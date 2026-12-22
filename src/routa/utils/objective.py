"""Shared D-MDVRPTW solution objective helpers."""

from dataclasses import dataclass
from typing import Dict, Set

from routa.schemas.instance import NodeType, RoutingInstance
from routa.schemas.solution import RoutingSolution
from routa.utils.preprocessor import calculate_travel_time


@dataclass(frozen=True)
class ObjectiveComponents:
    """Cost components of the D-MDVRPTW objective function.

    Attributes
    ----------
    deferral_cost : float
        Sum of deferral penalties for customers absent from all routes.
    travel_cost : float
        Sum of time-weighted travel arc costs across all routes.
    reassignment_cost : float
        Reassignment churn cost for customers assigned away from their prior
        vehicle.
    """

    deferral_cost: float = 0.0
    travel_cost: float = 0.0
    reassignment_cost: float = 0.0

    @property
    def total(self) -> float:
        """Return the total objective value.

        Returns
        -------
        float
            Sum of all objective cost components.
        """
        return self.deferral_cost + self.travel_cost + self.reassignment_cost

    @property
    def total_cost(self) -> float:
        """Return the total objective value as an alias for ``total``.

        Returns
        -------
        float
            Sum of all objective cost components.
        """
        return self.total


def calculate_objective_components(
    instance: RoutingInstance, solution: RoutingSolution
) -> ObjectiveComponents:
    """Calculate the D-MDVRPTW objective components for a solution.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance defining customers, vehicles, and parameters.
    solution : RoutingSolution
        The solution whose routes are evaluated.

    Returns
    -------
    ObjectiveComponents
        Deferral, travel, and reassignment cost components.
    """
    assigned_customers: Set[int] = set()
    assigned_vehicle: Dict[int, int] = {}
    travel_cost = 0.0

    for route_assignment in solution.routes:
        vehicle = instance.vehicles.get(route_assignment.vehicle_id)
        time_cost_rate = vehicle.time_cost_rate if vehicle is not None else 0.0
        route_nodes = route_assignment.route
        for position in range(len(route_nodes) - 1):
            origin_id = route_nodes[position]
            destination_id = route_nodes[position + 1]
            origin = instance.nodes.get(origin_id)
            destination = instance.nodes.get(destination_id)
            if origin is None or destination is None:
                continue
            distance = calculate_travel_time(origin, destination)
            travel_cost += distance * (1.0 + time_cost_rate)

        for node_id in route_nodes:
            node = instance.nodes.get(node_id)
            if node is None or node.node_type != NodeType.CUSTOMER:
                continue
            assigned_customers.add(node_id)
            assigned_vehicle[node_id] = route_assignment.vehicle_id

    deferral_cost = sum(
        node.deferral_penalty
        for node in instance.nodes.values()
        if node.node_type == NodeType.CUSTOMER
        and node.id not in assigned_customers
    )

    reassignment_cost = 0.0
    if instance.reassignment_weight > 0.0:
        reassigned_count = sum(
            1
            for customer_id in assigned_customers
            if instance.prior_assignments.get(customer_id)
            != assigned_vehicle[customer_id]
        )
        reassignment_cost = instance.reassignment_weight * reassigned_count

    return ObjectiveComponents(
        deferral_cost=float(deferral_cost),
        travel_cost=float(travel_cost),
        reassignment_cost=float(reassignment_cost),
    )


def calculate_solution_objective(
    instance: RoutingInstance, solution: RoutingSolution
) -> float:
    """Calculate the D-MDVRPTW objective value for a routing solution.

    The objective is the sum of customer deferral penalties, time-weighted
    travel arc costs, and reassignment churn costs, matching the MILP
    objective rule.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance defining customers, vehicles, and parameters.
    solution : RoutingSolution
        The solution whose routes are evaluated.

    Returns
    -------
    float
        Total objective value for the solution.
    """
    return calculate_objective_components(instance, solution).total
