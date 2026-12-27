"""Integration tests for the Adaptive Large Neighborhood Search solver."""

import pytest

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import RoutingSolution, SolverConfig
from routa.solvers import ALNSSolver
from routa.solvers.base import BaseSolver


def _depot(node_id: int = 0, time_window: tuple[float, float] = (0.0, 200.0)) -> Node:
    """Create a depot node."""
    return Node(
        id=node_id,
        x=0.0,
        y=0.0,
        demand=0.0,
        time_window=time_window,
        service_time=0.0,
        node_type=NodeType.DEPOT,
    )


def _customer(
    node_id: int,
    x: float,
    y: float,
    demand: float = 5.0,
    time_window: tuple[float, float] = (0.0, 200.0),
    service_time: float = 1.0,
    mandatory: bool = True,
    deferral_penalty: float = 1000.0,
) -> Node:
    """Create a customer node."""
    return Node(
        id=node_id,
        x=x,
        y=y,
        demand=demand,
        time_window=time_window,
        service_time=service_time,
        node_type=NodeType.CUSTOMER,
        is_mandatory=mandatory,
        deferral_penalty=deferral_penalty,
    )


def _vehicle(
    vehicle_id: int = 1,
    depot_id: int = 0,
    capacity: float = 100.0,
    max_route_duration: float = 200.0,
    resource_min: float = 0.0,
    resource_max: float = 1000.0,
    time_cost_rate: float = 0.0,
) -> Vehicle:
    """Create a vehicle."""
    return Vehicle(
        id=vehicle_id,
        capacity=capacity,
        depot_id=depot_id,
        max_route_duration=max_route_duration,
        resource_min=resource_min,
        resource_max=resource_max,
        time_cost_rate=time_cost_rate,
    )


def _small_instance() -> RoutingInstance:
    """Build a small feasible instance."""
    return RoutingInstance(
        instance_id="small_inst",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0, demand=10.0, time_window=(0.0, 100.0)),
            2: _customer(2, 6.0, 8.0, demand=20.0, time_window=(0.0, 100.0)),
        },
        vehicles={1: _vehicle(capacity=50.0)},
    )


def _config(**kwargs: object) -> SolverConfig:
    """Build a deterministic solver configuration with generous time."""
    params = {
        "max_iterations": 25,
        "time_limit": 60.0,
        "random_seed": 7,
    }
    params.update(kwargs)
    return SolverConfig(**params)


def test_alns_solver_inherits_base_solver_and_returns_solution() -> None:
    """Test ALNSSolver contract and output schema."""
    solver = ALNSSolver()
    solution = solver.solve(_small_instance(), _config())
    assert isinstance(solver, BaseSolver)
    assert isinstance(solution, RoutingSolution)
    assert solution.instance_id == "small_inst"
    assert solution.solver_name == "ALNSSolver"


def test_alns_solver_covers_mandatory_customers() -> None:
    """Test an ALNS solve covers mandatory customers and is feasible."""
    instance = _small_instance()
    solution = ALNSSolver().solve(instance, _config())
    visited = {
        node_id
        for route in solution.routes
        for node_id in route.route
        if node_id in instance.nodes
        and instance.nodes[node_id].node_type == NodeType.CUSTOMER
    }
    assert {1, 2}.issubset(visited)
    assert solution.metrics.is_feasible is True
    assert solution.metrics.deferred_count == 0


def test_alns_solver_respects_capacity_and_time_windows() -> None:
    """Test route capacity and time-window feasibility of the output."""
    instance = RoutingInstance(
        instance_id="tight_inst",
        nodes={
            0: _depot(time_window=(0.0, 200.0)),
            1: _customer(1, 5.0, 0.0, demand=8.0, time_window=(0.0, 30.0)),
            2: _customer(2, 10.0, 0.0, demand=7.0, time_window=(5.0, 50.0)),
            3: _customer(3, 15.0, 0.0, demand=6.0, time_window=(10.0, 80.0)),
        },
        vehicles={1: _vehicle(capacity=25.0)},
    )
    solution = ALNSSolver().solve(instance, _config(max_iterations=30))

    for route in solution.routes:
        load = sum(
            instance.nodes[node_id].demand
            for node_id in route.route
            if node_id in instance.nodes
            and instance.nodes[node_id].node_type == NodeType.CUSTOMER
        )
        assert load <= instance.vehicles[route.vehicle_id].capacity
        for node_id, arrival in zip(route.route, route.arrival_times):
            assert arrival <= instance.nodes[node_id].time_window[1] + 1e-9


def test_alns_solver_defers_optional_customer_with_impossible_window() -> None:
    """Test an impossible optional customer is deferred rather than forced."""
    instance = RoutingInstance(
        instance_id="defer_inst",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0, time_window=(0.0, 100.0)),
            2: _customer(
                2,
                6.0,
                8.0,
                demand=1.0,
                time_window=(0.0, 0.0),
                mandatory=False,
            ),
        },
        vehicles={1: _vehicle(capacity=50.0)},
    )
    solution = ALNSSolver().solve(instance, _config(max_iterations=15))

    assert solution.deferred_customers == [2]
    assert solution.metrics.deferred_count == 1
    assert solution.metrics.is_feasible is True
    assert all(2 not in route.route for route in solution.routes)


