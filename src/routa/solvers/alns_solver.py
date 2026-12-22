"""Adaptive Large Neighborhood Search (ALNS) solver for D-MDVRPTW snapshots."""

from __future__ import annotations

import math
import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, Field, field_validator, model_validator

from routa.schemas.instance import Node, NodeType, RoutingInstance, Vehicle
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
    SolverConfig,
)
from routa.solvers.base import BaseSolver
from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver
from routa.utils.objective import calculate_solution_objective
from routa.utils.preprocessor import calculate_travel_time
from routa.utils.validator import verify_solution_feasibility

_TIME_TOLERANCE = 1e-9
_RESOURCE_TOLERANCE = 1e-9
_MANDATORY_PENALTY = 1.0e9

DESTROY_OPERATORS: Tuple[str, ...] = ("random", "worst", "shaw", "route")
REPAIR_OPERATORS: Tuple[str, ...] = ("greedy", "regret2", "random_greedy")


class ALNSConfig(BaseModel):
    """Tunable parameters for the ALNS solver.

    Parameters
    ----------
    destroy_operators : list[str], optional
        Registered destroy operators to use.
    repair_operators : list[str], optional
        Registered repair operators to use.
    min_removal : int, optional
        Minimum number of customers removed by a destroy operator.
    max_removal_fraction : float, optional
        Maximum fraction of customers removed per destroy move.
    regret_k : int, optional
        Regret parameter used by the ``regret2`` repair operator.
    segment_length : int, optional
        Number of iterations in an adaptive scoring segment.
    reaction_factor : float, optional
        Weight update reaction factor.
    score_new_best : float, optional
        Score awarded for a new global best solution.
    score_improved : float, optional
        Score awarded for improving the current solution.
    score_accepted : float, optional
        Score awarded for an accepted non-improving solution.
    weight_floor : float, optional
        Minimum adaptive operator weight.
    temperature_start_fraction : float, optional
        Initial SA temperature as a fraction of the initial objective magnitude.
    temperature_end : float, optional
        Final SA temperature.
    no_improvement_limit : int | None, optional
        Stop after this many iterations without a new best solution.
    warm_start : bool, optional
        Warm-start construction from the greedy heuristic when possible.
    """

    destroy_operators: List[str] = Field(
        default_factory=lambda: ["random", "worst", "shaw", "route"]
    )
    repair_operators: List[str] = Field(
        default_factory=lambda: ["greedy", "regret2", "random_greedy"]
    )
    min_removal: int = 1
    max_removal_fraction: float = 0.35
    regret_k: int = 2
    segment_length: int = 25
    reaction_factor: float = 0.2
    score_new_best: float = 33.0
    score_improved: float = 9.0
    score_accepted: float = 3.0
    weight_floor: float = 0.05
    temperature_start_fraction: float = 0.05
    temperature_end: float = 0.001
    no_improvement_limit: Optional[int] = None
    warm_start: bool = False

    @field_validator("destroy_operators")
    @classmethod
    def _validate_destroy_operators(cls, value: List[str]) -> List[str]:
        """Validate that destroy operator names are registered and non-empty."""
        if not value:
            raise ValueError("destroy_operators must not be empty")
        unknown = [name for name in value if name not in DESTROY_OPERATORS]
        if unknown:
            raise ValueError(f"unknown destroy operator(s): {unknown}")
        return value

    @field_validator("repair_operators")
    @classmethod
    def _validate_repair_operators(cls, value: List[str]) -> List[str]:
        """Validate that repair operator names are registered and non-empty."""
        if not value:
            raise ValueError("repair_operators must not be empty")
        unknown = [name for name in value if name not in REPAIR_OPERATORS]
        if unknown:
            raise ValueError(f"unknown repair operator(s): {unknown}")
        return value

    @model_validator(mode="after")
    def _validate_numeric_bounds(self) -> "ALNSConfig":
        """Validate cross-field numeric bounds."""
        if not 0.0 < self.max_removal_fraction <= 1.0:
            raise ValueError("max_removal_fraction must satisfy 0 < value <= 1")
        if self.segment_length < 1:
            raise ValueError("segment_length must be >= 1")
        if self.regret_k < 2:
            raise ValueError("regret_k must be >= 2")
        return self


class _TravelCache:
    """Precomputed travel distances, edge costs, and resource consumption.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance whose node and vehicle pairs are cached.
    """

    def __init__(self, instance: RoutingInstance) -> None:
        self.distance: Dict[Tuple[int, int], float] = {}
        self.edge_cost: Dict[Tuple[int, int, int], float] = {}
        self.edge_resource: Dict[Tuple[int, int, int], float] = {}

        node_ids = list(instance.nodes.keys())
        for i in node_ids:
            for j in node_ids:
                if i == j:
                    distance = 0.0
                else:
                    distance = calculate_travel_time(instance.nodes[i], instance.nodes[j])
                self.distance[(i, j)] = distance

        for vehicle_id, vehicle in instance.vehicles.items():
            for i in node_ids:
                for j in node_ids:
                    distance = self.distance[(i, j)]
                    self.edge_cost[(vehicle_id, i, j)] = distance * (
                        1.0 + vehicle.time_cost_rate
                    )
                    self.edge_resource[(vehicle_id, i, j)] = distance * (
                        1.0 + vehicle.time_proportional_resource_rate
                    )

    def dist(self, i: int, j: int) -> float:
        """Return the cached travel distance between two nodes."""
        return self.distance[(i, j)]

    def cost(self, vehicle_id: int, i: int, j: int) -> float:
        """Return the cached time-weighted edge cost for a vehicle and arc."""
        return self.edge_cost[(vehicle_id, i, j)]

    def resource(self, vehicle_id: int, i: int, j: int) -> float:
        """Return the cached resource consumption for a vehicle and arc."""
        return self.edge_resource[(vehicle_id, i, j)]


@dataclass
class _LockedChain:
    """Ordered block of customers that must be embedded for a locked-arc chain."""

    nodes: List[int]
    block: List[int]
    placement: str
    required_depot: Optional[int]


