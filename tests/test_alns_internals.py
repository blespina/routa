"""Unit tests for Adaptive Large Neighborhood Search internals."""

import random

import pytest

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import SolverConfig
from routa.solvers.alns_solver import (
    DESTROY_REGISTRY,
    REPAIR_REGISTRY,
    ALNSConfig,
    _AdaptiveOperatorSelector,
    _ALNSContext,
    _ALNSState,
    _build_initial_state,
    _evaluate_objective,
    _insertion_delta,
    _insertion_feasible,
    _insertion_positions,
    _LockedArcGuard,
    _removal_delta,
    _RouteState,
    _TravelCache,
)


def _depot(node_id: int = 0) -> Node:
    """Create a depot node."""
    return Node(
        id=node_id,
        x=0.0,
        y=0.0,
        demand=0.0,
        time_window=(0.0, 1000.0),
        service_time=0.0,
        node_type=NodeType.DEPOT,
    )


def _customer(
    node_id: int,
    x: float,
    y: float,
    demand: float = 5.0,
    time_window: tuple[float, float] = (0.0, 500.0),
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
    max_route_duration: float = 1000.0,
    resource_min: float = 0.0,
    resource_max: float = 1000.0,
) -> Vehicle:
    """Create a vehicle."""
    return Vehicle(
        id=vehicle_id,
        capacity=capacity,
        depot_id=depot_id,
        max_route_duration=max_route_duration,
        resource_min=resource_min,
        resource_max=resource_max,
    )


def _context(
    instance: RoutingInstance, config: ALNSConfig | None = None
) -> _ALNSContext:
    """Build an ALNS context for tests."""
    return _ALNSContext(
        instance=instance,
        travel_cache=_TravelCache(instance),
        guard=_LockedArcGuard(instance),
        config=config or ALNSConfig(),
    )


def _instance(
    customers: list[Node],
    vehicles: list[Vehicle],
    locked_arcs: list[tuple[int, int]] | None = None,
    reassignment_weight: float = 0.0,
    prior_assignments: dict[int, int] | None = None,
) -> RoutingInstance:
    """Build a routing instance from nodes, vehicles, and optional settings."""
    nodes = {0: _depot()}
    for customer in customers:
        nodes[customer.id] = customer
    return RoutingInstance(
        instance_id="internal",
        nodes=nodes,
        vehicles={vehicle.id: vehicle for vehicle in vehicles},
        locked_arcs=locked_arcs or [],
        time_horizon=1000.0,
        reassignment_weight=reassignment_weight,
        prior_assignments=prior_assignments or {},
    )


def test_insertion_feasibility_and_delta_match_brute_force() -> None:
    """Test O(1) insertion checks against a full route rebuild."""
    instance = _instance(
        [
            _customer(1, 4.0, 0.0, demand=5.0, time_window=(0.0, 100.0)),
            _customer(2, 8.0, 0.0, demand=5.0, time_window=(0.0, 100.0)),
            _customer(
                3,
                12.0,
                0.0,
                demand=5.0,
                time_window=(0.0, 100.0),
                mandatory=False,
                deferral_penalty=1000.0,
            ),
        ],
        [_vehicle(capacity=50.0)],
    )
    context = _context(instance)
    route = _RouteState(vehicle_id=1, nodes=[0, 1, 2, 0])
    assert route.rebuild(instance, instance.vehicles[1], context.travel_cache)
    state = _ALNSState(routes={1: route}, unassigned={3})
    state.objective = _evaluate_objective(instance, state)

    found_feasible = False
    for position in _insertion_positions(route.nodes):
        feasible = _insertion_feasible(
            instance,
            route,
            position,
            3,
            instance.vehicles[1],
            context.travel_cache,
            context.guard,
        )
        candidate_nodes = (
            route.nodes[:position] + [3] + route.nodes[position:]
        )
        candidate = _RouteState(vehicle_id=1, nodes=candidate_nodes)
        brute_force = candidate.rebuild(
            instance, instance.vehicles[1], context.travel_cache
        )
        assert feasible is brute_force
        if feasible:
            found_feasible = True
            delta = _insertion_delta(
                instance, route, position, 3, context.travel_cache
            )
            candidate_state = _ALNSState(
                routes={1: candidate}, unassigned={3} - {3}
            )
            expected = (
                _evaluate_objective(instance, candidate_state) - state.objective
            )
            assert delta == pytest.approx(expected)
    assert found_feasible


def test_removal_delta_matches_brute_force() -> None:
    """Test removal delta against a full route rebuild."""
    instance = _instance(
        [
            _customer(1, 4.0, 0.0, mandatory=False),
            _customer(2, 8.0, 0.0, mandatory=False),
        ],
        [_vehicle(capacity=50.0)],
    )
    context = _context(instance)
    route = _RouteState(vehicle_id=1, nodes=[0, 1, 2, 0])
    assert route.rebuild(instance, instance.vehicles[1], context.travel_cache)
    before = _ALNSState(routes={1: route}, unassigned=set())
    before.objective = _evaluate_objective(instance, before)

    removal_delta = _removal_delta(instance, route, 1, context.travel_cache)
    candidate = _RouteState(vehicle_id=1, nodes=[0, 2, 0])
    assert candidate.rebuild(instance, instance.vehicles[1], context.travel_cache)
    after = _ALNSState(routes={1: candidate}, unassigned={1})
    after.objective = _evaluate_objective(instance, after)

    assert removal_delta == pytest.approx(after.objective - before.objective)


