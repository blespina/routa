"""Tests for snapshot input mapping and the snapshot-solving slice."""

import pytest

from routa.io.canonical import canonical_digest
from routa.io.contracts import (
    LockedArcDTO,
    ParameterDTO,
    PriorAssignmentDTO,
    SimulationPayloadDTO,
    StepOutcome,
)
from routa.io.mapping import DomainSimulation, payload_to_domain
from routa.runner.step import solve_snapshot
from routa.schemas.instance import (
    InstanceValidationError,
    InstanceViolation,
    NodeType,
)
from routa.schemas.solution import SolverConfig
from routa.solvers.alns_solver import ALNSSolver


def test_payload_to_domain_produces_domain_inputs_and_metadata(
    payload_factory,
) -> None:
    """A valid payload maps to domain inputs plus reproducible metadata."""
    payload = payload_factory(
        parameters=(
            ParameterDTO(name="warm_start", value=False),
            ParameterDTO(name="destroy_operators", value=("random", "worst")),
        ),
        locked_arcs=(LockedArcDTO(from_node_id=0, to_node_id=1),),
        prior_assignments=(PriorAssignmentDTO(stop_id=1, vehicle_id=1),),
    )
    mapped = payload_to_domain(payload)

    assert isinstance(mapped, DomainSimulation)
    assert mapped.instance.instance_id == "sim-1"
    assert isinstance(mapped.config, SolverConfig)
    assert mapped.config.max_iterations == 10
    assert mapped.config.algorithm_params == {
        "destroy_operators": ["random", "worst"],
        "warm_start": False,
    }
    assert mapped.instance.nodes[1].node_type == NodeType.CUSTOMER
    assert mapped.instance.nodes[0].time_window == (0.0, 200.0)
    assert mapped.instance.locked_arcs == [(0, 1)]
    assert mapped.instance.prior_assignments == {1: 1}
    assert mapped.metadata.simulation_id == "sim-1"
    assert mapped.metadata.contract_version == "1"
    assert mapped.metadata.input_digest == canonical_digest(payload)
    assert mapped.metadata.solver_config_digest == canonical_digest(
        payload.solver_config
    )


def test_reordering_unordered_input_records_keeps_identity_and_output(
    payload_factory,
) -> None:
    """Record order changes neither domain inputs, digests, nor plan identity."""
    base = payload_factory(
        max_iterations=3,
        parameters=(
            ParameterDTO(name="warm_start", value=True),
            ParameterDTO(name="destroy_operators", value=("random", "route")),
        ),
    )
    alt = SimulationPayloadDTO(
        contract_version=base.contract_version,
        simulation_id=base.simulation_id,
        nodes=tuple(reversed(base.nodes)),
        vehicles=base.vehicles,
        locked_arcs=(),
        time_horizon=base.time_horizon,
        reassignment_weight=base.reassignment_weight,
        prior_assignments=base.prior_assignments,
        solver_config=base.solver_config.model_copy(
            update={
                "algorithm_params": tuple(
                    reversed(base.solver_config.algorithm_params)
                )
            }
        ),
    )

    mapped_a = payload_to_domain(base)
    mapped_b = payload_to_domain(alt)
    assert list(mapped_a.instance.nodes) == list(mapped_b.instance.nodes) == [0, 1, 2]
    assert mapped_a.metadata.input_digest == mapped_b.metadata.input_digest
    assert mapped_a.metadata.solver_config_digest == mapped_b.metadata.solver_config_digest

    first = solve_snapshot(base, ALNSSolver())
    second = solve_snapshot(alt, ALNSSolver())
    assert first.outcome is StepOutcome.VALID_PLAN
    assert second.outcome is StepOutcome.VALID_PLAN
    assert first.plan is not None and second.plan is not None
    assert first.plan.plan_id == second.plan.plan_id
    assert first.plan == second.plan


@pytest.mark.parametrize(
    "mutator, expected_violation",
    [
        (
            lambda data: data.update(
                {"nodes": list(data["nodes"]) + [dict(data["nodes"][1])]}
            ),
            InstanceViolation.DUPLICATE_NODE_ID,
        ),
        (
            lambda data: data.update(
                {"vehicles": list(data["vehicles"]) + [dict(data["vehicles"][0])]}
            ),
            InstanceViolation.DUPLICATE_VEHICLE_ID,
        ),
        (
            lambda data: data["prior_assignments"].extend(
                [
                    {"stop_id": 1, "vehicle_id": 1},
                    {"stop_id": 1, "vehicle_id": 1},
                ]
            ),
            InstanceViolation.DUPLICATE_PRIOR_ASSIGNMENT,
        ),
        (
            lambda data: data["vehicles"][0].update({"depot_id": 999}),
            InstanceViolation.UNKNOWN_DEPOT,
        ),
        (
            lambda data: data["locked_arcs"].append(
                {"from_node_id": 0, "to_node_id": 999}
            ),
            InstanceViolation.INVALID_LOCK_ENDPOINT,
        ),
        (
            lambda data: data["locked_arcs"].append(
                {"from_node_id": 0, "to_node_id": 1}
            )
            or data["locked_arcs"].append(
                {"from_node_id": 0, "to_node_id": 2}
            ),
            InstanceViolation.LOCK_CONFLICT,
        ),
        (
            lambda data: data["prior_assignments"].append(
                {"stop_id": 999, "vehicle_id": 1}
            ),
            InstanceViolation.DANGLING_PRIOR_ASSIGNMENT,
        ),
        (
            lambda data: data["prior_assignments"].append(
                {"stop_id": 1, "vehicle_id": 999}
            ),
            InstanceViolation.UNKNOWN_PRIOR_VEHICLE,
        ),
    ],
)
def test_invalid_relations_are_rejected_before_solving(
    payload_factory,
    mutator,
    expected_violation,
) -> None:
    """Duplicate IDs and invalid references fail domain validation before solve."""
    import json

    payload = payload_factory()
    data = payload.model_dump(mode="json")
    mutator(data)
    # Structural payload validation accepts the records; instance mapping owns
    # duplicate and relational checks.
    candidate = SimulationPayloadDTO.model_validate_json(json.dumps(data))
    with pytest.raises(InstanceValidationError) as exc_info:
        payload_to_domain(candidate)
    assert exc_info.value.violation is expected_violation

    result = solve_snapshot(candidate, ALNSSolver())
    assert result.outcome is StepOutcome.DOMAIN_REJECTED
    assert result.error is not None
    assert result.error.category.value == "domain_rejection"


def test_solve_snapshot_end_to_end_does_not_expose_domain_objects(
    payload_factory,
) -> None:
    """A snapshot maps to a domain solve and back to DTO-only outputs."""
    payload = payload_factory(max_iterations=5)
    result = solve_snapshot(payload, ALNSSolver())

    assert result.outcome is StepOutcome.VALID_PLAN
    assert result.error is None
    assert result.plan is not None
    assert result.plan.simulation_id == "sim-1"
    assert result.plan.routes
    assert all(route.vehicle_id == 1 for route in result.plan.routes)
    assert result.plan.deferred_customers == ()
    # Diagnostics and metrics are not part of the schedule plan contract.
    serialized = result.model_dump(mode="json")
    assert "solver_name" not in serialized
    assert "algorithm_stats" not in serialized
    assert "metrics" not in serialized