class _LockedArcGuard:
    """Validate and protect locked arcs across ALNS route states.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance carrying ``locked_arcs``.
    """

    def __init__(self, instance: RoutingInstance) -> None:
        self.arcs: Set[Tuple[int, int]] = set()
        self.protected_nodes: Set[int] = set()
        self.chains: List[_LockedChain] = []
        self.error: Optional[str] = None
        self._successor: Dict[int, int] = {}
        self._predecessor: Dict[int, int] = {}
        self._build(instance)

    def _build(self, instance: RoutingInstance) -> None:
        """Build chain structure and validate the locked-arc input."""
        raw_arcs: List[Tuple[int, int]] = []
        for arc in instance.locked_arcs:
            u, v = int(arc[0]), int(arc[1])
            if u not in instance.nodes or v not in instance.nodes:
                self.error = f"locked arc {(u, v)} references an unknown node"
                return
            if u == v:
                self.error = f"locked arc {(u, v)} is a self-loop"
                return
            if (u, v) in self.arcs:
                continue
            self.arcs.add((u, v))
            raw_arcs.append((u, v))

        for u, v in raw_arcs:
            if u in self._successor and self._successor[u] != v:
                self.error = f"locked arcs branch from node {u}"
                return
            if v in self._predecessor and self._predecessor[v] != u:
                self.error = f"locked arcs branch into node {v}"
                return
            self._successor[u] = v
            self._predecessor[v] = u

        self.protected_nodes = set(self._successor) | set(self._predecessor)
        involved = sorted(self.protected_nodes)
        visited: Set[int] = set()

        for start in involved:
            if start in visited or start in self._predecessor:
                continue
            chain_nodes: List[int] = []
            current = start
            while True:
                if current in visited:
                    self.error = f"locked arcs contain a malformed chain at node {current}"
                    return
                visited.add(current)
                chain_nodes.append(current)
                if current not in self._successor:
                    break
                current = self._successor[current]
            error = self._register_chain(instance, chain_nodes, closed=False)
            if error is not None:
                self.error = error
                return

        for start in involved:
            if start in visited:
                continue
            cycle_nodes: List[int] = []
            current = start
            while current not in visited:
                visited.add(current)
                cycle_nodes.append(current)
                if current not in self._successor:
                    self.error = f"locked arcs contain a malformed cycle at node {current}"
                    return
                current = self._successor[current]
            if current != start:
                self.error = f"locked arcs contain a malformed cycle at node {start}"
                return
            depots = [
                node_id
                for node_id in cycle_nodes
                if instance.nodes[node_id].node_type == NodeType.DEPOT
            ]
            if not depots:
                self.error = (
                    "locked arcs contain a cycle that does not include a depot: "
                    f"{cycle_nodes}"
                )
                return
            if len(depots) > 1:
                self.error = (
                    "locked cycle contains multiple depots and cannot be embedded: "
                    f"{cycle_nodes}"
                )
                return
            depot = depots[0]
            index = cycle_nodes.index(depot)
            rotated = cycle_nodes[index:] + cycle_nodes[:index]
            error = self._register_chain(instance, rotated, closed=True)
            if error is not None:
                self.error = error
                return

    def _register_chain(
        self,
        instance: RoutingInstance,
        chain_nodes: List[int],
        closed: bool,
    ) -> Optional[str]:
        """Register a validated locked chain and return an error message if invalid."""
        if len(chain_nodes) < 2:
            return f"locked chain {chain_nodes} is too short"
        depot_flags = [
            instance.nodes[node_id].node_type == NodeType.DEPOT
            for node_id in chain_nodes
        ]
        interior_depot = any(depot_flags[1:-1])
        if interior_depot:
            return f"locked chain {chain_nodes} contains an interior depot"

        if closed:
            depot = chain_nodes[0]
            block = chain_nodes[1:]
            self.chains.append(
                _LockedChain(
                    nodes=chain_nodes,
                    block=block,
                    placement="full",
                    required_depot=depot,
                )
            )
            return None

        start_is_depot = depot_flags[0]
        end_is_depot = depot_flags[-1]
        if start_is_depot and end_is_depot:
            if chain_nodes[0] != chain_nodes[-1]:
                return (
                    "locked chain starts at one depot and ends at another, which "
                    f"is unsupported: {chain_nodes}"
                )
            return f"locked chain {chain_nodes} should be represented as a cycle"
        if start_is_depot:
            self.chains.append(
                _LockedChain(
                    nodes=chain_nodes,
                    block=chain_nodes[1:],
                    placement="prefix",
                    required_depot=chain_nodes[0],
                )
            )
            return None
        if end_is_depot:
            self.chains.append(
                _LockedChain(
                    nodes=chain_nodes,
                    block=chain_nodes[:-1],
                    placement="suffix",
                    required_depot=chain_nodes[-1],
                )
            )
            return None
        self.chains.append(
            _LockedChain(
                nodes=chain_nodes,
                block=list(chain_nodes),
                placement="interior",
                required_depot=None,
            )
        )
        return None

    def can_insert_between(self, u: int, v: int) -> bool:
        """Return whether inserting between two adjacent nodes is allowed."""
        return (u, v) not in self.arcs

    def is_protected_node(self, node_id: int) -> bool:
        """Return whether removing a node would break a locked arc."""
        return node_id in self.protected_nodes

    def route_has_protected_arc(self, nodes: List[int]) -> bool:
        """Return whether any route arc is locked."""
        return any((nodes[i], nodes[i + 1]) in self.arcs for i in range(len(nodes) - 1))

    def validate(self, route_nodes: List[List[int]]) -> bool:
        """Return whether every locked arc appears in the supplied routes."""
        if self.error is not None:
            return False
        used: Set[Tuple[int, int]] = set()
        for nodes in route_nodes:
            for i in range(len(nodes) - 1):
                used.add((nodes[i], nodes[i + 1]))
        return self.arcs.issubset(used)


@dataclass
class _RouteProfile:
    """Precomputed scheduling profile for O(1) insertion evaluation."""

    earliest: List[float]
    latest: List[float]
    resource_prefix: List[float]
    resource_slack: List[float]
    initial_departure: float
    return_arrival: float
    duration: float

    @property
    def a(self) -> List[float]:
        """Return forward earliest service starts."""
        return self.earliest

    @property
    def b(self) -> List[float]:
        """Return backward latest service starts."""
        return self.latest

    @property
    def u(self) -> List[float]:
        """Return cumulative resource consumption prefixes."""
        return self.resource_prefix

    @property
    def slack(self) -> List[float]:
        """Return minimum resource slack suffixes."""
        return self.resource_slack

    def clone(self) -> "_RouteProfile":
        """Return a deep copy of the profile."""
        return _RouteProfile(
            earliest=list(self.earliest),
            latest=list(self.latest),
            resource_prefix=list(self.resource_prefix),
            resource_slack=list(self.resource_slack),
            initial_departure=self.initial_departure,
            return_arrival=self.return_arrival,
            duration=self.duration,
        )


