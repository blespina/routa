"""NiceGUI HMI cockpit wiring form, JSON editor, validation, and chart."""

from __future__ import annotations

import copy
import json
from typing import Any, Callable

from nicegui import ui

from routa.io.contracts import SCHEMA_VERSION, StepOutcome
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
  --nicegui-default-padding: 0.5rem;
  --nicegui-default-gap: 0.5rem;
  box-sizing: border-box;
}
.routa-cockpit, .routa-cockpit * { box-sizing: border-box; }
.routa-cockpit .nicegui-card,
.routa-cockpit .nicegui-tab-panel,
.routa-cockpit .nicegui-expansion-content {
  padding: 0.5rem;
  gap: 0.5rem;
}
.routa-cockpit .nicegui-card { align-items: stretch; }
.routa-cockpit .nicegui-tab-panel { align-items: stretch; }
.routa-cockpit .nicegui-expansion-content { padding: 0; gap: 0; display: block; }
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
.routa-cockpit .routa-kpi-card {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  justify-content: space-between;
  padding: 0.35rem 0.5rem;
  gap: 0.125rem;
}
.routa-field-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  column-gap: 0.5rem;
  row-gap: 0.25rem;
}
.routa-field-grid > * { min-width: 0; }
.routa-cockpit .routa-status-badge {
  display: inline-flex;
  flex-direction: row;
  align-items: center;
  gap: 0.25rem;
  white-space: nowrap;
}
.routa-ws-badge { flex: 0 0 auto; }
.routa-hero { display: flex; flex-direction: column; min-height: 0; overflow: hidden; }
.routa-hero .routa-hero-caption { height: 14px; }
.routa-hero .nicegui-echart { flex: 1; min-height: 0; width: 100%; height: 100%; }
.routa-diagnostics-root { flex: 0 0 auto; }
.routa-diagnostics-root .nicegui-expansion-content { padding: 0; gap: 0; display: block; }
.routa-diagnostics { display: flex; flex-direction: column; }
.routa-diagnostics .nicegui-tab-panel {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  height: 100%;
  padding: 0.25rem;
  gap: 0.25rem;
  overflow-y: auto;
}
.routa-diagnostics .q-tab-panels,
.routa-diagnostics .q-tab-panel { height: 100%; min-height: 0; }
.routa-cockpit .routa-control-bar { min-height: 48px; flex-wrap: nowrap; align-items: center; }
.routa-control-bar .q-slider { padding: 0 0.25rem; }
.routa-cockpit .q-tab-panel { transition: none !important; }
</style>
"""

_TONE_CLASSES: dict[str, tuple[str, ...]] = {
    "neutral": ("bg-slate-100", "border-slate-300", "text-slate-700"),
    "ok": ("bg-emerald-50", "border-emerald-300", "text-emerald-800"),
    "warn": ("bg-amber-50", "border-amber-300", "text-amber-900"),
    "error": ("bg-red-50", "border-red-300", "text-red-800"),
}
_ICON_TONE_CLASSES: dict[str, str] = {
    "neutral": "text-slate-600",
    "ok": "text-emerald-700",
    "warn": "text-amber-800",
    "error": "text-red-700",
}
_ALL_TONE_CLASSES = " ".join(
    class_name
    for classes in _TONE_CLASSES.values()
    for class_name in classes
)
_ALL_ICON_TONE_CLASSES = " ".join(_ICON_TONE_CLASSES.values())

_OUTCOME_DISPLAY: dict[StepOutcome, tuple[str, str, str]] = {
    StepOutcome.VALID_PLAN: ("Valid plan", "check_circle", "ok"),
    StepOutcome.INFEASIBLE: ("Infeasible", "warning", "warn"),
    StepOutcome.DOMAIN_REJECTED: ("Domain rejected", "error", "error"),
    StepOutcome.MALFORMED_INPUT: ("Malformed input", "error", "error"),
    StepOutcome.INTERNAL_ERROR: ("Internal error", "error", "error"),
}

_SECONDARY_CLASSES = "border-slate-400 text-slate-800"
_DESTRUCTIVE_CLASSES = "text-red-800 border-red-400"
_CARD_CLASSES = (
    "w-full min-w-0 p-2 gap-2 border border-slate-300 "
    "bg-white shadow-none rounded-md"
)
_KPI_CARD_CLASSES = (
    "routa-kpi-card h-16 min-w-0 p-1.5 gap-0 border border-slate-300 "
    "bg-white shadow-none rounded-md"
)
_KPI_CAPTION_CLASSES = (
    "text-[11px] font-medium uppercase tracking-wide text-slate-600"
)


def ui_page() -> None:
    """Build the HMI cockpit page.

    Returns
    -------
    None
        Page builder; the NiceGUI page decorator registers the page.
    """
    ui.add_head_html(_COCKPIT_CSS)
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    validation = validate_scenario_dict(document)
    holder: dict[str, Any] = {
        "document": document,
        "validation": validation,
        "scenario": validation.scenario,
        "editor": None,
        "json_touched": False,
        "timer": None,
        "start_button": None,
        "cancel_button": None,
        "client": None,
        "chart": None,
        "step_index": 0,
        "max_step": 0,
        "follow_latest_step": True,
        "updating_slider": False,
        "log_lines": ["WebSocket client: not connected"],
        "last_ws_status": "WebSocket client: not connected",
        "last_counts": None,
        "form_renderers": {},
        "timer_host": None,
    }

    with ui.element("div").classes(
        "routa-cockpit h-screen overflow-hidden flex flex-col gap-0 min-h-0 min-w-0"
    ):
        holder["timer_host"] = ui.element("div").classes(
            "routa-timer-host hidden"
        )
        _build_header(holder)
        with ui.element("div").classes(
            "routa-workspace flex flex-1 min-h-0 min-w-0 overflow-hidden"
        ):
            with ui.element("aside").classes(
                "routa-sidebar w-[380px] shrink-0 h-full overflow-y-auto "
                "border-r border-slate-300 bg-slate-50 flex flex-col min-h-0"
            ):
                _build_sidebar(holder)
            with ui.element("main").classes(
                "routa-main flex-1 min-w-0 h-full min-h-0 flex flex-col "
                "overflow-hidden p-0 gap-0 bg-slate-50"
            ):
                _build_kpi_strip(holder)
                _build_hero(holder)
                _build_control_bar(holder)
        _build_diagnostics(holder)

    ui.timer(0.2, lambda: _refresh_view(holder))


def _secondary_button(
    text: str,
    on_click: Callable[[], Any],
    *,
    icon: str | None = None,
) -> ui.button:
    """Build an outlined secondary button."""
    button = ui.button(text, on_click=on_click, color=None, icon=icon)
    button.props("outline flat").classes(_SECONDARY_CLASSES)
    return button


def _destructive_button(
    text: str,
    on_click: Callable[[], Any],
    *,
    icon: str = "delete",
) -> ui.button:
    """Build an outlined destructive button."""
    button = ui.button(text, on_click=on_click, color=None, icon=icon)
    button.props("outline").classes(_DESTRUCTIVE_CLASSES)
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
        "routa-status-badge items-center gap-1 rounded border "
        f"px-1.5 py-0.5 text-xs font-medium {extra_classes} "
        + " ".join(_TONE_CLASSES[tone])
    )
    with container:
        icon = ui.icon(icon_name).classes(
            f"text-sm {_ICON_TONE_CLASSES[tone]}"
        )
        label = ui.label(text).classes("text-xs font-medium leading-none")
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
        "routa-header h-12 w-full shrink-0 items-center gap-3 "
        "border-b border-slate-300 bg-white px-3"
    ):
        ui.label("ROUTA").classes(
            "text-sm font-bold tracking-widest text-slate-800 shrink-0"
        )
        holder["ws_badge"] = _status_badge(
            extra_classes="routa-ws-badge shrink-0",
            text="Disconnected",
            icon_name="cloud_off",
            tone="error",
        )
        ui.label(f"schema_version: {SCHEMA_VERSION}").classes(
            "font-mono text-xs text-slate-600 whitespace-nowrap shrink-0"
        )
        run_label = ui.label(
            f"run_id: {document.get('run_id', '')}"
        ).classes(
            "routa-run-id font-mono text-xs text-slate-600 truncate min-w-0"
        )
        holder["run_id_label"] = run_label
        ui.element("div").classes("flex-1 min-w-0")
        _secondary_button(
            "Load JSON", lambda: _load(holder), icon="upload"
        ).classes("shrink-0")
        _secondary_button(
            "Export", lambda: _download(holder), icon="download"
        ).classes("shrink-0")


def _build_sidebar(holder: dict[str, Any]) -> None:
    """Build the sidebar tab navigation and panels."""
    document = holder["document"]
    with ui.tabs().props("dense").classes(
        "routa-sidebar-tabs sticky top-0 z-10 w-full shrink-0 "
        "border-b border-slate-300 bg-white"
    ).mark("sidebar-tabs") as tabs:
        scenario_tab = ui.tab("Scenario")
        nodes_tab = ui.tab("Nodes")
        vehicles_tab = ui.tab("Vehicles")
        events_tab = ui.tab("Events")
    with ui.tab_panels(
        tabs,
        value=scenario_tab,
        animated=False,
        keep_alive=True,
    ).classes("w-full min-w-0 min-h-0 flex-1 bg-slate-50"):
        with ui.tab_panel(scenario_tab).classes("w-full min-w-0 min-h-0 p-2"):
            _build_scenario_sidebar(holder, document)
        with ui.tab_panel(nodes_tab).classes("w-full min-w-0 min-h-0 p-2"):
            holder["form_renderers"]["nodes"] = form_view.build_nodes_panel(
                document,
                on_change=lambda: _on_structure_change(holder),
            )
        with ui.tab_panel(vehicles_tab).classes("w-full min-w-0 min-h-0 p-2"):
            holder["form_renderers"][
                "vehicles"
            ] = form_view.build_vehicles_panel(
                document,
                on_change=lambda: _on_structure_change(holder),
            )
        with ui.tab_panel(events_tab).classes("w-full min-w-0 min-h-0 p-2"):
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
        "routa-view-tabs w-full shrink-0 border-b border-slate-300 bg-white"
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
            client = WsClient(server_url_input.value)
            try:
                await client.connect()
            except Exception as exc:  # pragma: no cover - network failure UI
                _append_log(holder, f"WebSocket connect failed: {exc}")
                _refresh_log_label(holder)
                return
            holder["client"] = client
            _append_log(holder, "WebSocket client: connected")
            _refresh_view(holder)

        connect_button.on_click(connect_handler)


def _build_kpi_strip(holder: dict[str, Any]) -> None:
    """Build the four-card KPI overview strip."""
    with ui.element("div").classes(
        "routa-kpi-strip w-full shrink-0"
    ):
        with ui.card().classes(_KPI_CARD_CLASSES):
            ui.label("Status").classes(_KPI_CAPTION_CLASSES)
            holder["status_kpi"] = _status_badge(
                extra_classes="routa-kpi-status min-w-0",
                text="Idle",
                icon_name="radio_button_unchecked",
                tone="neutral",
            )
        with ui.card().classes(_KPI_CARD_CLASSES):
            ui.label("Objective").classes(_KPI_CAPTION_CLASSES)
            ui.label("—").classes(
                "font-mono text-sm text-slate-800 leading-none"
            )
        with ui.card().classes(_KPI_CARD_CLASSES):
            ui.label("Violations").classes(_KPI_CAPTION_CLASSES)
            holder["violations_kpi"] = _status_badge(
                extra_classes="routa-kpi-violations min-w-0",
                text="0 errors",
                icon_name="check_circle",
                tone="ok",
            )
            outcome_label = ui.label("last outcome: —").classes(
                "font-mono text-[10px] text-slate-500 truncate min-w-0"
            )
            holder["violations_outcome"] = outcome_label
        with ui.card().classes(_KPI_CARD_CLASSES):
            ui.label("Step").classes(_KPI_CAPTION_CLASSES)
            step_value = ui.label("t = 0").classes(
                "font-mono text-sm text-slate-800 leading-none"
            )
            holder["step_kpi_value"] = step_value


def _build_hero(holder: dict[str, Any]) -> None:
    """Build the hero chart card filling the remaining viewport height."""
    scenario = holder.get("scenario")
    options = (
        chart_options.build_route_chart_options(scenario, None)
        if scenario is not None
        else {"series": []}
    )
    with ui.card().classes(
        "routa-hero flex-1 min-h-0 w-full overflow-hidden flex flex-col "
        "p-0 gap-0 border border-slate-300 bg-white shadow-none rounded-md"
    ):
        with ui.row(wrap=False).classes(
            "w-full shrink-0 items-center gap-2 routa-hero-caption"
        ):
            ui.label("Route / Network").classes(
                "text-xs font-semibold uppercase tracking-wide text-slate-600"
            )
            plan_label = ui.label("plan_id: —").classes(
                "font-mono text-xs text-slate-500 truncate min-w-0"
            )
            holder["plan_id_label"] = plan_label
        chart = ui.echart(options=options).classes(
            "w-full h-full min-h-0"
        )
        holder["chart"] = chart


def _build_control_bar(holder: dict[str, Any]) -> None:
    """Build the run/cancel control bar with the scrub slider."""
    with ui.row(wrap=False).classes(
        "routa-control-bar w-full shrink-0 items-center gap-2 "
        "border-t border-slate-300 bg-white px-2 py-0"
    ):
        run_button = ui.button(
            "Run",
            on_click=lambda: None,
            color=None,
            icon="play_arrow",
        )
        run_button.props("unelevated").classes(
            "routa-run-button bg-slate-900 text-white shrink-0"
        )
        run_button.disabled = not holder["validation"].valid
        holder["start_button"] = run_button
        cancel_button = ui.button(
            "Cancel",
            on_click=lambda: _on_cancel_click(holder),
            color=None,
            icon="stop",
        )
        cancel_button.props("outline").classes(
            "routa-cancel-button text-red-800 border-red-400 shrink-0"
        )
        cancel_button.disabled = True
        holder["cancel_button"] = cancel_button
        slider = ui.slider(
            min=0,
            max=0,
            step=1,
            value=0,
            on_change=lambda event: _on_step_change(holder, event),
        ).props("dense").classes("flex-1 min-w-0")
        holder["step_slider"] = slider
        step_label = ui.label("t = 0").classes(
            "font-mono text-xs text-slate-700 shrink-0"
        )
        holder["step_label"] = step_label


def _build_diagnostics(holder: dict[str, Any]) -> None:
    """Build the collapsed bottom diagnostics drawer."""
    with ui.expansion(
        "Diagnostics",
        value=False,
        icon="analytics",
    ).classes(
        "routa-diagnostics-root w-full shrink-0 "
        "border-t border-slate-300 bg-white"
    ).mark("diagnostics-expansion"):
        with ui.element("div").classes(
            "routa-diagnostics h-48 min-h-0 w-full overflow-hidden "
            "flex flex-col"
        ):
            with ui.tabs().props("dense").classes(
                "w-full shrink-0 border-b border-slate-300 bg-slate-50"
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
                "w-full flex-1 min-h-0 overflow-hidden"
            ):
                with ui.tab_panel(audit_tab).classes(
                    "routa-diagnostics-panel w-full h-full min-h-0 "
                    "overflow-y-auto p-2"
                ):
                    audit_label = ui.label("").classes(
                        "font-mono text-xs text-slate-800 "
                        "whitespace-pre-wrap break-all w-full"
                    )
                    holder["audit_label"] = audit_label
                with ui.tab_panel(step_tab).classes(
                    "routa-diagnostics-panel w-full h-full min-h-0 "
                    "overflow-y-auto p-2"
                ):
                    step_label = ui.label("").classes(
                        "font-mono text-xs text-slate-800 "
                        "whitespace-pre-wrap break-all w-full"
                    )
                    holder["step_result_label"] = step_label
                with ui.tab_panel(log_tab).classes(
                    "routa-diagnostics-panel w-full h-full min-h-0 "
                    "overflow-y-auto p-2"
                ):
                    log_label = ui.label(
                        "\n".join(holder["log_lines"])
                    ).classes(
                        "font-mono text-xs text-slate-800 "
                        "whitespace-pre-wrap break-all w-full"
                    )
                    holder["log_label"] = log_label


def _on_cancel_click(holder: dict[str, Any]) -> None:
    """Open a confirmation dialog when an active run can be cancelled."""
    client = holder.get("client")
    snapshot = getattr(client, "snapshot", None) if client is not None else None
    if client is None or snapshot is None:
        return
    if getattr(snapshot, "active_simulation_id", None) is None:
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
    _set_step_texts(holder, index)
    _update_hero_chart(holder)
    _update_step_result_diagnostic(holder)


def _set_step_texts(holder: dict[str, Any], index: int) -> None:
    """Update the scrub readouts for ``t = index``."""
    text = f"t = {index}"
    step_label = holder.get("step_label")
    if step_label is not None:
        step_label.set_text(text)
    step_kpi = holder.get("step_kpi_value")
    if step_kpi is not None:
        step_kpi.set_text(text)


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
    _update_kpis(holder, snapshot)
    _update_step_and_chart(holder, snapshot)
    _update_diagnostics(holder, client, snapshot)
    _update_cancel_state(holder, snapshot)


def _update_ws_badge(
    holder: dict[str, Any], snapshot: Any
) -> None:
    """Refresh the header WebSocket connection badge."""
    badge = holder.get("ws_badge")
    if badge is None:
        return
    connected = (
        snapshot is not None
        and getattr(snapshot, "handshake", None) is not None
        and not getattr(snapshot, "disconnected", False)
        and getattr(snapshot, "connection_error", None) is None
    )
    if connected:
        _set_status_badge(
            badge,
            text="Connected",
            icon_name="check_circle",
            tone="ok",
        )
    else:
        _set_status_badge(
            badge,
            text="Disconnected",
            icon_name="cloud_off",
            tone="error",
        )


def _update_kpis(holder: dict[str, Any], snapshot: Any) -> None:
    """Refresh the status and violation KPI badges."""
    step_results = _snapshot_items(snapshot, "step_results")
    last_outcome = step_results[-1].outcome if step_results else None
    cancelled = bool(getattr(snapshot, "cancelled", False)) if snapshot else False
    status_badge = holder.get("status_kpi")
    if status_badge is not None:
        if cancelled:
            _set_status_badge(
                status_badge,
                text="Cancelled",
                icon_name="warning",
                tone="warn",
            )
        elif last_outcome is None:
            _set_status_badge(
                status_badge,
                text="Idle",
                icon_name="radio_button_unchecked",
                tone="neutral",
            )
        else:
            text, icon_name, tone = _OUTCOME_DISPLAY.get(
                last_outcome,
                (_outcome_value(last_outcome), "error", "error"),
            )
            _set_status_badge(
                status_badge,
                text=text,
                icon_name=icon_name,
                tone=tone,
            )
    errors = _snapshot_items(snapshot, "errors")
    count = len(errors)
    violations_badge = holder.get("violations_kpi")
    if violations_badge is not None:
        if count:
            suffix = "error" if count == 1 else "errors"
            _set_status_badge(
                violations_badge,
                text=f"{count} {suffix}",
                icon_name="error",
                tone="error",
            )
        else:
            _set_status_badge(
                violations_badge,
                text="0 errors",
                icon_name="check_circle",
                tone="ok",
            )
    outcome_label = holder.get("violations_outcome")
    if outcome_label is not None:
        last_text = (
            f"last outcome: {_outcome_value(last_outcome)}"
            if last_outcome is not None
            else "last outcome: —"
        )
        if outcome_label.text != last_text:
            outcome_label.set_text(last_text)


def _update_step_and_chart(holder: dict[str, Any], snapshot: Any) -> None:
    """Refresh slider bounds, step readouts, chart, and plan caption."""
    step_results = _snapshot_items(snapshot, "step_results")
    max_step = max(0, len(step_results) - 1)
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
    _set_step_texts(holder, step_index)
    _update_hero_chart(holder)


def _selected_plan(
    snapshot: Any, index: int, follow_latest: bool
) -> Any:
    """Resolve the plan for a step from cached step results or plans."""
    step_results = _snapshot_items(snapshot, "step_results")
    if step_results:
        selected = len(step_results) - 1 if follow_latest else index
        if 0 <= selected < len(step_results):
            return getattr(step_results[selected], "plan", None)
        return None
    plans = _snapshot_items(snapshot, "plans")
    if not plans:
        return None
    selected = len(plans) - 1 if follow_latest else index
    return plans[selected] if 0 <= selected < len(plans) else None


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
    plan_label = holder.get("plan_id_label")
    if plan_label is not None:
        text = (
            f"plan_id: {plan.plan_id}"
            if plan is not None and getattr(plan, "plan_id", None)
            else "plan_id: —"
        )
        if plan_label.text != text:
            plan_label.set_text(text)


def _update_diagnostics(
    holder: dict[str, Any], client: Any, snapshot: Any
) -> None:
    """Refresh audit JSON, selected step JSON, and bounded stream log."""
    audits = _snapshot_items(snapshot, "audits")
    audit_text = _pretty_json(audits[-1]) if audits else ""
    audit_label = holder.get("audit_label")
    if audit_label is not None and audit_label.text != audit_text:
        audit_label.set_text(audit_text)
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
            _append_log(
                holder,
                f"step_result: {_outcome_value(last.outcome)}",
            )
        if len(plans) > prev_plans:
            last_plan = plans[-1]
            _append_log(
                holder,
                f"schedule_plan: {getattr(last_plan, 'plan_id', '')}",
            )
        if len(audits) > prev_audits:
            _append_log(holder, "audit_record received")
        if len(errors) > prev_errors:
            last_error = errors[-1]
            _append_log(
                holder,
                f"error: {getattr(last_error, 'code', '')}",
            )
    holder["last_counts"] = counts
    _refresh_log_label(holder)


def _update_step_result_diagnostic(holder: dict[str, Any]) -> None:
    """Show the currently selected step result as pretty JSON."""
    label = holder.get("step_result_label")
    if label is None:
        return
    client = holder.get("client")
    snapshot = getattr(client, "snapshot", None) if client is not None else None
    step_results = _snapshot_items(snapshot, "step_results")
    index = int(holder.get("step_index", 0))
    step = step_results[index] if 0 <= index < len(step_results) else None
    text = _pretty_json(step) if step is not None else ""
    if label.text != text:
        label.set_text(text)


def _update_cancel_state(holder: dict[str, Any], snapshot: Any) -> None:
    """Enable Cancel only while a simulation is active."""
    cancel_button = holder.get("cancel_button")
    if cancel_button is None:
        return
    active = (
        snapshot is not None
        and getattr(snapshot, "active_simulation_id", None) is not None
        and not getattr(snapshot, "disconnected", False)
        and not getattr(snapshot, "cancelled", False)
    )
    if cancel_button.disabled != (not active):
        cancel_button.disabled = not active


def _connection_message(client: Any, snapshot: Any) -> str:
    """Return the human-readable WebSocket connection state."""
    if client is None or snapshot is None:
        return "WebSocket client: not connected"
    if getattr(snapshot, "disconnected", False):
        return "WebSocket client: disconnected"
    connection_error = getattr(snapshot, "connection_error", None)
    if connection_error:
        return f"WebSocket client: error ({connection_error})"
    if getattr(snapshot, "handshake", None) is not None:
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
    label = holder.get("log_label")
    if label is None:
        return
    text = "\n".join(holder.get("log_lines", []))
    if label.text != text:
        label.set_text(text)


def _snapshot_items(snapshot: Any, name: str) -> list[Any]:
    """Return a snapshot list attribute or an empty list."""
    if snapshot is None:
        return []
    items = getattr(snapshot, name, None)
    return list(items) if items else []


def _outcome_value(outcome: Any) -> str:
    """Return the public string value of a step outcome or enum."""
    return str(getattr(outcome, "value", outcome))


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
        upload = ui.upload().props("flat bordered").classes("w-full")

        def handler(event: Any) -> None:
            _read_upload(holder, event.file)
            dialog.close()

        upload.on_upload(handler)
    dialog.open()


def _read_upload(holder: dict[str, Any], file: Any) -> None:
    """Parse an uploaded scenario JSON file into the document."""
    text = file.read()
    if isinstance(text, bytes):
        text = text.decode("utf-8")
    try:
        parsed = json_to_form(text)
    except ValueError:
        return
    holder["document"].clear()
    holder["document"].update(parsed)
    _validate_now(holder)
    _refresh_form_panels(holder)


def _download(holder: dict[str, Any]) -> None:
    """Offer the current document as a downloadable JSON file."""
    ui.download(
        form_to_json(holder["document"]),
        filename="scenario.json",
        media_type="application/json",
    )


def _format(holder: dict[str, Any]) -> None:
    """Reformat the shared document as indented JSON."""
    parsed = json_to_form(form_to_json(holder["document"]))
    holder["document"].clear()
    holder["document"].update(parsed)
    _validate_now(holder)
    _refresh_form_panels(holder)


def _validate_now(holder: dict[str, Any]) -> ScenarioValidationResult:
    """Run the shared validation pipeline over the document."""
    result = validate_scenario_dict(holder["document"])
    holder["validation"] = result
    if result.scenario is not None:
        holder["scenario"] = result.scenario
    if holder["editor"] is not None:
        text = form_to_json(holder["document"])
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
    renderer = holder.get("form_renderers", {}).get("events")
    if renderer is not None:
        renderer()
    _schedule_validation(holder)


def _refresh_form_panels(holder: dict[str, Any]) -> None:
    """Rebuild form panels after replacing the shared document."""
    for renderer in holder.get("form_renderers", {}).values():
        renderer()


def _schedule_validation(holder: dict[str, Any]) -> None:
    """Schedule a debounced validation run in a persistent slot."""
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


__all__ = ["ui_page"]
