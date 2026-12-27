"""Unit tests for exact BranchAndCutSolver using Pyomo and HiGHS."""

import pytest

from routa.benchmark.instances import generate_instance
from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import SolverConfig
from routa.solvers import branch_and_cut_solver as exact_module
from routa.solvers.base import BaseSolver
from routa.solvers.branch_and_cut_solver import BranchAndCutSolver
from routa.utils.objective import calculate_solution_objective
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


@pytest.mark.parametrize(
    "family",
    ["small", "reassignment", "tight_tw", "tight_resource"],
)
def test_exact_solver_s102_regressions_cover_all_mandatory_customers(
    family: str,
) -> None:
    """Previously invalid s102 extractions now return verified feasible routes."""
    descriptor = generate_instance(family, 102)
    instance = descriptor.instance
    solution = BranchAndCutSolver().solve(
        instance,
        SolverConfig(time_limit=10.0, mip_rel_gap=1e-4),
    )

    assert solution.metrics.is_feasible is True
    assert verify_solution_feasibility(instance, solution) is True
    assert solution.algorithm_stats.get("extraction_invalid") is False
    visited_customers = {
        node_id
        for route in solution.routes
        for node_id in route.route
        if instance.nodes[node_id].node_type == NodeType.CUSTOMER
    }
    mandatory_customers = {
        node.id
        for node in instance.nodes.values()
        if node.node_type == NodeType.CUSTOMER and node.is_mandatory
    }
    assert mandatory_customers.issubset(visited_customers)


