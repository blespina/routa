"""NiceGUI HMI cockpit wiring form, JSON editor, validation, and chart."""

from __future__ import annotations

import asyncio
import copy
import inspect
import json
import math
import numbers
from collections.abc import Mapping
from contextlib import contextmanager
from decimal import Decimal
from typing import Any, Callable, Optional

from nicegui import ui

from routa.io.contracts import SCHEMA_VERSION
from routa.ui import chart_options, editor_view, form_view
from routa.ui.form_state import form_to_json, json_to_form
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT
from routa.ui.validation import (
    ScenarioIssue,
    ScenarioValidationResult,
    validate_scenario_dict,
)
from routa.ui.ws_client import WsClient

_DEBOUNCE_INTERVAL_MS = 200
_DEFAULT_SERVER_URL = "ws://127.0.0.1:8765"
_MAX_LOG_LINES = 200

_TAB_TO_PANEL: dict[str, str] = {
    "Scenario": "scenario",
    "Nodes": "nodes",
    "Vehicles": "vehicles",
    "Events": "events",
}

_COCKPIT_CSS = """
<style>
html, body { height: 100%; margin: 0; overflow: hidden; }
.nicegui-content {
  height: 100dvh;
  min-height: 0;
  padding: 0;
  gap: 0;
  overflow: hidden;
}
.routa-cockpit {
  height: 100dvh;
  overflow: hidden;
  box-sizing: border-box;
}
.routa-cockpit, .routa-cockpit * { box-sizing: border-box; }
.routa-sidebar { width: 380px; min-width: 380px; max-width: 380px; flex: 0 0 380px; }
.routa-timer-host { display: none; }
.routa-sidebar .q-tab-panel { overflow: visible; }
.routa-sidebar .nicegui-codemirror { width: 100%; max-width: 100%; }
.routa-header { height: 48px; flex-wrap: nowrap; display: flex; flex-direction: row; align-items: center; }
.routa-kpi-strip {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 0.5rem;
}
.routa-field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0.5rem;
}
.routa-field-grid > * { min-width: 0; }
.routa-cockpit .routa-status-badge {
  display: inline-flex;
  flex-direction: row;
  align-items: center;
  white-space: nowrap;
}
.routa-ws-badge { flex: 0 0 auto; }
.routa-hero { display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.routa-hero .nicegui-echart { flex: 1; min-height: 0; width: 100%; height: 100%; }
.routa-diagnostics-root { flex: 0 0 auto; }
.routa-diagnostics { display: flex; flex-direction: column; }
.routa-control-bar .q-slider { padding: 0 0.25rem; }
.routa-cockpit .q-tab-panel { transition: none !important; }
</style>
"""

_TONE_CLASSES: dict[str, tuple[str, ...]] = {
    "neutral": ("bg-slate-100", "border-slate-300", "text-slate-700"),
    "ok": ("bg-emerald-50", "border-emerald-200", "text-emerald-700"),
    "warn": ("bg-amber-50", "border-amber-300", "text-amber-900"),
    "error": ("bg-red-50", "border-red-200", "text-red-700"),
    "offline": ("bg-slate-100", "border-slate-300", "text-slate-600"),
}
_ICON_TONE_CLASSES: dict[str, str] = {
    "neutral": "text-slate-600",
    "ok": "text-emerald-700",
    "warn": "text-amber-800",
    "error": "text-red-700",
    "offline": "text-slate-600",
}
_ALL_TONE_CLASSES = " ".join(
    class_name
    for classes in _TONE_CLASSES.values()
    for class_name in classes
)
_ALL_ICON_TONE_CLASSES = " ".join(_ICON_TONE_CLASSES.values())

_CARD_CLASSES = (
    "w-full p-3 bg-white border border-slate-200 shadow-none"
)
_KPI_CARD_CLASSES = (
    "routa-kpi-card p-2.5 bg-white border border-slate-200 shadow-none"
)
_KPI_CAPTION_CLASSES = (
    "text-[11px] uppercase tracking-wide text-slate-500"
)


@contextmanager
def _sync_guard(holder: dict[str, Any]):
    """Suppress UI->state feedback loops during hydration and rebuilds."""
    prev = bool(holder.get("syncing", False))
    holder["syncing"] = True
    try:
        yield
    finally:
        holder["syncing"] = prev
        timer = holder.get("timer")
        if not prev and timer is not None:
            timer.cancel()
            holder["timer"] = None


async def auto_connect(holder: dict[str, Any]) -> None:
    """Automatically attempt connecting to the WebSocket server on startup."""
    if holder.get("client") is not None:
        return
    import sys
    ws_client_cls = getattr(sys.modules[__name__], "WsClient", WsClient)
    client = ws_client_cls(_DEFAULT_SERVER_URL)
    holder["client"] = client
    _refresh_view(holder)
    try:
        await client.connect()
    except Exception as exc:  # pragma: no cover - network failure UI
        client.snapshot.connection_error = str(exc)
        _append_log(holder, f"WebSocket connect failed: {exc}")
        _refresh_log_label(holder)
    _refresh_view(holder)


