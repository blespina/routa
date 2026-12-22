"""Tests for local scenario.json loading and validation."""

import json

import pytest
from pydantic import ValidationError

from routa.sim.scenario import Scenario, load_scenario, parse_scenario


def _scenario_data(payload_factory, **overrides):
    """Build raw scenario JSON data from a valid payload fixture."""
    data = {
        "scenario_version": "1",
        "run_id": "demo-001",
        "payload": payload_factory().model_dump(mode="json"),
        "epochs": [0.0, 30.0],
    }
    data.update(overrides)
    return data


def test_required_and_optional_scenario_fields(payload_factory) -> None:
    """Required fields validate and optional placeholders have defaults."""
    data = _scenario_data(payload_factory)
    scenario = Scenario.model_validate_json(json.dumps(data))
    assert scenario.scenario_version == "1"
    assert scenario.run_id == "demo-001"
    assert scenario.epochs == (0.0, 30.0)
    assert scenario.events == ()
    assert scenario.events_file is None

    minimal = _scenario_data(payload_factory)
    del minimal["epochs"]
    defaulted = Scenario.model_validate_json(json.dumps(minimal))
    assert defaulted.epochs == (0.0,)

    for field in ("scenario_version", "run_id", "payload"):
        missing = _scenario_data(payload_factory)
        del missing[field]
        with pytest.raises(ValidationError):
            Scenario.model_validate_json(json.dumps(missing))


def test_strict_unknown_field_rejection(payload_factory) -> None:
    """Unknown top-level scenario fields are rejected."""
    data = _scenario_data(payload_factory, solver="alns")
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))

    data = _scenario_data(payload_factory, state="anything")
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))


@pytest.mark.parametrize("version", ["2", 1, None, "01"])
def test_scenario_version_validation(payload_factory, version) -> None:
    """Only supported scenario version string is accepted."""
    data = _scenario_data(payload_factory, scenario_version=version)
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))


@pytest.mark.parametrize(
    "run_id",
    ["", "a/b", "a\\b", "..", ".hidden", "has space", "run:1"],
)
def test_run_id_must_be_non_empty_and_filesystem_safe(
    payload_factory, run_id
) -> None:
    """Unsafe or empty run identifiers are rejected."""
    data = _scenario_data(payload_factory, run_id=run_id)
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))


@pytest.mark.parametrize(
    "epochs",
    [
        [],
        [-1.0],
        [0.0, 0.0],
        [30.0, 0.0],
        [0.0, -5.0],
    ],
)
def test_epoch_validation(payload_factory, epochs) -> None:
    """Epochs must be non-empty, non-negative, and strictly ascending."""
    data = _scenario_data(payload_factory, epochs=epochs)
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))


def test_non_finite_epoch_is_rejected(payload_factory) -> None:
    """Non-finite numbers are rejected by strict local validation."""
    data = _scenario_data(payload_factory)
    data["epochs"] = [0.0, float("inf")]
    with pytest.raises(ValidationError):
        Scenario.model_validate(data)


def test_payload_is_strictly_validated(payload_factory) -> None:
    """Nested payload validation is strict and rejects unknown fields."""
    data = _scenario_data(payload_factory)
    data["payload"]["unexpected"] = True
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))

    data = _scenario_data(payload_factory)
    del data["payload"]["simulation_id"]
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))

    data = _scenario_data(payload_factory)
    data["payload"]["time_horizon"] = "200.0"
    with pytest.raises(ValidationError):
        Scenario.model_validate_json(json.dumps(data))


def test_event_placeholders_are_preserved_without_side_effects(
    payload_factory, tmp_path
) -> None:
    """Events and events_file are opaque placeholders and never loaded."""
    events_file = tmp_path / "events.jsonl"
    events = [{"kind": "future-event", "payload": {"x": 1}}, "opaque"]
    data = _scenario_data(
        payload_factory, events=events, events_file=str(events_file)
    )

    scenario = parse_scenario(json.dumps(data))

    assert list(scenario.events) == events
    assert scenario.events_file == str(events_file)
    assert not events_file.exists()


def test_load_scenario_reads_file(payload_factory, tmp_path) -> None:
    """load_scenario parses a scenario file without touching events_file."""
    events_file = tmp_path / "events.jsonl"
    scenario_path = tmp_path / "scenario.json"
    data = _scenario_data(
        payload_factory, events=[], events_file=str(events_file)
    )
    scenario_path.write_text(json.dumps(data), encoding="utf-8")

    scenario = load_scenario(scenario_path)

    assert scenario.run_id == "demo-001"
    assert scenario.events_file == str(events_file)
    assert not events_file.exists()
