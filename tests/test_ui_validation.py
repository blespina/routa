"""Tests for the strict scenario validation pipeline."""

import copy
import json
from typing import Any

from routa.sim.scenario import Scenario
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT
from routa.ui.validation import (
    ScenarioValidationResult,
    validate_scenario_dict,
    validate_scenario_text,
)


def _set_path(document: dict, dotted: str, value: Any) -> None:
    """Set a value at a dotted path like ``payload.nodes.0.x``."""
    parts = dotted.split(".")
    target: Any = document
    for part in parts[:-1]:
        if isinstance(target, list):
            target = target[int(part)]
        else:
            target = target[part]
    last = parts[-1]
    if isinstance(target, list):
        target[int(last)] = value
    else:
        target[last] = value


def _mutated(**overrides: Any) -> dict:
    """Return a deep copy of the default scenario with overrides applied."""
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    for key, value in overrides.items():
        _set_path(document, key, value)
    return document


def test_valid_minimal_scenario_dict() -> None:
    """The default scenario dict passes the strict pipeline."""
    result = validate_scenario_dict(DEFAULT_SCENARIO_DICT)
    assert isinstance(result, ScenarioValidationResult)
    assert result.valid
    assert isinstance(result.scenario, Scenario)
    assert result.issues == ()


def test_valid_minimal_scenario_text() -> None:
    """A scenario JSON text passes the strict pipeline."""
    text = json.dumps(DEFAULT_SCENARIO_DICT)
    result = validate_scenario_text(text)
    assert result.valid
    assert result.scenario is not None
    assert result.issues == ()


def test_malformed_json_reports_line_and_column() -> None:
    """Malformed JSON maps the JSON error to line and column."""
    result = validate_scenario_text('{"scenario_version": "1",')
    assert not result.valid
    assert result.scenario is None
    assert len(result.issues) == 1
    issue = result.issues[0]
    assert issue.path == "<json>"
    assert issue.line == 1
    assert issue.column is not None


def test_non_object_scenario_document() -> None:
    """A non-object document is rejected."""
    result = validate_scenario_dict([1, 2, 3])
    assert not result.valid
    assert result.scenario is None
    assert len(result.issues) == 1
    assert result.issues[0].path == "<root>"


def test_strict_unknown_top_level_field() -> None:
    """Unknown top-level scenario fields are rejected with a dotted path."""
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    document["unexpected"] = 1
    result = validate_scenario_dict(document)
    assert not result.valid
    assert result.scenario is None
    paths = [issue.path for issue in result.issues]
    assert "unexpected" in paths


def test_unsafe_run_id() -> None:
    """An unsafe run_id is rejected with path ``run_id``."""
    result = validate_scenario_dict(_mutated(run_id="../evil"))
    assert not result.valid
    assert result.scenario is None
    paths = [issue.path for issue in result.issues]
    assert "run_id" in paths


def test_bad_epochs_not_ascending() -> None:
    """Non-ascending epochs are rejected with path ``epochs``."""
    result = validate_scenario_dict(_mutated(epochs=[1.0, 1.0]))
    assert not result.valid
    assert result.scenario is None
    paths = [issue.path for issue in result.issues]
    assert "epochs" in paths


def test_nested_dotted_path_for_wrong_field_type() -> None:
    """A wrong node x type maps to ``payload.nodes.0.x``."""
    result = validate_scenario_dict(_mutated(**{"payload.nodes.0.x": "abc"}))
    assert not result.valid
    paths = [issue.path for issue in result.issues]
    assert "payload.nodes.0.x" in paths


def test_nested_dotted_path_for_invalid_time_window() -> None:
    """An invalid time window maps to its model path."""
    result = validate_scenario_dict(
        _mutated(**{"payload.nodes.0.time_window.earliest": 300.0})
    )
    assert not result.valid
    paths = [issue.path for issue in result.issues]
    assert "payload.nodes.0.time_window" in paths


def test_relational_duplicate_node_id() -> None:
    """Duplicate node identifiers are rejected by the relational layer."""
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    document["payload"]["nodes"].append(copy.deepcopy(document["payload"]["nodes"][0]))
    result = validate_scenario_dict(document)
    assert not result.valid
    assert result.scenario is not None
    paths = [issue.path for issue in result.issues]
    assert "payload.nodes" in paths


def test_relational_dangling_prior_assignment() -> None:
    """A prior assignment pointing at an unknown stop is rejected."""
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    document["payload"]["prior_assignments"] = [{"stop_id": 99, "vehicle_id": 1}]
    result = validate_scenario_dict(document)
    assert not result.valid
    paths = [issue.path for issue in result.issues]
    assert "payload.prior_assignments" in paths


def test_relational_unknown_depot() -> None:
    """A vehicle referencing an unknown depot is rejected."""
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    document["payload"]["vehicles"][0]["depot_id"] = 99
    result = validate_scenario_dict(document)
    assert not result.valid
    paths = [issue.path for issue in result.issues]
    assert "payload.vehicles" in paths
