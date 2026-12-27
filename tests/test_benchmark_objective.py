"""Tests for benchmark objective, digest, and gap helpers."""

import pytest

from routa.benchmark.objective import (
    calculate_objective_breakdown,
    canonical_solution_payload,
    derive_deferred_customers,
    gap_to_best_pct,
    gap_to_optimal_pct,
    gap_to_reference_pct,
    solution_digest,
)
from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
    SolverConfig,
)
from routa.solvers.branch_and_cut_solver import BranchAndCutSolver


def _instance() -> RoutingInstance:
    """Build a tiny two-customer instance for objective calibration."""
    return RoutingInstance(
        instance_id="calibration",
        nodes={
            0: Node(
                id=0,
                x=0.0,
                y=0.0,
                node_type=NodeType.DEPOT,
                is_mandatory=False,
            ),
            1: Node(
                id=1,
                x=3.0,
                y=4.0,
                demand=1.0,
                service_time=1.0,
                time_window=(0.0, 100.0),
                node_type=NodeType.CUSTOMER,
                deferral_penalty=500.0,
            ),
            2: Node(
                id=2,
                x=6.0,
                y=8.0,
                demand=1.0,
                service_time=1.0,
                time_window=(0.0, 100.0),
                node_type=NodeType.CUSTOMER,
                deferral_penalty=500.0,
            ),
            3: Node(
                id=3,
                x=100.0,
                y=100.0,
                node_type=NodeType.CUSTOMER,
                is_mandatory=False,
                deferral_penalty=40.0,
            ),
        },
        vehicles={
            1: Vehicle(
                id=1,
                capacity=10.0,
                depot_id=0,
                max_route_duration=100.0,
                resource_min=0.0,
                resource_max=100.0,
                time_cost_rate=0.5,
            )
        },
        reassignment_weight=2.0,
        prior_assignments={1: 1},
    )


def test_breakdown_matches_shared_formula_and_derives_deferrals() -> None:
    """Benchmark breakdown wraps the shared objective helper."""
    instance = _instance()
    solution = RoutingSolution(
        instance_id="calibration",
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 2, 0],
                arrival_times=[0.0, 5.0, 10.0, 20.0],
                departure_times=[0.0, 6.0, 11.0, 20.0],
            )
        ],
        metrics=SolutionMetrics(is_feasible=True),
    )

    breakdown = calculate_objective_breakdown(instance, solution)
    # Route arcs: 5 + 5 + 10 = 20; rate 0.5 -> travel cost 30.
    assert breakdown.travel_cost == pytest.approx(30.0)
    # Customer 3 is absent -> deferral penalty 40.
    assert breakdown.deferral_cost == pytest.approx(40.0)
    # Customer 1 matches prior vehicle 1; customer 2 has no prior -> churn 2.
    assert breakdown.reassignment_cost == pytest.approx(2.0)
    assert breakdown.total == pytest.approx(72.0)
    assert derive_deferred_customers(instance, solution) == [3]


def test_solution_digest_is_timing_and_solver_independent() -> None:
    """Solution digests ignore computation time and solver identity."""
    first = RoutingSolution(
        instance_id="calibration",
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 5.0, 10.0],
                departure_times=[0.0, 5.0, 10.0],
            )
        ],
        metrics=SolutionMetrics(computation_time=0.1),
        solver_name="A",
    )
    second = first.model_copy(
        update={
            "metrics": SolutionMetrics(computation_time=9.9),
            "solver_name": "B",
        }
    )
    changed = first.model_copy(
        update={
            "routes": [
                RouteAssignment(
                    vehicle_id=1,
                    route=[0, 1, 0],
                    arrival_times=[0.0, 5.0, 11.0],
                    departure_times=[0.0, 5.0, 11.0],
                )
            ]
        }
    )

    assert solution_digest(first) == solution_digest(second)
    assert solution_digest(first) != solution_digest(changed)
    assert canonical_solution_payload(first)["routes"][0]["route"] == [0, 1, 0]


def test_gap_helpers() -> None:
    """Gap helpers compute percentage differences and handle missing values."""
    assert gap_to_reference_pct(110.0, 100.0) == pytest.approx(10.0)
    assert gap_to_optimal_pct(100.0, 100.0) == pytest.approx(0.0)
    assert gap_to_best_pct(125.0, 100.0) == pytest.approx(25.0)
    assert gap_to_reference_pct(1.0, 0.0) is None
    assert gap_to_reference_pct(0.0, 0.0) == pytest.approx(0.0)
    assert gap_to_optimal_pct(None, 100.0) is None
    assert gap_to_best_pct(100.0, None) is None


def test_highs_optimum_matches_analytical_objective() -> None:
    """The exact solver's reported objective matches analytical calibration."""
    instance = _instance()
    solution = BranchAndCutSolver().solve(
        instance, SolverConfig(time_limit=10.0, mip_rel_gap=1e-4)
    )

    assert solution.metrics.is_feasible is True
    breakdown = calculate_objective_breakdown(instance, solution)
    # Optimal route 0 -> 1 -> 2 -> 0 has distance 20; with rate 0.5 cost 30.
    # Customer 1 matches prior vehicle 1; customer 2 is reassigned -> 2.
    # Optional customer 3 is deferred -> 40.
    assert breakdown.travel_cost == pytest.approx(30.0)
    assert breakdown.reassignment_cost == pytest.approx(2.0)
    assert breakdown.deferral_cost == pytest.approx(40.0)
    assert solution.metrics.objective_value == pytest.approx(breakdown.total)
    assert solution.metrics.objective_value == pytest.approx(72.0)
