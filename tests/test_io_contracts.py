"""Unit tests for transport DTO contract semantics."""

import json

import pytest
from pydantic import ValidationError

from routa.io.contracts import (
    ErrorCategory,
    ErrorCode,
    HostObservationDTO,
    NodeDTO,
    NodeKind,
    PayloadViolation,
    PublicErrorDTO,
    RouteDTO,
    RuntimeObservationDTO,
    RuntimeStatisticDTO,
    SchedulePlanDTO,
    SimulationPayloadDTO,
    StepOutcome,
    StepResultDTO,
    TimeWindowDTO,
    VehicleDTO,
    validate_payload_relations,
)
from routa.io.mapping import DomainSimulation, payload_to_domain
from routa.schemas.instance import NodeType


def test_dto_is_immutable_through_nested_collections(payload_factory) -> None:
    """DTO assignments fail after construction, including nested collections."""
    payload = payload_factory()

    with pytest.raises(ValidationError):
        payload.simulation_id = "changed"
    with pytest.raises(ValidationError):
        payload.solver_config.max_iterations = 99
    with pytest.raises(ValidationError):
        payload.nodes[0].demand = 1.0
    with pytest.raises(ValidationError):
        payload.nodes[0].time_window.latest = 999.0
    with pytest.raises(ValidationError):
        payload.nodes = ()
    assert isinstance(payload.nodes, tuple)
    with pytest.raises(AttributeError):
        payload.nodes.append(payload.nodes[0])  # type: ignore[attr-defined]


def test_unknown_fields_wrong_types_and_non_finite_values_are_rejected(
    payload_factory,
) -> None:
    """Extra fields, wrong types, and non-finite numbers are not coerced."""
    base = payload_factory()
    data = base.model_dump(mode="json")
    data["unexpected"] = True
    with pytest.raises(ValidationError):
        SimulationPayloadDTO.model_validate_json(json.dumps(data))

    with pytest.raises(ValidationError):
        NodeDTO(
            id="1",  # type: ignore[arg-type]
            x=0.0,
            y=0.0,
            demand=0.0,
            time_window=TimeWindowDTO(earliest=0.0, latest=10.0),
            service_time=0.0,
            node_kind=NodeKind.CUSTOMER,
            deferral_penalty=1.0,
            is_mandatory=True,
        )
    with pytest.raises(ValidationError):
        NodeDTO(
            id=1,
            x="0.0",  # type: ignore[arg-type]
            y=0.0,
            demand=0.0,
            time_window=TimeWindowDTO(earliest=0.0, latest=10.0),
            service_time=0.0,
            node_kind=NodeKind.CUSTOMER,
            deferral_penalty=1.0,
            is_mandatory=True,
        )

    for value in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError):
            NodeDTO(
                id=1,
                x=value,
                y=0.0,
                demand=0.0,
                time_window=TimeWindowDTO(earliest=0.0, latest=10.0),
                service_time=0.0,
                node_kind=NodeKind.CUSTOMER,
                deferral_penalty=1.0,
                is_mandatory=True,
            )
        with pytest.raises(ValidationError):
            RouteDTO(
                vehicle_id=1,
                stops=(0, 1, 0),
                arrival_times=(0.0, value, 2.0),
                departure_times=(0.0, 1.0, 2.0),
            )
        with pytest.raises(ValidationError):
            RuntimeObservationDTO(
                wall_clock_seconds=value,
                host=HostObservationDTO(
                    hostname="host", platform="linux", python_version="3.10"
                ),
                statistics=(),
            )


def test_dto_stored_collections_are_immutable_but_json_uses_arrays(
    payload_factory,
) -> None:
    """Tuples serialize as JSON arrays while remaining immutable in Python."""
    payload = payload_factory()
    encoded = payload.model_dump_json()
    assert '"nodes":[' in encoded
    assert isinstance(payload.nodes, tuple)

    decoded = SimulationPayloadDTO.model_validate_json(encoded)
    assert decoded == payload


def test_contract_enums_and_versions_are_contract_owned() -> None:
    """Contract enums do not inherit domain enums and versions are explicit."""
    assert not issubclass(NodeKind, NodeType)
    assert StepOutcome.VALID_PLAN.value == "valid_plan"
    assert "contract_version" in SimulationPayloadDTO.model_fields

    with pytest.raises(ValidationError):
        SimulationPayloadDTO.model_validate_json(
            '{"contract_version":"2","simulation_id":"x","nodes":[],"vehicles":[],'
            '"locked_arcs":[],"time_horizon":1,"reassignment_weight":0,'
            '"prior_assignments":[],"solver_config":{"max_iterations":1,'
            '"time_limit":1,"random_seed":1,"mip_rel_gap":0.1,'
            '"algorithm_params":[]}}'
        )