def ui_page() -> None:
    """Build the HMI cockpit page.

    Returns
    -------
    None
        Page builder; the NiceGUI page decorator registers the page.
    """
    ui.add_head_html(_COCKPIT_CSS)
    ui.query("body").classes("m-0 p-0 overflow-hidden bg-slate-100")
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    validation = validate_scenario_dict(document)
    holder: dict[str, Any] = {
        "document": document,
        "validation": validation,
        "scenario": validation.scenario,
        "editor": None,
        "json_touched": False,
        "syncing": False,
        "timer": None,
        "start_button": None,
        "cancel_button": None,
        "client": None,
        "chart": None,
        "step_index": 0,
        "max_step": 0,
        "follow_latest_step": True,
        "updating_slider": False,
        "log_lines": [],
        "last_ws_status": "WebSocket client: not connected",
        "last_counts": None,
        "form_renderers": {},
        "dirty_panels": set(),
        "sidebar_tabs": None,
        "timer_host": None,
        "scenario_state": {"dt_s": 60},
    }

    with ui.column().classes("w-screen h-screen overflow-hidden gap-0 routa-cockpit"):
        holder["timer_host"] = ui.element("div").classes(
            "routa-timer-host hidden"
        )
        _build_header(holder)
        with ui.row().classes("flex-1 w-full min-h-0 gap-0 overflow-hidden routa-workspace"):
            with ui.column().classes(
                "w-[380px] shrink-0 h-full bg-slate-50 border-r border-slate-200 "
                "flex flex-col overflow-hidden routa-sidebar"
            ):
                _build_sidebar(holder)
            with ui.column().classes(
                "flex-1 h-full p-3 gap-3 bg-slate-100 overflow-hidden routa-main"
            ):
                _build_kpi_strip(holder)
                _build_hero(holder)
                _build_control_bar(holder)
        _build_diagnostics(holder)

    ui.timer(0.2, lambda: _refresh_view(holder))
    ui.timer(0.2, lambda: asyncio.create_task(auto_connect(holder)), once=True)


def _secondary_button(
    text: str,
    on_click: Callable[[], Any],
    *,
    icon: str | None = None,
) -> ui.button:
    """Build an outlined secondary button."""
    button = ui.button(text, on_click=on_click, color=None, icon=icon)
    button.props("outline dense size=sm").classes("text-xs")
    return button


def _destructive_button(
    text: str,
    on_click: Callable[[], Any],
    *,
    icon: str = "delete",
) -> ui.button:
    """Build a flat destructive button."""
    button = ui.button(text, on_click=on_click, color=None, icon=icon)
    button.props("flat dense color=negative size=sm").classes("text-xs")
    return button


def _status_badge(
    *,
    extra_classes: str,
    text: str,
    icon_name: str,
    tone: str,
) -> dict[str, Any]:
    """Build a status badge pairing icon, text, and semantic color."""
    container = ui.row(wrap=False).classes(
        "routa-status-badge items-center gap-1.5 px-2 py-0.5 rounded border text-xs "
        f"{extra_classes} "
        + " ".join(_TONE_CLASSES[tone])
    )
    with container:
        icon = ui.icon(icon_name, size="14px").classes(
            _ICON_TONE_CLASSES[tone]
        )
        label = ui.label(text).classes("text-xs leading-none")
    return {
        "container": container,
        "icon": icon,
        "label": label,
        "text": text,
        "icon_name": icon_name,
        "tone": tone,
    }


def _set_status_badge(
    badge: dict[str, Any],
    *,
    text: str,
    icon_name: str,
    tone: str,
) -> None:
    """Update a status badge without relying on color alone."""
    if (
        badge.get("text") == text
        and badge.get("icon_name") == icon_name
        and badge.get("tone") == tone
    ):
        return
    badge["text"] = text
    badge["icon_name"] = icon_name
    badge["tone"] = tone
    badge["icon"].props["name"] = icon_name
    badge["icon"].classes(
        remove=_ALL_ICON_TONE_CLASSES,
        add=_ICON_TONE_CLASSES[tone],
    )
    badge["container"].classes(
        remove=_ALL_TONE_CLASSES,
        add=" ".join(_TONE_CLASSES[tone]),
    )
    badge["label"].set_text(text)


def _build_header(holder: dict[str, Any]) -> None:
    """Build the single-row cockpit header."""
    document = holder["document"]
    with ui.row(wrap=False).classes(
        "h-12 px-4 bg-slate-900 text-slate-100 border-b border-slate-800 "
        "flex items-center justify-between shrink-0 routa-header"
    ):
        with ui.row(wrap=False).classes("items-center gap-3"):
            ui.label("ROUTA").classes("font-semibold tracking-wider text-sm")
            holder["ws_badge"] = _status_badge(
                extra_classes="routa-ws-badge shrink-0",
                text="○ WS Offline",
                icon_name="wifi_off",
                tone="offline",
            )
            ui.label(f"schema v{SCHEMA_VERSION}").classes(
                "text-xs text-slate-400 font-mono"
            )
            run_label = ui.label(
                f"run_id: {document.get('run_id', '')}"
            ).classes(
                "routa-run-id text-xs text-slate-400 font-mono truncate min-w-0"
            )
            holder["run_id_label"] = run_label
        with ui.row(wrap=False).classes("items-center gap-2"):
            ui.button(
                "Load JSON", on_click=lambda: _load(holder)
            ).props("outline dense color=white").classes("text-xs")
            ui.button(
                "Export", on_click=lambda: _download(holder)
            ).props("outline dense color=white").classes("text-xs")


