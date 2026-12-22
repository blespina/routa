"""Tests for the additive detailed snapshot solving helper."""

import json

from routa.io.contracts import (
    ErrorCategory,
    ErrorCode,
    SimulationPayloadDTO,
    StepOutcome,
)
from routa.io.mapping import solve_snapshot, solve_snapshot_detailed
from routa.io.mapping.step import StepExecution
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
)
from routa.solvers.base import BaseSolver


class _SolutionSolver(BaseSolver):
    """Solver stub returning a fixed feasible or infeasible solution."""

    def __init__(self, feasible: bool) -> None:
        self.feasible = feasible

    def solve(self, instance, config):
        """Return a solution matching the mapped instance identity."""
        return RoutingSolution(
            instance_id=instance.instance_id,
            routes=[
                RouteAssignment(
                    vehicle_id=1,
                    route=[0, 1, 0],
                    arrival_times=[0.0, 5.0, 10.0],
                    departure_times=[0.0, 6.0, 10.0],
                )
            ],
            metrics=SolutionMetrics(
                total_distance=10.0,
                total_travel_time=10.0,
                total_wait_time=0.0,
                is_feasible=self.feasible,
                computation_time=0.01,
            ),
            solver_name="StubSolver",
        )


class _RaisingSolver(BaseSolver):
    """Solver stub raising an internal exception."""

    def solve(self, instance, config):
        """Raise a sensitive internal error."""
        raise RuntimeError("sensitive failure")


def test_detailed_helper_matches_solve_snapshot_for_valid_and_infeasible(
    payload_factory,
) -> None:
    """Valid and infeasible solves expose both result and domain solution."""
    payload = payload_factory()
    for feasible in (True, False):
        solver = _SolutionSolver(feasible=feasible)
        execution = solve_snapshot_detailed(payload, solver)
        result = solve_snapshot(payload, solver)

        assert isinstance(execution, StepExecution)
        assert execution.result == result
        assert execution.solution is not None
        assert execution.result.plan is not None
        if feasible:
            assert execution.result.outcome is StepOutcome.VALID_PLAN
        else:
            assert execution.result.outcome is StepOutcome.INFEASIBLE


def test_detailed_helper_returns_none_solution_on_domain_and_internal_errors(
    payload_factory,
) -> None:
    """No solve succeeded for domain rejection or internal failures."""
    duplicate_data = payload_factory().model_dump(mode="json")
    duplicate_data["nodes"].append(dict(duplicate_data["nodes"][1]))
    duplicate_payload = SimulationPayloadDTO.model_validate_json(
        json.dumps(duplicate_data)
    )

    rejected = solve_snapshot_detailed(duplicate_payload, _SolutionSolver(True))
    rejected_plain = solve_snapshot(duplicate_payload, _SolutionSolver(True))
    assert rejected.result == rejected_plain
    assert rejected.solution is None
    assert rejected.result.outcome is StepOutcome.DOMAIN_REJECTED
    assert rejected.result.error is not None
    assert rejected.result.error.category is ErrorCategory.DOMAIN_REJECTION
    assert rejected.result.error.code is ErrorCode.DUPLICATE_NODE_ID

    payload = payload_factory()
    failed = solve_snapshot_detailed(payload, _RaisingSolver())
    failed_plain = solve_snapshot(payload, _RaisingSolver())
    assert failed.result == failed_plain
    assert failed.solution is None
    assert failed.result.outcome is StepOutcome.INTERNAL_ERROR
    assert failed.result.error is not None
    assert failed.result.error.category is ErrorCategory.INTERNAL_ERROR
