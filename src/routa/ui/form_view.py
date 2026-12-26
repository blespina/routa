"""Structured Form widgets built from the scenario document."""

from __future__ import annotations

from typing import Any, Callable

from nicegui import ui

from routa.io.contracts.enums import NodeKind
from routa.ui.form_state import (
    add_record,
    get_field,
    parse_epochs_text,
    parse_parameter_value_text,
    remove_record,
    set_field,
)

_NODE_KINDS = [kind.value for kind in NodeKind]

_GRID_CLASSES = "routa-field-grid grid grid-cols-2 gap-2 w-full min-w-0"
_CARD_CLASSES = (
    "w-full p-3 gap-2 bg-white border border-slate-200 shadow-none"
)
_SECTION_LABEL_CLASSES = (
    "text-xs font-semibold uppercase text-slate-500 mb-2"
)


def _ensure_list(document: dict[str, Any], path: str) -> list[Any]:
    """Return a mutable list at ``path``, creating missing parents if needed."""
    current: Any = document
    parts = path.split(".")
    for key in parts[:-1]:
        next_val = current.get(key)
        if not isinstance(next_val, dict):
            next_val = {}
            current[key] = next_val
        current = next_val
    last = parts[-1]
    value = current.get(last)
    if not isinstance(value, list):
        value = []
        current[last] = value
    return value


def build_scenario_panel(
    document: dict[str, Any],
    on_change: Callable[[], None],
    scenario_state: dict[str, Any] | None = None,
) -> Callable[[], None]:
    """Build the Scenario tab panel bound to ``document``.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    on_change : Callable[[], None]
        Callback invoked after any document mutation.
    scenario_state : dict[str, Any] | None, optional
        UI-only scenario state holding the solver step ``dt_s`` value.

    Returns
    -------
    Callable[[], None]
        Renderer that rebuilds the panel from the current document.
    """
    container = ui.column().classes("w-full min-w-0 gap-2")
    if scenario_state is None:
        scenario_state = {"dt_s": 60}
    building = False

    def guarded_on_change() -> None:
        if building:
            return
        on_change()

    def is_building() -> bool:
        return building

    def render() -> None:
        nonlocal building
        building = True
        try:
            container.clear()
            with container:
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Horizon & Solver").classes(_SECTION_LABEL_CLASSES)
                    with ui.element("div").classes(_GRID_CLASSES):
                        _build_number_input(
                            document,
                            "payload.time_horizon",
                            "Horizon (s)",
                            guarded_on_change,
                            is_building=is_building,
                        )
                        _build_step_dt_input(
                            scenario_state,
                            guarded_on_change,
                            is_building=is_building,
                        )
                        _build_int_input(
                            document,
                            "payload.solver_config.random_seed",
                            "Seed",
                            guarded_on_change,
                            is_building=is_building,
                        )
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Scenario").classes(_SECTION_LABEL_CLASSES)
                    with ui.element("div").classes(_GRID_CLASSES):
                        _build_text_input(
                            document,
                            "run_id",
                            "run_id",
                            guarded_on_change,
                            is_building=is_building,
                        )
                        _build_epochs_input(
                            document,
                            guarded_on_change,
                            is_building=is_building,
                        )
                    ui.label(
                        f"scenario_version: {_text_value(get_field(document, 'scenario_version'))}"
                    ).classes("text-xs font-mono text-slate-600")
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Payload").classes(_SECTION_LABEL_CLASSES)
                    with ui.element("div").classes(_GRID_CLASSES):
                        _build_text_input(
                            document,
                            "payload.simulation_id",
                            "simulation_id",
                            guarded_on_change,
                            is_building=is_building,
                        )
                        _build_number_input(
                            document,
                            "payload.reassignment_weight",
                            "reassignment_weight",
                            guarded_on_change,
                            is_building=is_building,
                        )
                    ui.label(
                        f"contract_version: {_text_value(get_field(document, 'payload.contract_version'))}"
                    ).classes("text-xs font-mono text-slate-600")
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Solver config").classes(_SECTION_LABEL_CLASSES)
                    with ui.element("div").classes(_GRID_CLASSES):
                        _build_number_input(
                            document,
                            "payload.solver_config.max_iterations",
                            "max_iterations",
                            guarded_on_change,
                            is_building=is_building,
                        )
                        _build_number_input(
                            document,
                            "payload.solver_config.time_limit",
                            "time_limit",
                            guarded_on_change,
                            is_building=is_building,
                        )
                        _build_number_input(
                            document,
                            "payload.solver_config.mip_rel_gap",
                            "mip_rel_gap",
                            guarded_on_change,
                            is_building=is_building,
                        )
                    ui.label("Algorithm parameters").classes(
                        "text-xs font-medium text-slate-600 mt-1"
                    )
                    parameters = _ensure_list(
                        document, "payload.solver_config.algorithm_params"
                    )
                    if not parameters:
                        ui.label("No algorithm parameters").classes(
                            "text-xs text-slate-500"
                        )
                    for index in range(len(parameters)):
                        _build_algorithm_param_row(
                            document,
                            index,
                            guarded_on_change,
                            render,
                            is_building=is_building,
                        )
                    _secondary_button(
                        "Add parameter",
                        lambda: _add_algorithm_param(
                            document, on_change, render
                        ),
                        icon="add",
                    )
        finally:
            building = False

    render()
    return render