def _build_sidebar(holder: dict[str, Any]) -> None:
    """Build the sidebar tab navigation and panels."""
    document = holder["document"]
    with ui.tabs().classes(
        "routa-sidebar-tabs w-full bg-white border-b border-slate-200 shrink-0"
    ).mark("sidebar-tabs") as tabs:
        scenario_tab = ui.tab("Scenario")
        nodes_tab = ui.tab("Nodes")
        vehicles_tab = ui.tab("Vehicles")
        events_tab = ui.tab("Events")
    holder["sidebar_tabs"] = tabs

    def on_tab_change(event: Any) -> None:
        panel = _TAB_TO_PANEL.get(str(event.value))
        if panel and panel in holder.get("dirty_panels", ()):
            _flush_panel(holder, panel)

    tabs.on_value_change(on_tab_change)

    with ui.tab_panels(
        tabs,
        value=scenario_tab,
        animated=False,
        keep_alive=True,
    ).classes("flex-1 w-full overflow-y-auto p-3 bg-slate-50"):
        with ui.tab_panel(scenario_tab).classes("p-0 gap-3"):
            _build_scenario_sidebar(holder, document)
        with ui.tab_panel(nodes_tab).classes("p-0 gap-2"):
            holder["form_renderers"]["nodes"] = form_view.build_nodes_panel(
                document,
                on_change=lambda: _on_structure_change(holder),
            )
        with ui.tab_panel(vehicles_tab).classes("p-0 gap-2"):
            holder["form_renderers"][
                "vehicles"
            ] = form_view.build_vehicles_panel(
                document,
                on_change=lambda: _on_structure_change(holder),
            )
        with ui.tab_panel(events_tab).classes("p-0 gap-2"):
            holder["form_renderers"]["events"] = (
                form_view.build_events_panel(
                    document,
                    on_change=lambda: _schedule_validation(holder),
                )
            )


def _build_scenario_sidebar(
    holder: dict[str, Any], document: dict[str, Any]
) -> None:
    """Build the Scenario panel with form/JSON toggle and controls."""
    with ui.tabs().props("dense").classes(
        "routa-view-tabs w-full shrink-0 border-b border-slate-200 bg-white"
    ).mark("view-tabs") as view_tabs:
        structured_tab = ui.tab("Structured Form").mark(
            "view-tab-structured"
        )
        json_tab = ui.tab("JSON").mark("view-tab-json")
    with ui.tab_panels(
        view_tabs,
        value=structured_tab,
        animated=False,
        keep_alive=True,
    ).classes("w-full min-w-0"):
        with ui.tab_panel(structured_tab).classes("w-full min-w-0 p-1"):
            holder["form_renderers"][
                "scenario"
            ] = form_view.build_scenario_panel(
                document,
                on_change=lambda: _schedule_validation(holder),
                scenario_state=holder["scenario_state"],
            )
        with ui.tab_panel(json_tab).classes("w-full min-w-0 p-1"):
            text = form_to_json(document)
            editor = editor_view.build_json_editor(
                text,
                line_tooltips=_issue_line_tooltips(
                    text, holder["validation"].issues
                ),
                on_change=lambda event: _on_json_change(holder, event),
            ).classes("w-full min-w-0")
            holder["editor"] = editor

    with ui.card().classes(_CARD_CLASSES + " mt-2"):
        holder["validation_badge"] = _status_badge(
            extra_classes="routa-validation-badge",
            text="No validation issues",
            icon_name="check_circle",
            tone="ok",
        )
        issues_label = ui.label("").classes(
            "text-xs text-slate-600 whitespace-pre-wrap break-words"
        )
        holder["issues_label"] = issues_label
        _update_validation_display(holder, holder["validation"])
        with ui.row(wrap=False).classes("w-full items-center gap-2"):
            _secondary_button(
                "Validate",
                lambda: _validate_now(holder),
                icon="check",
            )
            _secondary_button(
                "Format JSON",
                lambda: _format(holder),
                icon="format_align_left",
            )
        server_url_input = ui.input(
            "Server URL", value=_DEFAULT_SERVER_URL
        ).props("dense outlined").classes("w-full")
        connect_button = _secondary_button(
            "Connect",
            lambda: None,
            icon="link",
        )

        async def connect_handler(event: Any) -> None:
            """Connect to the configured WebSocket server."""
            import sys
            ws_client_cls = getattr(sys.modules[__name__], "WsClient", WsClient)
            client = ws_client_cls(server_url_input.value)
            holder["client"] = client
            _refresh_view(holder)
            try:
                await client.connect()
            except Exception as exc:  # pragma: no cover - network failure UI
                client.snapshot.connection_error = str(exc)
                _append_log(holder, f"WebSocket connect failed: {exc}")
                _refresh_log_label(holder)
                _refresh_view(holder)
                return
            _append_log(holder, "WebSocket client: connected")
            _refresh_view(holder)

        connect_button.on_click(connect_handler)


def _build_kpi_strip(holder: dict[str, Any]) -> None:
    """Build the four-card KPI overview strip."""
    with ui.grid(columns=4).classes(
        "routa-kpi-strip w-full gap-2 shrink-0"
    ):
        for title in ("Status", "Objective", "Violations", "Step"):
            with ui.card().classes(_KPI_CARD_CLASSES):
                ui.label(title).classes(_KPI_CAPTION_CLASSES)
                if title == "Status":
                    holder["status_kpi"] = ui.label("IDLE").classes(
                        "text-base text-slate-800"
                    )
                elif title == "Objective":
                    holder["objective_kpi_value"] = ui.label("—").classes(
                        "text-base text-slate-800 font-mono"
                    )
                elif title == "Violations":
                    holder["violations_kpi_value"] = ui.label("0").classes(
                        "text-base text-slate-800 font-mono"
                    )
                else:
                    holder["step_kpi_value"] = ui.label("0 / 0").classes(
                        "text-base text-slate-800 font-mono"
                    )


