"""Deterministic benchmark instance generator and named instance suite."""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from routa.io.canonical import canonical_digest
from routa.schemas.instance import (
    Node,
    NodeType,
    RoutingInstance,
    Vehicle,
    validate_instance_relations,
)
from routa.schemas.solution import RouteAssignment, RoutingSolution
from routa.utils.preprocessor import calculate_travel_time
from routa.utils.validator import verify_solution_feasibility

FAMILY_SPECS: Dict[str, Dict[str, Tuple[int, int]]] = {
    "smoke": {"customers": (2, 5), "depots": (1, 1), "vehicles": (1, 1)},
    "small": {"customers": (8, 12), "depots": (1, 2), "vehicles": (2, 3)},
    "medium": {"customers": (15, 24), "depots": (2, 2), "vehicles": (3, 5)},
    "large": {"customers": (30, 50), "depots": (3, 3), "vehicles": (5, 8)},
    "locked_chains": {
        "customers": (10, 20),
        "depots": (1, 1),
        "vehicles": (1, 1),
    },
    "optional_deferral": {
        "customers": (10, 20),
        "depots": (1, 2),
        "vehicles": (2, 3),
    },
    "reassignment": {
        "customers": (10, 20),
        "depots": (1, 2),
        "vehicles": (2, 3),
    },
    "tight_tw": {"customers": (10, 20), "depots": (1, 2), "vehicles": (2, 3)},
    "tight_resource": {
        "customers": (10, 20),
        "depots": (1, 2),
        "vehicles": (2, 3),
    },
}

FAMILIES: Tuple[str, ...] = tuple(FAMILY_SPECS)
DEFAULT_SEEDS: Tuple[int, ...] = (101, 102, 103)


@dataclass(frozen=True)
class BenchmarkInstance:
    """Descriptor for a deterministic benchmark instance.

    Parameters
    ----------
    instance_id : str
        Stable identifier for the instance.
    family : str
        Benchmark family name.
    seed : int
        Accepted generation seed.
    params : Dict[str, Any]
        Generation parameters and counts.
    features : Dict[str, bool]
        Feature flags present in the instance.
    instance_digest : str
        Canonical digest of the routing instance.
    instance : RoutingInstance
        The generated routing instance.
    rejected_seeds : Tuple[int, ...], optional
        Seeds rejected during deterministic rejection sampling.
    """

    instance_id: str
    family: str
    seed: int
    params: Dict[str, Any]
    features: Dict[str, bool]
    instance_digest: str
    instance: RoutingInstance = field(repr=False)
    rejected_seeds: Tuple[int, ...] = ()

    @property
    def n_customers(self) -> int:
        """Return the number of customer nodes."""
        return int(self.params["n_customers"])

    @property
    def n_vehicles(self) -> int:
        """Return the number of vehicles."""
        return int(self.params["n_vehicles"])

    @property
    def n_depots(self) -> int:
        """Return the number of depots."""
        return int(self.params["n_depots"])


def instance_digest(instance: RoutingInstance) -> str:
    """Return the canonical digest of a routing instance.

    Parameters
    ----------
    instance : RoutingInstance
        Instance to hash.

    Returns
    -------
    str
        Canonical SHA-256 digest.
    """
    return canonical_digest(instance.model_dump(mode="json"))


def _route_order(
    customer_ids: Sequence[int],
    depot_id: int,
    node_lookup: Dict[int, Node],
) -> List[int]:
    """Order customers by deterministic nearest-neighbor traversal."""
    remaining = set(customer_ids)
    ordered: List[int] = []
    current = depot_id
    while remaining:
        next_id = min(
            remaining,
            key=lambda customer_id: (
                calculate_travel_time(
                    node_lookup[current], node_lookup[customer_id]
                ),
                customer_id,
            ),
        )
        ordered.append(next_id)
        remaining.remove(next_id)
        current = next_id
    return ordered


def _route_schedule(
    route: Sequence[int], node_lookup: Dict[int, Node]
) -> Tuple[List[float], List[float], float]:
    """Build feasible arrival/departure schedules along a route."""
    arrival_times = [node_lookup[route[0]].time_window[0]]
    departure_times = [
        arrival_times[0] + node_lookup[route[0]].service_time
    ]
    current_time = departure_times[0]
    previous_id = route[0]
    for node_id in route[1:]:
        travel = calculate_travel_time(
            node_lookup[previous_id], node_lookup[node_id]
        )
        arrival = current_time + travel
        wait = max(0.0, node_lookup[node_id].time_window[0] - arrival)
        service_start = arrival + wait
        departure = service_start + node_lookup[node_id].service_time
        arrival_times.append(arrival)
        departure_times.append(departure)
        current_time = departure
        previous_id = node_id
    duration = arrival_times[-1] - arrival_times[0]
    return arrival_times, departure_times, duration


