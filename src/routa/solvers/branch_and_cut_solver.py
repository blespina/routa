"""Concrete Exact Branch-and-Cut MILP solver using Pyomo and HiGHS for D-MDVRPTW."""

import math
import time
from typing import Dict, List, Optional

import pyomo.environ as pyo

from routa.schemas.instance import NodeType, RoutingInstance
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
    SolverConfig,
)
from routa.solvers.base import BaseSolver
from routa.utils.objective import calculate_solution_objective
from routa.utils.preprocessor import (
    calculate_edge_resource_consumption,
    calculate_travel_time,
    compute_big_m_r,
    compute_big_m_t,
    get_feasible_vehicle_arcs,
)
from routa.utils.validator import verify_solution_feasibility


class BranchAndCutSolver(BaseSolver):
    """Exact MILP solver using Pyomo and HiGHS for D-MDVRPTW.

    Implements the rolling-horizon mixed-integer linear programming (MILP) formulation
    with tightened Big-$M$ bounds, valid inequalities, deferral penalties, and
    reassignment churn control.
    """

    def solve(
        self,
        instance: RoutingInstance,
        config: SolverConfig,
        *,
        initial_solution: Optional[RoutingSolution] = None,
    ) -> RoutingSolution:
        """Solve the routing instance using Pyomo and HiGHS.

        Parameters
        ----------
        instance : RoutingInstance
            The routing problem instance.
        config : SolverConfig
            Configuration parameters for the solver.
        initial_solution : RoutingSolution | None, optional
            Optional feasible solution for the same instance used as a
            discrete warm start. Invalid or foreign solutions are ignored.

        Returns
        -------
        RoutingSolution
            The optimal or bounded-gap routing solution.
        """
        start_time = time.time()
        model_build_start = time.perf_counter()

        # 1. Preprocess and get feasible arcs
        feasible_arcs_map = get_feasible_vehicle_arcs(instance)

        # 2. Initialize Pyomo Concrete Model
        model = pyo.ConcreteModel(name="D-MDVRPTW_Exact")

        # Define Sets
        customers = [
            n.id for n in instance.nodes.values()
            if n.node_type == NodeType.CUSTOMER
        ]
        vehicles = list(instance.vehicles.keys())

        model.C = pyo.Set(initialize=customers)
        model.K = pyo.Set(initialize=vehicles)
        model.N = pyo.Set(initialize=list(instance.nodes.keys()))

        # Arc sets per vehicle
        vehicle_arcs_dict = {}
        for k in vehicles:
            vehicle_arcs_dict[k] = feasible_arcs_map.get(k, [])
        
        # Define pyomo indexed sets for arcs
        def arc_init(m):
            for k in m.K:
                for (i, j) in vehicle_arcs_dict[k]:
                    yield (k, i, j)

        model.ArcSet = pyo.Set(dimen=3, initialize=arc_init)

        # Helper dictionaries for incoming/outgoing arcs per vehicle and node
        out_arcs_dict: Dict[int, Dict[int, List[int]]] = {k: {} for k in vehicles}
        in_arcs_dict: Dict[int, Dict[int, List[int]]] = {k: {} for k in vehicles}
        for k, i, j in model.ArcSet:
            out_arcs_dict[k].setdefault(i, []).append(j)
            in_arcs_dict[k].setdefault(j, []).append(i)

        # 3. Define Decision Variables
        # x[k, i, j]: binary arc traversal
        model.x = pyo.Var(model.ArcSet, domain=pyo.Binary, doc="Arc traversal indicator")

        # y[i]: binary stop deferral
        model.y = pyo.Var(model.C, domain=pyo.Binary, doc="Stop deferral indicator")

        # t[i, k]: service start time
        def t_bounds(m, i, k):
            node = instance.nodes[i]
            return (node.time_window[0], min(node.time_window[1], instance.time_horizon))
        model.t = pyo.Var(model.N, model.K, domain=pyo.Reals, bounds=t_bounds, doc="Service start time")

        # r[i, k]: remaining resource upon arrival
        def r_bounds(m, i, k):
            veh = instance.vehicles[k]
            return (veh.resource_min, veh.resource_max)
        model.r = pyo.Var(model.N, model.K, domain=pyo.Reals, bounds=r_bounds, doc="Remaining resource upon arrival")

        # 4. Define Objective Function
        # Z = sum P_i y_i + sum_k sum_{(i,j)} tilde{c}_ijk x_ijk + lambda_reassign sum_i sum_k (1 - bar{z}_ik) z_ik
        # where z_ik = sum_{j in delta^+_k(i)} x_{ijk}
        def objective_rule(m):
            # Deferral penalty
            deferral_cost = sum(
                instance.nodes[i].deferral_penalty * m.y[i]
                for i in m.C
            )

            # Traversal & time operating cost
            traversal_cost = 0.0
            for k, i, j in m.ArcSet:
                node_i = instance.nodes[i]
                node_j = instance.nodes[j]
                veh = instance.vehicles[k]
                t_tr = calculate_travel_time(node_i, node_j)
                c_edge = t_tr  # base edge cost
                tilde_c = c_edge + veh.time_cost_rate * t_tr
                traversal_cost += tilde_c * m.x[k, i, j]

            # Reassignment churn cost
            reassignment_cost = 0.0
            lambda_reassign = instance.reassignment_weight
            if lambda_reassign > 0.0:
                for i in m.C:
                    for k in m.K:
                        # Check if vehicle k is capable for customer i
                        veh = instance.vehicles[k]
                        if instance.nodes[i].demand > veh.capacity:
                            continue
                        # implied z_{ik} = sum_{j in out_arcs} x_{k, i, j}
                        out_j = out_arcs_dict[k].get(i, [])
                        if out_j:
                            z_ik = sum(m.x[k, i, j] for j in out_j)
                            bar_z_ik = 1.0 if instance.prior_assignments.get(i) == k else 0.0
                            reassignment_cost += lambda_reassign * (1.0 - bar_z_ik) * z_ik

            return deferral_cost + traversal_cost + reassignment_cost

        model.obj = pyo.Objective(rule=objective_rule, sense=pyo.minimize)

        # 5. Constraints
        # (1) Coverage constraint: sum_k sum_{j} x_{ijk} + y_i = 1 for all i in C
        def cover_rule(m, i):
            expr = 0.0
            for k in m.K:
                veh = instance.vehicles[k]
                if instance.nodes[i].demand <= veh.capacity:
                    out_j = out_arcs_dict[k].get(i, [])
                    for j in out_j:
                        expr += m.x[k, i, j]
            return expr + m.y[i] == 1.0
        model.cover_constraint = pyo.Constraint(model.C, rule=cover_rule)

        # (2) Mandatory stops: y_i = 0 if is_mandatory
        def mandatory_rule(m, i):
            node = instance.nodes[i]
            if node.is_mandatory:
                return m.y[i] == 0.0
            return pyo.Constraint.Skip
        model.mandatory_constraint = pyo.Constraint(model.C, rule=mandatory_rule)

        # (3) Origin departure & depot return balance
        def origin_departure_rule(m, k):
            veh = instance.vehicles[k]
            o_k = veh.depot_id
            out_j = out_arcs_dict[k].get(o_k, [])
            return sum(m.x[k, o_k, j] for j in out_j) <= 1.0
        model.origin_constraint = pyo.Constraint(model.K, rule=origin_departure_rule)

        def depot_balance_rule(m, k):
            veh = instance.vehicles[k]
            o_k = veh.depot_id
            out_j = out_arcs_dict[k].get(o_k, [])
            in_i = in_arcs_dict[k].get(o_k, [])
            return sum(m.x[k, o_k, j] for j in out_j) == sum(m.x[k, i, o_k] for i in in_i)
        model.depot_balance_constraint = pyo.Constraint(model.K, rule=depot_balance_rule)

        # (4) Flow conservation: sum_{i} x_{ikj} - sum_{nxt_node} x_{jnxt_k} = 0 for all k, j in C
        def flow_conservation_rule(m, k, j):
            in_i = in_arcs_dict[k].get(j, [])
            out_nodes = out_arcs_dict[k].get(j, [])
            lhs = sum(m.x[k, i, j] for i in in_i)
            rhs = sum(m.x[k, j, nxt_node] for nxt_node in out_nodes)
            return lhs == rhs
        
        # Valid vehicle-customer pairs for flow conservation
        flow_set = []
        for k in model.K:
            for j in model.C:
                if j in out_arcs_dict[k] or j in in_arcs_dict[k]:
                    flow_set.append((k, j))
        model.flow_set = pyo.Set(dimen=2, initialize=flow_set)
        model.flow_constraint = pyo.Constraint(model.flow_set, rule=flow_conservation_rule)

        # (5) Availability & Time windows
        def avail_rule(m, k):
            veh = instance.vehicles[k]
            o_k = veh.depot_id
            node_o = instance.nodes[o_k]
            alpha_k = 0.0
            return m.t[o_k, k] >= max(alpha_k, node_o.time_window[0])
        model.avail_constraint = pyo.Constraint(model.K, rule=avail_rule)

        def tw_prop_rule(m, k, i, j):
            if instance.nodes[j].node_type == NodeType.DEPOT:
                return pyo.Constraint.Skip
            node_i = instance.nodes[i]
            node_j = instance.nodes[j]
            t_tr = calculate_travel_time(node_i, node_j)
            M_t = compute_big_m_t(instance, k, i, j, instance.time_horizon)
            return m.t[i, k] + node_i.service_time + t_tr - M_t * (1.0 - m.x[k, i, j]) <= m.t[j, k]
        model.tw_constraint = pyo.Constraint(model.ArcSet, rule=tw_prop_rule)

        # (6) Capacity bounds: sum_i d_i sum_j x_{ijk} <= Q_k
        def capacity_rule(m, k):
            veh = instance.vehicles[k]
            expr = 0.0
            for i in m.C:
                if instance.nodes[i].demand <= veh.capacity:
                    out_j = out_arcs_dict[k].get(i, [])
                    for j in out_j:
                        expr += instance.nodes[i].demand * m.x[k, i, j]
            return expr <= veh.capacity
        model.capacity_constraint = pyo.Constraint(model.K, rule=capacity_rule)

        # (7) Resource initialization & propagation
        def res_init_rule(m, k):
            veh = instance.vehicles[k]
            o_k = veh.depot_id
            return m.r[o_k, k] == veh.resource_max
        model.res_init_constraint = pyo.Constraint(model.K, rule=res_init_rule)

        def res_prop_rule(m, k, i, j):
            if instance.nodes[j].node_type == NodeType.DEPOT:
                return pyo.Constraint.Skip
            node_i = instance.nodes[i]
            node_j = instance.nodes[j]
            veh = instance.vehicles[k]
            t_tr = calculate_travel_time(node_i, node_j)
            gamma = calculate_edge_resource_consumption(node_i, node_j, veh, t_tr)
            M_r = compute_big_m_r(instance, k, i, j)
            return m.r[j, k] - m.r[i, k] + gamma <= M_r * (1.0 - m.x[k, i, j])
        model.res_prop_constraint = pyo.Constraint(model.ArcSet, rule=res_prop_rule)

        # (8) Locked arcs: x_{ijk} = 1 for (k, i, j) in locked
        def locked_rule(m, k, i, j):
            return m.x[k, i, j] == 1.0

        locked_arc_set = []
        for (u, v) in instance.locked_arcs:
            for k in model.K:
                if (k, u, v) in model.ArcSet:
                    locked_arc_set.append((k, u, v))
        model.LockedArcSet = pyo.Set(dimen=3, initialize=locked_arc_set)
        model.locked_constraint = pyo.Constraint(model.LockedArcSet, rule=locked_rule)

        # 4. Optional discrete warm start from a validated feasible solution
        warm_start_active = _is_usable_initial_solution(
            instance, initial_solution
        )
        if warm_start_active:
            _apply_initial_solution(model, instance, initial_solution)

        # 5. HiGHS Solver Integration
        opt = pyo.SolverFactory('highs')
        opt.options['time_limit'] = config.time_limit
        opt.options['mip_rel_gap'] = getattr(config, 'mip_rel_gap', 1e-4)
        if warm_start_active:
            try:
                if hasattr(opt.config, 'warmstart_discrete_vars'):
                    opt.config.warmstart_discrete_vars = True
            except Exception:
                pass

        arc_count = len(model.ArcSet)
        model_build_s = time.perf_counter() - model_build_start

        highs_solve_start = time.perf_counter()
        try:
            results = opt.solve(model, tee=False)
        except Exception:
            highs_solve_s = time.perf_counter() - highs_solve_start
            # Fallback or handle solver execution error
            metrics = SolutionMetrics(
                is_feasible=False,
                computation_time=time.time() - start_time,
            )
            solution = RoutingSolution(
                instance_id=instance.instance_id,
                routes=[],
                metrics=metrics,
                solver_name="BranchAndCutSolver",
            )
            solution.metrics.objective_value = calculate_solution_objective(
                instance, solution
            )
            solution.algorithm_stats = _build_algorithm_stats(
                model_build_s=model_build_s,
                highs_solve_s=highs_solve_s,
                validation_s=0.0,
                warm_start_used=warm_start_active,
                arc_count=arc_count,
                opt=None,
                results=None,
            )
            return solution

        highs_solve_s = time.perf_counter() - highs_solve_start

        # 6. Solution Extraction & Validation
        extraction_start = time.perf_counter()
        routes: List[RouteAssignment] = []
        total_distance = 0.0
        total_travel_time = 0.0
        total_wait_time = 0.0

        for k in vehicles:
            veh = instance.vehicles[k]
            o_k = veh.depot_id
            
            # Trace path from o_k using active x variables
            current_node = o_k
            path = [current_node]
            arrival_times = [pyo.value(model.t[current_node, k])]
            departure_times = [pyo.value(model.t[current_node, k]) + instance.nodes[current_node].service_time]
            
            route_dist = 0.0

            visited_in_route = set([o_k])
            while True:
                next_node = None
                out_j = out_arcs_dict[k].get(current_node, [])
                for j in out_j:
                    if pyo.value(model.x[k, current_node, j]) > 0.5:
                        if j not in visited_in_route or j == o_k:
                            next_node = j
                            break
                if next_node is None:
                    # Try finding any active arc from current_node
                    for j in out_j:
                        if pyo.value(model.x[k, current_node, j]) > 0.5:
                            next_node = j
                            break

                if next_node is None or next_node == o_k:
                    if next_node == o_k:
                        path.append(o_k)
                        arr = pyo.value(model.t[o_k, k])
                        dep = arr
                        arrival_times.append(arr)
                        departure_times.append(dep)
                        node_curr = instance.nodes[current_node]
                        node_next = instance.nodes[o_k]
                        d = calculate_travel_time(node_curr, node_next)
                        route_dist += d
                        total_travel_time += d
                    break

                visited_in_route.add(next_node)
                node_curr = instance.nodes[current_node]
                node_next = instance.nodes[next_node]
                d = calculate_travel_time(node_curr, node_next)
                route_dist += d
                total_travel_time += d

                arr = pyo.value(model.t[next_node, k])
                wait = max(0.0, node_next.time_window[0] - arr)
                total_wait_time += wait
                start_serv = arr + wait
                dep = start_serv + node_next.service_time

                path.append(next_node)
                arrival_times.append(arr)
                departure_times.append(dep)

                current_node = next_node

            if len(path) > 2:  # More than just depot -> depot
                total_distance += route_dist
                routes.append(
                    RouteAssignment(
                        vehicle_id=k,
                        route=path,
                        arrival_times=arrival_times,
                        departure_times=departure_times,
                    )
                )

        computation_time = time.time() - start_time
        metrics = SolutionMetrics(
            total_distance=total_distance,
            total_travel_time=total_travel_time,
            total_wait_time=total_wait_time,
            is_feasible=False,
            computation_time=computation_time,
        )

        solution = RoutingSolution(
            instance_id=instance.instance_id,
            routes=routes,
            metrics=metrics,
            solver_name="BranchAndCutSolver",
        )

        is_feas = verify_solution_feasibility(instance, solution)
        solution.metrics = SolutionMetrics(
            total_distance=total_distance,
            total_travel_time=total_travel_time,
            total_wait_time=total_wait_time,
            is_feasible=is_feas,
            computation_time=computation_time,
            objective_value=calculate_solution_objective(instance, solution),
        )
        validation_s = time.perf_counter() - extraction_start
        solution.algorithm_stats = _build_algorithm_stats(
            model_build_s=model_build_s,
            highs_solve_s=highs_solve_s,
            validation_s=validation_s,
            warm_start_used=warm_start_active,
            arc_count=arc_count,
            opt=opt,
            results=results,
        )

        return solution