@dataclass
class _RouteState:
    """Mutable schedule, metrics, and insertion profile for one vehicle route."""

    vehicle_id: int
    nodes: List[int]
    arrival_times: List[float] = field(default_factory=list)
    departure_times: List[float] = field(default_factory=list)
    load: float = 0.0
    distance: float = 0.0
    travel_time: float = 0.0
    wait_time: float = 0.0
    duration: float = 0.0
    resource_used: float = 0.0
    route_cost: float = 0.0
    profile: Optional[_RouteProfile] = None
    feasible: bool = False

    def rebuild(
        self,
        instance: RoutingInstance,
        vehicle: Vehicle,
        travel_cache: _TravelCache,
    ) -> bool:
        """Recompute the route schedule, cost, metrics, and insertion profile.

        Parameters
        ----------
        instance : RoutingInstance
            The routing instance.
        vehicle : Vehicle
            The vehicle operating the route.
        travel_cache : _TravelCache
            Precomputed travel and resource values.

        Returns
        -------
        bool
            ``True`` when the route satisfies all feasibility rules.
        """
        depot_id = vehicle.depot_id
        if not self.nodes:
            self.nodes = [depot_id]
        nodes = self.nodes
        if depot_id not in instance.nodes:
            self.feasible = False
            return False
        if nodes[0] != depot_id or nodes[-1] != depot_id:
            self.feasible = False
            return False

        for node_id in nodes[1:-1]:
            if node_id not in instance.nodes:
                self.feasible = False
                return False
            if instance.nodes[node_id].node_type == NodeType.DEPOT:
                self.feasible = False
                return False

        depot = instance.nodes[depot_id]
        initial_departure = max(0.0, depot.time_window[0])
        load = sum(
            instance.nodes[node_id].demand
            for node_id in nodes[1:-1]
            if instance.nodes[node_id].node_type == NodeType.CUSTOMER
        )
        if load > vehicle.capacity + _TIME_TOLERANCE:
            self.feasible = False
            return False

        count = len(nodes)
        arrival_times = [0.0] * count
        departure_times = [0.0] * count
        service_starts = [0.0] * count
        arrival_times[0] = initial_departure
        service_starts[0] = initial_departure
        departure_times[0] = initial_departure + depot.service_time

        remaining_resource = vehicle.resource_max
        distance = 0.0
        travel_time = 0.0
        wait_time = 0.0
        edge_cost = 0.0

        for position in range(1, count):
            pred = nodes[position - 1]
            node_id = nodes[position]
            node = instance.nodes[node_id]
            travel = travel_cache.dist(pred, node_id)
            arrival = departure_times[position - 1] + travel
            wait = max(0.0, node.time_window[0] - arrival)
            service_start = arrival + wait
            latest = _latest_service_start(node, instance)
            if service_start > latest + _TIME_TOLERANCE:
                self.feasible = False
                return False
            departure = service_start + node.service_time

            arrival_times[position] = arrival
            service_starts[position] = service_start
            departure_times[position] = departure
            distance += travel
            travel_time += travel
            wait_time += wait
            edge_cost += travel_cache.cost(self.vehicle_id, pred, node_id)

            remaining_resource -= travel_cache.resource(
                self.vehicle_id, pred, node_id
            )
            if remaining_resource < vehicle.resource_min - _RESOURCE_TOLERANCE:
                self.feasible = False
                return False

        return_arrival = service_starts[-1]
        duration = return_arrival - initial_departure
        if duration > vehicle.max_route_duration + _TIME_TOLERANCE:
            self.feasible = False
            return False

        reassignment_cost = 0.0
        if instance.reassignment_weight > 0.0:
            for node_id in nodes[1:-1]:
                if instance.nodes[node_id].node_type != NodeType.CUSTOMER:
                    continue
                if instance.prior_assignments.get(node_id) != self.vehicle_id:
                    reassignment_cost += instance.reassignment_weight

        profile = _build_route_profile(instance, vehicle, travel_cache, nodes)
        self.arrival_times = arrival_times
        self.departure_times = departure_times
        self.load = load
        self.distance = distance
        self.travel_time = travel_time
        self.wait_time = wait_time
        self.duration = duration
        self.resource_used = vehicle.resource_max - remaining_resource
        self.route_cost = edge_cost + reassignment_cost
        self.profile = profile
        self.feasible = True
        return True

    def clone(self) -> "_RouteState":
        """Return a deep copy of the route state."""
        return _RouteState(
            vehicle_id=self.vehicle_id,
            nodes=list(self.nodes),
            arrival_times=list(self.arrival_times),
            departure_times=list(self.departure_times),
            load=self.load,
            distance=self.distance,
            travel_time=self.travel_time,
            wait_time=self.wait_time,
            duration=self.duration,
            resource_used=self.resource_used,
            route_cost=self.route_cost,
            profile=self.profile.clone() if self.profile is not None else None,
            feasible=self.feasible,
        )


@dataclass
class _ALNSState:
    """Complete ALNS solution state: routes, deferred customers, and objective."""

    routes: Dict[int, _RouteState]
    unassigned: Set[int]
    objective: float = 0.0

    def clone(self) -> "_ALNSState":
        """Return a deep copy of the ALNS state."""
        return _ALNSState(
            routes={key: route.clone() for key, route in self.routes.items()},
            unassigned=set(self.unassigned),
            objective=self.objective,
        )


@dataclass
class _Insertion:
    """A feasible customer insertion candidate."""

    delta: float
    route_id: int
    position: int
    customer_id: int


@dataclass
class _ALNSContext:
    """Shared references passed to destroy and repair operators."""

    instance: RoutingInstance
    travel_cache: _TravelCache
    guard: _LockedArcGuard
    config: ALNSConfig


def _latest_service_start(node: Node, instance: RoutingInstance) -> float:
    """Return the latest permitted service start under the planning horizon."""
    return min(node.time_window[1], instance.time_horizon)


def _build_route_profile(
    instance: RoutingInstance,
    vehicle: Vehicle,
    travel_cache: _TravelCache,
    nodes: List[int],
) -> _RouteProfile:
    """Build forward/backward time and resource profiles for a route."""
    count = len(nodes)
    depot = instance.nodes[vehicle.depot_id]
    initial_departure = max(0.0, depot.time_window[0])
    earliest = [0.0] * count
    latest = [0.0] * count
    resource_prefix = [0.0] * count
    resource_slack = [0.0] * count

    earliest[0] = initial_departure
    for position in range(1, count):
        pred = nodes[position - 1]
        node_id = nodes[position]
        node = instance.nodes[node_id]
        earliest[position] = max(
            earliest[position - 1]
            + instance.nodes[pred].service_time
            + travel_cache.dist(pred, node_id),
            node.time_window[0],
        )

    latest[count - 1] = _latest_service_start(instance.nodes[nodes[-1]], instance)
    for position in range(count - 2, -1, -1):
        node_id = nodes[position]
        next_id = nodes[position + 1]
        node = instance.nodes[node_id]
        latest[position] = min(
            _latest_service_start(node, instance),
            latest[position + 1]
            - travel_cache.dist(node_id, next_id)
            - node.service_time,
        )

    for position in range(1, count):
        resource_prefix[position] = (
            resource_prefix[position - 1]
            + travel_cache.resource(
                vehicle.id, nodes[position - 1], nodes[position]
            )
        )

    usable_resource = vehicle.resource_max - vehicle.resource_min
    resource_slack[count - 1] = usable_resource - resource_prefix[count - 1]
    for position in range(count - 2, -1, -1):
        resource_slack[position] = min(
            usable_resource - resource_prefix[position],
            resource_slack[position + 1],
        )

    return _RouteProfile(
        earliest=earliest,
        latest=latest,
        resource_prefix=resource_prefix,
        resource_slack=resource_slack,
        initial_departure=initial_departure,
        return_arrival=earliest[-1],
        duration=earliest[-1] - initial_departure,
    )