def _reference_solution(
    routes_by_vehicle: Dict[int, List[int]],
    node_lookup: Dict[int, Node],
) -> RoutingSolution:
    """Construct a reference feasible solution for verification."""
    assignments: List[RouteAssignment] = []
    for vehicle_id in sorted(routes_by_vehicle):
        route = routes_by_vehicle[vehicle_id]
        if len(route) <= 2:
            continue
        arrival_times, departure_times, _ = _route_schedule(route, node_lookup)
        assignments.append(
            RouteAssignment(
                vehicle_id=vehicle_id,
                route=list(route),
                arrival_times=arrival_times,
                departure_times=departure_times,
            )
        )
    return RoutingSolution(instance_id="reference", routes=assignments)


def _generate_candidate(
    family: str, seed: int
) -> Tuple[RoutingInstance, Dict[str, Any], Dict[str, bool]]:
    """Generate one candidate instance and its reference route metadata."""
    if family not in FAMILY_SPECS:
        raise ValueError(f"unknown benchmark family: {family}")
    spec = FAMILY_SPECS[family]
    rng = random.Random(seed)

    n_customers = rng.randint(*spec["customers"])
    n_depots = rng.randint(*spec["depots"])
    n_vehicles = max(n_depots, rng.randint(*spec["vehicles"]))
    time_horizon = 1000.0

    node_lookup: Dict[int, Node] = {}
    depot_ids: List[int] = []
    for depot_index in range(n_depots):
        depot_id = depot_index
        depot_ids.append(depot_id)
        angle = 2.0 * math.pi * depot_index / max(1, n_depots)
        radius = 10.0 if n_depots > 1 else 0.0
        node_lookup[depot_id] = Node(
            id=depot_id,
            x=20.0 + radius * math.cos(angle),
            y=20.0 + radius * math.sin(angle),
            demand=0.0,
            time_window=(0.0, time_horizon),
            service_time=0.0,
            node_type=NodeType.DEPOT,
            deferral_penalty=0.0,
            is_mandatory=False,
        )

    customer_ids: List[int] = []
    optional_ids: List[int] = []
    impossible_optional_ids: List[int] = []
    for offset in range(n_customers):
        customer_id = n_depots + offset
        customer_ids.append(customer_id)
        node_lookup[customer_id] = Node(
            id=customer_id,
            x=rng.uniform(0.0, 40.0),
            y=rng.uniform(0.0, 40.0),
            demand=rng.uniform(1.0, 5.0),
            time_window=(0.0, time_horizon),
            service_time=rng.uniform(0.5, 2.0),
            node_type=NodeType.CUSTOMER,
            deferral_penalty=rng.uniform(80.0, 200.0),
            is_mandatory=True,
        )

    if family == "optional_deferral":
        optional_count = max(2, int(round(0.3 * n_customers)))
        optional_ids = sorted(rng.sample(customer_ids, optional_count))
        for customer_id in optional_ids:
            node = node_lookup[customer_id]
            node.is_mandatory = False
            node.deferral_penalty = rng.uniform(5.0, 60.0)
        impossible_optional_ids = optional_ids[:1]
        for customer_id in impossible_optional_ids:
            node_lookup[customer_id].time_window = (0.0, 0.0)

    served_customers = [
        customer_id
        for customer_id in customer_ids
        if customer_id not in impossible_optional_ids
    ]

    vehicle_ids = list(range(1, n_vehicles + 1))
    vehicle_depots = {
        vehicle_id: depot_ids[(vehicle_id - 1) % len(depot_ids)]
        for vehicle_id in vehicle_ids
    }
    customer_vehicle: Dict[int, int] = {}
    for index, customer_id in enumerate(served_customers):
        customer_vehicle[customer_id] = vehicle_ids[index % n_vehicles]

    routes_by_vehicle: Dict[int, List[int]] = {}
    for vehicle_id in vehicle_ids:
        depot_id = vehicle_depots[vehicle_id]
        assigned = [
            customer_id
            for customer_id in served_customers
            if customer_vehicle[customer_id] == vehicle_id
        ]
        ordered = _route_order(assigned, depot_id, node_lookup)
        routes_by_vehicle[vehicle_id] = [depot_id] + ordered + [depot_id]

    if family == "tight_tw":
        for vehicle_id in vehicle_ids:
            route = routes_by_vehicle[vehicle_id]
            if len(route) <= 2:
                continue
            arrival_times, _, _ = _route_schedule(route, node_lookup)
            for node_id, arrival in zip(route[1:-1], arrival_times[1:-1]):
                node = node_lookup[node_id]
                node.time_window = (
                    max(0.0, arrival - 0.5),
                    min(time_horizon, arrival + 0.5),
                )

    locked_arcs: List[Tuple[int, int]] = []
    if family == "locked_chains":
        first_route = routes_by_vehicle[vehicle_ids[0]]
        chain_nodes = first_route[1:-1]
        for index in range(min(2, max(0, len(chain_nodes) - 1))):
            locked_arcs.append((chain_nodes[index], chain_nodes[index + 1]))

    prior_assignments: Dict[int, int] = {}
    reassignment_weight = 0.0
    if family == "reassignment":
        for customer_id in customer_ids:
            assigned_vehicle = customer_vehicle.get(customer_id, vehicle_ids[0])
            if len(vehicle_ids) > 1 and rng.random() < 0.5:
                alternatives = [
                    vehicle_id
                    for vehicle_id in vehicle_ids
                    if vehicle_id != assigned_vehicle
                ]
                prior_assignments[customer_id] = rng.choice(alternatives)
            else:
                prior_assignments[customer_id] = assigned_vehicle
        reassignment_weight = rng.uniform(1.0, 5.0)

    vehicles: Dict[int, Vehicle] = {}
    for vehicle_id in vehicle_ids:
        route = routes_by_vehicle[vehicle_id]
        depot_id = vehicle_depots[vehicle_id]
        customer_nodes = [
            node_lookup[node_id]
            for node_id in route[1:-1]
            if node_lookup[node_id].node_type == NodeType.CUSTOMER
        ]
        load = sum(node.demand for node in customer_nodes)
        time_cost_rate = rng.choice([0.0, 0.0, 0.1, 0.2])
        time_resource_rate = (
            0.25 if family == "tight_resource" else rng.choice([0.0, 0.0, 0.1])
        )
        travel_consumption = 0.0
        for position in range(len(route) - 1):
            travel = calculate_travel_time(
                node_lookup[route[position]],
                node_lookup[route[position + 1]],
            )
            travel_consumption += travel * (1.0 + time_resource_rate)
        _, _, duration = _route_schedule(route, node_lookup)
        if family == "tight_resource":
            max_route_duration = max(1.0, duration * 1.05 + 1.0)
            resource_max = max(1.0, travel_consumption * 1.05 + 1.0)
        else:
            max_route_duration = max(50.0, duration * 1.5 + 20.0)
            resource_max = max(1000.0, travel_consumption + 100.0)
        vehicles[vehicle_id] = Vehicle(
            id=vehicle_id,
            capacity=max(10.0, load * 1.15 + 5.0),
            depot_id=depot_id,
            max_route_duration=max_route_duration,
            resource_min=0.0,
            resource_max=resource_max,
            time_cost_rate=time_cost_rate,
            time_proportional_resource_rate=time_resource_rate,
        )

    nodes = {node_id: node_lookup[node_id] for node_id in sorted(node_lookup)}
    instance = RoutingInstance(
        instance_id=f"{family}-s{seed}",
        nodes=nodes,
        vehicles=vehicles,
        locked_arcs=locked_arcs,
        time_horizon=time_horizon,
        reassignment_weight=reassignment_weight,
        prior_assignments=prior_assignments,
    )
    reference = _reference_solution(routes_by_vehicle, node_lookup)
    verify_solution_feasibility(instance, reference)

    features = {
        "multi_depot": n_depots > 1,
        "multi_vehicle": n_vehicles > 1,
        "locked_arcs": bool(locked_arcs),
        "locked_chains": family == "locked_chains",
        "optional_deferral": bool(optional_ids),
        "reassignment": bool(prior_assignments),
        "tight_tw": family == "tight_tw",
        "tight_resource": family == "tight_resource",
    }
    params: Dict[str, Any] = {
        "n_customers": n_customers,
        "n_depots": n_depots,
        "n_vehicles": n_vehicles,
        "time_horizon": time_horizon,
        "locked_arc_count": len(locked_arcs),
        "optional_count": len(optional_ids),
        "reassignment_weight": reassignment_weight,
        "seed": seed,
    }
    return instance, params, features


