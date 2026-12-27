"""Tests for headless form state helpers and Form <-> JSON round-trips."""

import json

import pytest

from routa.ui.form_state import (
    add_record,
    form_to_json,
    get_field,
    json_to_form,
    parse_epochs_text,
    parse_parameter_value_text,
    remove_record,
    set_field,
)
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT
from routa.ui.validation import validate_scenario_dict


def test_default_scenario_dict_is_valid() -> None:
    """The default scenario document passes the strict validation."""
    result = validate_scenario_dict(DEFAULT_SCENARIO_DICT)
    assert result.valid


def test_get_and_set_nested_field() -> None:
    """Nested get/set round-trips through dotted paths."""
    document = json.loads(json.dumps(DEFAULT_SCENARIO_DICT))
    assert get_field(document, "payload.nodes.0.x") == 0.0
    set_field(document, "payload.nodes.0.x", 5.0)
    assert get_field(document, "payload.nodes.0.x") == 5.0
    set_field(document, "payload.nodes.0.demand", 3.0)
    assert get_field(document, "payload.nodes.0.demand") == 3.0
    set_field(document, "run_id", "edited")
    assert get_field(document, "run_id") == "edited"


def test_add_and_remove_record() -> None:
    """Records can be appended and removed from list paths."""
    document = json.loads(json.dumps(DEFAULT_SCENARIO_DICT))
    record = {
        "id": 3,
        "x": 1.0,
        "y": 1.0,
        "demand": 0.0,
        "time_window": {"earliest": 0.0, "latest": 10.0},
        "service_time": 0.0,
        "node_kind": "customer",
        "deferral_penalty": 0.0,
        "is_mandatory": False,
    }
    index = add_record(document, "payload.nodes", record)
    assert index == len(document["payload"]["nodes"]) - 1
    assert get_field(document, f"payload.nodes.{index}.id") == 3
    remove_record(document, "payload.nodes", index)
    assert len(document["payload"]["nodes"]) == 3


def test_parse_epochs_text() -> None:
    """Epoch text parses into a float tuple."""
    assert parse_epochs_text("0.0, 5.0, 10.0") == (0.0, 5.0, 10.0)
    assert parse_epochs_text("0.0") == (0.0,)
    with pytest.raises(ValueError):
        parse_epochs_text("")
    with pytest.raises(ValueError):
        parse_epochs_text("0.0, abc")


def test_parse_parameter_value_text() -> None:
    """Parameter values parse as JSON-typed expressions or plain strings."""
    assert parse_parameter_value_text("null") is None
    assert parse_parameter_value_text("true") is True
    assert parse_parameter_value_text("false") is False
    assert parse_parameter_value_text("3") == 3
    assert parse_parameter_value_text("2.5") == 2.5
    assert parse_parameter_value_text('"abc"') == "abc"
    assert parse_parameter_value_text("abc") == "abc"
    assert parse_parameter_value_text("[1, 2]") == [1, 2]
    with pytest.raises(ValueError):
        parse_parameter_value_text("")


def test_form_to_json_and_json_to_form_round_trip() -> None:
    """Form serialization and parsing round-trip the document."""
    text = form_to_json(DEFAULT_SCENARIO_DICT)
    parsed = json_to_form(text)
    assert parsed == DEFAULT_SCENARIO_DICT
    assert json.loads(text) == DEFAULT_SCENARIO_DICT