def _insertion_positions(nodes: List[int]) -> List[int]:
    """Return valid insertion indices for a route node list."""
    if len(nodes) == 1:
        return [1]
    return list(range(1, len(nodes)))


def _insertion_delta(
    instance: RoutingInstance,
    route: _RouteState,
    position: int,
    customer_id: int,
    travel_cache: _TravelCache,
) -> float:
    """Return the objective delta of inserting a customer at a route position."""
    nodes = route.nodes
    if len(nodes) == 1:
        pred = nodes[0]
        next_id = nodes[0]
    else:
        pred = nodes[position - 1]
        next_id = nodes[position]
    vehicle_id = route.vehicle_id
    edge_delta = (
        travel_cache.cost(vehicle_id, pred, customer_id)
        + travel_cache.cost(vehicle_id, customer_id, next_id)
        - travel_cache.cost(vehicle_id, pred, next_id)
    )
    reassignment_delta = (
        0.0
        if instance.prior_assignments.get(customer_id) == vehicle_id
        else instance.reassignment_weight
    )
    deferral_penalty = instance.nodes[customer_id].deferral_penalty
    return edge_delta + reassignment_delta - deferral_penalty


def _insertion_feasible(
    instance: RoutingInstance,
    route: _RouteState,
    position: int,
    customer_id: int,
    vehicle: Vehicle,
    travel_cache: _TravelCache,
    guard: _LockedArcGuard,
) -> bool:
    """Return whether an insertion is feasible using the O(1) profile checks."""
    profile = route.profile
    if profile is None or not route.feasible:
        return False
    node = instance.nodes[customer_id]
    if route.load + node.demand > vehicle.capacity + _TIME_TOLERANCE:
        return False

    nodes = route.nodes
    if len(nodes) == 1:
        pred = nodes[0]
        next_id = nodes[0]
        earliest_pred = profile.earliest[0]
        latest_next = profile.latest[0]
        earliest_next = profile.earliest[0]
        prefix = 0.0
        slack = profile.resource_slack[0]
    else:
        pred = nodes[position - 1]
        next_id = nodes[position]
        earliest_pred = profile.earliest[position - 1]
        latest_next = profile.latest[position]
        earliest_next = profile.earliest[position]
        prefix = profile.resource_prefix[position - 1]
        slack = profile.resource_slack[position]

    if not guard.can_insert_between(pred, next_id):
        return False

    arrival_customer = max(
        earliest_pred
        + instance.nodes[pred].service_time
        + travel_cache.dist(pred, customer_id),
        node.time_window[0],
    )
    if arrival_customer > _latest_service_start(node, instance) + _TIME_TOLERANCE:
        return False

    arrival_next = (
        arrival_customer
        + node.service_time
        + travel_cache.dist(customer_id, next_id)
    )
    if arrival_next > latest_next + _TIME_TOLERANCE:
        return False

    resource_to_customer = travel_cache.resource(
        vehicle.id, pred, customer_id
    )
    if (
        vehicle.resource_max - (prefix + resource_to_customer)
        < vehicle.resource_min - _RESOURCE_TOLERANCE
    ):
        return False

    added_resource = (
        resource_to_customer
        + travel_cache.resource(vehicle.id, customer_id, next_id)
        - travel_cache.resource(vehicle.id, pred, next_id)
    )
    if slack < added_resource - _RESOURCE_TOLERANCE:
        return False

    push = max(0.0, arrival_next - earliest_next)
    if (
        profile.return_arrival
        + push
        - profile.initial_departure
        > vehicle.max_route_duration + _TIME_TOLERANCE
    ):
        return False

    return True


def _removal_delta(
    instance: RoutingInstance,
    route: _RouteState,
    customer_id: int,
    travel_cache: _TravelCache,
) -> float:
    """Return the objective delta of removing an assigned customer."""
    position = route.nodes.index(customer_id)
    return -_insertion_delta(instance, route, position, customer_id, travel_cache)


def _evaluate_objective(instance: RoutingInstance, state: _ALNSState) -> float:
    """Recompute the full ALNS objective, including mandatory-stop penalties."""
    total = sum(route.route_cost for _, route in sorted(state.routes.items()))
    for customer_id in sorted(state.unassigned):
        node = instance.nodes.get(customer_id)
        if node is None:
            continue
        total += node.deferral_penalty
        if node.is_mandatory:
            total += _MANDATORY_PENALTY
    return total


def _customer_ids(instance: RoutingInstance) -> List[int]:
    """Return sorted customer node IDs."""
    return sorted(
        node.id
        for node in instance.nodes.values()
        if node.node_type == NodeType.CUSTOMER
    )


def _assigned_customers(
    instance: RoutingInstance, state: _ALNSState
) -> Set[int]:
    """Return the set of customer IDs currently present in routes."""
    assigned: Set[int] = set()
    for route in state.routes.values():
        for node_id in route.nodes[1:-1]:
            if instance.nodes.get(node_id) is not None:
                if instance.nodes[node_id].node_type == NodeType.CUSTOMER:
                    assigned.add(node_id)
    return assigned


def _refresh_unassigned(
    instance: RoutingInstance, state: _ALNSState
) -> None:
    """Recompute the unassigned set from the current routes."""
    state.unassigned = set(_customer_ids(instance)) - _assigned_customers(
        instance, state
    )


def _apply_insertion(
    state: _ALNSState,
    insertion: _Insertion,
    instance: RoutingInstance,
    travel_cache: _TravelCache,
) -> bool:
    """Apply an insertion candidate and rebuild the affected route."""
    route = state.routes[insertion.route_id]
    vehicle = instance.vehicles[route.vehicle_id]
    original_nodes = list(route.nodes)
    if len(route.nodes) == 1:
        depot = route.nodes[0]
        route.nodes = [depot, insertion.customer_id, depot]
    else:
        route.nodes.insert(insertion.position, insertion.customer_id)
    if not route.rebuild(instance, vehicle, travel_cache):
        route.nodes = original_nodes
        route.rebuild(instance, vehicle, travel_cache)
        return False
    state.unassigned.discard(insertion.customer_id)
    return True


def _remove_customer(
    state: _ALNSState,
    customer_id: int,
    instance: RoutingInstance,
    travel_cache: _TravelCache,
    guard: _LockedArcGuard,
) -> bool:
    """Remove a customer from its route when the locked-arc guard permits it."""
    if guard.is_protected_node(customer_id):
        return False
    for route_id in sorted(state.routes):
        route = state.routes[route_id]
        if customer_id not in route.nodes:
            continue
        index = route.nodes.index(customer_id)
        if index == 0 or index == len(route.nodes) - 1:
            return False
        original_nodes = list(route.nodes)
        nodes = list(route.nodes)
        del nodes[index]
        if len(nodes) == 2:
            nodes = [nodes[0]]
        route.nodes = nodes
        vehicle = instance.vehicles[route.vehicle_id]
        if not route.rebuild(instance, vehicle, travel_cache):
            route.nodes = original_nodes
            route.rebuild(instance, vehicle, travel_cache)
            return False
        state.unassigned.add(customer_id)
        return True
    return False


