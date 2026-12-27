"""Tests for the greedy then branch-and-cut solver pipeline."""

import pytest

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
    SolverConfig,
)
from routa.solvers import greedy_then_exact_solver as pipeline_module
from routa.solvers.base import BaseSolver
from routa.solvers.branch_and_cut_solver import BranchAndCutSolver
from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver
from routa.solvers.greedy_then_exact_solver import GreedyThenExactSolver
from routa.utils.validator import verify_solution_feasibility


def _build_instance() -> RoutingInstance:
    """Build a small feasible domain instance for pipeline tests."""
    return RoutingInstance(
        instance_id="pipeline-test",
        nodes={
            0: Node(
                id=0,
                x=0.0,
                y=0.0,
                demand=0.0,
                time_window=(0.0, 100.0),
                service_time=0.0,
                node_type=NodeType.DEPOT,
                is_mandatory=False,
            ),
            1: Node(
                id=1,
                x=3.0,
                y=4.0,
                demand=10.0,
                time_window=(0.0, 50.0),
                service_time=2.0,
                node_type=NodeType.CUSTOMER,
                is_mandatory=True,
            ),
            2: Node(
                id=2,
                x=6.0,
                y=8.0,
                demand=15.0,
                time_window=(5.0, 60.0),
                service_time=2.0,
                node_type=NodeType.CUSTOMER,
                is_mandatory=True,
            ),
        },
        vehicles={
            1: Vehicle(
                id=1,
                capacity=50.0,
                depot_id=0,
                max_route_duration=100.0,
                resource_min=0.0,
                resource_max=100.0,
            )
        },
        time_horizon=100.0,
    )


def _build_infeasible_instance() -> RoutingInstance:
    """Build a small instance with an unreachable mandatory customer."""
    return RoutingInstance(
        instance_id="pipeline-infeasible",
        nodes={
            0: Node(
                id=0,
                x=0.0,
                y=0.0,
                demand=0.0,
                time_window=(0.0, 10.0),
                service_time=0.0,
                node_type=NodeType.DEPOT,
                is_mandatory=False,
            ),
            1: Node(
                id=1,
                x=100.0,
                y=0.0,
                demand=1.0,
                time_window=(0.0, 1.0),
                service_time=0.0,
                node_type=NodeType.CUSTOMER,
                is_mandatory=True,
            ),
        },
        vehicles={
            1: Vehicle(
                id=1,
                capacity=10.0,
                depot_id=0,
                max_route_duration=100.0,
                resource_min=0.0,
                resource_max=200.0,
            )
        },
        time_horizon=10.0,
    )


def _solution(
    instance_id: str,
    *,
    feasible: bool,
    solver_name: str,
    objective_value: float = 7.5,
) -> RoutingSolution:
    """Build a domain solution fixture for a given instance identity."""
    return RoutingSolution(
        instance_id=instance_id,
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 5.0, 10.0],
                departure_times=[0.0, 7.0, 10.0],
            )
        ],
        metrics=SolutionMetrics(
            total_distance=10.0,
            total_travel_time=10.0,
            total_wait_time=0.0,
            is_feasible=feasible,
            computation_time=0.01,
            objective_value=objective_value,
        ),
        solver_name=solver_name,
    )


def test_greedy_then_exact_returns_exact_with_pipeline_name() -> None:
    """Feasible pipeline returns exact solution labelled with pipeline identity."""
    instance = _build_instance()
    config = SolverConfig(time_limit=10.0, mip_rel_gap=1e-4)

    result = GreedyThenExactSolver().solve(instance, config)

    assert isinstance(GreedyThenExactSolver(), BaseSolver)
    assert result.solver_name == "GreedyThenExactSolver"
    assert result.metrics.is_feasible is True
    assert verify_solution_feasibility(instance, result) is True
    assert result.algorithm_stats["greedy_feasible"] is True
    assert result.algorithm_stats["warm_start_used"] is True
    assert result.algorithm_stats["fallback_to_greedy"] is False
    assert result.algorithm_stats["greedy_time_s"] >= 0.0
    assert result.algorithm_stats["exact_time_s"] >= 0.0
    # Optimal route 0 -> 1 -> 2 -> 0 has distance 5 + 5 + 10 = 20.
    assert result.metrics.objective_value == pytest.approx(20.0)
    assert result.metrics.objective_value > 0.0


def test_exact_solver_receives_greedy_initial_solution(monkeypatch) -> None:
    """Pipeline passes the feasible greedy solution to branch-and-cut."""
    instance = _build_instance()
    config = SolverConfig(time_limit=10.0)
    greedy = GreedyHeuristicSolver().solve(instance, config)
    captured = {}

    class RecordingExactSolver:
        """Exact solver stub recording the supplied warm start."""

        def solve(self, inst, cfg, *, initial_solution=None):
            """Record arguments and return a feasible solution."""
            captured["instance"] = inst
            captured["config"] = cfg
            captured["initial_solution"] = initial_solution
            return _solution(inst.instance_id, feasible=True, solver_name="ExactStub")

    monkeypatch.setattr(pipeline_module, "BranchAndCutSolver", RecordingExactSolver)

    result = GreedyThenExactSolver().solve(instance, config)

    assert captured["instance"] is instance
    assert captured["config"] is config
    assert captured["initial_solution"] is not None
    assert captured["initial_solution"].routes == greedy.routes
    assert result.solver_name == "GreedyThenExactSolver"
    assert result.algorithm_stats["warm_start_used"] is True
    assert result.algorithm_stats["fallback_to_greedy"] is False


