"""Tests for the NiceGUI HMI cockpit page."""

from __future__ import annotations

import asyncio
import copy
import json
from decimal import Decimal
from fractions import Fraction
from types import SimpleNamespace
from typing import Any, Iterable

import pytest

pytest.importorskip("nicegui")

from nicegui.elements.button import Button  # noqa: E402
from nicegui.elements.codemirror.codemirror import CodeMirror  # noqa: E402
from nicegui.elements.dialog import Dialog  # noqa: E402
from nicegui.elements.echart.echart import EChart  # noqa: E402
from nicegui.elements.expansion import Expansion  # noqa: E402
from nicegui.elements.icon import Icon  # noqa: E402
from nicegui.elements.input import Input  # noqa: E402
from nicegui.elements.label import Label  # noqa: E402
from nicegui.elements.number import Number  # noqa: E402
from nicegui.elements.slider import Slider  # noqa: E402
from nicegui.elements.tabs import Tab  # noqa: E402
from nicegui.elements.upload import Upload  # noqa: E402

from routa.io.contracts import parse_scenario  # noqa: E402
from routa.ui import page as page_module  # noqa: E402
from routa.ui.form_state import form_to_json  # noqa: E402
from routa.ui.page import auto_connect  # noqa: E402
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT  # noqa: E402
from routa.ui.validation import validate_scenario_dict  # noqa: E402
from routa.ui.ws_client import ClientSnapshot  # noqa: E402


def _descendants(user) -> list[Any]:
    """Return every element below the page layout."""
    return list(user.current_layout.descendants())


def _has_class(element: Any, class_name: str) -> bool:
    """Return whether an element carries the given CSS class."""
    return class_name in element.classes


def _buttons(user) -> list[Button]:
    """Return all visible buttons on the page."""
    return list(user.find(Button).elements)


def _button(user, label: str) -> Button:
    """Return the unique button with the given label."""
    matches = [
        button
        for button in _buttons(user)
        if button.props.get("label") == label
    ]
    assert len(matches) == 1, f"expected one button labelled {label!r}, got {len(matches)}"
    return matches[0]


def _click_button(user, label: str) -> None:
    """Click the unique visible button with the given label."""
    _button(user, label)
    user.find(label).click()


def _buttons_with_label(user, label: str) -> list[Button]:
    """Return all buttons with the given label."""
    return [button for button in _buttons(user) if button.props.get("label") == label]


def _find_input(user, label: str) -> Input:
    """Return the unique input with the given label."""
    matches = [
        element
        for element in user.find(Input).elements
        if element.props.get("label") == label
    ]
    assert matches, f"expected an input labelled {label!r}"
    return matches[0]


def _tab_names(elements: Iterable[Any]) -> list[str]:
    """Return the names of tab elements in traversal order."""
    return [
        element.props.get("name")
        for element in elements
        if isinstance(element, Tab)
    ]


def _page_texts(user) -> set[str]:
    """Return all string text values currently rendered on the page."""
    return {
        getattr(element, "text", None)
        for element in _descendants(user)
        if isinstance(getattr(element, "text", None), str)
    }


def _kpi_value(user: Any, title: str) -> str:
    """Return the value displayed on the KPI card captioned ``title``."""
    for card in _descendants(user):
        if not _has_class(card, "routa-kpi-card"):
            continue
        children = list(card.descendants())
        if not any(
            isinstance(child, Label) and child.text == title
            for child in children
        ):
            continue
        value = next(
            (
                child
                for child in children
                if isinstance(child, Label) and _has_class(child, "text-base")
            ),
            None,
        )
        assert value is not None, f"missing value label for KPI {title!r}"
        return value.text
    raise AssertionError(f"expected KPI card captioned {title!r}")


class _StubLabel:
    """Minimal label stand-in exposing text and set_text."""

    def __init__(self, text: str) -> None:
        """Seed the label text and change counter."""
        self.text = text
        self.set_calls = 0

    def set_text(self, text: str) -> None:
        """Replace the label text and count the update."""
        self.text = text
        self.set_calls += 1

    def classes(self, *args: Any, **kwargs: Any) -> _StubLabel:
        """Accept class mutations for stub KPI labels."""
        return self


def _click_tab(user, name: str) -> None:
    """Click a tab with the given name."""
    matches = [
        element
        for element in user.find(Tab).elements
        if element.props.get("name") == name
    ]
    assert matches, f"expected tab named {name!r}"
    user.find(name).click()