def generate_instance(
    family: str,
    seed: int = DEFAULT_SEEDS[0],
    *,
    max_attempts: int = 100,
) -> BenchmarkInstance:
    """Generate a deterministic feasible benchmark instance.

    Parameters
    ----------
    family : str
        Benchmark family name.
    seed : int, optional
        Requested starting seed.
    max_attempts : int, optional
        Maximum rejection-sampling attempts.

    Returns
    -------
    BenchmarkInstance
        Descriptor with validated instance and canonical digest.

    Raises
    ------
    RuntimeError
        If no feasible instance is found within ``max_attempts``.
    """
    if family not in FAMILY_SPECS:
        raise ValueError(f"unknown benchmark family: {family}")
    rejected: List[int] = []
    current_seed = seed
    for _ in range(max_attempts):
        try:
            instance, params, features = _generate_candidate(family, current_seed)
            validate_instance_relations(instance)
        except Exception:
            rejected.append(current_seed)
            current_seed += 1
            continue
        return BenchmarkInstance(
            instance_id=instance.instance_id,
            family=family,
            seed=current_seed,
            params=params,
            features=features,
            instance_digest=instance_digest(instance),
            rejected_seeds=tuple(rejected),
            instance=instance,
        )
    raise RuntimeError(
        f"unable to generate feasible {family!r} instance after {max_attempts} attempts"
    )


