"""NiceGUI HMI page wiring form, JSON editor, validation, and chart."""

from __future__ import annotations

import copy
from typing import Any

from nicegui import ui

from routa.ui import chart_options, editor_view, form_view
from routa.ui.form_state import form_to_json, json_to_form
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT
from routa.ui.validation import ScenarioIssue, ScenarioValidationResult, validate_scenario_dict
from routa.ui.ws_client import WsClient

_DEBOUNCE_INTERVAL_MS = 200
_DEFAULT_SERVER_URL = "ws://127.0.0.1:8765"


def ui_page() -> None:
    """Build the HMI page.

    Returns
    -------
    None
        Page builder; the NiceGUI page decorator registers the page.
    """
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    validation = validate_scenario_dict(document)
    holder: dict[str, Any] = {
        "document": document,
        "validation": validation,
        "editor": None,
        "json_touched": False,
        "timer": None,
        "start_button": None,
        "client": None,
    }

    with ui.card():
        with ui.row():
            ui.button("Load .json", on_click=lambda: _load(holder))
            ui.button("Download", on_click=lambda: _download(holder))
            ui.button("Format JSON", on_click=lambda: _format(holder))
            start_button = ui.button("Start", on_click=lambda: None)
            start_button.disabled = not validation.valid
            holder["start_button"] = start_button

    with ui.card():
        with ui.tabs():
            with ui.tab("Structured Form"):
                form_view.build_form(
                    document,
                    on_change=lambda: _schedule_validation(holder),
                )
            with ui.tab("JSON"):
                text = form_to_json(document)
                editor = editor_view.build_json_editor(
                    text,
                    line_tooltips=_issue_line_tooltips(text, validation.issues),
                    on_change=lambda event: _on_json_change(holder, event),
                )
                holder["editor"] = editor

    with ui.card():
        ui.label(
            "No validation issues" if validation.valid else "Validation issues present"
        )
        ui.button("Validate", on_click=lambda: _validate_now(holder))
        server_url_input = ui.input("Server URL", value=_DEFAULT_SERVER_URL)
        connect_button = ui.button("Connect")
        status_label = ui.label("WebSocket client: not connected")

        async def connect_handler(event: Any) -> None:
            """Connect to the configured WebSocket server."""
            client = WsClient(server_url_input.value)
            await client.connect()
            holder["client"] = client
            status_label.set_text("WebSocket client: connected")

        connect_button.on_click(connect_handler)

    scenario = validation.scenario
    if scenario is None:
        return
    options = chart_options.build_route_chart_options(scenario, None)
    chart = ui.echart(options=options).classes("w-full aspect-square")

    def refresh_chart() -> None:
        """Refresh chart options from the latest plan snapshot."""
        client = holder.get("client")
        if client is None or scenario is None:
            return
        snapshot = client.snapshot
        plan = snapshot.plans[-1] if snapshot.plans else None
        options = chart_options.build_route_chart_options(scenario, plan)
        chart.options = options
        chart.update()
        if snapshot.disconnected:
            status_label.set_text("WebSocket client: disconnected")
        elif snapshot.handshake is not None:
            status_label.set_text(
                f"WebSocket client: connected ({len(snapshot.plans)} plans)"
            )

    ui.timer(0.2, refresh_chart)


def _load(holder: dict[str, Any]) -> None:
    """Load a scenario JSON file selected via the upload widget."""
    upload = ui.upload()
    upload.on_upload(lambda event: _read_upload(holder, event.file))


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


def _download(holder: dict[str, Any]) -> None:
    """Offer the current document as a downloadable JSON file."""
    ui.download(
        form_to_json(holder["document"]),
        filename="scenario.json",
        media_type="application/json",
    )


def _format(holder: dict[str, Any]) -> None:
    """Reformat the shared document as indented JSON."""
    holder["document"] = json_to_form(form_to_json(holder["document"]))
    _validate_now(holder)


def _validate_now(holder: dict[str, Any]) -> ScenarioValidationResult:
    """Run the shared validation pipeline over the document."""
    result = validate_scenario_dict(holder["document"])
    holder["validation"] = result
    if holder["editor"] is not None:
        text = form_to_json(holder["document"])
        editor_view.update_json_editor_text(holder["editor"], text)
        holder["editor"].line_tooltips = _issue_line_tooltips(
            text, result.issues
        )
    if holder["start_button"] is not None:
        holder["start_button"].disabled = not result.valid
    return result


def _schedule_validation(holder: dict[str, Any]) -> None:
    """Schedule a debounced validation run."""
    if holder["timer"] is not None:
        holder["timer"].cancel()
    holder["timer"] = ui.timer(
        _DEBOUNCE_INTERVAL_MS,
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