def _build_algorithm_stats(
    *,
    model_build_s: float,
    highs_solve_s: float,
    validation_s: float,
    warm_start_used: bool,
    arc_count: int,
    opt: object,
    results: object,
) -> Dict[str, object]:
    """Build solver diagnostic statistics from a HiGHS solve.

    Parameters
    ----------
    model_build_s : float
        Model construction and preprocessing time in seconds.
    highs_solve_s : float
        HiGHS solve wall-clock time in seconds.
    validation_s : float
        Solution extraction and validation time in seconds.
    warm_start_used : bool
        Whether a discrete warm start was applied.
    arc_count : int
        Number of vehicle arcs in the model.
    opt : object
        Pyomo solver instance, or ``None`` on solver failure.
    results : object
        Pyomo solver results, or ``None`` on solver failure.

    Returns
    -------
    Dict[str, object]
        Backward-compatible diagnostic statistics.
    """
    stats: Dict[str, object] = {
        "model_build_s": float(model_build_s),
        "highs_solve_s": float(highs_solve_s),
        "validation_s": float(validation_s),
        "warm_start_used": bool(warm_start_used),
        "arc_count": int(arc_count),
    }

    termination_condition = None
    if results is not None:
        try:
            termination_condition = str(results.solver.termination_condition)
        except Exception:
            termination_condition = None
    if termination_condition is not None:
        stats["termination_condition"] = termination_condition

    info = None
    if opt is not None:
        solver_model = getattr(opt, "_solver_model", None)
        if solver_model is not None:
            try:
                info = solver_model.getInfo()
            except Exception:
                info = None
    if info is not None:
        for attribute, key in (
            ("mip_gap", "mip_gap"),
            ("mip_dual_bound", "mip_dual_bound"),
            ("mip_node_count", "mip_node_count"),
        ):
            try:
                value = getattr(info, attribute)
            except Exception:
                continue
            if value is None:
                continue
            if isinstance(value, float) and not math.isfinite(value):
                continue
            if key == "mip_node_count":
                stats[key] = int(value)
            else:
                stats[key] = float(value)

    if results is not None:
        try:
            lower_bound = results.problem.lower_bound
            upper_bound = results.problem.upper_bound
        except Exception:
            lower_bound = None
            upper_bound = None
        if "mip_dual_bound" not in stats and lower_bound is not None:
            try:
                lower_value = float(lower_bound)
            except (TypeError, ValueError):
                lower_value = None
            if lower_value is not None and math.isfinite(lower_value):
                stats["mip_dual_bound"] = lower_value
        if "mip_gap" not in stats and lower_bound is not None and upper_bound is not None:
            try:
                lower_value = float(lower_bound)
                upper_value = float(upper_bound)
            except (TypeError, ValueError):
                lower_value = None
                upper_value = None
            if (
                lower_value is not None
                and upper_value is not None
                and abs(upper_value) > 1e-12
            ):
                gap = abs(upper_value - lower_value) / abs(upper_value)
                if math.isfinite(gap):
                    stats["mip_gap"] = float(gap)

    return stats


