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

_SCALAR_TEXT_FIELDS = (
    "run_id",
    "payload.simulation_id",
)
_SCALAR_NUMBER_FIELDS = (
    "payload.time_horizon",
    "payload.reassignment_weight",
    "payload.solver_config.max_iterations",
    "payload.solver_config.time_limit",
    "payload.solver_config.random_seed",
    "payload.solver_config.mip_rel_gap",
)


def build_form(document: dict[str, Any], on_change: Callable[[], None]) -> None:
    """Build the Structured Form bound to ``document``.

    Parameters
    ----------
    document : dict[str, Any]
        Shared scenario document mapping.
    on_change : Callable[[], None]
        Callback invoked after any document mutation.
    """
    with ui.card():
        ui.label("Structured Form")
        _bind_text_fields(document, on_change, _SCALAR_TEXT_FIELDS)
        _bind_number_fields(document, on_change, _SCALAR_NUMBER_FIELDS)
        _bind_epochs(document, on_change)
        _bind_node_rows(document, on_change)
        _bind_vehicle_rows(document, on_change)
        _bind_locked_arc_rows(document, on_change)
        _bind_prior_assignment_rows(document, on_change)
        _bind_solver_params(document, on_change)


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


def _bind_text_fields(
    document: dict[str, Any],
    on_change: Callable[[], None],
    paths: tuple[str, ...],
) -> None:
    """Bind string fields without silent coercion."""
    for path in paths:
        element = ui.input(label=path, value=_text_value(get_field(document, path)))

        def handler(event: Any, _path: str = path) -> None:
            set_field(document, _path, event.value)
            on_change()

        element.on_value_change(handler)


def _bind_number_fields(
    document: dict[str, Any],
    on_change: Callable[[], None],
    paths: tuple[str, ...],
) -> None:
    """Bind numeric fields; empty inputs become ``None``."""
    for path in paths:
        element = ui.number(
            label=path.split(".")[-1],
            value=get_field(document, path),
        )

        def handler(event: Any, _path: str = path) -> None:
            set_field(document, _path, event.value)
            on_change()

        element.on_value_change(handler)


def _bind_epochs(document: dict[str, Any], on_change: Callable[[], None]) -> None:
    """Bind the comma-separated epochs text input."""
    text = ",".join(str(epoch) for epoch in get_field(document, "epochs"))
    element = ui.input(label="epochs", value=text)

    def handler(event: Any) -> None:
        try:
            epochs = parse_epochs_text(event.value)
        except ValueError:
            set_field(document, "epochs", [])
            on_change()
            return
        set_field(document, "epochs", list(epochs))
        on_change()

    element.on_value_change(handler)


def _bind_node_rows(document: dict[str, Any], on_change: Callable[[], None]) -> None:
    """Bind the repeatable node row cards."""
    for index in range(len(document["payload"]["nodes"])):
        _build_node_row(document, index, on_change)
    ui.button("Add node", on_click=lambda: _add_node(document, on_change))
    for index in range(len(document["payload"]["nodes"])):
        ui.button(
            f"Remove node {index}",
            on_click=lambda index=index: _remove_node(document, index),
        )


def _add_node(document: dict[str, Any], on_change: Callable[[], None]) -> None:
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


def _remove_node(document: dict[str, Any], index: int) -> None:
    remove_record(document, "payload.nodes", index)