def _all_insertions(
    state: _ALNSState,
    customer_id: int,
    context: _ALNSContext,
) -> List[_Insertion]:
    """Return every feasible insertion candidate for a customer."""
    insertions: List[_Insertion] = []
    instance = context.instance
    for route_id in sorted(state.routes):
        route = state.routes[route_id]
        if not route.feasible or route.profile is None:
            continue
        vehicle = instance.vehicles[route_id]
        for position in _insertion_positions(route.nodes):
            if not _insertion_feasible(
                instance,
                route,
                position,
                customer_id,
                vehicle,
                context.travel_cache,
                context.guard,
            ):
                continue
            insertions.append(
                _Insertion(
                    delta=_insertion_delta(
                        instance,
                        route,
                        position,
                        customer_id,
                        context.travel_cache,
                    ),
                    route_id=route_id,
                    position=position,
                    customer_id=customer_id,
                )
            )
    return insertions


def _best_insertion(
    state: _ALNSState,
    customer_id: int,
    context: _ALNSContext,
) -> Optional[_Insertion]:
    """Return the feasible insertion with the smallest delta."""
    insertions = _all_insertions(state, customer_id, context)
    if not insertions:
        return None
    return min(insertions, key=lambda item: (item.delta, item.route_id, item.position))


def _construct_customers(
    state: _ALNSState,
    context: _ALNSContext,
) -> None:
    """Insert mandatory customers first, then profitable optional customers."""
    instance = context.instance
    pending_mandatory = [
        customer_id
        for customer_id in sorted(state.unassigned)
        if instance.nodes[customer_id].is_mandatory
    ]
    while pending_mandatory:
        best: Optional[_Insertion] = None
        for customer_id in pending_mandatory:
            insertion = _best_insertion(state, customer_id, context)
            if insertion is None:
                continue
            if best is None or insertion.delta < best.delta:
                best = insertion
        if best is None:
            break
        if not _apply_insertion(
            state, best, instance, context.travel_cache
        ):
            pending_mandatory.remove(best.customer_id)
            continue
        pending_mandatory.remove(best.customer_id)

    optional_customers = [
        customer_id
        for customer_id in sorted(state.unassigned)
        if not instance.nodes[customer_id].is_mandatory
    ]
    for customer_id in optional_customers:
        insertion = _best_insertion(state, customer_id, context)
        if insertion is None:
            continue
        if insertion.delta < 0.0:
            _apply_insertion(state, insertion, instance, context.travel_cache)


def _chain_candidate_nodes(
    nodes: List[int], block: List[int], position: int
) -> List[int]:
    """Return candidate route nodes after embedding a locked block."""
    if len(nodes) == 1:
        depot = nodes[0]
        return [depot] + list(block) + [depot]
    return list(nodes[:position]) + list(block) + list(nodes[position:])


def _chain_positions(
    chain: _LockedChain, nodes: List[int]
) -> List[int]:
    """Return allowed insertion positions for a locked chain block."""
    if chain.placement == "full":
        return [1] if len(nodes) == 1 else []
    if len(nodes) == 1:
        return [1]
    if chain.placement == "prefix":
        return [1]
    if chain.placement == "suffix":
        return [len(nodes) - 1]
    return list(range(1, len(nodes)))


def _seed_locked_chains(
    state: _ALNSState,
    context: _ALNSContext,
) -> Optional[str]:
    """Embed every locked chain into the initial solution."""
    guard = context.guard
    instance = context.instance
    if guard.error is not None:
        return guard.error

    for chain in guard.chains:
        placed = False
        for route_id in sorted(state.routes):
            route = state.routes[route_id]
            vehicle = instance.vehicles[route_id]
            if (
                chain.required_depot is not None
                and vehicle.depot_id != chain.required_depot
            ):
                continue
            if chain.placement == "full" and len(route.nodes) != 1:
                continue
            for position in _chain_positions(chain, route.nodes):
                if len(route.nodes) > 1:
                    pred = route.nodes[position - 1]
                    next_id = route.nodes[position]
                    if not guard.can_insert_between(pred, next_id):
                        continue
                candidate_nodes = _chain_candidate_nodes(
                    route.nodes, chain.block, position
                )
                candidate = _RouteState(
                    vehicle_id=route_id, nodes=candidate_nodes
                )
                if not candidate.rebuild(
                    instance, vehicle, context.travel_cache
                ):
                    continue
                state.routes[route_id] = candidate
                placed = True
                break
            if placed:
                break
        if not placed:
            return (
                "unable to embed locked arc chain "
                f"{chain.nodes} into any feasible vehicle route"
            )

    if not guard.validate([route.nodes for route in state.routes.values()]):
        return "locked arcs are not all present after initial construction"
    return None


def _build_warm_start_state(
    instance: RoutingInstance,
    config: SolverConfig,
    travel_cache: _TravelCache,
) -> _ALNSState:
    """Build an initial state from a greedy heuristic solution."""
    empty_routes: Dict[int, _RouteState] = {}
    for vehicle_id, vehicle in sorted(instance.vehicles.items()):
        route = _RouteState(vehicle_id=vehicle_id, nodes=[vehicle.depot_id])
        route.rebuild(instance, vehicle, travel_cache)
        empty_routes[vehicle_id] = route

    greedy_config = SolverConfig(
        max_iterations=config.max_iterations,
        time_limit=config.time_limit,
        random_seed=config.random_seed,
    )
    try:
        greedy_solution = GreedyHeuristicSolver().solve(instance, greedy_config)
    except Exception:
        greedy_solution = None

    used_vehicles: Set[int] = set()
    if greedy_solution is not None:
        for assignment in greedy_solution.routes:
            vehicle_id = assignment.vehicle_id
            if vehicle_id not in instance.vehicles:
                continue
            if vehicle_id in used_vehicles:
                continue
            candidate = _RouteState(
                vehicle_id=vehicle_id, nodes=list(assignment.route)
            )
            vehicle = instance.vehicles[vehicle_id]
            if not candidate.rebuild(instance, vehicle, travel_cache):
                continue
            empty_routes[vehicle_id] = candidate
            used_vehicles.add(vehicle_id)

    state = _ALNSState(routes=empty_routes, unassigned=set())
    _refresh_unassigned(instance, state)
    return state


def _build_initial_state(
    instance: RoutingInstance,
    config: SolverConfig,
    alns_config: ALNSConfig,
    context: _ALNSContext,
    rng: random.Random,
) -> Tuple[_ALNSState, Optional[str]]:
    """Construct the initial solution, optionally warm-started."""
    if alns_config.warm_start and not instance.locked_arcs:
        state = _build_warm_start_state(
            instance, config, context.travel_cache
        )
    else:
        routes: Dict[int, _RouteState] = {}
        for vehicle_id, vehicle in sorted(instance.vehicles.items()):
            route = _RouteState(
                vehicle_id=vehicle_id, nodes=[vehicle.depot_id]
            )
            route.rebuild(instance, vehicle, context.travel_cache)
            routes[vehicle_id] = route
        state = _ALNSState(
            routes=routes,
            unassigned=set(_customer_ids(instance)),
            objective=0.0,
        )
        error = _seed_locked_chains(state, context)
        if error is not None:
            state.objective = _evaluate_objective(instance, state)
            return state, error
        _refresh_unassigned(instance, state)

    _construct_customers(state, context)
    _refresh_unassigned(instance, state)
    state.objective = _evaluate_objective(instance, state)
    return state, None