def generate_suite(
    families: Optional[Iterable[str]] = None,
    seeds: Sequence[int] = DEFAULT_SEEDS,
) -> List[BenchmarkInstance]:
    """Generate the named deterministic benchmark suite.

    Parameters
    ----------
    families : Iterable[str] | None, optional
        Families to include; defaults to all families.
    seeds : Sequence[int], optional
        Requested seed per instance in each family.

    Returns
    -------
    List[BenchmarkInstance]
        Deterministically ordered benchmark instances.

    Raises
    ------
    ValueError
        If an unknown family is requested.
    """
    selected = list(FAMILIES if families is None else families)
    unknown = [family for family in selected if family not in FAMILY_SPECS]
    if unknown:
        raise ValueError(f"unknown benchmark family/families: {unknown}")
    instances: List[BenchmarkInstance] = []
    for family in selected:
        for seed in seeds:
            instances.append(generate_instance(family, seed))
    return instances


def manifest_entry(instance: BenchmarkInstance) -> Dict[str, Any]:
    """Return the serializable manifest entry for an instance descriptor.

    Parameters
    ----------
    instance : BenchmarkInstance
        Instance descriptor to serialize.

    Returns
    -------
    Dict[str, Any]
        Manifest entry without the full routing instance payload.
    """
    return {
        "instance_id": instance.instance_id,
        "family": instance.family,
        "seed": instance.seed,
        "params": dict(instance.params),
        "features": dict(instance.features),
        "instance_digest": instance.instance_digest,
        "rejected_seeds": list(instance.rejected_seeds),
    }


def suite_manifest(instances: Sequence[BenchmarkInstance]) -> List[Dict[str, Any]]:
    """Return manifest entries for a sequence of benchmark instances.

    Parameters
    ----------
    instances : Sequence[BenchmarkInstance]
        Instance descriptors to serialize.

    Returns
    -------
    List[Dict[str, Any]]
        Ordered manifest entries.
    """
    return [manifest_entry(instance) for instance in instances]


def manifest_digest(instances: Sequence[BenchmarkInstance]) -> str:
    """Return the canonical digest of a benchmark suite manifest.

    Parameters
    ----------
    instances : Sequence[BenchmarkInstance]
        Instance descriptors to digest.

    Returns
    -------
    str
        Canonical SHA-256 digest of the manifest.
    """
    return canonical_digest(suite_manifest(instances))


def export_instance_json(instance: BenchmarkInstance, path: str | Path) -> Path:
    """Write a frozen instance JSON file for auditability.

    Parameters
    ----------
    instance : BenchmarkInstance
        Instance descriptor to export.
    path : str | Path
        Destination JSON path.

    Returns
    -------
    Path
        The written path.
    """
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "descriptor": manifest_entry(instance),
        "instance": instance.instance.model_dump(mode="json"),
    }
    destination.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return destination