def test_missing_fields_and_null_are_distinct(payload_factory) -> None:
    """Absent required fields and explicit nulls fail structural validation."""
    payload = payload_factory()
    data = payload.model_dump(mode="json")
    del data["simulation_id"]
    with pytest.raises(ValidationError):
        SimulationPayloadDTO.model_validate_json(json.dumps(data))

    with pytest.raises(ValidationError):
        RouteDTO(
            vehicle_id=1,
            stops=None,  # type: ignore[arg-type]
            arrival_times=(),
            departure_times=(),
        )


def test_self_contained_cross_field_checks() -> None:
    """Self-contained cross-field checks are rejected by DTO validation."""
    with pytest.raises(ValidationError):
        TimeWindowDTO(earliest=10.0, latest=5.0)
    with pytest.raises(ValidationError):
        VehicleDTO(
            id=1,
            capacity=10.0,
            depot_id=0,
            max_route_duration=10.0,
            resource_min=5.0,
            resource_max=4.0,
            time_cost_rate=0.0,
            time_proportional_resource_rate=0.0,
        )
    with pytest.raises(ValidationError):
        RouteDTO(
            vehicle_id=1,
            stops=(0, 1, 0),
            arrival_times=(0.0, 1.0),
            departure_times=(0.0, 1.0, 2.0),
        )
    with pytest.raises(ValidationError):
        PublicErrorDTO(
            category=ErrorCategory.INFEASIBLE_SOLVE,
            code=ErrorCode.UNKNOWN_DEPOT,
            message="bad",
        )


def test_step_result_requires_explicit_plan_and_error_fields(
    domain_solution_factory,
) -> None:
    """Step results carry explicit nulls for inapplicable fields."""
    with pytest.raises(ValidationError):
        StepResultDTO(
            contract_version="1",
            outcome=StepOutcome.VALID_PLAN,
            plan=None,
            error=None,
        )
    with pytest.raises(ValidationError):
        StepResultDTO(
            contract_version="1",
            outcome=StepOutcome.VALID_PLAN,
        )
    with pytest.raises(ValidationError):
        StepResultDTO(
            contract_version="1",
            outcome=StepOutcome.MALFORMED_INPUT,
            plan=None,
            error=None,
        )


def test_schedule_plan_rejects_inconsistent_plan_identity(payload_factory) -> None:
    """Schedule plan DTO validates the content-addressed plan identifier."""
    payload = payload_factory()
    mapped: DomainSimulation = payload_to_domain(payload)
    from routa.schemas.solution import RouteAssignment, RoutingSolution

    solution = RoutingSolution(
        instance_id=mapped.instance.instance_id,
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 5.0, 10.0],
                departure_times=[0.0, 6.0, 10.0],
            )
        ],
    )
    from routa.io.mapping import plan_to_dto

    plan = plan_to_dto(solution)
    data = plan.model_dump(mode="json")
    data["plan_id"] = "sha256:" + "0" * 64
    with pytest.raises(ValidationError):
        SchedulePlanDTO.model_validate_json(json.dumps(data))


def test_runtime_statistics_reject_non_finite_and_duplicate_names() -> None:
    """Runtime observations are typed, finite, and uniquely named."""
    host = HostObservationDTO(
        hostname="host", platform="linux", python_version="3.10"
    )
    with pytest.raises(ValidationError):
        RuntimeObservationDTO(
            wall_clock_seconds=1.0,
            host=host,
            statistics=(
                RuntimeStatisticDTO(name="iterations", value=1),
                RuntimeStatisticDTO(name="iterations", value=2),
            ),
        )
    with pytest.raises(ValidationError):
        RuntimeObservationDTO(
            wall_clock_seconds=1.0,
            host=host,
            statistics=(RuntimeStatisticDTO(name="x", value=float("nan")),),
        )


def test_dto_relation_validator_returns_typed_issues(payload_factory) -> None:
    """Contract-owned relational validation returns typed path-bearing issues."""
    data = payload_factory().model_dump(mode="json")
    data["vehicles"][0]["depot_id"] = 999
    payload = SimulationPayloadDTO.model_validate_json(json.dumps(data))

    issues = validate_payload_relations(payload)
    assert len(issues) == 1
    assert issues[0].violation is PayloadViolation.UNKNOWN_DEPOT
    assert issues[0].path == "payload.vehicles"
    assert "999" in issues[0].message
