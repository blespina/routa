"""Unit tests for exact BranchAndCutSolver using Pyomo and HiGHS."""

import pytest

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import SolverConfig
from routa.solvers.base import BaseSolver
from routa.solvers.branch_and_cut_solver import BranchAndCutSolver
from routa.utils.validator import verify_solution_feasibility


def test_branch_and_cut_solver_basic() -> None:
    """Test BranchAndCutSolver solves a small D-MDVRPTW instance successfully."""
    node0 = Node(
        id=0, x=0.0, y=0.0, demand=0.0,
        time_window=(0.0, 100.0), service_time=0.0,
        node_type=NodeType.DEPOT, is_mandatory=False
    )
    node1 = Node(
        id=1, x=3.0, y=4.0, demand=10.0,
        time_window=(0.0, 50.0), service_time=2.0,
        node_type=NodeType.CUSTOMER, is_mandatory=True
    )
    node2 = Node(
        id=2, x=6.0, y=8.0, demand=15.0,
        time_window=(5.0, 60.0), service_time=2.0,
        node_type=NodeType.CUSTOMER, is_mandatory=True
    )

    vehicle = Vehicle(
        id=1, capacity=50.0, depot_id=0, max_route_duration=100.0,
        resource_min=0.0, resource_max=100.0
    )

    instance = RoutingInstance(
        instance_id="exact_test_1",
        nodes={0: node0, 1: node1, 2: node2},
        vehicles={1: vehicle},
        locked_arcs=[],
        time_horizon=100.0,
    )

    config = SolverConfig(time_limit=10.0, mip_rel_gap=1e-4)
    solver = BranchAndCutSolver()

    assert isinstance(solver, BaseSolver)
    solution = solver.solve(instance, config)

    assert solution.instance_id == "exact_test_1"
    assert solution.solver_name == "BranchAndCutSolver"
    assert solution.metrics.is_feasible is True
    assert verify_solution_feasibility(instance, solution) is True
    assert solution.metrics.objective_value > 0.0
    # Optimal route visits 0 -> 1 -> 2 -> 0 with distances 5 + 5 + 10.
    assert solution.metrics.objective_value == pytest.approx(20.0)
    stats = solution.algorithm_stats
    for key in (
        "model_build_s",
        "highs_solve_s",
        "validation_s",
        "warm_start_used",
        "arc_count",
    ):
        assert key in stats
    assert stats["warm_start_used"] is False
    assert stats["arc_count"] > 0
    assert stats["model_build_s"] >= 0.0
    assert stats["highs_solve_s"] >= 0.0
    assert stats["validation_s"] >= 0.0
    assert stats["termination_condition"] == "optimal"
    assert stats["mip_gap"] == pytest.approx(0.0, abs=1e-6)
    assert stats["mip_dual_bound"] == pytest.approx(20.0)
    assert isinstance(stats["mip_node_count"], int)


def test_branch_and_cut_solver_locked_arcs() -> None:
    """Test BranchAndCutSolver respects locked arcs."""
    node0 = Node(
        id=0, x=0.0, y=0.0, demand=0.0,
        time_window=(0.0, 100.0), service_time=0.0,
        node_type=NodeType.DEPOT, is_mandatory=False
    )
    node1 = Node(
        id=1, x=2.0, y=0.0, demand=10.0,
        time_window=(0.0, 50.0), service_time=1.0,
        node_type=NodeType.CUSTOMER, is_mandatory=True
    )

    vehicle = Vehicle(
        id=1, capacity=50.0, depot_id=0, max_route_duration=100.0,
        resource_min=0.0, resource_max=100.0
    )

    instance = RoutingInstance(
        instance_id="exact_test_lock",
        nodes={0: node0, 1: node1},
        vehicles={1: vehicle},
        locked_arcs=[(0, 1), (1, 0)],
        time_horizon=100.0,
    )

    config = SolverConfig(time_limit=10.0)
    solver = BranchAndCutSolver()
    solution = solver.solve(instance, config)

    assert solution.metrics.is_feasible is True
    # Verify locked arcs are present in solution routes
    used_arcs = set()
    for route in solution.routes:
        for i in range(len(route.route) - 1):
            used_arcs.add((route.route[i], route.route[i+1]))
    
    assert (0, 1) in used_arcs
    assert (1, 0) in used_arcs
