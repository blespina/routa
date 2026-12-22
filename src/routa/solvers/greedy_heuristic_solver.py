"""Concrete greedy constructive heuristic solver implementation for D-MDVRPTW."""

import math
import time

from routa.schemas.instance import Node, NodeType, RoutingInstance
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
    SolverConfig,
)
from routa.solvers.base import BaseSolver
from routa.utils.objective import calculate_solution_objective
from routa.utils.validator import verify_solution_feasibility


class GreedyHeuristicSolver(BaseSolver):
    """Concrete greedy constructive heuristic solver for D-MDVRPTW.

    Implements a greedy constructive routing strategy for the Dynamic Multi-Depot
    Vehicle Routing Problem with Time Windows (D-MDVRPTW). The solver iteratively
    assigns unvisited customers to available vehicles while strictly enforcing
    vehicle payload capacities, service time windows, and chronological travel
    time propagation.

    Attributes
    ----------
    None
    """

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Solve the routing instance using a greedy constructive heuristic.

        The solution procedure constructs vehicle routes sequentially using the
        following heuristic principles:

        - Greedy Constructive Routing: Iteratively evaluates unvisited customers
          and appends feasible stops based on spatial proximity and resource constraints.
        - Vehicle Capacity & Resource Management: Enforces vehicle payload limits ($Q_k$)
          such that cumulative customer demands do not exceed vehicle capacity.
        - Time-Window Propagation & Waiting Times: Dynamically propagates arrival times,
          calculates early arrival waiting times, service start times, and departure times
          at each node.
        - Fallback Routing: Generates direct depot-customer-depot round trips for any
          customers left unassigned after vehicle iteration, ensuring complete instance coverage.

        Parameters
        ----------
        instance : RoutingInstance
            The routing problem instance containing nodes, vehicles, and constraints.
        config : SolverConfig
            Configuration parameters for the solver (e.g., iterations, time limit).

        Returns
        -------
        RoutingSolution
            The computed routing solution containing route assignments and evaluation metrics.
        """
        start_time = time.time()

        routes: list[RouteAssignment] = []
        total_distance = 0.0
        total_travel_time = 0.0
        total_wait_time = 0.0

        # Extract customers and depots from the routing instance
        customers = [
            n for n in instance.nodes.values()
            if n.node_type == NodeType.CUSTOMER
        ]
        depots = {
            n.id: n for n in instance.nodes.values()
            if n.node_type == NodeType.DEPOT
        }

        unvisited = set(c.id for c in customers)

        # Iterate over available vehicle resources to build constructive routes
        for vehicle_id, vehicle in instance.vehicles.items():
            if not unvisited:
                break

            depot_id = vehicle.depot_id
            depot = depots.get(
                depot_id, list(depots.values())[0] if depots else None
            )
            if not depot:
                continue

            current_node = depot.id
            current_load = 0.0
            current_time = depot.time_window[0]

            route_nodes = [current_node]
            arrival_times = [current_time]
            departure_times = [current_time]

            route_distance = 0.0

            assigned_this_vehicle = []
            # Evaluate unvisited customer nodes for greedy insertion feasibility
            for cust_id in list(unvisited):
                cust = instance.nodes[cust_id]
                # Check vehicle payload capacity constraint
                if current_load + cust.demand <= vehicle.capacity:
                    prev_node = instance.nodes[current_node]
                    dist = math.hypot(
                        cust.x - prev_node.x, cust.y - prev_node.y
                    )

                    # Propagate arrival time and check time window feasibility
                    arrival = current_time + dist
                    if arrival <= cust.time_window[1]:
                        # Calculate waiting time for early arrival and subsequent service timing
                        wait = max(0.0, cust.time_window[0] - arrival)
                        start_service = arrival + wait
                        departure = start_service + cust.service_time

                        route_distance += dist
                        total_travel_time += dist
                        total_wait_time += wait

                        route_nodes.append(cust_id)
                        arrival_times.append(arrival)
                        departure_times.append(departure)

                        current_load += cust.demand
                        current_time = departure
                        current_node = cust_id
                        assigned_this_vehicle.append(cust_id)

            # Remove successfully assigned customers from the unvisited pool
            for cid in assigned_this_vehicle:
                unvisited.remove(cid)

            # Finalize route return arc back to the vehicle originating depot
            prev_node = instance.nodes[current_node]
            return_dist = math.hypot(
                depot.x - prev_node.x, depot.y - prev_node.y
            )
            return_arrival = current_time + return_dist

            route_distance += return_dist
            total_travel_time += return_dist

            route_nodes.append(depot.id)
            arrival_times.append(return_arrival)
            departure_times.append(return_arrival)

            total_distance += route_distance

            routes.append(
                RouteAssignment(
                    vehicle_id=vehicle_id,
                    route=route_nodes,
                    arrival_times=arrival_times,
                    departure_times=departure_times,
                )
            )

        # Apply fallback direct routing for any remaining unassigned customers
        for cust_id in unvisited:
            cust = instance.nodes[cust_id]
            depot_id = list(depots.keys())[0] if depots else 0
            depot = depots.get(depot_id, Node(id=depot_id, x=0.0, y=0.0))
            dist = math.hypot(cust.x - depot.x, cust.y - depot.y)
            fallback_vehicle = (
                list(instance.vehicles.keys())[0]
                if instance.vehicles else 1
            )
            routes.append(
                RouteAssignment(
                    vehicle_id=fallback_vehicle,
                    route=[depot_id, cust_id, depot_id],
                    arrival_times=[0.0, dist, dist * 2],
                    departure_times=[0.0, dist, dist * 2],
                )
            )
            total_distance += dist * 2
            total_travel_time += dist * 2

        # Accumulate solution metrics and computation timing
        metrics = SolutionMetrics(
            total_distance=total_distance,
            total_travel_time=total_travel_time,
            total_wait_time=total_wait_time,
            is_feasible=False,
            computation_time=time.time() - start_time,
        )

        solution = RoutingSolution(
            instance_id=instance.instance_id,
            routes=routes,
            metrics=metrics,
            solver_name="GreedyHeuristicSolver",
        )

        # Perform independent solution feasibility validation
        is_feas = verify_solution_feasibility(instance, solution)
        solution.metrics = SolutionMetrics(
            total_distance=metrics.total_distance,
            total_travel_time=metrics.total_travel_time,
            total_wait_time=metrics.total_wait_time,
            is_feasible=is_feas,
            computation_time=metrics.computation_time,
            objective_value=calculate_solution_objective(instance, solution),
        )

        return solution