DestroyOperator = Callable[
    [_ALNSState, int, _ALNSContext, random.Random], None
]
RepairOperator = Callable[
    [_ALNSState, int, _ALNSContext, random.Random], None
]


def _eligible_removals(
    state: _ALNSState,
    instance: RoutingInstance,
    guard: _LockedArcGuard,
) -> List[Tuple[int, int]]:
    """Return customer/route pairs that may be removed without breaking locks."""
    eligible: List[Tuple[int, int]] = []
    seen: Set[int] = set()
    for route_id in sorted(state.routes):
        route = state.routes[route_id]
        for index in range(1, len(route.nodes) - 1):
            customer_id = route.nodes[index]
            node = instance.nodes.get(customer_id)
            if node is None or node.node_type != NodeType.CUSTOMER:
                continue
            if guard.is_protected_node(customer_id):
                continue
            if customer_id in seen:
                continue
            seen.add(customer_id)
            eligible.append((customer_id, route_id))
    return eligible


def _destroy_random(
    state: _ALNSState,
    count: int,
    context: _ALNSContext,
    rng: random.Random,
) -> None:
    """Remove a uniformly random selection of eligible customers."""
    eligible = _eligible_removals(state, context.instance, context.guard)
    rng.shuffle(eligible)
    removed = 0
    for customer_id, _ in eligible:
        if removed >= count:
            break
        if _remove_customer(
            state,
            customer_id,
            context.instance,
            context.travel_cache,
            context.guard,
        ):
            removed += 1


def _destroy_worst(
    state: _ALNSState,
    count: int,
    context: _ALNSContext,
    rng: random.Random,
) -> None:
    """Remove customers with the largest removal gain, with randomization."""
    removed = 0
    while removed < count:
        eligible = _eligible_removals(state, context.instance, context.guard)
        scored: List[Tuple[float, int]] = []
        for customer_id, route_id in eligible:
            route = state.routes[route_id]
            gain = _removal_delta(
                context.instance, route, customer_id, context.travel_cache
            )
            scored.append((gain, customer_id))
        if not scored:
            break
        scored.sort(key=lambda item: (-item[0], item[1]))
        index = min(len(scored) - 1, int((rng.random() ** 4) * len(scored)))
        customer_id = scored[index][1]
        if _remove_customer(
            state,
            customer_id,
            context.instance,
            context.travel_cache,
            context.guard,
        ):
            removed += 1
        else:
            break


def _shaw_relatedness(
    customer_id: int,
    reference_id: int,
    instance: RoutingInstance,
    travel_cache: _TravelCache,
) -> float:
    """Return the Shaw relatedness score between two customers."""
    customer = instance.nodes[customer_id]
    reference = instance.nodes[reference_id]
    return (
        travel_cache.dist(customer_id, reference_id)
        + 0.5 * abs(customer.time_window[0] - reference.time_window[0])
        + 0.5 * abs(customer.time_window[1] - reference.time_window[1])
        + 0.5 * abs(customer.demand - reference.demand)
    )


def _destroy_shaw(
    state: _ALNSState,
    count: int,
    context: _ALNSContext,
    rng: random.Random,
) -> None:
    """Remove a spatially, temporally, and demand-related cluster."""
    eligible = _eligible_removals(state, context.instance, context.guard)
    if not eligible:
        return
    removed_ids: Set[int] = set()
    reference_id = rng.choice(eligible)[0]
    removed = 0
    while removed < count:
        candidates = [
            customer_id
            for customer_id, _ in eligible
            if customer_id not in removed_ids
        ]
        if not candidates:
            break
        scored = [
            (
                _shaw_relatedness(
                    customer_id,
                    reference_id,
                    context.instance,
                    context.travel_cache,
                ),
                customer_id,
            )
            for customer_id in candidates
        ]
        scored.sort(key=lambda item: (item[0], item[1]))
        index = min(len(scored) - 1, int((rng.random() ** 3) * len(scored)))
        customer_id = scored[index][1]
        if not _remove_customer(
            state,
            customer_id,
            context.instance,
            context.travel_cache,
            context.guard,
        ):
            break
        removed_ids.add(customer_id)
        reference_id = customer_id
        removed += 1


def _destroy_route(
    state: _ALNSState,
    count: int,
    context: _ALNSContext,
    rng: random.Random,
) -> None:
    """Remove every customer from a randomly selected unprotected route."""
    candidates: List[int] = []
    for route_id in sorted(state.routes):
        route = state.routes[route_id]
        customers = [
            node_id
            for node_id in route.nodes[1:-1]
            if node_id in context.instance.nodes
        ]
        if not customers:
            continue
        if context.guard.route_has_protected_arc(route.nodes):
            continue
        candidates.append(route_id)
    if not candidates:
        _destroy_random(state, count, context, rng)
        return
    route_id = rng.choice(candidates)
    customers = [
        node_id
        for node_id in state.routes[route_id].nodes[1:-1]
        if node_id in context.instance.nodes
    ]
    for customer_id in customers:
        _remove_customer(
            state,
            customer_id,
            context.instance,
            context.travel_cache,
            context.guard,
        )


def _repair_greedy(
    state: _ALNSState,
    count: int,
    context: _ALNSContext,
    rng: random.Random,
) -> None:
    """Insert mandatory customers and profitable optional customers greedily."""
    instance = context.instance
    pending_mandatory = [
        customer_id
        for customer_id in sorted(state.unassigned)
        if instance.nodes[customer_id].is_mandatory
    ]
    while pending_mandatory:
        best: Optional[_Insertion] = None
        for customer_id in pending_mandatory:
            insertion = _best_insertion(state, customer_id, context)
            if insertion is None:
                continue
            if best is None or insertion.delta < best.delta:
                best = insertion
        if best is None:
            break
        if not _apply_insertion(
            state, best, instance, context.travel_cache
        ):
            pending_mandatory.remove(best.customer_id)
            continue
        pending_mandatory.remove(best.customer_id)

    optional_customers = [
        customer_id
        for customer_id in sorted(state.unassigned)
        if not instance.nodes[customer_id].is_mandatory
    ]
    for customer_id in optional_customers:
        insertion = _best_insertion(state, customer_id, context)
        if insertion is not None and insertion.delta < 0.0:
            _apply_insertion(state, insertion, instance, context.travel_cache)