def _build_hero(holder: dict[str, Any]) -> None:
    """Build the hero chart card filling the remaining viewport height."""
    scenario = holder.get("scenario")
    options = (
        chart_options.build_route_chart_options(scenario, None)
        if scenario is not None
        else {"series": []}
    )
    with ui.card().classes(
        "routa-hero flex-1 w-full p-2 bg-white border border-slate-200 "
        "shadow-none min-h-0 flex flex-col"
    ):
        chart = ui.echart(options=options).classes(
            "w-full h-full min-h-0"
        )
        holder["chart"] = chart


def _build_control_bar(holder: dict[str, Any]) -> None:
    """Build the run/cancel control bar with the scrub slider."""
    with ui.card().classes(
        "w-full px-3 py-2 bg-white border border-slate-200 shadow-none "
        "shrink-0 routa-control-bar"
    ):
        with ui.row().classes("w-full items-center gap-3"):
            async def run_handler(event: Any = None) -> None:
                """Start simulation run via WebSocket client."""
                client = holder.get("client")
                scenario = holder.get("scenario")
                validation = holder.get("validation")
                if validation is None or not validation.valid:
                    return
                if client is None or scenario is None:
                    _append_log(holder, "Cannot run: client or scenario missing")
                    _refresh_log_label(holder)
                    return
                snapshot = getattr(client, "snapshot", None)
                if snapshot is None or _read_field(snapshot, "disconnected"):
                    _append_log(holder, "Cannot run: WebSocket not connected")
                    _refresh_log_label(holder)
                    return
                try:
                    await client.start_simulation(scenario)
                    _append_log(holder, f"Simulation started: {scenario.payload.simulation_id}")
                except Exception as exc:
                    _append_log(holder, f"Start simulation failed: {exc}")
                    _refresh_log_label(holder)
                    return
                _refresh_view(holder)

            run_button = ui.button(
                "Run",
                icon="play_arrow",
            ).mark("run-button")
            run_button.on_click(run_handler)
            run_button.props("unelevated dense color=slate-900").classes(
                "routa-run-button text-xs bg-slate-900 text-white"
            )
            run_button.disabled = not holder["validation"].valid
            holder["start_button"] = run_button
            cancel_button = ui.button(
                "Cancel",
                on_click=lambda: _on_cancel_click(holder),
                icon="stop",
            )
            cancel_button.props("outline dense color=negative").classes(
                "routa-cancel-button text-xs"
            )
            cancel_button.disabled = True
            holder["cancel_button"] = cancel_button
            slider = ui.slider(
                min=0,
                max=1,
                step=1,
                value=0,
                on_change=lambda event: _on_step_change(holder, event),
            ).classes("flex-1")
            holder["step_slider"] = slider
            step_label = ui.label("t=0").classes(
                "text-xs font-mono text-slate-600 w-16 text-right"
            )
            holder["step_label"] = step_label


def _build_diagnostics(holder: dict[str, Any]) -> None:
    """Build the collapsed bottom diagnostics drawer."""
    with ui.expansion(
        "Diagnostics (Audit / StepResultDTO / Logs)",
        value=False,
        icon="terminal",
    ).classes(
        "w-full bg-white border-t border-slate-300 shrink-0 routa-diagnostics-root"
    ).props("dense header-class='text-xs font-medium text-slate-700 px-4 py-1.5'").mark("diagnostics-expansion"):
        with ui.tabs().classes(
            "routa-diagnostics-tabs w-full border-b border-slate-200"
        ) as tabs:
            audit_tab = ui.tab("audit.json")
            step_tab = ui.tab("StepResultDTO")
            log_tab = ui.tab("Stream Log")
        with ui.tab_panels(
            tabs,
            value=audit_tab,
            animated=False,
            keep_alive=True,
        ).classes(
            "w-full h-44 overflow-y-auto p-2 bg-slate-950 text-slate-100"
        ):
            with ui.tab_panel(audit_tab).classes("p-0"):
                audit_code = ui.code(
                    "{}", language="json"
                ).classes("text-xs")
                holder["audit_code"] = audit_code
            with ui.tab_panel(step_tab).classes("p-0"):
                step_code = ui.code(
                    "{}", language="json"
                ).classes("text-xs")
                holder["step_result_code"] = step_code
            with ui.tab_panel(log_tab).classes("p-0"):
                log_code = ui.code(
                    "\n".join(holder["log_lines"]) or "(empty)",
                    language="log",
                ).classes("text-xs")
                holder["log_code"] = log_code


def _on_cancel_click(holder: dict[str, Any]) -> None:
    """Open a confirmation dialog when an active run can be cancelled."""
    client = holder.get("client")
    snapshot = getattr(client, "snapshot", None) if client is not None else None
    if client is None or snapshot is None:
        return
    if _read_field(snapshot, "active_simulation_id") is None:
        return

    def confirm() -> Any:
        return client.cancel()

    with ui.dialog() as dialog, ui.card().classes("gap-2 p-3"):
        ui.label("Cancel active run?").classes(
            "text-sm font-semibold text-slate-800"
        )
        ui.label(
            "The active simulation run will be cancelled."
        ).classes("text-xs text-slate-600")
        with ui.row().classes("w-full justify-end gap-2"):
            _secondary_button(
                "Keep running",
                dialog.close,
                icon="play_arrow",
            )
            _destructive_button(
                "Cancel run",
                _confirmed_dialog_action(dialog, confirm),
                icon="stop",
            )
    dialog.open()