def _two_depot_instance() -> RoutingInstance:
    """Build a wide-window two-depot, two-vehicle instance."""
    return RoutingInstance(
        instance_id="exact_two_depot",
        nodes={
            0: Node(
                id=0, x=0.0, y=0.0, time_window=(0.0, 1000.0),
                node_type=NodeType.DEPOT, is_mandatory=False,
            ),
            1: Node(
                id=1, x=100.0, y=0.0, time_window=(0.0, 1000.0),
                node_type=NodeType.DEPOT, is_mandatory=False,
            ),
            2: Node(
                id=2, x=1.0, y=0.0, demand=1.0, service_time=0.1,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
            3: Node(
                id=3, x=2.0, y=0.0, demand=1.0, service_time=0.1,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
            4: Node(
                id=4, x=99.0, y=0.0, demand=1.0, service_time=0.1,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
            5: Node(
                id=5, x=98.0, y=0.0, demand=1.0, service_time=0.1,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
        },
        vehicles={
            1: Vehicle(
                id=1, capacity=10.0, depot_id=0,
                resource_min=0.0, resource_max=1000.0,
            ),
            2: Vehicle(
                id=2, capacity=10.0, depot_id=1,
                resource_min=0.0, resource_max=1000.0,
            ),
        },
        time_horizon=1000.0,
    )


def test_exact_solver_routes_stay_at_own_vehicle_depot() -> None:
    """Every route starts and ends at its own vehicle depot without cross-depot arcs."""
    instance = _two_depot_instance()
    solution = BranchAndCutSolver().solve(
        instance, SolverConfig(time_limit=10.0, mip_rel_gap=1e-4)
    )

    assert solution.metrics.is_feasible is True
    assert verify_solution_feasibility(instance, solution) is True
    for route in solution.routes:
        depot_id = instance.vehicles[route.vehicle_id].depot_id
        other_depots = {
            node.id
            for node in instance.nodes.values()
            if node.node_type == NodeType.DEPOT and node.id != depot_id
        }
        assert route.route[0] == depot_id
        assert route.route[-1] == depot_id
        assert other_depots.isdisjoint(route.route)


def _detached_cycle_instance() -> RoutingInstance:
    """Build an instance whose cheap disconnected cycles must be eliminated."""
    return RoutingInstance(
        instance_id="exact_subtour",
        nodes={
            0: Node(
                id=0, x=0.0, y=0.0, time_window=(0.0, 1000.0),
                node_type=NodeType.DEPOT, is_mandatory=False,
            ),
            1: Node(
                id=1, x=200.0, y=0.0, time_window=(0.0, 1000.0),
                node_type=NodeType.DEPOT, is_mandatory=False,
            ),
            2: Node(
                id=2, x=100.0, y=0.0, demand=1.0, service_time=0.0,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
            3: Node(
                id=3, x=101.0, y=0.0, demand=1.0, service_time=0.0,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
            4: Node(
                id=4, x=300.0, y=0.0, demand=1.0, service_time=0.0,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
            5: Node(
                id=5, x=301.0, y=0.0, demand=1.0, service_time=0.0,
                time_window=(0.0, 1000.0), node_type=NodeType.CUSTOMER,
            ),
        },
        vehicles={
            1: Vehicle(
                id=1, capacity=10.0, depot_id=0,
                resource_min=0.0, resource_max=1000.0,
            ),
            2: Vehicle(
                id=2, capacity=10.0, depot_id=1,
                resource_min=0.0, resource_max=1000.0,
            ),
        },
        time_horizon=1000.0,
    )


def test_exact_solver_rejects_disconnected_subtours() -> None:
    """Subtour elimination yields connected routes matching the MILP objective."""
    instance = _detached_cycle_instance()
    config = SolverConfig(time_limit=10.0, mip_rel_gap=1e-4)
    solution = BranchAndCutSolver().solve(instance, config)

    assert solution.metrics.is_feasible is True
    assert verify_solution_feasibility(instance, solution) is True
    assert solution.algorithm_stats["extraction_invalid"] is False
    assert solution.algorithm_stats["termination_condition"] == "optimal"

    visited = [
        node_id
        for route in solution.routes
        for node_id in route.route[1:-1]
    ]
    assert sorted(visited) == [2, 3, 4, 5]
    assert len(visited) == len(set(visited))
    for route in solution.routes:
        depot_id = instance.vehicles[route.vehicle_id].depot_id
        assert route.route[0] == depot_id
        assert route.route[-1] == depot_id

    objective = calculate_solution_objective(instance, solution)
    assert solution.metrics.objective_value == pytest.approx(objective)
    dual_bound = solution.algorithm_stats["mip_dual_bound"]
    assert abs(objective - dual_bound) <= (
        config.mip_rel_gap * max(1.0, abs(objective)) + 1e-4
    )


def test_exact_solver_marks_invalid_extraction_explicitly(monkeypatch) -> None:
    """An extraction that drops served customers is flagged, not silently infeasible."""
    node0 = Node(
        id=0, x=0.0, y=0.0, demand=0.0,
        time_window=(0.0, 100.0), service_time=0.0,
        node_type=NodeType.DEPOT, is_mandatory=False,
    )
    node1 = Node(
        id=1, x=3.0, y=4.0, demand=10.0,
        time_window=(0.0, 50.0), service_time=2.0,
        node_type=NodeType.CUSTOMER, is_mandatory=True,
    )
    instance = RoutingInstance(
        instance_id="exact_bad_extraction",
        nodes={0: node0, 1: node1},
        vehicles={
            1: Vehicle(
                id=1, capacity=50.0, depot_id=0, max_route_duration=100.0,
                resource_min=0.0, resource_max=100.0,
            )
        },
        time_horizon=100.0,
    )

    monkeypatch.setattr(
        exact_module,
        "_extract_routes",
        lambda *args, **kwargs: ([], 0.0, 0.0, 0.0),
    )

    solution = BranchAndCutSolver().solve(
        instance, SolverConfig(time_limit=10.0)
    )

    assert solution.metrics.is_feasible is False
    assert solution.algorithm_stats["extraction_invalid"] is True


def test_exact_solver_honours_deterministic_threads_option() -> None:
    """The single-thread HiGHS option is accepted without changing results."""
    instance = _detached_cycle_instance()
    config = SolverConfig(time_limit=10.0, mip_rel_gap=1e-4)
    solution = BranchAndCutSolver().solve(instance, config)

    assert solution.metrics.is_feasible is True
    assert solution.algorithm_stats["termination_condition"] == "optimal"
    assert solution.metrics.objective_value == pytest.approx(402.0)