def _is_usable_initial_solution(
    instance: RoutingInstance,
    initial_solution: Optional[RoutingSolution],
) -> bool:
    """Return whether a warm start belongs to the instance and is feasible."""
    if initial_solution is None:
        return False
    if initial_solution.instance_id != instance.instance_id:
        return False
    try:
        return verify_solution_feasibility(instance, initial_solution)
    except Exception:
        return False


def _apply_initial_solution(
    model: pyo.ConcreteModel,
    instance: RoutingInstance,
    initial_solution: RoutingSolution,
) -> None:
    """Seed integer arc and deferral variables from a feasible solution."""
    for k, i, j in model.ArcSet:
        model.x[k, i, j].value = 0.0

    visited_customers = set()
    for route_assignment in initial_solution.routes:
        vehicle_id = route_assignment.vehicle_id
        route = route_assignment.route
        for position in range(len(route) - 1):
            u = route[position]
            v = route[position + 1]
            if (vehicle_id, u, v) in model.ArcSet:
                model.x[vehicle_id, u, v].value = 1.0
        for node_id in route[1:-1]:
            node = instance.nodes.get(node_id)
            if node is not None and node.node_type == NodeType.CUSTOMER:
                visited_customers.add(node_id)

    deferred = set(initial_solution.deferred_customers)
    for customer_id in model.C:
        if customer_id in deferred or customer_id not in visited_customers:
            model.y[customer_id].value = 1.0
        else:
            model.y[customer_id].value = 0.0
