"""Unit tests for solution feasibility validator."""

import pytest

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import RouteAssignment, RoutingSolution, SolutionMetrics
from routa.utils.validator import verify_solution_feasibility


@pytest.fixture
def sample_instance() -> RoutingInstance:
    """Fixture for sample RoutingInstance."""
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
        time_window=(10.0, 60.0), service_time=2.0,
        node_type=NodeType.CUSTOMER
    )
    vehicle = Vehicle(
        id=1, capacity=50.0, depot_id=0, max_route_duration=100.0
    )
    return RoutingInstance(
        instance_id="val_inst",
        nodes={0: node0, 1: node1, 2: node2},
        vehicles={1: vehicle},
        locked_arcs=[(0, 1)],
        time_horizon=100.0,
    )


def test_valid_solution_feasibility(sample_instance: RoutingInstance) -> None:
    """Test validator returns True for a valid solution."""
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 2, 0],
        arrival_times=[0.0, 5.0, 12.0, 22.0],
        departure_times=[0.0, 7.0, 14.0, 22.0],
    )
    metrics = SolutionMetrics(
        total_distance=20.0,
        total_travel_time=20.0,
        total_wait_time=0.0,
        is_feasible=True,
    )
    solution = RoutingSolution(
        instance_id="val_inst",
        routes=[route],
        metrics=metrics,
        solver_name="TestSolver",
    )

    assert verify_solution_feasibility(sample_instance, solution) is True


def test_capacity_violation(sample_instance: RoutingInstance) -> None:
    """Test validator flags capacity overflow."""
    sample_instance.vehicles[1].capacity = 15.0  # 10 + 20 = 30 > 15
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 2, 0],
        arrival_times=[0.0, 5.0, 12.0, 22.0],
        departure_times=[0.0, 7.0, 14.0, 22.0],
    )
    metrics = SolutionMetrics(
        total_distance=20.0,
        total_travel_time=20.0,
        total_wait_time=0.0,
        is_feasible=True,
    )
    solution = RoutingSolution(
        instance_id="val_inst",
        routes=[route],
        metrics=metrics,
        solver_name="TestSolver",
    )

    assert verify_solution_feasibility(sample_instance, solution) is False


def test_time_window_violation(sample_instance: RoutingInstance) -> None:
    """Test validator flags time window violation."""
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 2, 0],
        arrival_times=[0.0, 5.0, 70.0, 80.0],
        departure_times=[0.0, 7.0, 72.0, 80.0],
    )
    metrics = SolutionMetrics(
        total_distance=20.0,
        total_travel_time=20.0,
        total_wait_time=0.0,
        is_feasible=True,
    )
    solution = RoutingSolution(
        instance_id="val_inst",
        routes=[route],
        metrics=metrics,
        solver_name="TestSolver",
    )

    assert verify_solution_feasibility(sample_instance, solution) is False


def test_locked_arc_violation(sample_instance: RoutingInstance) -> None:
    """Test validator flags violation of locked arc (0, 1)."""
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 2, 0],
        arrival_times=[0.0, 10.0, 20.0],
        departure_times=[0.0, 12.0, 20.0],
    )
    metrics = SolutionMetrics(
        total_distance=20.0,
        total_travel_time=20.0,
        total_wait_time=0.0,
        is_feasible=True,
    )
    solution = RoutingSolution(
        instance_id="val_inst",
        routes=[route],
        metrics=metrics,
        solver_name="TestSolver",
    )

    assert verify_solution_feasibility(sample_instance, solution) is False


def test_mandatory_stops_violation(sample_instance: RoutingInstance) -> None:
    """Test validator flags missing mandatory customers."""
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 0],
        arrival_times=[0.0, 5.0, 10.0],
        departure_times=[0.0, 7.0, 10.0],
    )
    metrics = SolutionMetrics(
        total_distance=10.0,
        total_travel_time=10.0,
        total_wait_time=0.0,
        is_feasible=True,
    )
    solution = RoutingSolution(
        instance_id="val_inst",
        routes=[route],
        metrics=metrics,
        solver_name="TestSolver",
    )

    assert verify_solution_feasibility(sample_instance, solution) is False


def test_optional_customer_deferral_is_feasible() -> None:
    """Test that an omitted optional customer does not invalidate a solution."""
    depot = Node(
        id=0, x=0.0, y=0.0, demand=0.0,
        time_window=(0.0, 100.0), service_time=0.0,
        node_type=NodeType.DEPOT,
    )
    mandatory = Node(
        id=1, x=3.0, y=4.0, demand=10.0,
        time_window=(0.0, 50.0), service_time=2.0,
        node_type=NodeType.CUSTOMER, is_mandatory=True,
    )
    optional = Node(
        id=2, x=100.0, y=100.0, demand=5.0,
        time_window=(0.0, 1.0), service_time=1.0,
        node_type=NodeType.CUSTOMER, is_mandatory=False,
    )
    vehicle = Vehicle(id=1, capacity=50.0, depot_id=0)
    instance = RoutingInstance(
        instance_id="optional_inst",
        nodes={0: depot, 1: mandatory, 2: optional},
        vehicles={1: vehicle},
        time_horizon=100.0,
    )
    solution = RoutingSolution(
        instance_id="optional_inst",
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 5.0, 10.0],
                departure_times=[0.0, 7.0, 10.0],
            )
        ],
        solver_name="TestSolver",
    )

    assert verify_solution_feasibility(instance, solution) is True


def test_resource_endurance_violation() -> None:
    """Test validator flags a route that exhausts the vehicle resource."""
    depot = Node(
        id=0, x=0.0, y=0.0, demand=0.0,
        time_window=(0.0, 100.0), service_time=0.0,
        node_type=NodeType.DEPOT,
    )
    customer = Node(
        id=1, x=10.0, y=0.0, demand=1.0,
        time_window=(0.0, 50.0), service_time=0.0,
        node_type=NodeType.CUSTOMER, is_mandatory=True,
    )
    vehicle = Vehicle(
        id=1, capacity=10.0, depot_id=0,
        resource_min=0.0, resource_max=15.0,
    )
    instance = RoutingInstance(
        instance_id="resource_inst",
        nodes={0: depot, 1: customer},
        vehicles={1: vehicle},
        time_horizon=100.0,
    )
    # Round trip consumes 20 resource units, exceeding resource_max = 15.
    solution = RoutingSolution(
        instance_id="resource_inst",
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 10.0, 20.0],
                departure_times=[0.0, 10.0, 20.0],
            )
        ],
        solver_name="TestSolver",
    )

    assert verify_solution_feasibility(instance, solution) is False