def build_nodes_panel(
    document: dict[str, Any], on_change: Callable[[], None]
) -> Callable[[], None]:
    """Build the Nodes tab panel of repeatable node cards.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    on_change : Callable[[], None]
        Callback invoked after any document mutation.

    Returns
    -------
    Callable[[], None]
        Renderer that rebuilds the panel from the current document.
    """
    container = ui.column().classes("w-full min-w-0 gap-2")
    building = False

    def guarded_on_change() -> None:
        if building:
            return
        on_change()

    def is_building() -> bool:
        return building

    def render() -> None:
        nonlocal building
        building = True
        try:
            container.clear()
            with container:
                nodes = _ensure_list(document, "payload.nodes")
                with ui.row(wrap=False).classes(
                    "w-full justify-between items-center mb-1"
                ):
                    ui.label(f"Nodes ({len(nodes)})").classes(
                        "text-xs font-semibold text-slate-600"
                    )
                    _secondary_button(
                        "Add Node",
                        lambda: _add_node(document, on_change, render),
                        icon=None,
                    )
                if not nodes:
                    ui.label("No nodes").classes("text-xs text-slate-500")
                for index in range(len(nodes)):
                    _build_node_row(
                        document,
                        index,
                        guarded_on_change,
                        render,
                        is_building=is_building,
                    )
        finally:
            building = False

    render()
    return render


def build_vehicles_panel(
    document: dict[str, Any], on_change: Callable[[], None]
) -> Callable[[], None]:
    """Build the Vehicles tab panel of repeatable vehicle cards.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    on_change : Callable[[], None]
        Callback invoked after any document mutation.

    Returns
    -------
    Callable[[], None]
        Renderer that rebuilds the panel from the current document.
    """
    container = ui.column().classes("w-full min-w-0 gap-2")
    building = False

    def guarded_on_change() -> None:
        if building:
            return
        on_change()

    def is_building() -> bool:
        return building

    def render() -> None:
        nonlocal building
        building = True
        try:
            container.clear()
            with container:
                vehicles = _ensure_list(document, "payload.vehicles")
                with ui.row(wrap=False).classes(
                    "w-full justify-between items-center mb-1"
                ):
                    ui.label(f"Vehicles ({len(vehicles)})").classes(
                        "text-xs font-semibold text-slate-600"
                    )
                    _secondary_button(
                        "Add vehicle",
                        lambda: _add_vehicle(document, on_change, render),
                        icon=None,
                    )
                if not vehicles:
                    ui.label("No vehicles").classes("text-xs text-slate-500")
                for index in range(len(vehicles)):
                    _build_vehicle_row(
                        document,
                        index,
                        guarded_on_change,
                        render,
                        is_building=is_building,
                    )
        finally:
            building = False

    render()
    return render


