"""Unit tests for canonical serialization and digests."""

from routa.io.canonical import (
    canonical_digest,
    canonical_json_bytes,
    canonical_json_text,
)
from routa.io.contracts import (
    LockedArcDTO,
    NodeDTO,
    NodeKind,
    PriorAssignmentDTO,
    RouteDTO,
    SchedulePlanDTO,
    TimeWindowDTO,
    compute_plan_id,
)


def test_canonical_output_is_independent_of_dict_and_set_insertion_order() -> None:
    """Mapping and set insertion order do not affect canonical bytes."""
    first = {"z": 1, "a": {"y": 2, "x": 3}}
    second = {"a": {"x": 3, "y": 2}, "z": 1}
    assert canonical_json_text(first) == canonical_json_text(second)
    assert canonical_json_bytes(first) == canonical_json_bytes(second)

    assert canonical_json_text({3, 1, 2}) == canonical_json_text({2, 3, 1})
    assert canonical_json_text({"b": 1.0, "a": "x"}) == '{"a":"x","b":1}'


def test_canonical_digest_is_stable_sha256_identifier() -> None:
    """Canonical digests are stable sha256-prefixed identifiers."""
    first = canonical_digest({"a": 1, "b": [2, 3]})
    second = canonical_digest({"b": [2, 3], "a": 1})
    assert first == second
    assert first.startswith("sha256:")
    assert len(first) == len("sha256:") + 64


def test_reordered_unordered_payload_records_share_canonical_form(
    payload_factory,
) -> None:
    """Reordering unordered input records leaves canonical payload identical."""
    base = payload_factory()
    nodes = (
        NodeDTO(
            id=2,
            x=6.0,
            y=8.0,
            demand=20.0,
            time_window=TimeWindowDTO(earliest=0.0, latest=150.0),
            service_time=1.0,
            node_kind=NodeKind.CUSTOMER,
            deferral_penalty=1000.0,
            is_mandatory=True,
        ),
        NodeDTO(
            id=1,
            x=3.0,
            y=4.0,
            demand=10.0,
            time_window=TimeWindowDTO(earliest=0.0, latest=100.0),
            service_time=1.0,
            node_kind=NodeKind.CUSTOMER,
            deferral_penalty=1000.0,
            is_mandatory=True,
        ),
        base.nodes[0],
    )
    reordered = base.model_copy(
        update={
            "nodes": nodes,
            "locked_arcs": (
                LockedArcDTO(from_node_id=1, to_node_id=2),
                LockedArcDTO(from_node_id=0, to_node_id=1),
            ),
        }
    )
    original = base.model_copy(
        update={
            "nodes": tuple(reversed(nodes)),
            "locked_arcs": (
                LockedArcDTO(from_node_id=0, to_node_id=1),
                LockedArcDTO(from_node_id=1, to_node_id=2),
            ),
            "prior_assignments": (
                PriorAssignmentDTO(stop_id=2, vehicle_id=1),
                PriorAssignmentDTO(stop_id=1, vehicle_id=1),
            ),
        }
    )
    reordered = reordered.model_copy(
        update={
            "prior_assignments": (
                PriorAssignmentDTO(stop_id=1, vehicle_id=1),
                PriorAssignmentDTO(stop_id=2, vehicle_id=1),
            )
        }
    )
    assert canonical_json_text(original) == canonical_json_text(reordered)
    assert canonical_digest(original) == canonical_digest(reordered)


def test_route_stop_and_time_array_ordering_is_preserved(payload_factory) -> None:
    """Route stops and aligned time arrays are never sorted by canonicalization."""
    routes = (
        RouteDTO(
            vehicle_id=1,
            stops=(0, 2, 1, 0),
            arrival_times=(0.0, 12.0, 20.0, 30.0),
            departure_times=(0.0, 13.0, 21.0, 30.0),
        ),
    )
    plan_id = compute_plan_id("sim-1", routes, (2,))
    plan = SchedulePlanDTO(
        contract_version="1",
        simulation_id="sim-1",
        plan_id=plan_id,
        routes=routes,
        deferred_customers=(2,),
    )
    text = canonical_json_text(plan)
    assert '"stops":[0,2,1,0]' in text
    assert '"arrival_times":[0,12,20,30]' in text
    assert '"departure_times":[0,13,21,30]' in text

    reordered_stops = (
        RouteDTO(
            vehicle_id=1,
            stops=(0, 1, 2, 0),
            arrival_times=(0.0, 12.0, 20.0, 30.0),
            departure_times=(0.0, 13.0, 21.0, 30.0),
        ),
    )
    other_id = compute_plan_id("sim-1", reordered_stops, (2,))
    assert other_id != plan_id


def test_plan_routes_and_deferred_sets_are_canonically_ordered(
    payload_factory,
) -> None:
    """Output plan canonical form sorts unordered routes and deferrals."""
    routes = (
        RouteDTO(
            vehicle_id=2,
            stops=(0, 1, 0),
            arrival_times=(0.0, 1.0, 2.0),
            departure_times=(0.0, 1.0, 2.0),
        ),
        RouteDTO(
            vehicle_id=1,
            stops=(0,),
            arrival_times=(0.0,),
            departure_times=(0.0,),
        ),
    )
    routes_sorted = tuple(sorted(routes, key=lambda route: route.vehicle_id))
    plan_id = compute_plan_id("sim-1", routes, (5, 2))
    first = SchedulePlanDTO(
        contract_version="1",
        simulation_id="sim-1",
        plan_id=plan_id,
        routes=routes,
        deferred_customers=(5, 2),
    )
    second = SchedulePlanDTO(
        contract_version="1",
        simulation_id="sim-1",
        plan_id=plan_id,
        routes=routes_sorted,
        deferred_customers=(2, 5),
    )
    assert canonical_json_text(first) == canonical_json_text(second)
    assert '"deferred_customers":[2,5]' in canonical_json_text(first)
    assert canonical_json_text(first).index('"vehicle_id":1') < canonical_json_text(
        first
    ).index('"vehicle_id":2')