def _build_node_row(
    document: dict[str, Any], index: int, on_change: Callable[[], None]
) -> None:
    with ui.card():
        ui.label(f"Node {index}")
        id_input = ui.input(
            "id", value=_int_value(get_field(document, f"payload.nodes.{index}.id"))
        )

        def id_handler(event: Any, index: int = index) -> None:
            try:
                value: int | None = int(event.value) if event.value.strip() else None
            except ValueError:
                value = None
            set_field(document, f"payload.nodes.{index}.id", value)
            on_change()

        id_input.on_value_change(id_handler)
        for path in (
            f"payload.nodes.{index}.x",
            f"payload.nodes.{index}.y",
            f"payload.nodes.{index}.demand",
            f"payload.nodes.{index}.service_time",
            f"payload.nodes.{index}.deferral_penalty",
            f"payload.nodes.{index}.time_window.earliest",
            f"payload.nodes.{index}.time_window.latest",
        ):
            element = ui.number(
                label=path.split(".")[-1],
                value=get_field(document, path),
            )

            def number_handler(event: Any, _path: str = path) -> None:
                set_field(document, _path, event.value)
                on_change()

            element.on_value_change(number_handler)
        kind_select = ui.select(
            options=_NODE_KINDS,
            value=get_field(document, f"payload.nodes.{index}.node_kind"),
        )

        def kind_handler(event: Any, index: int = index) -> None:
            set_field(document, f"payload.nodes.{index}.node_kind", event.value)
            on_change()

        kind_select.on_value_change(kind_handler)
        mandatory = ui.checkbox(
            value=get_field(document, f"payload.nodes.{index}.is_mandatory")
        )

        def mandatory_handler(event: Any, index: int = index) -> None:
            set_field(document, f"payload.nodes.{index}.is_mandatory", event.value)
            on_change()

        mandatory.on_value_change(mandatory_handler)


def _bind_vehicle_rows(document: dict[str, Any], on_change: Callable[[], None]) -> None:
    """Bind the repeatable vehicle row cards."""
    for index in range(len(document["payload"]["vehicles"])):
        _build_vehicle_row(document, index, on_change)
    ui.button("Add vehicle", on_click=lambda: _add_vehicle(document, on_change))


def _add_vehicle(document: dict[str, Any], on_change: Callable[[], None]) -> None:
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


def _build_vehicle_row(
    document: dict[str, Any], index: int, on_change: Callable[[], None]
) -> None:
    with ui.card():
        ui.label(f"Vehicle {index}")
        id_input = ui.input(
            "id", value=_int_value(get_field(document, f"payload.vehicles.{index}.id"))
        )

        def id_handler(event: Any, index: int = index) -> None:
            try:
                value: int | None = int(event.value) if event.value.strip() else None
            except ValueError:
                value = None
            set_field(document, f"payload.vehicles.{index}.id", value)
            on_change()

        id_input.on_value_change(id_handler)
        for path in (
            f"payload.vehicles.{index}.capacity",
            f"payload.vehicles.{index}.max_route_duration",
            f"payload.vehicles.{index}.resource_min",
            f"payload.vehicles.{index}.resource_max",
            f"payload.vehicles.{index}.time_cost_rate",
            f"payload.vehicles.{index}.time_proportional_resource_rate",
        ):
            element = ui.number(
                label=path.split(".")[-1],
                value=get_field(document, path),
            )

            def number_handler(event: Any, _path: str = path) -> None:
                set_field(document, _path, event.value)
                on_change()

            element.on_value_change(number_handler)
        depot_input = ui.input(
            "depot_id",
            value=_int_value(get_field(document, f"payload.vehicles.{index}.depot_id")),
        )

        def depot_handler(event: Any, index: int = index) -> None:
            try:
                value: int | None = int(event.value) if event.value.strip() else None
            except ValueError:
                value = None
            set_field(document, f"payload.vehicles.{index}.depot_id", value)
            on_change()

        depot_input.on_value_change(depot_handler)


def _bind_locked_arc_rows(
    document: dict[str, Any], on_change: Callable[[], None]
) -> None:
    """Bind the repeatable locked arc rows."""
    node_ids = [
        get_field(document, f"payload.nodes.{index}.id")
        for index in range(len(document["payload"]["nodes"]))
    ]
    for index in range(len(document["payload"]["locked_arcs"])):
        _build_locked_arc_row(document, index, node_ids, on_change)
    ui.button(
        "Add locked arc",
        on_click=lambda: _add_locked_arc(document, on_change),
    )


def _add_locked_arc(
    document: dict[str, Any], on_change: Callable[[], None]
) -> None:
    """Append a blank locked arc record."""
    record = {"from_node_id": None, "to_node_id": None}
    add_record(document, "payload.locked_arcs", record)
    on_change()


