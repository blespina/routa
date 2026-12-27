"""Unit tests for server validation errors and published mapping."""

import json

import pytest
from pydantic import ValidationError as PydanticValidationError

from routa.io.contracts import ErrorCode, PublicErrorDTO, error_category_for_code
from routa.io.mapping import public_error
from routa.server.errors import (
    ServerErrorCode,
    ValidationErrorDTO,
    make_validation_error,
    server_error_message,
    to_public_error,
    validation_error_from_pydantic,
)
from routa.server.protocol import ClientEnvelope

EXPECTED_PUBLISHED = {
    ServerErrorCode.MALFORMED_JSON: ErrorCode.MALFORMED_JSON,
    ServerErrorCode.SCHEMA_VIOLATION: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.INTERNAL_ERROR: ErrorCode.INTERNAL_ERROR,
    ServerErrorCode.UNSUPPORTED_SCHEMA_VERSION: (
        ErrorCode.UNSUPPORTED_CONTRACT_VERSION
    ),
    ServerErrorCode.HANDSHAKE_REQUIRED: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.UNEXPECTED_HANDSHAKE: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.UNSUPPORTED_COMMAND: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.UNSUPPORTED_EVENT: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.SIMULATION_ALREADY_RUNNING: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.SIMULATION_NOT_RUNNING: ErrorCode.SCHEMA_VIOLATION,
    ServerErrorCode.SIMULATION_ID_MISMATCH: ErrorCode.SCHEMA_VIOLATION,
}


def test_every_local_code_maps_to_published_public_error() -> None:
    """Every ServerErrorCode maps to a valid published PublicErrorDTO."""
    assert set(EXPECTED_PUBLISHED) == set(ServerErrorCode)
    for local_code in ServerErrorCode:
        expected = EXPECTED_PUBLISHED[local_code]
        error = make_validation_error(local_code, path="payload.nodes.0")
        published = error.to_public_error()
        assert published.code is expected
        assert published.category is error_category_for_code(expected)
        assert published.message == public_error(expected).message
        assert published == to_public_error(error)
        assert error.message == server_error_message(local_code)

        payload = published.model_dump(mode="json")
        validated = PublicErrorDTO.model_validate_json(json.dumps(payload))
        assert validated == published

        canonical = ValidationErrorDTO.model_validate_json(
            json.dumps(error.model_dump(mode="json"))
        )
        assert canonical == error


def test_static_messages_do_not_leak_details(payload_factory) -> None:
    """Messages and paths stay static and never include raw input excerpts."""
    payload_data = payload_factory().model_dump(mode="json")
    payload_data["nodes"][1]["demand"] = "SECRET_INPUT_DETAIL"
    raw = json.dumps(
        {
            "schema_version": "1",
            "message_id": "msg-1",
            "correlation_id": None,
            "sequence": 0,
            "kind": "start_simulation",
            "payload": {"payload": payload_data, "epochs": [0.0]},
        }
    )
    with pytest.raises(PydanticValidationError) as captured:
        ClientEnvelope.model_validate_json(raw)
    error = validation_error_from_pydantic(captured.value)
    assert error.code is ServerErrorCode.SCHEMA_VIOLATION
    assert error.path == "payload.nodes.1.demand"
    assert error.message == server_error_message(ServerErrorCode.SCHEMA_VIOLATION)
    assert "SECRET_INPUT_DETAIL" not in error.message
    assert "SECRET_INPUT_DETAIL" not in error.path
    published = error.to_public_error()
    assert "SECRET_INPUT_DETAIL" not in published.message
    assert published.model_dump(mode="json") == {
        "category": "malformed_message",
        "code": "schema_violation",
        "message": "The message failed structural validation.",
    }


def test_malformed_and_version_error_paths_are_null() -> None:
    """Malformed JSON and version errors carry no arbitrary detail path."""
    malformed = make_validation_error(ServerErrorCode.MALFORMED_JSON)
    assert malformed.path is None
    assert malformed.to_public_error().code is ErrorCode.MALFORMED_JSON

    version = make_validation_error(
        ServerErrorCode.UNSUPPORTED_SCHEMA_VERSION
    )
    assert version.path is None
    assert (
        version.to_public_error().code
        is ErrorCode.UNSUPPORTED_CONTRACT_VERSION
    )


def test_pydantic_error_without_details_produces_safe_default() -> None:
    """Empty Pydantic error detail lists still produce a static error."""
    exc = PydanticValidationError.from_exception_data(
        "Envelope", []
    )
    error = validation_error_from_pydantic(exc)
    assert error.code is ServerErrorCode.SCHEMA_VIOLATION
    assert error.path is None
    assert error.message == server_error_message(
        ServerErrorCode.SCHEMA_VIOLATION
    )
