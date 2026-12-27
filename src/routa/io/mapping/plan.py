"""Schedule plan DTO output and domain round-trip mapping."""


from pydantic import ValidationError

from routa.io.contracts.plan import (
    RouteDTO,
    SchedulePlanDTO,
    compute_plan_id,
)
from routa.io.mapping.errors import MappingError
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
)


def plan_to_dto(solution: RoutingSolution) -> SchedulePlanDTO:
    """Map an already evaluated routing solution into a schedule plan DTO.

    Solver diagnostics, metrics, feasibility certification, and runtime
    observations are excluded from the plan. Route stop and aligned timing
    array order are preserved; unordered route assignments and deferred
    customers are sorted by stable identifiers.

    Parameters
    ----------
    solution : RoutingSolution
        Evaluated domain routing solution.

    Returns
    -------
    SchedulePlanDTO
        Transport schedule plan with content-addressed identity.

    Raises
    ------
    MappingError
        If any domain value lacks a faithful contract representation.
    """
    vehicle_ids = [route.vehicle_id for route in solution.routes]
    if len(vehicle_ids) != len(set(vehicle_ids)):
        raise MappingError("routing solution contains duplicate vehicle routes")
    if len(solution.deferred_customers) != len(set(solution.deferred_customers)):
        raise MappingError("routing solution contains duplicate deferred stops")

    try:
        routes = tuple(
            RouteDTO(
                vehicle_id=route.vehicle_id,
                stops=tuple(route.route),
                arrival_times=tuple(route.arrival_times),
                departure_times=tuple(route.departure_times),
            )
            for route in sorted(
                solution.routes, key=lambda item: item.vehicle_id
            )
        )
        deferred = tuple(sorted(solution.deferred_customers))
        plan_id = compute_plan_id(solution.instance_id, routes, deferred)
        return SchedulePlanDTO(
            contract_version="1",
            simulation_id=solution.instance_id,
            plan_id=plan_id,
            routes=routes,
            deferred_customers=deferred,
        )
    except (ValidationError, TypeError, ValueError) as exc:
        raise MappingError(
            "routing solution cannot be mapped faithfully to a schedule plan"
        ) from exc


def plan_to_domain(plan: SchedulePlanDTO) -> RoutingSolution:
    """Reconstruct plan-level domain fields from a schedule plan DTO.

    The schedule plan carries only schedule semantics. Evaluation fields such
    as metrics, solver identity, and diagnostics are outside the plan contract
    and are left at neutral domain defaults; this function never certifies
    feasibility.

    Parameters
    ----------
    plan : SchedulePlanDTO
        Validated transport schedule plan.

    Returns
    -------
    RoutingSolution
        Domain solution carrying the plan's routes and deferred stops.
    """
    return RoutingSolution(
        instance_id=plan.simulation_id,
        routes=[
            RouteAssignment(
                vehicle_id=route.vehicle_id,
                route=list(route.stops),
                arrival_times=list(route.arrival_times),
                departure_times=list(route.departure_times),
            )
            for route in plan.routes
        ],
        deferred_customers=list(plan.deferred_customers),
    )
