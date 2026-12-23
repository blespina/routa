"""Contract-owned relational validation for simulation payload DTOs."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Dict, List, Tuple

from routa.io.contracts.enums import NodeKind
from routa.io.contracts.snapshot import SimulationPayloadDTO


class PayloadViolation(str, Enum):
    """Machine-readable categories for relational payload failures."""

    DUPLICATE_NODE_ID = "duplicate_node_id"
    DUPLICATE_VEHICLE_ID = "duplicate_vehicle_id"
    DUPLICATE_PRIOR_ASSIGNMENT = "duplicate_prior_assignment"
    NODE_ID_MISMATCH = "node_id_mismatch"
    VEHICLE_ID_MISMATCH = "vehicle_id_mismatch"
    UNKNOWN_DEPOT = "unknown_depot"
    DEPOT_NOT_DEPOT = "depot_not_depot"
    INVALID_LOCK_ENDPOINT = "invalid_lock_endpoint"
    LOCK_SELF_LOOP = "lock_self_loop"
    LOCK_CONFLICT = "lock_conflict"
    DANGLING_PRIOR_ASSIGNMENT = "dangling_prior_assignment"
    UNKNOWN_PRIOR_VEHICLE = "unknown_prior_vehicle"


@dataclass(frozen=True)
class PayloadRelationIssue:
    """One typed relational issue with a dotted document path.

    Parameters
    ----------
    violation : PayloadViolation
        Machine-readable violation category.
    path : str
        Dotted payload path where the issue was observed.
    message : str
        Human-readable diagnostic message without raw input excerpts.
    """

    violation: PayloadViolation
    path: str
    message: str


def validate_payload_relations(
    payload: SimulationPayloadDTO,
) -> Tuple[PayloadRelationIssue, ...]:
    """Validate relational invariants owned by the payload contract.

    The checks cover duplicate record identifiers, depot references, locked
    arc endpoints and conflicts, and prior assignment references. Feasibility
    constraints such as capacity, time windows, and resource endurance remain
    solver or domain concerns.

    Parameters
    ----------
    payload : SimulationPayloadDTO
        Validated transport payload to inspect.

    Returns
    -------
    tuple[PayloadRelationIssue, ...]
        Typed issues in deterministic record and field order.
    """
    issues: List[PayloadRelationIssue] = []

    seen_nodes = set()
    for node in payload.nodes:
        if node.id in seen_nodes:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.DUPLICATE_NODE_ID,
                    path="payload.nodes",
                    message=f"Duplicate node identifier: {node.id}.",
                )
            )
        seen_nodes.add(node.id)

    seen_vehicles = set()
    for vehicle in payload.vehicles:
        if vehicle.id in seen_vehicles:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.DUPLICATE_VEHICLE_ID,
                    path="payload.vehicles",
                    message=f"Duplicate vehicle identifier: {vehicle.id}.",
                )
            )
        seen_vehicles.add(vehicle.id)

    seen_prior_stops = set()
    for prior in payload.prior_assignments:
        if prior.stop_id in seen_prior_stops:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.DUPLICATE_PRIOR_ASSIGNMENT,
                    path="payload.prior_assignments",
                    message=(
                        "Duplicate prior assignment for stop "
                        f"{prior.stop_id}."
                    ),
                )
            )
        seen_prior_stops.add(prior.stop_id)

    nodes_by_id = {node.id: node for node in payload.nodes}
    vehicles_by_id = {vehicle.id: vehicle for vehicle in payload.vehicles}

    for vehicle in payload.vehicles:
        depot = nodes_by_id.get(vehicle.depot_id)
        if depot is None:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.UNKNOWN_DEPOT,
                    path="payload.vehicles",
                    message=(
                        f"Vehicle {vehicle.id} references unknown depot "
                        f"{vehicle.depot_id}."
                    ),
                )
            )
        elif depot.node_kind is not NodeKind.DEPOT:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.DEPOT_NOT_DEPOT,
                    path="payload.vehicles",
                    message=(
                        f"Vehicle {vehicle.id} depot {vehicle.depot_id} is "
                        "not a depot node."
                    ),
                )
            )

    outgoing: Dict[int, int] = {}
    incoming: Dict[int, int] = {}
    for arc in payload.locked_arcs:
        source, target = arc.from_node_id, arc.to_node_id
        if source not in nodes_by_id or target not in nodes_by_id:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.INVALID_LOCK_ENDPOINT,
                    path="payload.locked_arcs",
                    message=(
                        f"Locked arc ({source}, {target}) references an "
                        "unknown node."
                    ),
                )
            )
            continue
        if source == target:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.LOCK_SELF_LOOP,
                    path="payload.locked_arcs",
                    message=f"Locked arc ({source}, {target}) is a self-loop.",
                )
            )
            continue
        if source in outgoing and outgoing[source] != target:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.LOCK_CONFLICT,
                    path="payload.locked_arcs",
                    message=f"Locked arcs branch from node {source}.",
                )
            )
            continue
        if target in incoming and incoming[target] != source:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.LOCK_CONFLICT,
                    path="payload.locked_arcs",
                    message=f"Locked arcs branch into node {target}.",
                )
            )
            continue
        outgoing[source] = target
        incoming[target] = source

    for prior in payload.prior_assignments:
        if prior.stop_id not in nodes_by_id:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.DANGLING_PRIOR_ASSIGNMENT,
                    path="payload.prior_assignments",
                    message=(
                        "Prior assignment references unknown stop "
                        f"{prior.stop_id}."
                    ),
                )
            )
        if prior.vehicle_id not in vehicles_by_id:
            issues.append(
                PayloadRelationIssue(
                    violation=PayloadViolation.UNKNOWN_PRIOR_VEHICLE,
                    path="payload.prior_assignments",
                    message=(
                        "Prior assignment references unknown vehicle "
                        f"{prior.vehicle_id}."
                    ),
                )
            )

    return tuple(issues)


__all__ = [
    "PayloadRelationIssue",
    "PayloadViolation",
    "validate_payload_relations",
]