def _repair_random_greedy(
    state: _ALNSState,
    count: int,
    context: _ALNSContext,
    rng: random.Random,
) -> None:
    """Shuffle unassigned customers, then greedily best-insert each one."""
    instance = context.instance
    order = sorted(state.unassigned)
    rng.shuffle(order)
    for customer_id in order:
        if customer_id not in state.unassigned:
            continue
        insertion = _best_insertion(state, customer_id, context)
        if insertion is None:
            continue
        if instance.nodes[customer_id].is_mandatory or insertion.delta < 0.0:
            _apply_insertion(
                state, insertion, instance, context.travel_cache
            )


def _repair_regret(
    state: _ALNSState,
    count: int,
    context: _ALNSContext,
    rng: random.Random,
) -> None:
    """Insert the customer with the largest regret between best and k-th best."""
    instance = context.instance
    regret_k = context.config.regret_k
    while state.unassigned:
        best_customer: Optional[_Insertion] = None
        best_regret = -math.inf
        for customer_id in sorted(state.unassigned):
            node = instance.nodes[customer_id]
            insertions = _all_insertions(state, customer_id, context)
            if not insertions:
                continue
            insertions.sort(
                key=lambda item: (item.delta, item.route_id, item.position)
            )
            if not node.is_mandatory and insertions[0].delta >= 0.0:
                continue
            kth_index = min(regret_k, len(insertions)) - 1
            regret = insertions[kth_index].delta - insertions[0].delta
            if regret > best_regret + _TIME_TOLERANCE:
                best_regret = regret
                best_customer = insertions[0]
        if best_customer is None:
            break
        if not _apply_insertion(
            state, best_customer, instance, context.travel_cache
        ):
            state.unassigned.discard(best_customer.customer_id)


DESTROY_REGISTRY: Dict[str, DestroyOperator] = {
    "random": _destroy_random,
    "worst": _destroy_worst,
    "shaw": _destroy_shaw,
    "route": _destroy_route,
}

REPAIR_REGISTRY: Dict[str, RepairOperator] = {
    "greedy": _repair_greedy,
    "regret2": _repair_regret,
    "random_greedy": _repair_random_greedy,
}


@dataclass
class _OperatorRecord:
    """Adaptive weight, cumulative score, and usage counters for an operator."""

    name: str
    weight: float = 1.0
    score: float = 0.0
    uses: int = 0
    segment_score: float = 0.0
    segment_uses: int = 0


class _AdaptiveOperatorSelector:
    """Roulette-wheel adaptive operator selector.

    Parameters
    ----------
    names : List[str]
        Operator names.
    weight_floor : float
        Minimum operator weight.
    reaction_factor : float
        Weight update reaction factor.
    score_new_best : float
        Score for a new global best.
    score_improved : float
        Score for improving the current solution.
    score_accepted : float
        Score for an accepted non-improving solution.
    """

    def __init__(
        self,
        names: List[str],
        weight_floor: float,
        reaction_factor: float,
        score_new_best: float,
        score_improved: float,
        score_accepted: float,
    ) -> None:
        self.records: Dict[str, _OperatorRecord] = {
            name: _OperatorRecord(name=name) for name in names
        }
        self.weight_floor = weight_floor
        self.reaction_factor = reaction_factor
        self.score_new_best = score_new_best
        self.score_improved = score_improved
        self.score_accepted = score_accepted

    def select(self, rng: random.Random) -> str:
        """Select an operator using roulette-wheel sampling."""
        total = sum(record.weight for record in self.records.values())
        names = list(self.records)
        if total <= 0.0:
            return names[rng.randrange(len(names))]
        draw = rng.random() * total
        cumulative = 0.0
        for name in names:
            cumulative += self.records[name].weight
            if draw <= cumulative:
                return name
        return names[-1]

    def record(self, name: str, outcome: str) -> None:
        """Record an operator outcome score."""
        record = self.records[name]
        if outcome == "new_best":
            score = self.score_new_best
        elif outcome == "improved":
            score = self.score_improved
        elif outcome == "accepted":
            score = self.score_accepted
        else:
            score = 0.0
        record.score += score
        record.uses += 1
        record.segment_score += score
        record.segment_uses += 1

    def update(self) -> None:
        """Update weights at the end of an adaptive segment."""
        for record in self.records.values():
            if record.segment_uses > 0:
                average = record.segment_score / record.segment_uses
                record.weight = max(
                    self.weight_floor,
                    (1.0 - self.reaction_factor) * record.weight
                    + self.reaction_factor * average,
                )
            else:
                record.weight = max(
                    self.weight_floor,
                    (1.0 - self.reaction_factor) * record.weight,
                )
            record.segment_score = 0.0
            record.segment_uses = 0

    def weights(self) -> Dict[str, float]:
        """Return final operator weights."""
        return {name: record.weight for name, record in self.records.items()}

    def usage(self) -> Dict[str, int]:
        """Return cumulative operator usage counts."""
        return {name: record.uses for name, record in self.records.items()}

    def scores(self) -> Dict[str, float]:
        """Return cumulative operator scores."""
        return {name: record.score for name, record in self.records.items()}


def _sample_removal_count(
    instance: RoutingInstance,
    config: ALNSConfig,
    rng: random.Random,
) -> int:
    """Sample the number of customers a destroy operator should remove."""
    customer_count = len(_customer_ids(instance))
    upper = max(
        config.min_removal,
        int(config.max_removal_fraction * customer_count),
    )
    return rng.randint(config.min_removal, upper)


def _build_stats(
    iterations: int,
    initial_objective: float,
    best_objective: float,
    accepted: int,
    improved: int,
    new_best: int,
    temperature_final: float,
    destroy_selector: _AdaptiveOperatorSelector,
    repair_selector: _AdaptiveOperatorSelector,
    termination: str,
    error: Optional[str] = None,
) -> Dict[str, Any]:
    """Assemble the ALNS diagnostic statistics dictionary."""
    stats: Dict[str, Any] = {
        "iterations": iterations,
        "initial_objective": initial_objective,
        "best_objective": best_objective,
        "accepted": accepted,
        "improved": improved,
        "new_best": new_best,
        "temperature_final": temperature_final,
        "destroy_weights": destroy_selector.weights(),
        "repair_weights": repair_selector.weights(),
        "destroy_usage": destroy_selector.usage(),
        "repair_usage": repair_selector.usage(),
        "destroy_scores": destroy_selector.scores(),
        "repair_scores": repair_selector.scores(),
        "termination": termination,
    }
    if error is not None:
        stats["error"] = error
    return stats