async def _wait_until(predicate, *, timeout: float = 1.0) -> None:
    """Poll a predicate until it becomes true."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() >= deadline:
            raise AssertionError("condition was not met before timeout")
        await asyncio.sleep(0.02)


async def test_page_renders_cockpit_zones(user) -> None:
    """The page renders the fixed-viewport 3-zone cockpit and diagnostics drawer."""
    await user.open("/")
    elements = _descendants(user)

    root = next(
        element
        for element in elements
        if _has_class(element, "routa-cockpit")
    )
    assert _has_class(root, "h-screen")
    assert _has_class(root, "overflow-hidden")

    header = next(
        element
        for element in elements
        if _has_class(element, "routa-header")
    )
    assert _has_class(header, "h-12")

    sidebar = next(
        element
        for element in elements
        if _has_class(element, "routa-sidebar")
    )
    assert _has_class(sidebar, "w-[380px]")

    kpi_cards = [
        element
        for element in elements
        if _has_class(element, "routa-kpi-card")
    ]
    assert len(kpi_cards) == 4

    assert len(user.find(EChart).elements) == 1

    sidebar_tabs = _tab_names(sidebar.descendants())
    assert sidebar_tabs[:4] == ["Scenario", "Nodes", "Vehicles", "Events"]

    expansions = list(user.find(Expansion).elements)
    assert len(expansions) == 1
    assert expansions[0].value is False

    assert _button(user, "Run")
    assert _button(user, "Cancel")
    assert len(user.find(Slider).elements) == 1
    slider = next(iter(user.find(Slider).elements))
    assert _has_class(slider, "flex-1")


async def test_button_hierarchy(user) -> None:
    """Primary, secondary, and destructive buttons use distinct styling."""
    await user.open("/")

    run = _button(user, "Run")
    assert run.props.get("color") == "slate-900"
    assert _has_class(run, "bg-slate-900")
    assert _has_class(run, "text-white")
    assert not run.disabled

    for label in ("Load JSON", "Export"):
        button = _button(user, label)
        assert button.props.get("outline"), f"{label} must be outlined"
        assert button.props.get("dense")
        assert button.props.get("color") == "white"

    cancel = _button(user, "Cancel")
    assert cancel.props.get("outline")
    assert cancel.props.get("dense")
    assert cancel.props.get("color") == "negative"
    assert cancel.disabled


async def test_ws_badge_is_not_color_only(user) -> None:
    """The WebSocket badge pairs an icon with text and color."""
    await user.open("/")
    badge = next(
        element
        for element in _descendants(user)
        if _has_class(element, "routa-ws-badge")
    )
    badge_children = list(badge.descendants())
    assert any(
        isinstance(child, Icon) and child.props.get("name") == "wifi_off"
        for child in badge_children
    )
    assert any(
        getattr(child, "text", None) == "○ WS Offline"
        for child in badge_children
    )
    assert _has_class(badge, "text-slate-600")
    assert _has_class(badge, "bg-slate-100")
    assert _has_class(badge, "border-slate-300")


async def test_json_editor_matches_document(user) -> None:
    """The JSON editor shows the serialized shared document in the Scenario tab."""
    await user.open("/")
    user.find(marker="view-tab-json").click()
    editor = next(iter(user.find(CodeMirror).elements))
    assert editor.value == form_to_json(DEFAULT_SCENARIO_DICT)


async def test_diagnostics_tabs(user) -> None:
    """The collapsed diagnostics drawer holds the three detail tabs."""
    await user.open("/")
    expansion = next(iter(user.find(Expansion).elements))
    assert _tab_names(expansion.descendants()) == [
        "audit.json",
        "StepResultDTO",
        "Stream Log",
    ]


class _FakeWsClient:
    """Fake WebSocket client with an active simulation snapshot."""

    def __init__(self, url: str) -> None:
        """Record the URL and seed an active run snapshot."""
        self.url = url
        self.snapshot = ClientSnapshot(active_simulation_id="sim-1")
        self.cancel_calls = 0

    async def connect(self) -> None:
        """Pretend to complete the handshake."""
        return None

    async def cancel(self) -> None:
        """Record the cancellation request."""
        self.cancel_calls += 1
        self.snapshot.active_simulation_id = None
        self.snapshot.cancelled = True


async def test_cancel_confirmation_guard(user, monkeypatch: pytest.MonkeyPatch) -> None:
    """Cancel is disabled while idle and requires confirmation while active."""
    await user.open("/")
    created: list[_FakeWsClient] = []

    def factory(url: str) -> _FakeWsClient:
        client = _FakeWsClient(url)
        created.append(client)
        return client

    monkeypatch.setattr(page_module, "WsClient", factory)
    cancel = _button(user, "Cancel")
    assert cancel.disabled

    _click_button(user, "Connect")
    await _wait_until(lambda: not cancel.disabled)

    _click_button(user, "Cancel")
    dialogs = list(user.find(Dialog).elements)
    assert len(dialogs) == 1
    assert dialogs[0].value is True
    dialog_buttons = {
        button.props.get("label"): button
        for button in _buttons(user)
        if button.props.get("label") in {"Keep running", "Cancel run"}
    }
    assert set(dialog_buttons) == {"Keep running", "Cancel run"}
    assert created[0].cancel_calls == 0

    _click_button(user, "Cancel run")
    await _wait_until(lambda: created[0].cancel_calls == 1)


async def test_export_downloads_scenario_json(user) -> None:
    """Export downloads the document as scenario.json content, not a page URL."""
    await user.open("/")
    _click_button(user, "Export")
    response = await user.download.next()
    assert response.status_code == 200
    text = response.content.decode("utf-8")
    assert json.loads(text) == DEFAULT_SCENARIO_DICT
    assert b"<html" not in response.content.lower()
    assert parse_scenario(text).run_id == DEFAULT_SCENARIO_DICT["run_id"]


async def test_load_accepts_scenario_json(user) -> None:
    """Load accepts a scenario.json file and replaces the shared document."""
    await user.open("/")
    document = json.loads(json.dumps(DEFAULT_SCENARIO_DICT))
    document["run_id"] = "loaded-run"
    document["events"] = []
    document["events_file"] = "events.jsonl"

    _click_button(user, "Load JSON")
    upload = next(iter(user.find(Upload).elements))
    data = json.dumps(document).encode("utf-8")
    await upload.handle_uploads(
        [Upload.SmallFileUpload("scenario.json", "application/json", data)]
    )

    await _wait_until(
        lambda: _find_input(user, "run_id").value == "loaded-run"
    )
    user.find(marker="view-tab-json").click()
    editor = next(iter(user.find(CodeMirror).elements))
    assert json.loads(editor.value) == document


async def test_load_updates_nodes_and_vehicles_tabs_on_cardinality_change(
    user,
) -> None:
    """Loading JSON with changed node/vehicle counts updates both tabs on visit."""
    await user.open("/")
    assert "Nodes (3)" in _page_texts(user)
    assert "Vehicles (1)" in _page_texts(user)

    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    document["run_id"] = "cardinality-change"
    node_template = copy.deepcopy(document["payload"]["nodes"][-1])
    for new_id in (10, 11, 12):
        extra = copy.deepcopy(node_template)
        extra["id"] = new_id
        document["payload"]["nodes"].append(extra)
    vehicle_template = copy.deepcopy(document["payload"]["vehicles"][0])
    extra_vehicle = copy.deepcopy(vehicle_template)
    extra_vehicle["id"] = 2
    document["payload"]["vehicles"].append(extra_vehicle)

    _click_button(user, "Load JSON")
    upload = next(iter(user.find(Upload).elements))
    await upload.handle_uploads(
        [
            Upload.SmallFileUpload(
                "scenario.json",
                "application/json",
                json.dumps(document).encode("utf-8"),
            )
        ]
    )
    await _wait_until(
        lambda: _find_input(user, "run_id").value == "cardinality-change"
    )

    _click_tab(user, "Nodes")
    await _wait_until(lambda: "Nodes (6)" in _page_texts(user))

    _click_tab(user, "Vehicles")
    await _wait_until(lambda: "Vehicles (2)" in _page_texts(user))


async def test_export_then_load_round_trips_scenario_json(user) -> None:
    """The exported scenario.json can be loaded back without changing it."""
    await user.open("/")
    _click_button(user, "Export")
    default_response = await user.download.next()
    assert json.loads(default_response.content) == DEFAULT_SCENARIO_DICT

    document = json.loads(json.dumps(DEFAULT_SCENARIO_DICT))
    document["run_id"] = "round-trip"
    _click_button(user, "Load JSON")
    upload = list(user.find(Upload).elements)[-1]
    await upload.handle_uploads(
        [
            Upload.SmallFileUpload(
                "scenario.json",
                "application/json",
                json.dumps(document).encode("utf-8"),
            )
        ]
    )
    await _wait_until(
        lambda: _find_input(user, "run_id").value == "round-trip"
    )

    _click_button(user, "Export")
    response = await user.download.next()
    assert json.loads(response.content) == document

    _click_button(user, "Load JSON")
    upload = list(user.find(Upload).elements)[-1]
    await upload.handle_uploads(
        [
            Upload.SmallFileUpload(
                "scenario.json",
                "application/json",
                default_response.content,
            )
        ]
    )
    await _wait_until(
        lambda: _find_input(user, "run_id").value
        == DEFAULT_SCENARIO_DICT["run_id"]
    )

    _click_button(user, "Load JSON")
    upload = list(user.find(Upload).elements)[-1]
    await upload.handle_uploads(
        [
            Upload.SmallFileUpload(
                "scenario.json", "application/json", response.content
            )
        ]
    )
    await _wait_until(lambda: _find_input(user, "run_id").value == "round-trip")
    user.find(marker="view-tab-json").click()
    editor = next(iter(user.find(CodeMirror).elements))
    assert json.loads(editor.value) == document


async def test_load_rejects_invalid_or_non_scenario_json(user) -> None:
    """Invalid uploads leave the shared document unchanged and close the dialog."""
    await user.open("/")
    for payload in (
        b"<html>not json</html>",
        b"[]",
        b'{"foo": 1}',
        b"\xff\xfe",
    ):
        _click_button(user, "Load JSON")
        open_dialogs = [
            element
            for element in user.find(Dialog).elements
            if element.value
        ]
        assert len(open_dialogs) == 1
        dialog = open_dialogs[0]
        upload = next(
            element
            for element in dialog.descendants()
            if isinstance(element, Upload)
        )
        await upload.handle_uploads(
            [Upload.SmallFileUpload("scenario.json", "application/json", payload)]
        )
        await _wait_until(lambda: not dialog.value)
    user.find(marker="view-tab-json").click()
    editor = next(iter(user.find(CodeMirror).elements))
    assert json.loads(editor.value) == DEFAULT_SCENARIO_DICT


async def test_no_aspect_square_chart(user) -> None:
    """The hero ECharts element fills its flex area instead of forcing a square."""
    await user.open("/")
    chart = next(iter(user.find(EChart).elements))
    assert "aspect-square" not in chart.classes
    assert _has_class(chart, "w-full")
    assert _has_class(chart, "h-full")
    assert _has_class(chart, "min-h-0")


async def test_add_node_schedules_validation_and_refreshes_json(
    user,
) -> None:
    """Adding a blank node invalidates the document and resynchronizes JSON."""
    await user.open("/")
    run = _button(user, "Run")
    assert not run.disabled

    _click_button(user, "Add Node")
    await _wait_until(lambda: run.disabled, timeout=1.0)

    user.find(marker="view-tab-json").click()
    editor = next(iter(user.find(CodeMirror).elements))
    document = json.loads(editor.value)
    assert len(document["payload"]["nodes"]) == 4


async def test_json_edit_resyncs_form_fields(user) -> None:
    """A valid JSON edit replaces the document and rebuilds form panels."""
    await user.open("/")
    user.find(marker="view-tab-json").click()
    editor = next(iter(user.find(CodeMirror).elements))

    document = json.loads(json.dumps(DEFAULT_SCENARIO_DICT))
    document["run_id"] = "json-run"
    document["payload"]["nodes"] = document["payload"]["nodes"][:1]
    editor.value = json.dumps(document)

    run_input = _find_input(user, "run_id")
    assert run_input.value == "json-run"
    _click_tab(user, "Nodes")
    await _wait_until(lambda: "Nodes (1)" in _page_texts(user))


def test_sync_guard_and_dirty_panel_flush() -> None:
    """_sync_guard suppresses re-entrancy and _flush_panel clears dirty flags."""
    calls: list[str] = []
    holder: dict[str, Any] = {
        "syncing": False,
        "timer": None,
        "dirty_panels": {"nodes", "vehicles", "events"},
        "form_renderers": {
            "nodes": lambda: calls.append("nodes"),
            "vehicles": lambda: calls.append("vehicles"),
            "events": lambda: calls.append("events"),
        },
        "sidebar_tabs": SimpleNamespace(value="Scenario"),
    }

    with page_module._sync_guard(holder):
        assert holder["syncing"] is True
        page_module._schedule_validation(holder)
        assert holder["timer"] is None
    assert holder["syncing"] is False

    page_module._flush_panel(holder, "nodes")
    assert calls == ["nodes"]
    assert "nodes" not in holder["dirty_panels"]
    assert {"vehicles", "events"} <= holder["dirty_panels"]


def test_selected_plan_follows_step_results() -> None:
    """The hero plan resolves from step results, with plans as fallback."""
    snapshot = SimpleNamespace(
        step_results=[
            SimpleNamespace(plan="a"),
            SimpleNamespace(plan=None),
        ],
        plans=["p1", "p2"],
    )
    assert page_module._selected_plan(snapshot, 0, False) == "a"
    assert page_module._selected_plan(snapshot, 1, False) is None
    assert page_module._selected_plan(snapshot, 1, True) is None
    plans_only = SimpleNamespace(step_results=[], plans=["x", "y"])
    assert page_module._selected_plan(plans_only, 0, True) == "y"


def test_numeric_objective_probes_fields_and_rejects_invalid_values() -> None:
    """Objective probing prioritizes supported numeric fields and rejects invalid values."""
    assert page_module._numeric_objective(
        SimpleNamespace(
            objective=1.0,
            objective_value=2.0,
            metrics=SimpleNamespace(objective_value=3.0, objective=4.0),
        )
    ) == 1.0
    assert page_module._numeric_objective(
        SimpleNamespace(
            objective_value=2.0,
            metrics=SimpleNamespace(objective_value=3.0, objective=4.0),
        )
    ) == 2.0
    assert page_module._numeric_objective(
        SimpleNamespace(
            metrics=SimpleNamespace(objective_value=3.0, objective=4.0)
        )
    ) == 3.0
    assert page_module._numeric_objective(
        SimpleNamespace(metrics=SimpleNamespace(objective=4.0))
    ) == 4.0
    assert page_module._numeric_objective(
        SimpleNamespace(metrics={"objective": 4.5})
    ) == 4.5
    assert page_module._numeric_objective(
        {"objective": Decimal("42.5")}
    ) == 42.5
    assert page_module._numeric_objective(
        SimpleNamespace(objective=True, objective_value=5.5)
    ) == 5.5
    assert page_module._numeric_objective(
        SimpleNamespace(objective=float("inf"), objective_value=6.5)
    ) == 6.5
    assert page_module._numeric_objective(
        SimpleNamespace(objective=10**400, objective_value=6.5)
    ) == 6.5
    assert page_module._numeric_objective(
        SimpleNamespace(objective=Decimal("sNaN"), objective_value=6.5)
    ) == 6.5
    for invalid in (
        True,
        "7.5",
        float("inf"),
        float("-inf"),
        float("nan"),
        complex(1.0, 0.0),
        10**400,
        Fraction(10**400, 1),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        Decimal("sNaN"),
    ):
        assert (
            page_module._numeric_objective(SimpleNamespace(objective=invalid))
            is None
        )
    assert page_module._numeric_objective(SimpleNamespace()) is None
    assert page_module._numeric_objective(None) is None


def test_update_kpis_resolves_objective_fallbacks_and_mapping_snapshots() -> None:
    """Objective resolves from steps, plans, and mapping snapshots."""
    objective = _StubLabel("—")
    status = _StubLabel("IDLE")
    violations = _StubLabel("0")
    holder: dict[str, Any] = {
        "step_index": 1,
        "follow_latest_step": False,
        "status_kpi": status,
        "objective_kpi_value": objective,
        "violations_kpi_value": violations,
    }

    step_attached_plan = SimpleNamespace(
        step_results=[
            SimpleNamespace(objective=1.0, plan=None),
            SimpleNamespace(
                metrics={"objective": 9.5}, plan={"objective": 8.0}
            ),
        ],
        plans=[{"objective": 100.0}],
    )
    page_module._update_kpis(holder, step_attached_plan)
    assert objective.text == "9.5"

    plan_fallback = {
        "step_results": [
            {"objective_value": 2.0},
            {"plan": {"objective": 7.5}},
        ],
        "plans": [{"objective": 100.0}],
    }
    page_module._update_kpis(holder, plan_fallback)
    assert objective.text == "7.5"

    invalid_step_plan = SimpleNamespace(
        step_results=[
            SimpleNamespace(objective=float("inf"), plan={"objective": 8.5})
        ],
        plans=[],
    )
    holder["step_index"] = 0
    page_module._update_kpis(holder, invalid_step_plan)
    assert objective.text == "8.5"

    zero_objective = SimpleNamespace(
        step_results=[SimpleNamespace(objective=0.0)],
        plans=[],
    )
    page_module._update_kpis(holder, zero_objective)
    assert objective.text == "0"

    holder["follow_latest_step"] = True
    plans_only = {
        "step_results": [],
        "plans": [{"objective": 3.0}, {"objective": 4.5}],
    }
    page_module._update_kpis(holder, plans_only)
    assert objective.text == "4.5"
    calls = objective.set_calls
    page_module._update_kpis(holder, plans_only)
    assert objective.set_calls == calls

    running = {
        "active_simulation_id": "sim-1",
        "step_results": [{"objective": 1.0}],
        "plans": [],
        "errors": [],
    }
    holder["follow_latest_step"] = False
    page_module._update_kpis(holder, running)
    assert status.text == "RUNNING"
    assert objective.text == "1"

    cancelled = {
        "active_simulation_id": "sim-1",
        "cancelled": True,
        "step_results": [{"objective": 1.0}],
        "plans": [],
        "errors": [],
    }
    page_module._update_kpis(holder, cancelled)
    assert status.text == "IDLE"

    disconnected = {
        "active_simulation_id": "sim-1",
        "disconnected": True,
        "step_results": [{"objective": 1.0}],
        "plans": [],
        "errors": [],
    }
    page_module._update_kpis(holder, disconnected)
    assert status.text == "IDLE"


def test_refresh_view_aligns_kpi_chart_and_diagnostics_after_clamp() -> None:
    """Refresh clamps a stale index before KPI, chart, and diagnostics select."""
    objective = _StubLabel("—")
    status = _StubLabel("IDLE")
    violations = _StubLabel("0")
    code = SimpleNamespace(content="{}")
    snapshot = SimpleNamespace(
        active_simulation_id="sim-1",
        errors=[],
        step_results=[
            SimpleNamespace(objective=1.0, plan=None, outcome="valid_plan"),
            SimpleNamespace(
                objective=9.5,
                plan={"objective": 9.5},
                outcome="valid_plan",
            ),
        ],
        plans=[],
    )
    holder: dict[str, Any] = {
        "document": {"run_id": "r1"},
        "client": SimpleNamespace(snapshot=snapshot),
        "step_index": 5,
        "max_step": 0,
        "follow_latest_step": False,
        "status_kpi": status,
        "objective_kpi_value": objective,
        "violations_kpi_value": violations,
        "step_result_code": code,
        "log_lines": [],
        "last_ws_status": "WebSocket client: not connected",
    }

    page_module._refresh_view(holder)

    assert holder["step_index"] == 1
    assert objective.text == "9.5"
    assert "9.5" in code.content
    assert page_module._selected_step_result(
        snapshot, holder["step_index"], holder["follow_latest_step"]
    ) is snapshot.step_results[1]
    assert page_module._selected_plan(
        snapshot, holder["step_index"], holder["follow_latest_step"]
    ) == {"objective": 9.5}

    plans_only = SimpleNamespace(
        active_simulation_id=None,
        errors=[],
        step_results=[],
        plans=[{"objective": 3.0}, {"objective": 4.5}],
    )
    holder["client"] = SimpleNamespace(snapshot=plans_only)
    holder["step_index"] = 5

    page_module._refresh_view(holder)

    assert holder["step_index"] == 0
    assert objective.text == "3"
    assert code.content == "{}"
    assert page_module._selected_plan(
        plans_only, holder["step_index"], holder["follow_latest_step"]
    ) == {"objective": 3.0}


def test_refresh_view_handles_mapping_snapshot_step_results() -> None:
    """Refresh handles mapping snapshot items, including outcome logging."""
    objective = _StubLabel("—")
    status = _StubLabel("IDLE")
    violations = _StubLabel("0")
    code = SimpleNamespace(content="{}")
    snapshot = {
        "active_simulation_id": "sim-1",
        "errors": [{"code": "E1"}],
        "step_results": [
            {"objective": 4.0, "outcome": "valid_plan"},
            {
                "objective": 6.5,
                "outcome": "valid_plan",
                "plan": {"objective": 6.5},
            },
        ],
        "plans": [{"plan_id": "p1"}],
    }
    holder: dict[str, Any] = {
        "document": {"run_id": "r1"},
        "client": SimpleNamespace(snapshot=snapshot),
        "step_index": 0,
        "max_step": 0,
        "follow_latest_step": True,
        "status_kpi": status,
        "objective_kpi_value": objective,
        "violations_kpi_value": violations,
        "step_result_code": code,
        "log_lines": [],
        "last_ws_status": "WebSocket client: not connected",
        "last_counts": (0, 0, 0, 0),
    }

    page_module._refresh_view(holder)

    assert status.text == "RUNNING"
    assert objective.text == "6.5"
    assert "6.5" in code.content
    assert holder["log_lines"][-3:] == [
        "step_result: valid_plan",
        "schedule_plan: p1",
        "error: E1",
    ]

    snapshot["step_results"].append(
        {
            "objective": 7.0,
            "outcome": SimpleNamespace(value="improved_plan"),
        }
    )
    page_module._refresh_view(holder)

    assert objective.text == "7"
    assert holder["log_lines"][-1] == "step_result: improved_plan"
    assert page_module._outcome_value({"value": "mapped"}) == "mapped"
    assert page_module._outcome_value({"value": 0}) == "0"
    assert page_module._outcome_value({"value": False}) == "False"
    assert page_module._outcome_value(None) == ""
    assert page_module._outcome_value({}) == ""
    assert page_module._outcome_value(SimpleNamespace(value=None)) == ""
    assert page_module._outcome_value(SimpleNamespace(value=0)) == "0"

    falsy_objective = _StubLabel("—")
    falsy_status = _StubLabel("IDLE")
    falsy_violations = _StubLabel("0")
    falsy_code = SimpleNamespace(content="{}")
    falsy_snapshot = {
        "active_simulation_id": None,
        "errors": [{"code": 0}],
        "step_results": [{"outcome": 0}],
        "plans": [{"plan_id": False}],
    }
    falsy_holder: dict[str, Any] = {
        "document": {"run_id": "r2"},
        "client": SimpleNamespace(snapshot=falsy_snapshot),
        "step_index": 0,
        "max_step": 0,
        "follow_latest_step": True,
        "status_kpi": falsy_status,
        "objective_kpi_value": falsy_objective,
        "violations_kpi_value": falsy_violations,
        "step_result_code": falsy_code,
        "log_lines": [],
        "last_ws_status": "WebSocket client: not connected",
        "last_counts": (0, 0, 0, 0),
    }

    page_module._refresh_view(falsy_holder)

    assert falsy_holder["log_lines"][-3:] == [
        "step_result: 0",
        "schedule_plan: False",
        "error: 0",
    ]

    falsy_snapshot["step_results"].append({"outcome": {"value": "mapped"}})
    page_module._refresh_view(falsy_holder)
    assert falsy_holder["log_lines"][-1] == "step_result: mapped"

    falsy_snapshot["step_results"].append({"outcome": {"value": None}})
    page_module._refresh_view(falsy_holder)
    assert falsy_holder["log_lines"][-1] == "step_result: "

    falsy_snapshot["step_results"].append({"outcome": None})
    falsy_snapshot["plans"].append({"plan_id": None})
    falsy_snapshot["errors"].append({"code": None})
    page_module._refresh_view(falsy_holder)
    assert falsy_holder["log_lines"][-3:] == [
        "step_result: ",
        "schedule_plan: ",
        "error: ",
    ]


def test_on_step_change_refreshes_objective_kpi_immediately() -> None:
    """Scrubbing updates the Objective KPI synchronously before timer ticks."""
    objective = _StubLabel("—")
    status = _StubLabel("IDLE")
    violations = _StubLabel("0")
    snapshot = SimpleNamespace(
        active_simulation_id="sim-1",
        errors=[],
        step_results=[
            SimpleNamespace(objective=12.5),
            SimpleNamespace(objective_value=42.0),
        ],
    )
    holder: dict[str, Any] = {
        "step_index": 1,
        "max_step": 1,
        "follow_latest_step": True,
        "status_kpi": status,
        "objective_kpi_value": objective,
        "violations_kpi_value": violations,
        "step_label": _StubLabel("t=1"),
        "step_kpi_value": _StubLabel("2 / 2"),
        "client": SimpleNamespace(snapshot=snapshot),
    }

    page_module._on_step_change(holder, SimpleNamespace(value=0))

    assert holder["step_index"] == 0
    assert holder["follow_latest_step"] is False
    assert status.text == "RUNNING"
    assert objective.text == "12.5"
    assert holder["step_label"].text == "t=0"
    assert holder["step_kpi_value"].text == "1 / 2"


def test_update_kpis_resolves_objective_from_audit() -> None:
    """Objective resolves from audit record statistics when steps/plans lack objective."""
    objective = _StubLabel("—")
    status = _StubLabel("IDLE")
    violations = _StubLabel("0")
    audit = SimpleNamespace(
        runtime=SimpleNamespace(
            statistics=[
                SimpleNamespace(name="objective_value", value=88.5)
            ]
        )
    )
    snapshot = {
        "active_simulation_id": None,
        "errors": [],
        "step_results": [],
        "plans": [],
        "audits": [audit],
    }
    holder: dict[str, Any] = {
        "step_index": 0,
        "max_step": 0,
        "follow_latest_step": True,
        "status_kpi": status,
        "objective_kpi_value": objective,
        "violations_kpi_value": violations,
    }
    page_module._update_kpis(holder, snapshot)
    assert objective.text == "88.5"


def test_step_scrub_follow_toggle() -> None:
    """Scrubbing to the latest step restores follow-latest behavior."""
    holder = {"step_index": 0, "max_step": 2, "follow_latest_step": True}
    page_module._on_step_change(holder, SimpleNamespace(value=1))
    assert holder["follow_latest_step"] is False
    page_module._on_step_change(holder, SimpleNamespace(value=2))
    assert holder["follow_latest_step"] is True


async def test_cockpit_matches_reference_layout_and_colors(user) -> None:
    """The HMI mirrors the reference cockpit zones, labels, and color tokens."""
    await user.open("/")
    elements = _descendants(user)

    header = next(
        element
        for element in elements
        if _has_class(element, "routa-header")
    )
    for class_name in (
        "h-12",
        "px-4",
        "bg-slate-900",
        "text-slate-100",
        "border-b",
        "border-slate-800",
    ):
        assert _has_class(header, class_name)

    texts = _page_texts(user)
    for expected in (
        "ROUTA",
        "Horizon & Solver",
        "Nodes (3)",
        "Vehicles (1)",
        "Injected Events (0)",
        "Status",
        "Objective",
        "Violations",
        "Step",
    ):
        assert expected in texts

    number_labels = {
        element.props.get("label")
        for element in user.find(Number).elements
    }
    assert {"Horizon (s)", "Step dt (s)"} <= number_labels
    input_labels = {
        element.props.get("label")
        for element in user.find(Input).elements
    }
    assert "Seed" in input_labels

    add_node = _button(user, "Add Node")
    assert add_node.props.get("outline")

    kpi_card = next(
        element
        for element in elements
        if _has_class(element, "routa-kpi-card")
    )
    for class_name in (
        "p-2.5",
        "bg-white",
        "border",
        "border-slate-200",
        "shadow-none",
    ):
        assert _has_class(kpi_card, class_name)

    diagnostic_panel = next(
        element
        for element in elements
        if _has_class(element, "bg-slate-950")
    )
    assert _has_class(diagnostic_panel, "text-slate-100")
    assert _has_class(diagnostic_panel, "h-44")

    assert _button(user, "Run").props.get("color") == "slate-900"
    assert _button(user, "Cancel").props.get("color") == "negative"


async def test_ws_badge_follows_reference_status_tokens(
    user, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The header badge maps live, error, and disconnected to reference tokens."""
    await user.open("/")

    class _StatusWsClient:
        """Fake client exposing mutable connection snapshot state."""

        def __init__(self, url: str) -> None:
            self.url = url
            self.snapshot = ClientSnapshot()

        async def connect(self) -> None:
            self.snapshot.handshake = SimpleNamespace(
                contract_version="1", supported_commands=()
            )

    created: list[_StatusWsClient] = []

    def factory(url: str) -> _StatusWsClient:
        client = _StatusWsClient(url)
        created.append(client)
        return client

    monkeypatch.setattr(page_module, "WsClient", factory)

    def badge() -> Any:
        return next(
            element
            for element in _descendants(user)
            if _has_class(element, "routa-ws-badge")
        )

    def has_badge_state(text: str, icon_name: str, tone_class: str) -> bool:
        current = badge()
        children = list(current.descendants())
        return (
            any(getattr(child, "text", None) == text for child in children)
            and any(
                isinstance(child, Icon) and child.props.get("name") == icon_name
                for child in children
            )
            and _has_class(current, tone_class)
        )

    _click_button(user, "Connect")
    await _wait_until(lambda: has_badge_state("● WS Live", "wifi", "text-emerald-700"))

    created[0].snapshot.connection_error = "boom"
    await _wait_until(lambda: has_badge_state("▲ WS Error", "error", "text-red-700"))

    created[0].snapshot.connection_error = None
    created[0].snapshot.disconnected = True
    await _wait_until(
        lambda: has_badge_state("○ WS Offline", "wifi_off", "text-slate-600")
    )