def build_events_panel(
    document: dict[str, Any], on_change: Callable[[], None]
) -> Callable[[], None]:
    """Build the Events tab panel with arcs and prior assignments.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    on_change : Callable[[], None]
        Callback invoked after any document mutation.

    Returns
    -------
    Callable[[], None]
        Renderer that rebuilds the panel from the current document.
    """
    container = ui.column().classes("w-full min-w-0 gap-2")
    building = False

    def guarded_on_change() -> None:
        if building:
            return
        on_change()

    def is_building() -> bool:
        return building

    def render() -> None:
        nonlocal building
        building = True
        try:
            container.clear()
            with container:
                ui.label("Injected Events (0)").classes(
                    "text-xs font-semibold text-slate-600"
                )
                nodes = _ensure_list(document, "payload.nodes")
                vehicles = _ensure_list(document, "payload.vehicles")
                node_ids = [
                    get_field(document, f"payload.nodes.{index}.id")
                    for index in range(len(nodes))
                ]
                vehicle_ids = [
                    get_field(document, f"payload.vehicles.{index}.id")
                    for index in range(len(vehicles))
                ]
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Locked arcs").classes(_SECTION_LABEL_CLASSES)
                    arcs = _ensure_list(document, "payload.locked_arcs")
                    if not arcs:
                        ui.label("No locked arcs").classes(
                            "text-xs text-slate-500"
                        )
                    for index in range(len(arcs)):
                        _build_locked_arc_row(
                            document,
                            index,
                            node_ids,
                            guarded_on_change,
                            render,
                            is_building=is_building,
                        )
                    _secondary_button(
                        "Add locked arc",
                        lambda: _add_locked_arc(document, on_change, render),
                        icon="add",
                    )
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Prior assignments").classes(_SECTION_LABEL_CLASSES)
                    assignments = _ensure_list(
                        document, "payload.prior_assignments"
                    )
                    if not assignments:
                        ui.label("No prior assignments").classes(
                            "text-xs text-slate-500"
                        )
                    for index in range(len(assignments)):
                        _build_prior_assignment_row(
                            document,
                            index,
                            node_ids,
                            vehicle_ids,
                            guarded_on_change,
                            render,
                            is_building=is_building,
                        )
                    _secondary_button(
                        "Add prior assignment",
                        lambda: _add_prior_assignment(
                            document, on_change, render
                        ),
                        icon="add",
                    )
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Connection").classes(_SECTION_LABEL_CLASSES)
                    ui.label(
                        "Connection status is shown in the header WS badge."
                    ).classes("text-xs text-slate-600")
                with ui.card().classes(_CARD_CLASSES):
                    ui.label("Events").classes(_SECTION_LABEL_CLASSES)
                    ui.label("Event injection not exposed").classes(
                        "text-xs text-slate-600"
                    )
        finally:
            building = False

    render()
    return render


def _text_value(value: Any) -> str:
    """Render a scalar value for a text input."""
    if value is None:
        return ""
    return str(value)


def _int_value(value: Any) -> str:
    """Render a scalar value for an integer input."""
    if value is None:
        return ""
    return str(int(value))


def _describe_path(element: Any, path: str) -> Any:
    """Attach the full contract path to a compact field."""
    element.props(f'title="{path}"')
    element.tooltip(path)
    return element


def _secondary_button(
    text: str, on_click: Callable[[], Any], *, icon: str | None = None
) -> ui.button:
    """Build an outlined secondary button."""
    button = ui.button(text, on_click=on_click, color=None, icon=icon)
    button.props("outline dense size=sm")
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