def _solution_from_state(
    instance: RoutingInstance,
    state: _ALNSState,
    stats: Dict[str, Any],
    start_time: float,
    guard: Optional[_LockedArcGuard] = None,
) -> RoutingSolution:
    """Convert an ALNS state into the public routing solution schema."""
    routes: List[RouteAssignment] = []
    total_distance = 0.0
    total_travel_time = 0.0
    total_wait_time = 0.0
    for route_id in sorted(state.routes):
        route = state.routes[route_id]
        if len(route.nodes) <= 1:
            continue
        if len(route.nodes) == 2 and route.nodes[0] == route.nodes[-1]:
            continue
        routes.append(
            RouteAssignment(
                vehicle_id=route.vehicle_id,
                route=list(route.nodes),
                arrival_times=list(route.arrival_times),
                departure_times=list(route.departure_times),
            )
        )
        total_distance += route.distance
        total_travel_time += route.travel_time
        total_wait_time += route.wait_time

    deferred_customers = sorted(
        customer_id
        for customer_id in state.unassigned
        if customer_id in instance.nodes
        and not instance.nodes[customer_id].is_mandatory
    )
    metrics = SolutionMetrics(
        total_distance=total_distance,
        total_travel_time=total_travel_time,
        total_wait_time=total_wait_time,
        is_feasible=False,
        computation_time=time.time() - start_time,
        objective_value=0.0,
        deferred_count=len(deferred_customers),
    )
    if guard is not None:
        locked_preserved = guard.validate(
            [route.nodes for route in state.routes.values()]
        )
        stats["locked_arcs_preserved"] = locked_preserved
        if not locked_preserved and "error" not in stats:
            stats["error"] = (
                "locked arcs are not all present in the final solution"
            )
    solution = RoutingSolution(
        instance_id=instance.instance_id,
        routes=routes,
        metrics=metrics,
        solver_name="ALNSSolver",
        deferred_customers=deferred_customers,
        algorithm_stats=stats,
    )
    solution.metrics.objective_value = calculate_solution_objective(
        instance, solution
    )
    solution.metrics.is_feasible = verify_solution_feasibility(instance, solution)
    return solution


class ALNSSolver(BaseSolver):
    """Adaptive Large Neighborhood Search solver for a single D-MDVRPTW snapshot.

    The solver constructs an initial solution from locked-arc chains and a
    best-insertion heuristic, then repeatedly destroys and repairs parts of the
    solution while adapting operator weights using simulated annealing
    acceptance.
    """

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Solve one routing snapshot using Adaptive Large Neighborhood Search.

        Parameters
        ----------
        instance : RoutingInstance
            The routing problem instance snapshot.
        config : SolverConfig
            Solver configuration, including ALNS parameters in
            ``algorithm_params``.

        Returns
        -------
        RoutingSolution
            The best solution found, including deferral and algorithm diagnostics.
        """
        start_time = time.time()
        start_monotonic = time.monotonic()

        alns_config = ALNSConfig.model_validate(config.algorithm_params)
        travel_cache = _TravelCache(instance)
        guard = _LockedArcGuard(instance)
        context = _ALNSContext(
            instance=instance,
            travel_cache=travel_cache,
            guard=guard,
            config=alns_config,
        )
        rng = random.Random(config.random_seed)
        destroy_selector = _AdaptiveOperatorSelector(
            names=list(alns_config.destroy_operators),
            weight_floor=alns_config.weight_floor,
            reaction_factor=alns_config.reaction_factor,
            score_new_best=alns_config.score_new_best,
            score_improved=alns_config.score_improved,
            score_accepted=alns_config.score_accepted,
        )
        repair_selector = _AdaptiveOperatorSelector(
            names=list(alns_config.repair_operators),
            weight_floor=alns_config.weight_floor,
            reaction_factor=alns_config.reaction_factor,
            score_new_best=alns_config.score_new_best,
            score_improved=alns_config.score_improved,
            score_accepted=alns_config.score_accepted,
        )

        initial_state, error = _build_initial_state(
            instance, config, alns_config, context, rng
        )
        initial_objective = initial_state.objective
        best_state = initial_state.clone()
        best_objective = initial_objective

        if error is not None:
            stats = _build_stats(
                0,
                initial_objective,
                best_objective,
                0,
                0,
                0,
                0.0,
                destroy_selector,
                repair_selector,
                "error",
                error=error,
            )
            return _solution_from_state(instance, best_state, stats, start_time, guard)

        if config.max_iterations <= 0 or config.time_limit <= 0:
            termination = (
                "time_limit" if config.time_limit <= 0 else "max_iterations"
            )
            stats = _build_stats(
                0,
                initial_objective,
                best_objective,
                0,
                0,
                0,
                0.0,
                destroy_selector,
                repair_selector,
                termination,
            )
            return _solution_from_state(instance, best_state, stats, start_time, guard)

        temperature = alns_config.temperature_start_fraction * max(
            1.0, abs(initial_objective)
        )
        temperature = max(temperature, alns_config.temperature_end)
        if config.max_iterations > 0 and temperature > 0.0:
            ratio = max(alns_config.temperature_end, 0.0) / temperature
            cooling = ratio ** (1.0 / config.max_iterations)
        else:
            cooling = 1.0

        current_state = initial_state
        current_objective = initial_objective
        last_improvement = 0
        iterations = 0
        accepted_count = 0
        improved_count = 0
        new_best_count = 0
        termination = "max_iterations"

        for _ in range(config.max_iterations):
            if time.monotonic() - start_monotonic >= config.time_limit:
                termination = "time_limit"
                break
            if (
                alns_config.no_improvement_limit is not None
                and iterations - last_improvement
                >= alns_config.no_improvement_limit
            ):
                termination = "no_improvement"
                break

            iterations += 1
            destroy_name = destroy_selector.select(rng)
            repair_name = repair_selector.select(rng)
            candidate = current_state.clone()
            removal_count = _sample_removal_count(
                instance, alns_config, rng
            )
            DESTROY_REGISTRY[destroy_name](
                candidate, removal_count, context, rng
            )
            REPAIR_REGISTRY[repair_name](
                candidate, removal_count, context, rng
            )
            candidate.objective = _evaluate_objective(instance, candidate)
            candidate_objective = candidate.objective

            accepted = candidate_objective < current_objective - _TIME_TOLERANCE
            if not accepted and temperature > _TIME_TOLERANCE:
                delta = candidate_objective - current_objective
                accepted = rng.random() < math.exp(-delta / temperature)

            if candidate_objective < best_objective - _TIME_TOLERANCE:
                outcome = "new_best"
                best_state = candidate.clone()
                best_objective = candidate_objective
                last_improvement = iterations
                new_best_count += 1
            elif candidate_objective < current_objective - _TIME_TOLERANCE:
                outcome = "improved"
            elif accepted:
                outcome = "accepted"
            else:
                outcome = "rejected"

            if accepted:
                current_state = candidate
                current_objective = candidate_objective
                accepted_count += 1
                if outcome == "improved":
                    improved_count += 1

            destroy_selector.record(destroy_name, outcome)
            repair_selector.record(repair_name, outcome)
            temperature *= cooling

            if iterations % alns_config.segment_length == 0:
                destroy_selector.update()
                repair_selector.update()

        stats = _build_stats(
            iterations,
            initial_objective,
            best_objective,
            accepted_count,
            improved_count,
            new_best_count,
            temperature,
            destroy_selector,
            repair_selector,
            termination,
        )
        return _solution_from_state(instance, best_state, stats, start_time, guard)