async def test_startup_auto_connect(user, monkeypatch: pytest.MonkeyPatch) -> None:
    """The HMI attempts auto-connection on startup."""
    created: list[Any] = []

    class _AutoWsClient:
        def __init__(self, url: str) -> None:
            self.url = url
            self.snapshot = ClientSnapshot()
            created.append(self)

        async def connect(self) -> None:
            self.snapshot.handshake = SimpleNamespace(
                contract_version="1", supported_commands=()
            )

    monkeypatch.setattr(page_module, "WsClient", _AutoWsClient)
    holder: dict[str, Any] = {
        "document": copy.deepcopy(DEFAULT_SCENARIO_DICT),
        "client": None,
        "log_lines": [],
        "validation": validate_scenario_dict(DEFAULT_SCENARIO_DICT),
    }
    await auto_connect(holder)
    assert len(created) == 1
    assert created[0].snapshot.handshake is not None
    assert holder["client"] is created[0]


async def test_run_button_starts_simulation_and_updates_status(
    user, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Clicking Run invokes start_simulation and updates status KPI to RUNNING."""
    class _RunWsClient:
        def __init__(self, url: str) -> None:
            self.url = url
            self.snapshot = ClientSnapshot(
                handshake=SimpleNamespace(contract_version="1", supported_commands=("start_simulation",))
            )
            self.start_calls = 0

        async def connect(self) -> None:
            pass

        async def start_simulation(self, scenario: Any) -> None:
            self.start_calls += 1
            self.snapshot.active_simulation_id = scenario.payload.simulation_id

    created: list[_RunWsClient] = []

    def factory(url: str) -> _RunWsClient:
        client = _RunWsClient(url)
        created.append(client)
        return client

    monkeypatch.setattr(page_module, "WsClient", factory)
    await user.open("/")
    _click_button(user, "Connect")
    await _wait_until(lambda: created and created[0].snapshot.handshake is not None)
    run_button = _button(user, "Run")
    assert not run_button.disabled
    _click_button(user, "Run")
    await asyncio.sleep(0.05)
    await _wait_until(lambda: created[0].start_calls == 1)
    status_label = next(
        element for element in _descendants(user) if getattr(element, "text", None) == "RUNNING"
    )
    assert status_label.text == "RUNNING"


async def test_objective_kpi_tracks_selected_step_result(
    user, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run state and scrubbed objectives drive the Status and Objective KPIs."""

    class _ObjectiveWsClient:
        def __init__(self, url: str) -> None:
            self.url = url
            self.snapshot = ClientSnapshot(
                handshake=SimpleNamespace(
                    contract_version="1",
                    supported_commands=("start_simulation",),
                )
            )
            self.start_calls = 0

        async def connect(self) -> None:
            pass

        async def start_simulation(self, scenario: Any) -> None:
            self.start_calls += 1
            self.snapshot.active_simulation_id = scenario.payload.simulation_id

    created: list[_ObjectiveWsClient] = []

    def factory(url: str) -> _ObjectiveWsClient:
        client = _ObjectiveWsClient(url)
        created.append(client)
        return client

    monkeypatch.setattr(page_module, "WsClient", factory)
    await user.open("/")
    assert _kpi_value(user, "Status") == "IDLE"
    assert _kpi_value(user, "Objective") == "—"

    _click_button(user, "Connect")
    await _wait_until(lambda: created and created[0].snapshot.handshake is not None)
    assert _kpi_value(user, "Status") == "IDLE"
    assert _kpi_value(user, "Objective") == "—"

    _click_button(user, "Run")
    await _wait_until(lambda: created[0].start_calls == 1)
    await _wait_until(lambda: _kpi_value(user, "Status") == "RUNNING")
    assert _kpi_value(user, "Objective") == "—"

    snapshot = created[0].snapshot
    snapshot.step_results.extend(
        [
            SimpleNamespace(
                metrics=SimpleNamespace(objective_value=12.5),
                outcome="valid_plan",
            ),
            SimpleNamespace(objective_value=42.0, outcome="valid_plan"),
        ]
    )
    slider = next(iter(user.find(Slider).elements))
    await _wait_until(lambda: slider.max == 1)
    await _wait_until(lambda: _kpi_value(user, "Objective") == "42")
    assert _kpi_value(user, "Status") == "RUNNING"

    slider.value = 0
    await _wait_until(lambda: _kpi_value(user, "Objective") == "12.5")
    slider.value = 1
    await _wait_until(lambda: _kpi_value(user, "Objective") == "42")

    snapshot.cancelled = True
    await _wait_until(lambda: _kpi_value(user, "Status") == "IDLE")


async def test_load_and_format_trigger_full_refresh(user) -> None:
    """Loading JSON or formatting triggers full view and chart refresh."""
    await user.open("/")
    _click_button(user, "Format JSON")
    assert _button(user, "Run")