def _confirmed_dialog_action(
    dialog: Any, action: Callable[[], Any]
) -> Callable[[], Any]:
    """Close a dialog before running its confirmed action."""

    def handler() -> Any:
        dialog.close()
        return action()

    return handler


def _on_step_change(holder: dict[str, Any], event: Any) -> None:
    """Scrub cached client plans without requesting new server frames."""
    if holder.get("updating_slider"):
        return
    value = event.value
    index = int(value) if value is not None else 0
    if index < 0:
        index = 0
    holder["step_index"] = index
    holder["follow_latest_step"] = index >= int(holder.get("max_step", 0))
    client = holder.get("client")
    snapshot = getattr(client, "snapshot", None) if client is not None else None
    step_results = _snapshot_items(snapshot, "step_results")
    total_steps = len(step_results)
    _set_step_texts(holder, index, total_steps)
    _update_hero_chart(holder)
    _update_kpis(holder, snapshot)
    _update_step_result_diagnostic(holder)


def _set_step_texts(
    holder: dict[str, Any], index: int, total_steps: Optional[int] = None
) -> None:
    """Update the scrub readouts for ``t = index``."""
    max_step = int(holder.get("max_step", 0))
    if total_steps is None:
        total_steps = max_step + 1 if max_step > 0 or holder.get("max_step_has_items", True) else 0
    text = f"t={index}"
    step_label = holder.get("step_label")
    if step_label is not None:
        step_label.set_text(text)
    step_kpi = holder.get("step_kpi_value")
    if step_kpi is not None:
        if total_steps == 0:
            step_kpi.set_text("0 / 0")
        else:
            step_kpi.set_text(f"{index + 1} / {total_steps}")


def _refresh_view(holder: dict[str, Any]) -> None:
    """Refresh status, KPIs, hero chart, scrubber, and diagnostics."""
    document = holder["document"]
    run_label = holder.get("run_id_label")
    if run_label is not None:
        text = f"run_id: {document.get('run_id', '')}"
        if run_label.text != text:
            run_label.set_text(text)
    client = holder.get("client")
    snapshot = getattr(client, "snapshot", None) if client is not None else None
    _update_ws_badge(holder, snapshot)
    _update_step_and_chart(holder, snapshot)
    _update_kpis(holder, snapshot)
    _update_diagnostics(holder, client, snapshot)
    _update_cancel_state(holder, snapshot)


def _update_ws_badge(
    holder: dict[str, Any], snapshot: Any
) -> None:
    """Refresh the header WebSocket connection badge."""
    badge = holder.get("ws_badge")
    if badge is None:
        return
    client = holder.get("client")
    if client is None or snapshot is None:
        _set_status_badge(
            badge,
            text="○ WS Offline",
            icon_name="wifi_off",
            tone="offline",
        )
        return
    disconnected = _read_field(snapshot, "disconnected")
    connection_error = _read_field(snapshot, "connection_error")
    handshake = _read_field(snapshot, "handshake")
    connected = (
        handshake is not None
        and not disconnected
        and connection_error is None
    )
    if connected:
        _set_status_badge(
            badge,
            text="● WS Live",
            icon_name="wifi",
            tone="ok",
        )
    elif connection_error:
        _set_status_badge(
            badge,
            text="▲ WS Error",
            icon_name="error",
            tone="error",
        )
    elif disconnected:
        _set_status_badge(
            badge,
            text="○ WS Offline",
            icon_name="wifi_off",
            tone="offline",
        )
    else:
        _set_status_badge(
            badge,
            text="○ WS Connecting",
            icon_name="wifi",
            tone="neutral",
        )


def _update_kpis(holder: dict[str, Any], snapshot: Any) -> None:
    """Refresh the status, objective, and violation KPI values."""
    active = (
        snapshot is not None
        and _read_field(snapshot, "active_simulation_id") is not None
        and not _read_field(snapshot, "disconnected")
        and not _read_field(snapshot, "cancelled")
    )
    status_label = holder.get("status_kpi")
    if status_label is not None:
        status_text = "RUNNING" if active else "IDLE"
        if status_label.text != status_text:
            status_label.set_text(status_text)

    objective_val = holder.get("objective_kpi_value")
    if objective_val is not None:
        index = int(holder.get("step_index", 0))
        follow_latest = bool(holder.get("follow_latest_step", True))
        selected_step = _selected_step_result(snapshot, index, follow_latest)
        objective = _numeric_objective(selected_step)
        if objective is None:
            objective = _numeric_objective(
                _selected_plan(snapshot, index, follow_latest)
            )
        if objective is None:
            objective = _numeric_objective_from_audit(
                _selected_audit(snapshot, index, follow_latest)
            )
        objective_text = f"{objective:g}" if objective is not None else "—"
        if objective_val.text != objective_text:
            objective_val.set_text(objective_text)

    errors = _snapshot_items(snapshot, "errors")
    count = len(errors)
    violations_val = holder.get("violations_kpi_value")
    if violations_val is not None:
        text = str(count)
        if violations_val.text != text:
            violations_val.set_text(text)
        if count > 0:
            violations_val.classes(
                add="text-red-700 font-semibold", remove="text-slate-800"
            )
        else:
            violations_val.classes(
                add="text-slate-800", remove="text-red-700 font-semibold"
            )


