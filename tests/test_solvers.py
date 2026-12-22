"""Unit tests for Routing schemas and GreedyHeuristicSolver."""

import pytest

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
    SolverConfig,
)
from routa.solvers.base import BaseSolver
from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver


def test_schema_serialization() -> None:
    """Test Pydantic schemas serialization and deserialization."""
    node1 = Node(
        id=0, x=0.0, y=0.0, demand=0.0,
        time_window=(0.0, 100.0), service_time=0.0,
        node_type=NodeType.DEPOT
    )
    node2 = Node(
        id=1, x=10.0, y=10.0, demand=15.0,
        time_window=(10.0, 50.0), service_time=5.0,
        node_type=NodeType.CUSTOMER
    )

    vehicle = Vehicle(
        id=1, capacity=100.0, depot_id=0, max_route_duration=200.0
    )

    instance = RoutingInstance(
        instance_id="test_inst_1",
        nodes={0: node1, 1: node2},
        vehicles={1: vehicle},
        locked_arcs=[(0, 1)],
        time_horizon=100.0,
    )

    data = instance.model_dump()
    reconstructed = RoutingInstance.model_validate(data)
    assert reconstructed.instance_id == instance.instance_id
    assert reconstructed.nodes[1].demand == 15.0
    assert reconstructed.locked_arcs == [(0, 1)]

    config = SolverConfig(max_iterations=50, time_limit=10.0, random_seed=42)
    config_data = config.model_dump()
    reconstructed_config = SolverConfig.model_validate(config_data)
    assert reconstructed_config.max_iterations == 50

    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 0],
        arrival_times=[0.0, 14.14, 28.28],
        departure_times=[0.0, 19.14, 28.28],
    )
    metrics = SolutionMetrics(
        total_distance=28.28,
        total_travel_time=28.28,
        total_wait_time=0.0,
        is_feasible=True,
    )
    solution = RoutingSolution(
        instance_id="test_inst_1",
        routes=[route],
        metrics=metrics,
        solver_name="GreedyHeuristicSolver",
    )

    sol_data = solution.model_dump()
    reconstructed_sol = RoutingSolution.model_validate(sol_data)
    assert reconstructed_sol.metrics.is_feasible is True
    assert reconstructed_sol.routes[0].route == [0, 1, 0]


def test_solution_diagnostics_schema_defaults_and_roundtrip() -> None:
    """Test backward-compatible diagnostics fields serialize and deserialize."""
    metrics = SolutionMetrics()
    assert metrics.objective_value == 0.0
    assert metrics.deferred_count == 0

    default_solution = RoutingSolution(instance_id="diagnostics_inst")
    assert default_solution.deferred_customers == []
    assert default_solution.algorithm_stats == {}

    solution = RoutingSolution(
        instance_id="diagnostics_inst",
        metrics=SolutionMetrics(
            objective_value=12.5,
            deferred_count=2,
        ),
        solver_name="ALNSSolver",
        deferred_customers=[4, 5],
        algorithm_stats={"iterations": 7, "termination": "max_iterations"},
    )
    reconstructed = RoutingSolution.model_validate(solution.model_dump())

    assert reconstructed.metrics.objective_value == 12.5
    assert reconstructed.metrics.deferred_count == 2
    assert reconstructed.deferred_customers == [4, 5]
    assert reconstructed.algorithm_stats["iterations"] == 7


def test_greedy_heuristic_solver() -> None:
    """Test GreedyHeuristicSolver inherits from BaseSolver and produces solution."""
    node0 = Node(
        id=0, x=0.0, y=0.0, demand=0.0,
        time_window=(0.0, 100.0), service_time=0.0,
        node_type=NodeType.DEPOT
    )
    node1 = Node(
        id=1, x=3.0, y=4.0, demand=10.0,
        time_window=(0.0, 50.0), service_time=2.0,
        node_type=NodeType.CUSTOMER
    )
    node2 = Node(
        id=2, x=6.0, y=8.0, demand=20.0,
        time_window=(0.0, 50.0), service_time=2.0,
        node_type=NodeType.CUSTOMER
    )

    vehicle = Vehicle(
        id=1, capacity=50.0, depot_id=0, max_route_duration=100.0
    )

    instance = RoutingInstance(
        instance_id="small_inst",
        nodes={0: node0, 1: node1, 2: node2},
        vehicles={1: vehicle},
        locked_arcs=[],
        time_horizon=100.0,
    )

    config = SolverConfig(max_iterations=10, time_limit=5.0, random_seed=123)
    solver = GreedyHeuristicSolver()

    assert isinstance(solver, BaseSolver)
    solution = solver.solve(instance, config)

    assert isinstance(solution, RoutingSolution)
    assert solution.instance_id == "small_inst"
    assert solution.solver_name == "GreedyHeuristicSolver"
    assert len(solution.routes) > 0
    # Route 0 -> 1 -> 2 -> 0 has arc lengths 5 + 5 + 10 = 20.
    assert solution.metrics.objective_value == pytest.approx(20.0)
    assert solution.metrics.objective_value > 0.0