def _open_confirmation(
    title: str,
    message: str,
    confirm_label: str,
    on_confirm: Callable[[], Any],
) -> None:
    """Open a confirmation dialog before a destructive action."""
    with ui.dialog() as dialog, ui.card().classes("gap-2 p-3"):
        ui.label(title).classes("text-sm font-semibold text-slate-800")
        ui.label(message).classes("text-xs text-slate-600")
        with ui.row().classes("w-full justify-end gap-2"):
            _secondary_button("Keep", dialog.close)
            _destructive_button(confirm_label, _confirmed(dialog, on_confirm))
    dialog.open()


def _confirmed(
    dialog: Any, on_confirm: Callable[[], Any]
) -> Callable[[], Any]:
    """Close a dialog before invoking the confirmed action."""

    def handler() -> Any:
        dialog.close()
        return on_confirm()

    return handler


def _build_text_input(
    document: dict[str, Any],
    path: str,
    label: str,
    on_change: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> Any:
    """Bind a string field to a dense outlined input."""
    element = ui.input(label=label, value=_text_value(get_field(document, path)))

    def handler(event: Any) -> None:
        if is_building is not None and is_building():
            return
        set_field(document, path, event.value)
        on_change()

    element.on_value_change(handler)
    element.props("dense outlined")
    return _describe_path(element, path)


def _build_number_input(
    document: dict[str, Any],
    path: str,
    label: str,
    on_change: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> Any:
    """Bind a numeric field without silent string coercion."""
    element = ui.number(label=label, value=get_field(document, path))

    def handler(event: Any) -> None:
        if is_building is not None and is_building():
            return
        set_field(document, path, event.value)
        on_change()

    element.on_value_change(handler)
    element.props("dense outlined")
    return _describe_path(element, path)


def _build_int_input(
    document: dict[str, Any],
    path: str,
    label: str,
    on_change: Callable[[], None],
    after_change: Callable[[], None] | None = None,
    *,
    is_building: Callable[[], bool] | None = None,
) -> Any:
    """Bind an integer-formatted text field with ``None`` on invalid text."""
    element = ui.input(label=label, value=_int_value(get_field(document, path)))

    def handler(event: Any) -> None:
        if is_building is not None and is_building():
            return
        try:
            value: int | None = (
                int(event.value) if event.value.strip() else None
            )
        except ValueError:
            value = None
        set_field(document, path, value)
        on_change()
        if after_change is not None:
            after_change()

    element.on_value_change(handler)
    element.props("dense outlined")
    return _describe_path(element, path)


def _bind_epochs(
    document: dict[str, Any],
    on_change: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> Any:
    """Bind the comma-separated epochs text input."""
    text = ",".join(str(epoch) for epoch in get_field(document, "epochs"))
    element = ui.input(label="epochs", value=text)

    def handler(event: Any) -> None:
        if is_building is not None and is_building():
            return
        try:
            epochs = parse_epochs_text(event.value)
        except ValueError:
            set_field(document, "epochs", [])
            on_change()
            return
        set_field(document, "epochs", list(epochs))
        on_change()

    element.on_value_change(handler)
    element.props("dense outlined")
    return _describe_path(element, "epochs")


def _build_epochs_input(
    document: dict[str, Any],
    on_change: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> Any:
    """Build and bind the epochs input."""
    return _bind_epochs(document, on_change, is_building=is_building)


def _build_step_dt_input(
    scenario_state: dict[str, Any],
    on_change: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> Any:
    """Build the UI-only solver step ``dt_s`` numeric input."""
    element = ui.number(
        label="Step dt (s)", value=scenario_state.get("dt_s", 60)
    )

    def handler(event: Any) -> None:
        if is_building is not None and is_building():
            return
        scenario_state["dt_s"] = event.value
        on_change()

    element.on_value_change(handler)
    element.props("dense outlined")
    return element


def _add_node(
    document: dict[str, Any],
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Append a blank node record and refresh the panel."""
    record = {
        "id": None,
        "x": None,
        "y": None,
        "demand": None,
        "time_window": {"earliest": None, "latest": None},
        "service_time": None,
        "node_kind": "customer",
        "deferral_penalty": None,
        "is_mandatory": False,
    }
    add_record(document, "payload.nodes", record)
    on_change()
    rebuild()


def _remove_node(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Remove a node record and refresh the panel."""
    remove_record(document, "payload.nodes", index)
    on_change()
    rebuild()


def _build_node_row(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> None:
    """Build one compact node record card."""
    with ui.card().classes(
        "w-full p-2.5 bg-white border border-slate-200 shadow-none"
    ):
        identifier = get_field(document, f"payload.nodes.{index}.id")
        label_text = (
            str(identifier) if identifier is not None else f"node_{index}"
        )
        node_id_path = f"payload.nodes.{index}.id"
        with ui.row(wrap=False).classes(
            "w-full items-center justify-between gap-1"
        ):
            node_label = ui.label(label_text).classes(
                "text-xs font-mono font-medium"
            )
            _destructive_button(
                "Remove",
                lambda: _open_confirmation(
                    "Remove node?",
                    f"Remove node {index} from the payload?",
                    "Remove",
                    lambda: _remove_node(document, index, on_change, rebuild),
                ),
            )

        def refresh_node_label() -> None:
            current_id = get_field(document, node_id_path)
            node_label.set_text(
                str(current_id) if current_id is not None else f"node_{index}"
            )

        with ui.element("div").classes(_GRID_CLASSES + " mt-1"):
            _build_number_input(
                document,
                f"payload.nodes.{index}.x",
                "X",
                on_change,
                is_building=is_building,
            )
            _build_number_input(
                document,
                f"payload.nodes.{index}.y",
                "Y",
                on_change,
                is_building=is_building,
            )
            _build_int_input(
                document,
                node_id_path,
                "id",
                on_change,
                refresh_node_label,
                is_building=is_building,
            )
            _build_number_input(
                document,
                f"payload.nodes.{index}.demand",
                "demand",
                on_change,
                is_building=is_building,
            )
            _build_number_input(
                document,
                f"payload.nodes.{index}.time_window.earliest",
                "earliest",
                on_change,
                is_building=is_building,
            )
            _build_number_input(
                document,
                f"payload.nodes.{index}.time_window.latest",
                "latest",
                on_change,
                is_building=is_building,
            )
            _build_number_input(
                document,
                f"payload.nodes.{index}.service_time",
                "service_time",
                on_change,
                is_building=is_building,
            )
            kind_path = f"payload.nodes.{index}.node_kind"
            kind_select = ui.select(
                options=_NODE_KINDS,
                label="node_kind",
                value=get_field(document, kind_path),
            )

            def kind_handler(event: Any, _path: str = kind_path) -> None:
                if is_building is not None and is_building():
                    return
                set_field(document, _path, event.value)
                on_change()

            kind_select.on_value_change(kind_handler)
            kind_select.props("dense outlined")
            _describe_path(kind_select, kind_path)
            _build_number_input(
                document,
                f"payload.nodes.{index}.deferral_penalty",
                "deferral_penalty",
                on_change,
                is_building=is_building,
            )
            mandatory_path = f"payload.nodes.{index}.is_mandatory"
            mandatory = ui.checkbox(
                "is_mandatory",
                value=get_field(document, mandatory_path),
            )

            def mandatory_handler(event: Any, _path: str = mandatory_path) -> None:
                if is_building is not None and is_building():
                    return
                set_field(document, _path, event.value)
                on_change()

            mandatory.on_value_change(mandatory_handler)
            mandatory.props("dense")
            _describe_path(mandatory, mandatory_path)


def _add_vehicle(
    document: dict[str, Any],
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Append a blank vehicle record and refresh the panel."""
    record = {
        "id": None,
        "capacity": None,
        "depot_id": None,
        "max_route_duration": None,
        "resource_min": None,
        "resource_max": None,
        "time_cost_rate": None,
        "time_proportional_resource_rate": None,
    }
    add_record(document, "payload.vehicles", record)
    on_change()
    rebuild()


def _remove_vehicle(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Remove a vehicle record and refresh the panel."""
    remove_record(document, "payload.vehicles", index)
    on_change()
    rebuild()


def _build_vehicle_row(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> None:
    """Build one compact vehicle record card."""
    base = f"payload.vehicles.{index}"
    with ui.card().classes(_CARD_CLASSES):
        with ui.row(wrap=False).classes(
            "w-full items-center justify-between gap-1"
        ):
            ui.label(f"Vehicle {index}").classes(
                "text-xs font-semibold text-slate-700"
            )
            _destructive_button(
                "Remove",
                lambda: _open_confirmation(
                    "Remove vehicle?",
                    f"Remove vehicle {index} from the payload?",
                    "Remove",
                    lambda: _remove_vehicle(document, index, on_change, rebuild),
                ),
            )
        with ui.element("div").classes(_GRID_CLASSES):
            _build_int_input(
                document,
                f"{base}.id",
                "id",
                on_change,
                is_building=is_building,
            )
            _build_int_input(
                document,
                f"{base}.depot_id",
                "depot_id",
                on_change,
                is_building=is_building,
            )
            for field in (
                "capacity",
                "max_route_duration",
                "resource_min",
                "resource_max",
                "time_cost_rate",
                "time_proportional_resource_rate",
            ):
                _build_number_input(
                    document,
                    f"{base}.{field}",
                    field,
                    on_change,
                    is_building=is_building,
                )


def _add_locked_arc(
    document: dict[str, Any],
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Append a blank locked arc record and refresh the panel."""
    record = {"from_node_id": None, "to_node_id": None}
    add_record(document, "payload.locked_arcs", record)
    on_change()
    rebuild()


def _remove_locked_arc(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Remove a locked arc record and refresh the panel."""
    remove_record(document, "payload.locked_arcs", index)
    on_change()
    rebuild()


def _build_locked_arc_row(
    document: dict[str, Any],
    index: int,
    node_ids: list[Any],
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> None:
    """Build one compact locked arc record card."""
    base = f"payload.locked_arcs.{index}"
    with ui.card().classes(_CARD_CLASSES):
        with ui.row(wrap=False).classes(
            "w-full items-center justify-between gap-1"
        ):
            ui.label(f"Locked arc {index}").classes(
                "text-xs font-semibold text-slate-700"
            )
            _destructive_button(
                "Remove",
                lambda: _open_confirmation(
                    "Remove locked arc?",
                    f"Remove locked arc {index} from the payload?",
                    "Remove",
                    lambda: _remove_locked_arc(
                        document, index, on_change, rebuild
                    ),
                ),
            )
        with ui.element("div").classes(_GRID_CLASSES):
            for field, label in (
                ("from_node_id", "from_node_id"),
                ("to_node_id", "to_node_id"),
            ):
                path = f"{base}.{field}"
                select = ui.select(
                    options=node_ids,
                    label=label,
                    value=get_field(document, path),
                )

                def select_handler(
                    event: Any, _path: str = path
                ) -> None:
                    if is_building is not None and is_building():
                        return
                    set_field(document, _path, event.value)
                    on_change()

                select.on_value_change(select_handler)
                select.props("dense outlined")
                _describe_path(select, path)


def _add_prior_assignment(
    document: dict[str, Any],
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Append a blank prior assignment record and refresh the panel."""
    record = {"stop_id": None, "vehicle_id": None}
    add_record(document, "payload.prior_assignments", record)
    on_change()
    rebuild()


def _remove_prior_assignment(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Remove a prior assignment record and refresh the panel."""
    remove_record(document, "payload.prior_assignments", index)
    on_change()
    rebuild()


def _build_prior_assignment_row(
    document: dict[str, Any],
    index: int,
    node_ids: list[Any],
    vehicle_ids: list[Any],
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> None:
    """Build one compact prior assignment record card."""
    base = f"payload.prior_assignments.{index}"
    with ui.card().classes(_CARD_CLASSES):
        with ui.row(wrap=False).classes(
            "w-full items-center justify-between gap-1"
        ):
            ui.label(f"Prior assignment {index}").classes(
                "text-xs font-semibold text-slate-700"
            )
            _destructive_button(
                "Remove",
                lambda: _open_confirmation(
                    "Remove prior assignment?",
                    f"Remove prior assignment {index} from the payload?",
                    "Remove",
                    lambda: _remove_prior_assignment(
                        document, index, on_change, rebuild
                    ),
                ),
            )
        with ui.element("div").classes(_GRID_CLASSES):
            for field, label, options in (
                ("stop_id", "stop_id", node_ids),
                ("vehicle_id", "vehicle_id", vehicle_ids),
            ):
                path = f"{base}.{field}"
                select = ui.select(
                    options=options,
                    label=label,
                    value=get_field(document, path),
                )

                def select_handler(
                    event: Any, _path: str = path
                ) -> None:
                    if is_building is not None and is_building():
                        return
                    set_field(document, _path, event.value)
                    on_change()

                select.on_value_change(select_handler)
                select.props("dense outlined")
                _describe_path(select, path)


def _add_algorithm_param(
    document: dict[str, Any],
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Append a blank solver algorithm parameter and refresh the panel."""
    record = {"name": None, "value": None}
    add_record(document, "payload.solver_config.algorithm_params", record)
    on_change()
    rebuild()


def _remove_algorithm_param(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
) -> None:
    """Remove a solver algorithm parameter and refresh the panel."""
    remove_record(document, "payload.solver_config.algorithm_params", index)
    on_change()
    rebuild()


def _build_algorithm_param_row(
    document: dict[str, Any],
    index: int,
    on_change: Callable[[], None],
    rebuild: Callable[[], None],
    *,
    is_building: Callable[[], bool] | None = None,
) -> None:
    """Build one compact solver parameter record card."""
    base = f"payload.solver_config.algorithm_params.{index}"
    with ui.card().classes(_CARD_CLASSES):
        with ui.row(wrap=False).classes(
            "w-full items-center justify-between gap-1"
        ):
            ui.label(f"Parameter {index}").classes(
                "text-xs font-semibold text-slate-700"
            )
            _destructive_button(
                "Remove",
                lambda: _open_confirmation(
                    "Remove parameter?",
                    f"Remove solver parameter {index}?",
                    "Remove",
                    lambda: _remove_algorithm_param(
                        document, index, on_change, rebuild
                    ),
                ),
            )
        with ui.element("div").classes(_GRID_CLASSES):
            _build_text_input(
                document,
                f"{base}.name",
                "name",
                on_change,
                is_building=is_building,
            )
            value_path = f"{base}.value"
            value_input = ui.input(
                label="value",
                value=_text_value(get_field(document, value_path)),
            )

            def value_handler(event: Any, _path: str = value_path) -> None:
                if is_building is not None and is_building():
                    return
                try:
                    value = parse_parameter_value_text(event.value)
                except ValueError:
                    value = None
                set_field(document, _path, value)
                on_change()

            value_input.on_value_change(value_handler)
            value_input.props("dense outlined")
            _describe_path(value_input, value_path)


__all__ = [
    "build_events_panel",
    "build_nodes_panel",
    "build_scenario_panel",
    "build_vehicles_panel",
]