def _update_step_and_chart(holder: dict[str, Any], snapshot: Any) -> None:
    """Refresh slider bounds, step readouts, chart, and plan caption."""
    step_results = _snapshot_items(snapshot, "step_results")
    total_steps = len(step_results)
    max_step = max(0, total_steps - 1)
    if holder.get("follow_latest_step", True):
        step_index = max_step
    else:
        step_index = min(max(int(holder.get("step_index", 0)), 0), max_step)
    holder["step_index"] = step_index
    holder["max_step"] = max_step
    slider = holder.get("step_slider")
    if slider is not None:
        holder["updating_slider"] = True
        try:
            if slider.max != max_step:
                slider.max = max_step
            if slider.value != step_index:
                slider.value = step_index
        finally:
            holder["updating_slider"] = False
    _set_step_texts(holder, step_index, total_steps)
    _update_hero_chart(holder)


def _selected_step_result(
    snapshot: Any, index: int, follow_latest: bool
) -> Any:
    """Resolve the currently selected cached step result."""
    step_results = _snapshot_items(snapshot, "step_results")
    if not step_results:
        return None
    selected = len(step_results) - 1 if follow_latest else index
    if 0 <= selected < len(step_results):
        return step_results[selected]
    return None


def _selected_plan(
    snapshot: Any, index: int, follow_latest: bool
) -> Any:
    """Resolve the plan for a step from cached step results or plans."""
    step_results = _snapshot_items(snapshot, "step_results")
    if step_results:
        step = _selected_step_result(snapshot, index, follow_latest)
        return _read_field(step, "plan") if step is not None else None
    plans = _snapshot_items(snapshot, "plans")
    if not plans:
        return None
    selected = len(plans) - 1 if follow_latest else index
    return plans[selected] if 0 <= selected < len(plans) else None


def _selected_audit(
    snapshot: Any, index: int, follow_latest: bool
) -> Any:
    """Resolve the currently selected cached audit record."""
    audits = _snapshot_items(snapshot, "audits")
    if not audits:
        return None
    selected = len(audits) - 1 if follow_latest else index
    if 0 <= selected < len(audits):
        return audits[selected]
    return None


def _numeric_objective_from_audit(audit: Any) -> float | None:
    """Extract an objective value from an audit record's runtime statistics."""
    runtime = _read_field(audit, "runtime")
    statistics = _read_field(runtime, "statistics")
    if statistics:
        for stat in statistics:
            name = _read_field(stat, "name")
            if name in ("objective_value", "objective"):
                val = _read_field(stat, "value")
                if isinstance(val, bool) or not isinstance(
                    val, (numbers.Real, Decimal)
                ):
                    continue
                try:
                    num = float(val)
                except (OverflowError, TypeError, ValueError):
                    continue
                if math.isfinite(num):
                    return num
    return None


def _read_field(obj: Any, name: str) -> Any:
    """Read a field from an attribute or mapping object.

    Mapping support covers snapshot/item field reads and test doubles; hero
    rendering and live client snapshots expect dataclass/DTO attributes.
    """
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        return obj.get(name)
    return getattr(obj, name, None)


def _numeric_objective(obj: Any) -> float | None:
    """Extract a finite numeric objective from a step result or plan."""
    candidates = [
        _read_field(obj, "objective"),
        _read_field(obj, "objective_value"),
    ]
    metrics = _read_field(obj, "metrics")
    if metrics is not None:
        candidates.extend(
            [
                _read_field(metrics, "objective_value"),
                _read_field(metrics, "objective"),
            ]
        )
    for candidate in candidates:
        if isinstance(candidate, bool) or not isinstance(
            candidate, (numbers.Real, Decimal)
        ):
            continue
        try:
            value = float(candidate)
        except (OverflowError, TypeError, ValueError):
            continue
        if math.isfinite(value):
            return value
    return None


def _update_hero_chart(holder: dict[str, Any]) -> None:
    """Render the selected cached plan in the hero ECharts element."""
    client = holder.get("client")
    snapshot = getattr(client, "snapshot", None) if client is not None else None
    index = int(holder.get("step_index", 0))
    plan = _selected_plan(
        snapshot, index, holder.get("follow_latest_step", True)
    )
    chart = holder.get("chart")
    scenario = holder.get("scenario")
    if chart is not None and scenario is not None:
        options = chart_options.build_route_chart_options(scenario, plan)
        if chart.options != options:
            chart.props["options"] = options
            chart.update()


def _update_diagnostics(
    holder: dict[str, Any], client: Any, snapshot: Any
) -> None:
    """Refresh audit JSON, selected step JSON, and bounded stream log."""
    audits = _snapshot_items(snapshot, "audits")
    audit_text = _pretty_json(audits[-1]) if audits else "{}"
    audit_code = holder.get("audit_code")
    if audit_code is not None and getattr(audit_code, "content", None) != audit_text:
        audit_code.content = audit_text

    _update_step_result_diagnostic(holder)

    status_message = _connection_message(client, snapshot)
    if status_message != holder.get("last_ws_status"):
        holder["last_ws_status"] = status_message
        _append_log(holder, status_message)

    step_results = _snapshot_items(snapshot, "step_results")
    plans = _snapshot_items(snapshot, "plans")
    errors = _snapshot_items(snapshot, "errors")
    counts = (len(step_results), len(plans), len(audits), len(errors))
    previous = holder.get("last_counts")
    if previous is not None:
        prev_steps, prev_plans, prev_audits, prev_errors = previous
        if len(step_results) > prev_steps:
            last = step_results[-1]
            outcome = _read_field(last, "outcome")
            _append_log(
                holder,
                f"step_result: {'' if outcome is None else _outcome_value(outcome)}",
            )
        if len(plans) > prev_plans:
            last_plan = plans[-1]
            plan_id = _read_field(last_plan, "plan_id")
            _append_log(
                holder,
                f"schedule_plan: {'' if plan_id is None else plan_id}",
            )
        if len(audits) > prev_audits:
            _append_log(holder, "audit_record received")
        if len(errors) > prev_errors:
            last_error = errors[-1]
            error_code = _read_field(last_error, "code")
            _append_log(
                holder,
                f"error: {'' if error_code is None else error_code}",
            )
    holder["last_counts"] = counts
    _refresh_log_label(holder)