def test_alns_solver_preserves_locked_arc_cycle() -> None:
    """Test that a locked depot cycle is embedded as the route."""
    instance = RoutingInstance(
        instance_id="locked_inst",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0),
            2: _customer(2, 6.0, 8.0),
        },
        vehicles={1: _vehicle()},
        locked_arcs=[(0, 1), (1, 2), (2, 0)],
    )
    solution = ALNSSolver().solve(instance, _config(max_iterations=15))

    assert len(solution.routes) == 1
    assert solution.routes[0].route == [0, 1, 2, 0]
    assert solution.metrics.is_feasible is True


def test_alns_solver_is_reproducible_with_same_seed() -> None:
    """Test that identical seeds reproduce objective and route structure."""
    instance = _small_instance()
    config = _config(max_iterations=30, time_limit=60.0, random_seed=123)
    first = ALNSSolver().solve(instance, config)
    second = ALNSSolver().solve(instance, config)

    assert first.metrics.objective_value == pytest.approx(
        second.metrics.objective_value
    )
    assert [route.route for route in first.routes] == [
        route.route for route in second.routes
    ]


def test_alns_solver_respects_iteration_and_zero_limit() -> None:
    """Test iteration termination and zero-iteration initial construction."""
    instance = _small_instance()
    limited = ALNSSolver().solve(instance, _config(max_iterations=5))
    assert limited.algorithm_stats["iterations"] <= 5
    assert limited.algorithm_stats["termination"] in {
        "max_iterations",
        "time_limit",
        "no_improvement",
    }

    initial = ALNSSolver().solve(instance, _config(max_iterations=0))
    assert initial.algorithm_stats["iterations"] == 0
    assert initial.metrics.is_feasible is True
    assert initial.metrics.objective_value == pytest.approx(
        initial.algorithm_stats["initial_objective"]
    )


def test_alns_solver_edge_cases() -> None:
    """Test empty fleets, empty customer sets, and unembeddable locked arcs."""
    no_vehicles = RoutingInstance(
        instance_id="no_vehicles",
        nodes={0: _depot(), 1: _customer(1, 3.0, 4.0)},
        vehicles={},
    )
    solution = ALNSSolver().solve(no_vehicles, _config(max_iterations=3))
    assert solution.metrics.is_feasible is False

    no_customers = RoutingInstance(
        instance_id="no_customers",
        nodes={0: _depot()},
        vehicles={1: _vehicle()},
    )
    solution = ALNSSolver().solve(no_customers, _config(max_iterations=3))
    assert solution.metrics.is_feasible is True
    assert solution.routes == []

    unsuitable = RoutingInstance(
        instance_id="bad_locks",
        nodes={
            0: _depot(),
            1: _customer(1, 2.0, 0.0),
            2: _customer(2, 4.0, 0.0),
            3: _customer(3, 6.0, 0.0),
        },
        vehicles={1: _vehicle()},
        locked_arcs=[(1, 2), (2, 3), (3, 1)],
    )
    solution = ALNSSolver().solve(unsuitable, _config(max_iterations=3))
    assert solution.metrics.is_feasible is False
    assert "error" in solution.algorithm_stats


def test_alns_objective_matches_manual_formula() -> None:
    """Test the objective matches the MILP-style formula on a tiny route."""
    instance = RoutingInstance(
        instance_id="objective_inst",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0, demand=1.0),
        },
        vehicles={1: _vehicle(time_cost_rate=0.5)},
        reassignment_weight=2.0,
    )
    solution = ALNSSolver().solve(instance, _config(max_iterations=10))

    # Two arcs of length 5 at cost 5 * (1 + 0.5), plus churn because the
    # customer is absent from prior_assignments.
    expected = 2.0 * 5.0 * 1.5 + 2.0
    assert solution.metrics.objective_value == pytest.approx(expected)
    assert solution.metrics.objective_value == pytest.approx(
        solution.algorithm_stats["best_objective"]
    )
    assert solution.metrics.objective_value <= (
        solution.algorithm_stats["initial_objective"] + 1e-9
    )


def test_alns_objective_excludes_internal_mandatory_penalty() -> None:
    """Infeasible mandatory deferral reports public penalty, not search penalty."""
    instance = RoutingInstance(
        instance_id="mandatory_missing",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0, mandatory=True, deferral_penalty=250.0),
        },
        vehicles={},
    )
    solution = ALNSSolver().solve(instance, _config(max_iterations=0))

    assert solution.metrics.is_feasible is False
    assert solution.metrics.objective_value == pytest.approx(250.0)
    assert solution.algorithm_stats["best_objective"] == pytest.approx(
        250.0 + 1.0e9
    )


def test_alns_solver_uses_warm_start() -> None:
    """Test that warm-start construction still returns a feasible solution."""
    instance = _small_instance()
    solution = ALNSSolver().solve(
        instance,
        _config(
            max_iterations=10,
            algorithm_params={"warm_start": True},
        ),
    )
    assert solution.metrics.is_feasible is True
    assert solution.solver_name == "ALNSSolver"


def test_alns_solver_no_improvement_termination() -> None:
    """Test the optional no-improvement termination limit."""
    instance = _small_instance()
    solution = ALNSSolver().solve(
        instance,
        _config(
            max_iterations=100,
            algorithm_params={"no_improvement_limit": 2},
        ),
    )
    assert solution.algorithm_stats["termination"] in {
        "no_improvement",
        "max_iterations",
        "time_limit",
    }
    assert solution.algorithm_stats["iterations"] <= 100
