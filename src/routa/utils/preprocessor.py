r"""Pre-processing, infeasible edge filtering, and tightened Big-$M$ calculation for D-MDVRPTW exact solver."""

import math
from typing import Dict, List, Tuple

from routa.schemas.instance import NodeType, RoutingInstance


def calculate_travel_time(node_i, node_j) -> float:
    """Calculate travel time (Euclidean distance) between node_i and node_j."""
    return math.hypot(node_j.x - node_i.x, node_j.y - node_i.y)


def calculate_edge_resource_consumption(
    node_i, node_j, vehicle, travel_time: float
) -> float:
    r"""Calculate total resource expenditure $\gamma_{ijk}$ along edge $(i,j)$ for vehicle $k$."""
    # Base resource consumption can be distance or 0, plus time-proportional rate
    base_res = travel_time
    return base_res + vehicle.time_proportional_resource_rate * travel_time


def compute_big_m_t(
    instance: RoutingInstance, vehicle_id: int, i: int, j: int, t_max: float
) -> float:
    r"""Compute tightened non-relaxing temporal Big-$M$ constant $M^t_{ijk}$.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance.
    vehicle_id : int
        Vehicle ID $k$.
    i : int
        Origin node ID $i$.
    j : int
        Destination node ID $j$.
    t_max : float
        Maximum planning time horizon $T_{\max}$.

    Returns
    -------
    float
        Tightened temporal Big-$M$ value.
    """
    node_i = instance.nodes[i]
    node_j = instance.nodes[j]
    l_bar = min(node_i.time_window[1], t_max)
    s_i = node_i.service_time
    t_tr = calculate_travel_time(node_i, node_j)
    e_j = node_j.time_window[0]

    return max(0.0, l_bar + s_i + t_tr - e_j)


def compute_big_m_r(
    instance: RoutingInstance, vehicle_id: int, i: int, j: int
) -> float:
    """Compute tightened non-relaxing resource Big-$M$ constant $M^r_{ijk}$.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance.
    vehicle_id : int
        Vehicle ID $k$.
    i : int
        Origin node ID $i$.
    j : int
        Destination node ID $j$.

    Returns
    -------
    float
        Tightened resource Big-$M$ value.
    """
    vehicle = instance.vehicles[vehicle_id]
    node_i = instance.nodes[i]
    node_j = instance.nodes[j]
    t_tr = calculate_travel_time(node_i, node_j)
    gamma_ijk = calculate_edge_resource_consumption(node_i, node_j, vehicle, t_tr)

    return max(0.0, (vehicle.resource_max - vehicle.resource_min) + gamma_ijk)


def get_feasible_vehicle_arcs(instance: RoutingInstance) -> Dict[int, List[Tuple[int, int]]]:
    """Filter infeasible edges for each vehicle by time windows, resources, and depot ownership.

    A vehicle may only depart from and return to its own ``vehicle.depot_id``.
    Arcs incident to any other depot are therefore excluded so that the MILP
    cannot form cross-depot routes or disconnected depot-crossing subtours.

    Parameters
    ----------
    instance : RoutingInstance
        The routing problem instance.

    Returns
    -------
    Dict[int, List[Tuple[int, int]]]
        Mapping of vehicle ID to list of feasible directed arcs $(i, j)$.
    """
    feasible_arcs: Dict[int, List[Tuple[int, int]]] = {}
    all_nodes = list(instance.nodes.keys())

    for k, vehicle in instance.vehicles.items():
        edges = []
        alpha_k = 0.0  # earliest availability for vehicle k
        R_k = vehicle.resource_max
        r_min_k = vehicle.resource_min
        own_depot = vehicle.depot_id

        for i in all_nodes:
            node_i = instance.nodes[i]
            if node_i.node_type == NodeType.DEPOT and i != own_depot:
                continue
            for j in all_nodes:
                if i == j:
                    continue
                node_j = instance.nodes[j]
                if node_j.node_type == NodeType.DEPOT and j != own_depot:
                    continue

                # Check capability or demand constraints if applicable
                if node_i.node_type != NodeType.DEPOT and node_i.demand > vehicle.capacity:
                    continue
                if node_j.node_type != NodeType.DEPOT and node_j.demand > vehicle.capacity:
                    continue

                t_tr = calculate_travel_time(node_i, node_j)
                gamma_ijk = calculate_edge_resource_consumption(node_i, node_j, vehicle, t_tr)

                # Infeasible edge elimination criteria:
                # 1. max(alpha_k, e_i) + s_i + t_tr > l_j
                # 2. R_k - gamma_ijk < r_min_k
                earliest_dep_i = max(alpha_k, node_i.time_window[0])
                if earliest_dep_i + node_i.service_time + t_tr > node_j.time_window[1]:
                    continue
                if R_k - gamma_ijk < r_min_k:
                    continue

                edges.append((i, j))
        feasible_arcs[k] = edges

    return feasible_arcs