def _update_step_result_diagnostic(holder: dict[str, Any]) -> None:
    """Show the currently selected step result as pretty JSON."""
    code = holder.get("step_result_code")
    if code is None:
        return
    client = holder.get("client")
    snapshot = getattr(client, "snapshot", None) if client is not None else None
    step = _selected_step_result(
        snapshot,
        int(holder.get("step_index", 0)),
        bool(holder.get("follow_latest_step", True)),
    )
    text = _pretty_json(step) if step is not None else "{}"
    if getattr(code, "content", None) != text:
        code.content = text


def _update_cancel_state(holder: dict[str, Any], snapshot: Any) -> None:
    """Enable Cancel only while a simulation is active."""
    cancel_button = holder.get("cancel_button")
    if cancel_button is None:
        return
    active = (
        snapshot is not None
        and _read_field(snapshot, "active_simulation_id") is not None
        and not _read_field(snapshot, "disconnected")
        and not _read_field(snapshot, "cancelled")
    )
    if cancel_button.disabled != (not active):
        cancel_button.disabled = not active


def _connection_message(client: Any, snapshot: Any) -> str:
    """Return the human-readable WebSocket connection state."""
    if client is None or snapshot is None:
        return "WebSocket client: not connected"
    if _read_field(snapshot, "disconnected"):
        return "WebSocket client: disconnected"
    connection_error = _read_field(snapshot, "connection_error")
    if connection_error:
        return f"WebSocket client: error ({connection_error})"
    if _read_field(snapshot, "handshake") is not None:
        plans = _snapshot_items(snapshot, "plans")
        return f"WebSocket client: connected ({len(plans)} plans)"
    return "WebSocket client: not connected"


def _append_log(holder: dict[str, Any], message: str) -> None:
    """Append one bounded stream-log line."""
    lines = holder.setdefault("log_lines", [])
    lines.append(message)
    if len(lines) > _MAX_LOG_LINES:
        del lines[:-_MAX_LOG_LINES]


def _refresh_log_label(holder: dict[str, Any]) -> None:
    """Render the bounded stream log in the diagnostics tab."""
    code = holder.get("log_code")
    if code is None:
        return
    text = "\n".join(holder.get("log_lines", [])) or "(empty)"
    if getattr(code, "content", None) != text:
        code.content = text


def _snapshot_items(snapshot: Any, name: str) -> list[Any]:
    """Return a snapshot list attribute or mapping entry as a list."""
    items = _read_field(snapshot, name)
    return list(items) if items else []


def _outcome_value(outcome: Any) -> str:
    """Return the public string value of a step outcome or enum."""
    if isinstance(outcome, Mapping):
        value = outcome.get("value")
    else:
        value = getattr(outcome, "value", outcome)
    return "" if value is None else str(value)


def _pretty_json(value: Any) -> str:
    """Render a contract value as pretty-printed JSON."""
    if value is None:
        return ""
    if hasattr(value, "canonical_dict"):
        data = value.canonical_dict()
    elif hasattr(value, "model_dump"):
        data = value.model_dump(mode="json")
    else:
        data = value
    try:
        return json.dumps(data, indent=2, default=str)
    except TypeError:
        return str(data)


def _update_validation_display(
    holder: dict[str, Any], result: ScenarioValidationResult
) -> None:
    """Update the validation badge and issue text."""
    badge = holder.get("validation_badge")
    if badge is not None:
        if result.valid:
            _set_status_badge(
                badge,
                text="No validation issues",
                icon_name="check_circle",
                tone="ok",
            )
        else:
            _set_status_badge(
                badge,
                text="Validation issues present",
                icon_name="error",
                tone="error",
            )
    issues_label = holder.get("issues_label")
    if issues_label is not None:
        text = "\n".join(
            f"{issue.path}: {issue.message}" for issue in result.issues
        )
        if issues_label.text != text:
            issues_label.set_text(text)


def _load(holder: dict[str, Any]) -> None:
    """Load a scenario JSON file selected via the upload widget."""
    with ui.dialog() as dialog, ui.card().classes("gap-2 p-3"):
        ui.label("Load scenario JSON").classes(
            "text-sm font-semibold text-slate-800"
        )
        ui.upload(
            on_upload=lambda event: _on_upload(holder, event, dialog)
        ).props("flat bordered").classes("w-full")
    dialog.open()


async def _on_upload(
    holder: dict[str, Any], event: Any, dialog: Any
) -> None:
    """Load an uploaded scenario file and close the dialog."""
    try:
        await _read_upload(holder, event.file)
    finally:
        dialog.close()