@pytest.mark.parametrize("exact_mode", ["infeasible", "raises"])
def test_feasible_greedy_fallback_when_exact_fails(monkeypatch, exact_mode) -> None:
    """Feasible greedy solution is returned when exact is infeasible or raises."""
    instance = _build_instance()
    config = SolverConfig(time_limit=10.0)
    greedy = GreedyHeuristicSolver().solve(instance, config)
    assert greedy.metrics.is_feasible is True

    class FailingExactSolver:
        """Exact solver stub that is infeasible or raises."""

        def solve(self, inst, cfg, *, initial_solution=None):
            """Return an infeasible solution or raise an internal error."""
            if exact_mode == "raises":
                raise RuntimeError("exact solver failed")
            return _solution(inst.instance_id, feasible=False, solver_name="ExactStub")

    monkeypatch.setattr(pipeline_module, "BranchAndCutSolver", FailingExactSolver)

    result = GreedyThenExactSolver().solve(instance, config)

    assert result.metrics.is_feasible is True
    assert result.routes == greedy.routes
    assert result.solver_name == "GreedyThenExactSolver"
    assert result.algorithm_stats["greedy_feasible"] is True
    assert result.algorithm_stats["warm_start_used"] is True
    assert result.algorithm_stats["fallback_to_greedy"] is True
    assert result.metrics.objective_value == pytest.approx(
        greedy.metrics.objective_value
    )
    assert result.metrics.objective_value > 0.0


def test_both_infeasible_returns_infeasible_result(monkeypatch) -> None:
    """When greedy and exact are both infeasible the result stays infeasible."""
    instance = _build_infeasible_instance()
    config = SolverConfig(time_limit=5.0)
    greedy = GreedyHeuristicSolver().solve(instance, config)
    assert greedy.metrics.is_feasible is False
    captured = {}

    class InfeasibleExactSolver:
        """Exact solver stub returning an infeasible solution."""

        def solve(self, inst, cfg, *, initial_solution=None):
            """Record warm start and return an infeasible solution."""
            captured["initial_solution"] = initial_solution
            return _solution(inst.instance_id, feasible=False, solver_name="ExactStub")

    monkeypatch.setattr(pipeline_module, "BranchAndCutSolver", InfeasibleExactSolver)

    result = GreedyThenExactSolver().solve(instance, config)

    assert captured["initial_solution"] is None
    assert result.metrics.is_feasible is False
    assert result.solver_name == "GreedyThenExactSolver"
    assert result.algorithm_stats["greedy_feasible"] is False
    assert result.algorithm_stats["warm_start_used"] is False
    assert result.algorithm_stats["fallback_to_greedy"] is False
    assert result.metrics.objective_value == pytest.approx(7.5)
    assert result.metrics.objective_value > 0.0


def test_both_infeasible_with_raising_exact_returns_greedy_infeasible(
    monkeypatch,
) -> None:
    """Raising exact with infeasible greedy still returns an infeasible result."""
    instance = _build_infeasible_instance()
    config = SolverConfig(time_limit=5.0)

    class RaisingExactSolver:
        """Exact solver stub that always raises."""

        def solve(self, inst, cfg, *, initial_solution=None):
            """Raise an internal solver failure."""
            raise RuntimeError("solver failure")

    monkeypatch.setattr(pipeline_module, "BranchAndCutSolver", RaisingExactSolver)

    result = GreedyThenExactSolver().solve(instance, config)

    assert result.metrics.is_feasible is False
    assert result.solver_name == "GreedyThenExactSolver"
    assert result.algorithm_stats["fallback_to_greedy"] is False


def test_branch_and_cut_accepts_feasible_initial_solution() -> None:
    """BranchAndCutSolver accepts and preserves feasibility with a warm start."""
    instance = _build_instance()
    config = SolverConfig(time_limit=10.0, mip_rel_gap=1e-4)
    greedy = GreedyHeuristicSolver().solve(instance, config)
    assert greedy.metrics.is_feasible is True

    warmed = BranchAndCutSolver().solve(
        instance, config, initial_solution=greedy
    )
    baseline = BranchAndCutSolver().solve(instance, config)

    assert warmed.metrics.is_feasible is True
    assert baseline.metrics.is_feasible is True
    assert verify_solution_feasibility(instance, warmed) is True
    assert warmed.solver_name == "BranchAndCutSolver"


def test_branch_and_cut_ignores_foreign_or_infeasible_initial_solution() -> None:
    """Invalid warm starts are ignored rather than failing the solve."""
    instance = _build_instance()
    config = SolverConfig(time_limit=10.0)
    foreign = _solution("other-instance", feasible=True, solver_name="Stub")
    infeasible = _solution(instance.instance_id, feasible=False, solver_name="Stub")

    from_foreign = BranchAndCutSolver().solve(
        instance, config, initial_solution=foreign
    )
    from_infeasible = BranchAndCutSolver().solve(
        instance, config, initial_solution=infeasible
    )

    assert from_foreign.metrics.is_feasible is True
    assert from_infeasible.metrics.is_feasible is True
    assert verify_solution_feasibility(instance, from_foreign) is True
    assert verify_solution_feasibility(instance, from_infeasible) is True