def _two_route_state() -> tuple[RoutingInstance, _ALNSContext, _ALNSState]:
    """Build a two-route state with six removable customers."""
    customers = [
        _customer(node_id, float(node_id * 3), 0.0, mandatory=False)
        for node_id in range(1, 7)
    ]
    instance = _instance(customers, [_vehicle(), _vehicle(vehicle_id=2)])
    context = _context(instance)
    routes = {
        1: _RouteState(vehicle_id=1, nodes=[0, 1, 2, 3, 0]),
        2: _RouteState(vehicle_id=2, nodes=[0, 4, 5, 6, 0]),
    }
    for route in routes.values():
        assert route.rebuild(
            instance, instance.vehicles[route.vehicle_id], context.travel_cache
        )
    state = _ALNSState(routes=routes, unassigned=set())
    state.objective = _evaluate_objective(instance, state)
    return instance, context, state


@pytest.mark.parametrize("operator_name", ["random", "worst", "shaw", "route"])
def test_destroy_operators_remove_requested_count(operator_name: str) -> None:
    """Test that destroy operators remove the requested number when eligible."""
    _, context, state = _two_route_state()
    candidate = state.clone()
    rng = random.Random(7)
    DESTROY_REGISTRY[operator_name](candidate, 3, context, rng)
    assigned_after = sum(
        1
        for route in candidate.routes.values()
        for node_id in route.nodes[1:-1]
        if node_id in context.instance.nodes
        and context.instance.nodes[node_id].node_type == NodeType.CUSTOMER
    )
    assert assigned_after == 3
    assert len(candidate.unassigned) == 3


def test_destroy_operators_preserve_locked_arcs() -> None:
    """Test that destroy operators never split a locked arc."""
    customers = [
        _customer(1, 4.0, 0.0),
        _customer(2, 8.0, 0.0),
        _customer(3, 12.0, 0.0, mandatory=False),
        _customer(4, 16.0, 0.0, mandatory=False),
    ]
    instance = _instance(
        customers, [_vehicle(capacity=100.0)], locked_arcs=[(1, 2)]
    )
    context = _context(instance)
    state, error = _build_initial_state(
        instance,
        SolverConfig(max_iterations=1, time_limit=1.0),
        ALNSConfig(),
        context,
        random.Random(11),
    )
    assert error is None
    assert context.guard.validate([route.nodes for route in state.routes.values()])

    for operator_name in DESTROY_REGISTRY:
        for seed in range(10):
            candidate = state.clone()
            DESTROY_REGISTRY[operator_name](
                candidate, 4, context, random.Random(seed)
            )
            assert context.guard.validate(
                [route.nodes for route in candidate.routes.values()]
            )


def test_repair_greedy_reinserts_mandatory_customer() -> None:
    """Test that greedy repair always reinserts feasible mandatory customers."""
    instance = _instance([_customer(1, 5.0, 0.0)], [_vehicle()])
    context = _context(instance)
    route = _RouteState(vehicle_id=1, nodes=[0])
    assert route.rebuild(instance, instance.vehicles[1], context.travel_cache)
    state = _ALNSState(routes={1: route}, unassigned={1})
    state.objective = _evaluate_objective(instance, state)

    REPAIR_REGISTRY["greedy"](state, 1, context, random.Random(3))

    assert state.unassigned == set()
    assert state.routes[1].nodes == [0, 1, 0]


def test_repair_greedy_defers_unprofitable_optional_customer() -> None:
    """Test that optional repair leaves unprofitable customers deferred."""
    instance = _instance(
        [
            _customer(
                1,
                50.0,
                0.0,
                mandatory=False,
                deferral_penalty=0.0,
            )
        ],
        [_vehicle()],
    )
    context = _context(instance)
    route = _RouteState(vehicle_id=1, nodes=[0])
    assert route.rebuild(instance, instance.vehicles[1], context.travel_cache)
    state = _ALNSState(routes={1: route}, unassigned={1})
    state.objective = _evaluate_objective(instance, state)

    REPAIR_REGISTRY["greedy"](state, 1, context, random.Random(3))

    assert state.unassigned == {1}
    assert state.routes[1].nodes == [0]


def test_adaptive_selector_updates_weights_and_respects_floor() -> None:
    """Test adaptive weight updates and the configured weight floor."""
    selector = _AdaptiveOperatorSelector(
        names=["good", "bad", "unused"],
        weight_floor=0.05,
        reaction_factor=0.2,
        score_new_best=33.0,
        score_improved=9.0,
        score_accepted=3.0,
    )
    for _ in range(3):
        selector.record("good", "new_best")
        selector.record("bad", "rejected")
    selector.update()

    weights = selector.weights()
    assert weights["good"] == pytest.approx(0.8 * 1.0 + 0.2 * 33.0)
    assert weights["bad"] == pytest.approx(0.8 * 1.0 + 0.2 * 0.0)
    assert weights["unused"] == pytest.approx(0.8 * 1.0)
    assert all(weight >= 0.05 for weight in weights.values())

    for _ in range(20):
        selector.update()
    assert all(weight >= 0.05 - 1e-12 for weight in selector.weights().values())
    assert selector.usage()["good"] == 3


@pytest.mark.parametrize(
    "params",
    [
        {"destroy_operators": ["unknown"]},
        {"repair_operators": ["unknown"]},
        {"destroy_operators": []},
        {"repair_operators": []},
        {"max_removal_fraction": 0.0},
        {"max_removal_fraction": 1.5},
        {"segment_length": 0},
        {"regret_k": 1},
    ],
)
def test_invalid_config_raises_value_error(params: dict) -> None:
    """Test that invalid ALNS configuration values raise ValueError."""
    with pytest.raises(ValueError):
        ALNSConfig(**params)
