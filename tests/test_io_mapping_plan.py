"""Tests for plan output mapping and round trips."""

import pytest

from routa.io.canonical import canonical_digest
from routa.io.contracts import SchedulePlanDTO
from routa.io.mapping import (
    MappingError,
    plan_to_domain,
    plan_to_dto,
)
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
)


def test_plan_to_dto_preserves_order_and_sorts_unordered_sets(
    domain_solution_factory,
) -> None:
    """Route/stop/time order is preserved; routes and deferrals are sorted."""
    solution = domain_solution_factory(
        routes=[
            RouteAssignment(
                vehicle_id=2,
                route=[0, 2, 1, 0],
                arrival_times=[0.0, 4.0, 9.5, 15.0],
                departure_times=[0.0, 5.0, 10.5, 15.0],
            ),
            RouteAssignment(
                vehicle_id=1,
                route=[0, 3, 0],
                arrival_times=[0.0, 2.0, 6.0],
                departure_times=[0.0, 3.0, 6.0],
            ),
        ],
        deferred_customers=[9, 4, 7],
    )
    plan = plan_to_dto(solution)

    assert isinstance(plan, SchedulePlanDTO)
    assert [route.vehicle_id for route in plan.routes] == [1, 2]
    assert plan.routes[0].stops == (0, 3, 0)
    assert plan.routes[1].stops == (0, 2, 1, 0)
    assert plan.routes[1].arrival_times == (0.0, 4.0, 9.5, 15.0)
    assert plan.routes[1].departure_times == (0.0, 5.0, 10.5, 15.0)
    assert plan.deferred_customers == (4, 7, 9)
    assert plan.plan_id.startswith("sha256:")
    assert plan.plan_id == canonical_digest(
        {
            "simulation_id": plan.simulation_id,
            "routes": [route.canonical_dict() for route in plan.routes],
            "deferred_customers": [4, 7, 9],
        }
    )


def test_runtime_metrics_and_feasibility_flag_are_not_in_plan_identity(
    domain_solution_factory,
) -> None:
    """Plan identity excludes runtime observations and solver diagnostics."""
    first = domain_solution_factory(feasible=True)
    second = domain_solution_factory(feasible=False)
    second.metrics.computation_time = 999.0
    second.algorithm_stats["iterations"] = 1000

    plan_a = plan_to_dto(first)
    plan_b = plan_to_dto(second)
    assert plan_a == plan_b
    assert not hasattr(plan_a, "metrics")
    assert not hasattr(plan_a, "is_feasible")
    assert not hasattr(plan_a, "algorithm_stats")


def test_representable_plan_round_trips_without_losing_meaning(
    domain_solution_factory,
) -> None:
    """DTO-to-domain-to-DTO plan round trip preserves schedule meaning."""
    solution = domain_solution_factory(
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 2, 1, 0],
                arrival_times=[0.0, 4.0, 9.5, 15.0],
                departure_times=[0.0, 5.0, 10.5, 15.0],
            )
        ],
        deferred_customers=[3, 1],
    )
    plan = plan_to_dto(solution)
    domain_plan = plan_to_domain(plan)
    assert isinstance(domain_plan, RoutingSolution)
    assert domain_plan.instance_id == plan.simulation_id
    assert domain_plan.routes[0].route == [0, 2, 1, 0]
    assert domain_plan.routes[0].arrival_times == [0.0, 4.0, 9.5, 15.0]
    assert domain_plan.deferred_customers == [1, 3]
    assert plan_to_dto(domain_plan) == plan


def test_mapping_failures_raise_internal_error_without_partial_plan(
    domain_solution_factory,
) -> None:
    """Unrepresentable domain values fail rather than emitting defaults."""
    non_finite = domain_solution_factory(
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, float("nan"), 2.0],
                departure_times=[0.0, 1.0, 2.0],
            )
        ]
    )
    with pytest.raises(MappingError):
        plan_to_dto(non_finite)

    mismatched = domain_solution_factory(
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 1.0],
                departure_times=[0.0, 1.0, 2.0],
            )
        ]
    )
    with pytest.raises(MappingError):
        plan_to_dto(mismatched)

    duplicate_vehicle = domain_solution_factory(
        routes=[
            RouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 1.0, 2.0],
                departure_times=[0.0, 1.0, 2.0],
            ),
            RouteAssignment(
                vehicle_id=1,
                route=[0, 2, 0],
                arrival_times=[0.0, 3.0, 4.0],
                departure_times=[0.0, 3.0, 4.0],
            ),
        ]
    )
    with pytest.raises(MappingError):
        plan_to_dto(duplicate_vehicle)

    empty_identity = domain_solution_factory(instance_id="")
    with pytest.raises(MappingError):
        plan_to_dto(empty_identity)
