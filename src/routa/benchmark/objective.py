"""Benchmark objective wrapper: cost breakdown, digests, and gap helpers."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from routa.io.canonical import canonical_digest
from routa.schemas.instance import NodeType, RoutingInstance
from routa.schemas.solution import RoutingSolution
from routa.utils.objective import (
    ObjectiveComponents,
    calculate_objective_components,
    calculate_solution_objective,
)

ObjectiveBreakdown = ObjectiveComponents


def calculate_objective_breakdown(
    instance: RoutingInstance, solution: RoutingSolution
) -> ObjectiveBreakdown:
    """Return the objective cost breakdown for a solution.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance.
    solution : RoutingSolution
        The solution to evaluate.

    Returns
    -------
    ObjectiveBreakdown
        Deferral, travel, and reassignment cost components.
    """
    return calculate_objective_components(instance, solution)


def canonical_solution_payload(solution: RoutingSolution) -> Dict[str, Any]:
    """Build a deterministic, timing-free representation of a solution.

    Parameters
    ----------
    solution : RoutingSolution
        The solution to normalize.

    Returns
    -------
    Dict[str, Any]
        Canonical payload suitable for hashing and serialization.
    """
    routes = [
        {
            "vehicle_id": int(route.vehicle_id),
            "route": [int(node_id) for node_id in route.route],
            "arrival_times": [float(value) for value in route.arrival_times],
            "departure_times": [float(value) for value in route.departure_times],
        }
        for route in solution.routes
    ]
    return {
        "instance_id": solution.instance_id,
        "routes": routes,
        "deferred_customers": sorted(int(customer) for customer in solution.deferred_customers),
    }


def solution_digest(solution: RoutingSolution) -> str:
    """Return a canonical SHA-256 digest of a routing solution.

    Parameters
    ----------
    solution : RoutingSolution
        The solution to digest.

    Returns
    -------
    str
        Canonical digest of the timing-free solution payload.
    """
    return canonical_digest(canonical_solution_payload(solution))


def derive_deferred_customers(
    instance: RoutingInstance, solution: RoutingSolution
) -> List[int]:
    """Derive deferred customer IDs from route coverage.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance.
    solution : RoutingSolution
        The solution whose routes define coverage.

    Returns
    -------
    List[int]
        Sorted IDs of customers absent from every route.
    """
    visited = set()
    for route_assignment in solution.routes:
        for node_id in route_assignment.route:
            node = instance.nodes.get(node_id)
            if node is not None and node.node_type == NodeType.CUSTOMER:
                visited.add(node_id)
    return sorted(
        node.id
        for node in instance.nodes.values()
        if node.node_type == NodeType.CUSTOMER and node.id not in visited
    )


def gap_to_reference_pct(
    objective: Optional[float], reference: Optional[float]
) -> Optional[float]:
    """Compute the percentage gap from an objective to a reference value.

    Parameters
    ----------
    objective : float | None
        Candidate objective value.
    reference : float | None
        Reference (optimal or best-known) objective value.

    Returns
    -------
    float | None
        Percentage gap, or ``None`` when either value is missing or the
        reference is zero.
    """
    if objective is None or reference is None:
        return None
    if abs(reference) <= 1e-12:
        if abs(objective) <= 1e-12:
            return 0.0
        return None
    return 100.0 * (objective - reference) / abs(reference)


def gap_to_optimal_pct(
    objective: Optional[float], optimal_objective: Optional[float]
) -> Optional[float]:
    """Compute the percentage optimality gap.

    Parameters
    ----------
    objective : float | None
        Candidate objective value.
    optimal_objective : float | None
        Proven optimal objective value.

    Returns
    -------
    float | None
        Percentage gap to the proven optimum, if available.
    """
    return gap_to_reference_pct(objective, optimal_objective)


def gap_to_best_pct(
    objective: Optional[float], best_objective: Optional[float]
) -> Optional[float]:
    """Compute the percentage gap to the best feasible objective.

    Parameters
    ----------
    objective : float | None
        Candidate objective value.
    best_objective : float | None
        Best feasible objective value across benchmark variants.

    Returns
    -------
    float | None
        Percentage gap to the best known feasible objective.
    """
    return gap_to_reference_pct(objective, best_objective)


def calculate_benchmark_objective(
    instance: RoutingInstance, solution: RoutingSolution
) -> float:
    """Return the shared objective value for benchmark records.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance.
    solution : RoutingSolution
        The solution to evaluate.

    Returns
    -------
    float
        Total objective value.
    """
    return calculate_solution_objective(instance, solution)
