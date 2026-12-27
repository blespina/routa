"""Routing instance domain models and relational validation."""

from enum import Enum
from typing import Dict, List, Tuple

from pydantic import BaseModel, Field


class NodeType(str, Enum):
    """Enumeration of node types in the routing problem."""

    DEPOT = "depot"
    CUSTOMER = "customer"
    STATION = "station"


class Node(BaseModel):
    """Represents a location (depot, customer, or station) in the routing network.

    Parameters
    ----------
    id : int
        Unique identifier of the node.
    x : float
        X coordinate of the node.
    y : float
        Y coordinate of the node.
    demand : float, optional
        Demand associated with the node (0 for depots/stations).
    time_window : Tuple[float, float], optional
        Time window as (earliest_time, latest_time).
    service_time : float, optional
        Service duration required at the node.
    node_type : NodeType, optional
        Type of the node (depot, customer, station).
    """

    id: int
    x: float
    y: float
    demand: float = 0.0
    time_window: Tuple[float, float] = (0.0, 1000.0)
    service_time: float = 0.0
    node_type: NodeType = NodeType.CUSTOMER
    deferral_penalty: float = 1000.0
    is_mandatory: bool = True


class Vehicle(BaseModel):
    r"""Represents a vehicle specification in the routing fleet.

    Parameters
    ----------
    id : int
        Unique identifier of the vehicle.
    capacity : float
        Maximum load capacity of the vehicle.
    depot_id : int
        ID of the starting/ending depot for the vehicle.
    max_route_duration : float, optional
        Maximum allowable duration for a route assigned to this vehicle.
    resource_min : float, optional
        Minimum resource/endurance level $r^{\min}_k$.
    resource_max : float, optional
        Maximum resource/endurance level $R_k$.
    time_cost_rate : float, optional
        Time-proportional operating cost rate $c^{\text{time}}_k$.
    time_proportional_resource_rate : float, optional
        Time-proportional resource consumption rate $\rho^{\text{time}}_k$.
    """

    id: int
    capacity: float
    depot_id: int
    max_route_duration: float = 1000.0
    resource_min: float = 0.0
    resource_max: float = 1000.0
    time_cost_rate: float = 0.0
    time_proportional_resource_rate: float = 0.0


class RoutingInstance(BaseModel):
    r"""Container for a D-MDVRPTW problem snapshot and parameters.

    Parameters
    ----------
    instance_id : str
        Unique identifier for the routing instance.
    nodes : Dict[int, Node]
        Mapping of node ID to Node object.
    vehicles : Dict[int, Vehicle]
        Mapping of vehicle ID to Vehicle object.
    locked_arcs : List[Tuple[int, int]], optional
        Pre-assigned or locked arcs $\mathcal{L}(\tau)$ that cannot be modified.
    time_horizon : float, optional
        Planning time horizon limit.
    reassignment_weight : float, optional
        Weight $\lambda_{\text{reassign}}$ for reassignment churn cost.
    prior_assignments : Dict[int, int], optional
        Mapping of stop ID to prior vehicle ID ($\bar{z}_{ik}$).
    """

    instance_id: str
    nodes: Dict[int, Node] = Field(default_factory=dict)
    vehicles: Dict[int, Vehicle] = Field(default_factory=dict)
    locked_arcs: List[Tuple[int, int]] = Field(default_factory=list)
    time_horizon: float = 1000.0
    reassignment_weight: float = 0.0
    prior_assignments: Dict[int, int] = Field(default_factory=dict)


class InstanceViolation(str, Enum):
    """Machine-readable categories for relational routing instance failures."""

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


class InstanceValidationError(ValueError):
    """Raised when a routing instance violates a relational invariant.

    Parameters
    ----------
    violation : InstanceViolation
        Machine-readable violation category.
    message : str
        Internal diagnostic message; callers must not expose it publicly.
    """

    def __init__(self, violation: InstanceViolation, message: str) -> None:
        super().__init__(message)
        self.violation = violation


def validate_instance_relations(instance: RoutingInstance) -> None:
    """Validate relational invariants owned by the routing instance domain.

    The checks cover entity key/identifier consistency, depot references, locked
    arc endpoints and conflicts, and prior assignment references. Feasibility
    constraints such as capacity, time windows, and resource endurance belong
    to solvers and the independent validator, not this function.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance to validate in place.

    Raises
    ------
    InstanceValidationError
        If the instance violates a relational invariant.
    """
    for key, node in instance.nodes.items():
        if node.id != key:
            raise InstanceValidationError(
                InstanceViolation.NODE_ID_MISMATCH,
                f"node key {key} does not match node id {node.id}",
            )
    for key, vehicle in instance.vehicles.items():
        if vehicle.id != key:
            raise InstanceValidationError(
                InstanceViolation.VEHICLE_ID_MISMATCH,
                f"vehicle key {key} does not match vehicle id {vehicle.id}",
            )

    for vehicle in instance.vehicles.values():
        depot = instance.nodes.get(vehicle.depot_id)
        if depot is None:
            raise InstanceValidationError(
                InstanceViolation.UNKNOWN_DEPOT,
                f"vehicle {vehicle.id} references unknown depot {vehicle.depot_id}",
            )
        if depot.node_type != NodeType.DEPOT:
            raise InstanceValidationError(
                InstanceViolation.DEPOT_NOT_DEPOT,
                f"vehicle {vehicle.id} depot {vehicle.depot_id} is not a depot node",
            )

    outgoing: Dict[int, int] = {}
    incoming: Dict[int, int] = {}
    for arc in instance.locked_arcs:
        if len(arc) != 2:
            raise InstanceValidationError(
                InstanceViolation.INVALID_LOCK_ENDPOINT,
                f"locked arc {arc!r} is not a pair of node ids",
            )
        source, target = arc[0], arc[1]
        if source not in instance.nodes or target not in instance.nodes:
            raise InstanceValidationError(
                InstanceViolation.INVALID_LOCK_ENDPOINT,
                f"locked arc ({source}, {target}) references an unknown node",
            )
        if source == target:
            raise InstanceValidationError(
                InstanceViolation.LOCK_SELF_LOOP,
                f"locked arc ({source}, {target}) is a self-loop",
            )
        if source in outgoing and outgoing[source] != target:
            raise InstanceValidationError(
                InstanceViolation.LOCK_CONFLICT,
                f"locked arcs branch from node {source}",
            )
        if target in incoming and incoming[target] != source:
            raise InstanceValidationError(
                InstanceViolation.LOCK_CONFLICT,
                f"locked arcs branch into node {target}",
            )
        outgoing[source] = target
        incoming[target] = source

    for stop_id, vehicle_id in instance.prior_assignments.items():
        if stop_id not in instance.nodes:
            raise InstanceValidationError(
                InstanceViolation.DANGLING_PRIOR_ASSIGNMENT,
                f"prior assignment references unknown stop {stop_id}",
            )
        if vehicle_id not in instance.vehicles:
            raise InstanceValidationError(
                InstanceViolation.UNKNOWN_PRIOR_VEHICLE,
                f"prior assignment references unknown vehicle {vehicle_id}",
            )