async def _read_upload(holder: dict[str, Any], file: Any) -> None:
    """Parse an uploaded scenario JSON file into the document."""
    try:
        content = file.read()
        if inspect.isawaitable(content):
            content = await content
        if isinstance(content, bytes):
            content = content.decode("utf-8")
        parsed = json_to_form(content)
    except (OSError, ValueError) as exc:
        _append_log(holder, f"Load JSON failed: {exc}")
        _refresh_log_label(holder)
        ui.notify(f"Load JSON failed: {exc}", type="negative")
        return

    preview = validate_scenario_dict(parsed)
    if preview.scenario is None:
        msg = (
            "; ".join(f"{i.path}: {i.message}" for i in preview.issues)
            or "invalid schema"
        )
        _append_log(holder, f"Load JSON rejected: {msg}")
        _refresh_log_label(holder)
        ui.notify(f"Load JSON rejected: {msg}", type="negative")
        return

    holder["document"].clear()
    holder["document"].update(parsed)
    holder["json_touched"] = False
    holder["step_index"] = 0
    holder["follow_latest_step"] = True
    with _sync_guard(holder):
        _validate_now(holder)
        _refresh_form_panels(holder)
    _refresh_view(holder)
    _update_hero_chart(holder)


def _download(holder: dict[str, Any]) -> None:
    """Offer the current document as a downloadable JSON file."""
    ui.download(
        form_to_json(holder["document"]).encode("utf-8"),
        filename="scenario.json",
        media_type="application/json",
    )


def _format(holder: dict[str, Any]) -> None:
    """Reformat the shared document as indented JSON."""
    parsed = json_to_form(form_to_json(holder["document"]))
    holder["document"].clear()
    holder["document"].update(parsed)
    with _sync_guard(holder):
        _validate_now(holder)
        _refresh_form_panels(holder)
    _refresh_view(holder)
    _update_hero_chart(holder)


def _validate_now(holder: dict[str, Any]) -> ScenarioValidationResult:
    """Run the shared validation pipeline over the document."""
    result = validate_scenario_dict(holder["document"])
    holder["validation"] = result
    if result.scenario is not None:
        holder["scenario"] = result.scenario
    if holder["editor"] is not None:
        text = form_to_json(holder["document"])
        with _sync_guard(holder):
            editor_view.update_json_editor_text(holder["editor"], text)
            holder["editor"].line_tooltips = _issue_line_tooltips(
                text, result.issues
            )
    if holder["start_button"] is not None:
        holder["start_button"].disabled = not result.valid
    _update_validation_display(holder, result)
    return result


def _on_structure_change(holder: dict[str, Any]) -> None:
    """Refresh dependent Events selects and schedule validation."""
    if holder.get("syncing"):
        return
    tabs = holder.get("sidebar_tabs")
    active_tab = getattr(tabs, "value", None) if tabs is not None else None
    active_panel = _TAB_TO_PANEL.get(str(active_tab), "scenario")
    if active_panel == "events":
        _flush_panel(holder, "events")
    else:
        holder.setdefault("dirty_panels", set()).add("events")
    _schedule_validation(holder)


def _flush_panel(holder: dict[str, Any], name: str) -> None:
    """Rebuild one form panel and clear its dirty flag."""
    renderer = holder.get("form_renderers", {}).get(name)
    if renderer is None:
        return
    holder.setdefault("dirty_panels", set()).discard(name)
    with _sync_guard(holder):
        renderer()


def _refresh_form_panels(holder: dict[str, Any]) -> None:
    """Rebuild the active form panel now and mark inactive ones dirty."""
    renderers = holder.get("form_renderers", {})
    dirty: set[str] = holder.setdefault("dirty_panels", set())
    dirty.update(renderers.keys())

    tabs = holder.get("sidebar_tabs")
    active_tab = getattr(tabs, "value", None) if tabs is not None else None
    active_panel = _TAB_TO_PANEL.get(str(active_tab), "scenario")
    _flush_panel(holder, active_panel)

    if active_panel != "events" and "events" in renderers:
        dirty.add("events")


def _schedule_validation(holder: dict[str, Any]) -> None:
    """Schedule a debounced validation run in a persistent slot."""
    if holder.get("syncing"):
        return
    timer = holder.get("timer")
    if timer is not None:
        timer.cancel()
    host = holder.get("timer_host")
    if host is None:
        return
    with host:
        holder["timer"] = ui.timer(
            _DEBOUNCE_INTERVAL_MS / 1000,
            lambda: _validate_now(holder),
            once=True,
        )


def _on_json_change(
    holder: dict[str, Any], event: Any
) -> None:
    """Apply a JSON editor text change to the shared document."""
    if holder.get("syncing"):
        return
    text = event.value
    try:
        parsed = json_to_form(text)
    except ValueError:
        holder["json_touched"] = True
        return
    holder["json_touched"] = False
    document = holder["document"]
    document.clear()
    document.update(parsed)
    with _sync_guard(holder):
        _validate_now(holder)
        _refresh_form_panels(holder)


def _issue_line_tooltips(
    text: str,
    issues: tuple[ScenarioIssue, ...],
) -> dict[int, str]:
    """Map validation issues to JSON line tooltips."""
    tooltips: dict[int, str] = {}
    for issue in issues:
        line = _find_line(text, issue.path)
        if line is not None:
            tooltips[line] = issue.message
    return tooltips


def _find_line(text: str, path: str) -> int | None:
    """Find the first line containing the last path segment."""
    last = path.split(".")[-1]
    for number, line in enumerate(text.splitlines(), start=1):
        if last in line:
            return number
    return None


__all__ = ["ui_page", "auto_connect"]
