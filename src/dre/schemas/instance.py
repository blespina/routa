"""Routing instance definitions and schemas."""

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


class Vehicle(BaseModel):
    """Represents a vehicle specification in the routing fleet.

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
    """

    id: int
    capacity: float
    depot_id: int
    max_route_duration: float = 1000.0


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
    """

    instance_id: str
    nodes: Dict[int, Node] = Field(default_factory=dict)
    vehicles: Dict[int, Vehicle] = Field(default_factory=dict)
    locked_arcs: List[Tuple[int, int]] = Field(default_factory=list)
    time_horizon: float = 1000.0