def _build_locked_arc_row(
    document: dict[str, Any],
    index: int,
    node_ids: list,
    on_change: Callable[[], None],
) -> None:
    with ui.card():
        ui.label(f"Locked arc {index}")
        from_node = ui.select(
            options=node_ids,
            value=get_field(document, f"payload.locked_arcs.{index}.from_node_id"),
        )

        def from_handler(event: Any, index: int = index) -> None:
            set_field(document, f"payload.locked_arcs.{index}.from_node_id", event.value)
            on_change()

        def to_handler(event: Any, index: int = index) -> None:
            set_field(document, f"payload.locked_arcs.{index}.to_node_id", event.value)
            on_change()

        to_node = ui.select(
            options=node_ids,
            value=get_field(document, f"payload.locked_arcs.{index}.to_node_id"),
        )
        from_node.on_value_change(from_handler)
        to_node.on_value_change(to_handler)


def _bind_prior_assignment_rows(
    document: dict[str, Any], on_change: Callable[[], None]
) -> None:
    """Bind the repeatable prior assignment rows."""
    node_ids = [
        get_field(document, f"payload.nodes.{index}.id")
        for index in range(len(document["payload"]["nodes"]))
    ]
    vehicle_ids = [
        get_field(document, f"payload.vehicles.{index}.id")
        for index in range(len(document["payload"]["vehicles"]))
    ]
    for index in range(len(document["payload"]["prior_assignments"])):
        _build_prior_assignment_row(document, index, node_ids, vehicle_ids, on_change)
    ui.button(
        "Add prior assignment",
        on_click=lambda: _add_prior_assignment(document, on_change),
    )


def _add_prior_assignment(
    document: dict[str, Any], on_change: Callable[[], None]
) -> None:
    """Append a blank prior assignment record."""
    record = {"stop_id": None, "vehicle_id": None}
    add_record(document, "payload.prior_assignments", record)
    on_change()


def _build_prior_assignment_row(
    document: dict[str, Any],
    index: int,
    node_ids: list,
    vehicle_ids: list,
    on_change: Callable[[], None],
) -> None:
    with ui.card():
        ui.label(f"Prior assignment {index}")
        stop = ui.select(
            options=node_ids,
            value=get_field(document, f"payload.prior_assignments.{index}.stop_id"),
        )
        vehicle = ui.select(
            options=vehicle_ids,
            value=get_field(
                document, f"payload.prior_assignments.{index}.vehicle_id"
            ),
        )

        def stop_handler(event: Any, index: int = index) -> None:
            set_field(
                document, f"payload.prior_assignments.{index}.stop_id", event.value
            )
            on_change()

        def vehicle_handler(event: Any, index: int = index) -> None:
            set_field(
                document,
                f"payload.prior_assignments.{index}.vehicle_id",
                event.value,
            )
            on_change()

        stop.on_value_change(stop_handler)
        vehicle.on_value_change(vehicle_handler)


def _bind_solver_params(
    document: dict[str, Any], on_change: Callable[[], None]
) -> None:
    """Bind the solver algorithm parameter rows."""
    for index in range(len(document["payload"]["solver_config"]["algorithm_params"])):
        _build_algorithm_param_row(document, index, on_change)
    ui.button(
        "Add parameter",
        on_click=lambda: _add_algorithm_param(document, on_change),
    )


def _add_algorithm_param(document: dict[str, Any], on_change: Callable[[], None]) -> None:
    record = {"name": None, "value": None}
    add_record(document, "payload.solver_config.algorithm_params", record)
    on_change()


def _build_algorithm_param_row(
    document: dict[str, Any], index: int, on_change: Callable[[], None]
) -> None:
    with ui.card():
        ui.label(f"Parameter {index}")
        name_input = ui.input(
            "name",
            value=_text_value(
                get_field(document, f"payload.solver_config.algorithm_params.{index}.name")
            ),
        )

        def name_handler(event: Any, index: int = index) -> None:
            set_field(
                document,
                f"payload.solver_config.algorithm_params.{index}.name",
                event.value,
            )
            on_change()

        name_input.on_value_change(name_handler)
        value_input = ui.input(
            "value",
            value=_text_value(
                get_field(
                    document,
                    f"payload.solver_config.algorithm_params.{index}.value",
                )
            ),
        )

        def value_handler(event: Any, index: int = index) -> None:
            try:
                value = parse_parameter_value_text(event.value)
            except ValueError:
                value = None
            set_field(
                document,
                f"payload.solver_config.algorithm_params.{index}.value",
                value,
            )
            on_change()

        value_input.on_value_change(value_handler)


__all__ = ["build_form"]
