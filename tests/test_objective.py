"""Analytical tests for the shared solution objective helper."""

import pytest

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import RouteAssignment, RoutingSolution
from routa.utils.objective import (
    ObjectiveComponents,
    calculate_objective_components,
    calculate_solution_objective,
)


def _depot(node_id: int = 0, x: float = 0.0, y: float = 0.0) -> Node:
    """Create a depot node."""
    return Node(
        id=node_id,
        x=x,
        y=y,
        node_type=NodeType.DEPOT,
        is_mandatory=False,
    )


def _customer(
    node_id: int,
    x: float,
    y: float,
    *,
    penalty: float = 100.0,
    mandatory: bool = True,
) -> Node:
    """Create a customer node."""
    return Node(
        id=node_id,
        x=x,
        y=y,
        demand=1.0,
        deferral_penalty=penalty,
        is_mandatory=mandatory,
        node_type=NodeType.CUSTOMER,
    )


def _vehicle(
    vehicle_id: int = 1,
    depot_id: int = 0,
    *,
    time_cost_rate: float = 0.0,
) -> Vehicle:
    """Create a vehicle."""
    return Vehicle(
        id=vehicle_id,
        capacity=100.0,
        depot_id=depot_id,
        max_route_duration=1000.0,
        resource_max=1000.0,
        time_cost_rate=time_cost_rate,
    )


def _solution(routes: list[RouteAssignment]) -> RoutingSolution:
    """Wrap route assignments in a routing solution."""
    return RoutingSolution(instance_id="objective-test", routes=routes)


def test_empty_routes_charge_deferral_penalties() -> None:
    """All absent customers incur their deferral penalties."""
    instance = RoutingInstance(
        instance_id="objective-test",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0, penalty=125.0),
            2: _customer(2, 6.0, 8.0, penalty=75.0, mandatory=False),
        },
        vehicles={1: _vehicle()},
        reassignment_weight=5.0,
        prior_assignments={1: 1, 2: 1},
    )

    assert calculate_solution_objective(instance, _solution([])) == pytest.approx(200.0)


def test_time_cost_rate_scales_travel_cost() -> None:
    """Travel arc cost is distance multiplied by one plus the vehicle rate."""
    instance = RoutingInstance(
        instance_id="objective-test",
        nodes={0: _depot(), 1: _customer(1, 3.0, 4.0)},
        vehicles={1: _vehicle(time_cost_rate=0.25)},
    )
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 0],
        arrival_times=[0.0, 5.0, 10.0],
        departure_times=[0.0, 5.0, 10.0],
    )

    components = calculate_objective_components(instance, _solution([route]))
    assert components.travel_cost == pytest.approx(10.0 * 1.25)
    assert components.deferral_cost == 0.0
    assert components.reassignment_cost == 0.0
    assert components.total == pytest.approx(12.5)


def test_reassignment_weight_counts_customers_away_from_prior_vehicle() -> None:
    """Only customers assigned away from their prior vehicle incur churn."""
    instance = RoutingInstance(
        instance_id="objective-test",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0),
            2: _customer(2, 0.0, 4.0),
        },
        vehicles={
            1: _vehicle(vehicle_id=1, time_cost_rate=0.0),
            2: _vehicle(vehicle_id=2, time_cost_rate=0.0),
        },
        reassignment_weight=3.0,
        prior_assignments={1: 2, 2: 1},
    )
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 2, 0],
        arrival_times=[0.0, 5.0, 9.0, 13.0],
        departure_times=[0.0, 5.0, 9.0, 13.0],
    )

    components = calculate_objective_components(instance, _solution([route]))
    # Customer 1 moved from vehicle 2 to 1; customer 2 stayed on vehicle 1.
    assert components.reassignment_cost == pytest.approx(3.0)
    # Arc lengths: 5 + 3 + 4 = 12.
    assert components.travel_cost == pytest.approx(12.0)


def test_deferral_travel_and_reassignment_combined() -> None:
    """The total sums deferral, travel, and reassignment components."""
    instance = RoutingInstance(
        instance_id="objective-test",
        nodes={
            0: _depot(),
            1: _customer(1, 3.0, 4.0, penalty=40.0),
            2: _customer(2, 6.0, 8.0, penalty=60.0, mandatory=False),
        },
        vehicles={1: _vehicle(time_cost_rate=0.5)},
        reassignment_weight=2.0,
    )
    route = RouteAssignment(
        vehicle_id=1,
        route=[0, 1, 0],
        arrival_times=[0.0, 5.0, 10.0],
        departure_times=[0.0, 5.0, 10.0],
    )

    components = calculate_objective_components(instance, _solution([route]))
    assert components == ObjectiveComponents(
        deferral_cost=60.0,
        travel_cost=15.0,
        reassignment_cost=2.0,
    )
    assert calculate_solution_objective(instance, _solution([route])) == pytest.approx(
        77.0
    )


def test_multi_depot_and_station_nodes() -> None:
    """Stations are traversed in travel cost but never penalized as customers."""
    station = Node(
        id=3,
        x=1.0,
        y=0.0,
        node_type=NodeType.STATION,
        deferral_penalty=9999.0,
        is_mandatory=False,
    )
    instance = RoutingInstance(
        instance_id="objective-test",
        nodes={
            0: _depot(0, 0.0, 0.0),
            1: _customer(1, 2.0, 0.0, penalty=10.0),
            2: _customer(2, 2.0, 2.0, penalty=20.0),
            3: station,
            4: _depot(4, 5.0, 0.0),
            5: _customer(5, 5.0, 2.0, penalty=30.0),
            6: _customer(6, 6.0, 3.0, penalty=30.0, mandatory=False),
        },
        vehicles={
            1: _vehicle(1, depot_id=0, time_cost_rate=0.0),
            2: _vehicle(2, depot_id=4, time_cost_rate=1.0),
        },
        reassignment_weight=4.0,
        prior_assignments={1: 2, 2: 2, 5: 2},
    )
    route_one = RouteAssignment(
        vehicle_id=1,
        route=[0, 3, 1, 2, 0],
        arrival_times=[0.0] * 5,
        departure_times=[0.0] * 5,
    )
    route_two = RouteAssignment(
        vehicle_id=2,
        route=[4, 5, 4],
        arrival_times=[0.0] * 3,
        departure_times=[0.0] * 3,
    )

    components = calculate_objective_components(
        instance, _solution([route_one, route_two])
    )
    # Route 1 arcs: 1 + 1 + 2 + sqrt(8) at rate 0.
    # Route 2 arcs: 2 + 2 = 4 at rate 1.0 -> cost 8.
    assert components.travel_cost == pytest.approx(4.0 + 8.0**0.5 + 8.0)
    # Customers 1 and 2 both moved away from prior vehicle; customer 6 absent.
    assert components.reassignment_cost == pytest.approx(8.0)
    assert components.deferral_cost == pytest.approx(30.0)
    assert components.total == pytest.approx(50.0 + 8.0**0.5)
