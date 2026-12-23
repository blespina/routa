"""Tests for typed DTO fields replacing untyped Any containers."""

import json

import pytest
from pydantic import ValidationError

from routa.io.contracts import (
    InjectEventPayload,
    Scenario,
)
from routa.schemas.solution import (
    RoutingSolution,
    SolverConfig,
)


def test_solver_config_algorithm_params_are_typed_and_finite() -> None:
    """Algorithm parameters accept typed scalars/arrays and reject bad data."""
    config = SolverConfig(
        algorithm_params={
            "limit": 2,
            "flag": True,
            "weights": (1, 2.5),
            "label": "value",
        }
    )
    assert config.algorithm_params["weights"] == (1, 2.5)

    with pytest.raises(ValidationError):
        SolverConfig(algorithm_params={"bad": float("nan")})
    with pytest.raises(ValidationError):
        SolverConfig(algorithm_params={"bad": {"nested": 1}})  # type: ignore[arg-type]


def test_routing_solution_algorithm_stats_are_typed_and_finite() -> None:
    """Solution diagnostics accept typed primitives and reject non-finite data."""
    solution = RoutingSolution(
        instance_id="typed-stats",
        algorithm_stats={"iterations": 3, "termination": "optimal"},
    )
    assert solution.algorithm_stats["iterations"] == 3

    with pytest.raises(ValidationError):
        RoutingSolution(
            instance_id="bad-stats",
            algorithm_stats={"gap": float("inf")},
        )
    with pytest.raises(ValidationError):
        RoutingSolution(
            instance_id="bad-tree",
            algorithm_stats={"nested": {"bad": object()}},
        )


def test_event_payload_event_values_are_restricted_primitives() -> None:
    """Inject-event bodies allow finite scalar/array values only."""
    payload = InjectEventPayload.model_validate_json(
        json.dumps(
            {
                "simulation_id": "sim-1",
                "event_kind": "new_order",
                "event": {
                    "at": 1.0,
                    "tags": ["a", 2],
                    "flag": True,
                    "none": None,
                },
            }
        )
    )
    assert payload.event["tags"] == ("a", 2)

    with pytest.raises(ValidationError):
        InjectEventPayload.model_validate_json(
            json.dumps(
                {
                    "simulation_id": "sim-1",
                    "event_kind": "new_order",
                    "event": {"nested": {"not": "allowed"}},
                }
            )
        )
    with pytest.raises(ValidationError):
        InjectEventPayload.model_validate_json(
            '{"simulation_id":"sim-1","event_kind":"new_order",'
            '"event":{"bad":NaN}}'
        )


def test_scenario_events_are_typed_and_finite(payload_factory) -> None:
    """Scenario event placeholders accept JSON-like trees with finite numbers."""
    base = {
        "scenario_version": "1",
        "run_id": "demo-1",
        "payload": payload_factory().model_dump(mode="json"),
        "events": [{"kind": "future", "values": [1, 2.5]}],
    }
    scenario = Scenario.model_validate_json(json.dumps(base))
    assert scenario.events == ({"kind": "future", "values": [1, 2.5]},)

    for bad in (float("nan"), float("inf")):
        bad_document = dict(base)
        bad_document["events"] = [bad]
        with pytest.raises(ValidationError):
            Scenario.model_validate_json(json.dumps(bad_document))
