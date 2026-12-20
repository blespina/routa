"""Independent solution feasibility validator for routing engine."""

from routa.schemas.instance import NodeType, RoutingInstance
from routa.schemas.solution import RoutingSolution
from routa.utils.preprocessor import (
    calculate_edge_resource_consumption,
    calculate_travel_time,
)

_RESOURCE_TOLERANCE = 1e-9


def verify_solution_feasibility(
    instance: RoutingInstance, solution: RoutingSolution
) -> bool:
    """Verify whether a routing solution satisfies all instance constraints and feasibility rules.

    Checks performed:
    1. Mandatory customer stops coverage (optional customers may be deferred).
    2. Vehicle capacity bounds at every step.
    3. Time window constraints (arrival <= latest time window bound).
    4. Resource endurance bounds (remaining resource never below its minimum).
    5. Locked arcs compliance (all arcs in instance.locked_arcs must be present in routes).

    Parameters
    ----------
    instance : RoutingInstance
        The problem instance containing nodes, vehicles, and constraints.
    solution : RoutingSolution
        The routing solution to evaluate.

    Returns
    -------
    bool
        True if the solution is entirely feasible, False otherwise.
    """
    required_customers = {
        n.id for n in instance.nodes.values()
        if n.node_type == NodeType.CUSTOMER and n.is_mandatory
    }
    visited_customers = set()

    used_arcs = set()

    for route_assignment in solution.routes:
        vehicle_id = route_assignment.vehicle_id
        if vehicle_id not in instance.vehicles:
            return False

        vehicle = instance.vehicles[vehicle_id]
        route = route_assignment.route
        arrival_times = route_assignment.arrival_times
        departure_times = route_assignment.departure_times

        if not route:
            continue

        depot_id = vehicle.depot_id
        if route[0] != depot_id or route[-1] != depot_id:
            return False

        current_load = 0.0
        remaining_resource = vehicle.resource_max

        if len(route) != len(arrival_times) or len(route) != len(departure_times):
            return False

        for i in range(len(route) - 1):
            u = route[i]
            v = route[i + 1]
            used_arcs.add((u, v))

            if u not in instance.nodes or v not in instance.nodes:
                return False

            node_u = instance.nodes[u]
            node_v = instance.nodes[v]

            travel_time = calculate_travel_time(node_u, node_v)
            remaining_resource -= calculate_edge_resource_consumption(
                node_u, node_v, vehicle, travel_time
            )
            if remaining_resource < vehicle.resource_min - _RESOURCE_TOLERANCE:
                return False

            if node_v.node_type == NodeType.CUSTOMER:
                visited_customers.add(v)
                current_load += node_v.demand
                if current_load > vehicle.capacity:
                    return False

            arr_v = arrival_times[i + 1]
            if arr_v > node_v.time_window[1]:
                return False

        if arrival_times[-1] - arrival_times[0] > vehicle.max_route_duration:
            return False

    if not required_customers.issubset(visited_customers):
        return False

    for arc in instance.locked_arcs:
        if arc not in used_arcs:
            return False

    return True
