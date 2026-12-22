"""Unit tests for strict server protocol envelopes and payloads."""

import json

import pytest
from pydantic import ValidationError

from routa.io.canonical import canonical_json_text
from routa.io.contracts import ErrorCategory, ErrorCode, PublicErrorDTO
from routa.server.errors import ServerErrorCode, ValidationErrorDTO
from routa.server.protocol import (
    CancelledDTO,
    CancelPayload,
    ClientEnvelope,
    EmptyPayload,
    HandshakeResponsePayload,
    InjectEventPayload,
    ServerEnvelope,
    StartSimulationPayload,
)


def _client(
    kind,
    payload,
    *,
    schema_version="1",
    message_id="msg-client-1",
    correlation_id=None,
    sequence=0,
    **extra,
):
    """Build and validate a JSON client envelope from Python values."""
    data = {
        "schema_version": schema_version,
        "message_id": message_id,
        "correlation_id": correlation_id,
        "sequence": sequence,
        "kind": kind,
        "payload": payload,
    }
    data.update(extra)
    return json.dumps(data)


def test_client_envelope_strictness_and_frozen_model(payload_factory) -> None:
    """Extra fields, wrong types, bad versions, and mutation are rejected."""
    raw = _client("schema_handshake", {})
    envelope = ClientEnvelope.model_validate_json(raw)
    with pytest.raises(ValidationError):
        envelope.message_id = "changed"

    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("schema_handshake", {}, extra_field=True)
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("schema_handshake", {"extra": 1})
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("schema_handshake", {}, schema_version="2")
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("schema_handshake", {}, schema_version=1)
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("schema_handshake", {}, message_id="")
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("schema_handshake", {}, sequence=True)
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("schema_handshake", {}, sequence=-1)
        )
    missing_correlation = json.loads(_client("schema_handshake", {}))
    del missing_correlation["correlation_id"]
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(json.dumps(missing_correlation))

    start_payload = payload_factory().model_dump(mode="json")
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client(
                "start_simulation",
                {"payload": start_payload, "epochs": [0.0], "extra": 1},
            )
        )


def test_start_simulation_epochs_defaults_and_validation(
    payload_factory,
) -> None:
    """Epochs default to (0.0,) and must be finite, non-negative, ascending."""
    payload_data = payload_factory().model_dump(mode="json")
    default = ClientEnvelope.model_validate_json(
        _client(
            "start_simulation",
            {"payload": payload_data},
        )
    )
    assert isinstance(default.payload, StartSimulationPayload)
    assert default.payload.epochs == (0.0,)

    configured = ClientEnvelope.model_validate_json(
        _client(
            "start_simulation",
            {"payload": payload_data, "epochs": [0.0, 30.0]},
        )
    )
    assert configured.payload.epochs == (0.0, 30.0)

    for bad_epochs in ([], [1.0, 1.0], [2.0, 1.0], [-1.0], ["0.0"]):
        with pytest.raises(ValidationError):
            ClientEnvelope.model_validate_json(
                _client(
                    "start_simulation",
                    {"payload": payload_data, "epochs": bad_epochs},
                )
            )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            json.dumps(
                {
                    "schema_version": "1",
                    "message_id": "m",
                    "correlation_id": None,
                    "sequence": 0,
                    "kind": "start_simulation",
                    "payload": {"payload": payload_data, "epochs": [0.0]},
                },
                allow_nan=True,
            ).replace("0.0", "NaN", 1)
        )


def test_inject_event_validates_finite_json_scalars_and_arrays() -> None:
    """Event bodies accept finite scalars/arrays and reject nested objects."""
    valid = ClientEnvelope.model_validate_json(
        _client(
            "inject_event",
            {
                "simulation_id": "sim-1",
                "event_kind": "new_request",
                "event": {
                    "id": 1,
                    "active": True,
                    "payload": [1, 2.5, "x", None, [False]],
                },
            },
        )
    )
    assert isinstance(valid.payload, InjectEventPayload)
    assert valid.payload.event["id"] == 1

    for bad_event in (
        {"nested": {"x": 1}},
        {"bad": float("nan")},
        {"bad": float("inf")},
    ):
        with pytest.raises(ValidationError):
            ClientEnvelope.model_validate_json(
                _client(
                    "inject_event",
                    {
                        "simulation_id": "sim-1",
                        "event_kind": "new_request",
                        "event": bad_event,
                    },
                )
            )
    with pytest.raises(ValidationError):
        InjectEventPayload(
            simulation_id="sim-1",
            event_kind="new_request",
            event={"bad": object()},
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client(
                "inject_event",
                {
                    "simulation_id": "",
                    "event_kind": "new_request",
                    "event": {},
                },
            )
        )
    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client(
                "inject_event",
                {
                    "simulation_id": "sim-1",
                    "event_kind": "",
                    "event": {},
                },
            )
        )


def test_cancel_and_kind_payload_mismatch(payload_factory) -> None:
    """Cancel payload validates and mismatched kind/payload is rejected."""
    envelope = ClientEnvelope.model_validate_json(
        _client("cancel", {"simulation_id": "sim-1"})
    )
    assert isinstance(envelope.payload, CancelPayload)
    assert envelope.payload.simulation_id == "sim-1"

    payload_data = payload_factory().model_dump(mode="json")
    mismatches = [
        ("cancel", {"payload": payload_data, "epochs": [0.0]}),
        ("start_simulation", {"simulation_id": "sim-1"}),
        ("schema_handshake", {"simulation_id": "sim-1"}),
        ("schema_handshake", {"payload": payload_data}),
        ("inject_event", {"simulation_id": "sim-1"}),
    ]
    for kind, payload in mismatches:
        with pytest.raises(ValidationError):
            ClientEnvelope.model_validate_json(_client(kind, payload))

    with pytest.raises(ValidationError):
        ClientEnvelope.model_validate_json(
            _client("unknown_command", {})
        )


def test_server_envelope_literals_payloads_and_canonical_round_trip(
    payload_factory,
) -> None:
    """Server envelopes enforce literals, payload pairing, and canonical JSON."""
    handshake = ServerEnvelope(
        schema_version="1",
        message_id="msg-1",
        correlation_id="client-1",
        sequence=0,
        kind="schema_handshake",
        payload=HandshakeResponsePayload(
            contract_version="1",
            supported_commands=("start_simulation", "inject_event", "cancel"),
        ),
    )
    encoded = canonical_json_text(handshake)
    decoded = ServerEnvelope.model_validate_json(encoded)
    assert decoded == handshake
    assert decoded.payload.contract_version == "1"
    with pytest.raises(ValidationError):
        decoded.message_id = "changed"

    validation_error = ValidationErrorDTO(
        code=ServerErrorCode.MALFORMED_JSON,
        message="The message is not valid JSON.",
        path=None,
    )
    frames = [
        ServerEnvelope(
            schema_version="1",
            message_id="msg-2",
            correlation_id="client-1",
            sequence=1,
            kind="validation_error",
            payload=validation_error,
        ),
        ServerEnvelope(
            schema_version="1",
            message_id="msg-3",
            correlation_id="client-1",
            sequence=2,
            kind="public_error",
            payload=PublicErrorDTO(
                category=ErrorCategory.MALFORMED_MESSAGE,
                code=ErrorCode.MALFORMED_JSON,
                message="The message is not valid JSON.",
            ),
        ),
        ServerEnvelope(
            schema_version="1",
            message_id="msg-4",
            correlation_id="client-1",
            sequence=3,
            kind="cancelled",
            payload=CancelledDTO(simulation_id="sim-1"),
        ),
    ]
    for frame in frames:
        assert (
            ServerEnvelope.model_validate_json(canonical_json_text(frame))
            == frame
        )

    with pytest.raises(ValidationError):
        ServerEnvelope.model_validate_json(
            json.dumps(
                {
                    "schema_version": "2",
                    "message_id": "msg",
                    "correlation_id": None,
                    "sequence": 0,
                    "kind": "cancelled",
                    "payload": {"simulation_id": "sim-1"},
                }
            )
        )
    with pytest.raises(ValidationError):
        ServerEnvelope.model_validate_json(
            json.dumps(
                {
                    "schema_version": "1",
                    "message_id": "msg",
                    "correlation_id": None,
                    "sequence": 0,
                    "kind": "schema_handshake",
                    "payload": {
                        "contract_version": "2",
                        "supported_commands": ["start_simulation"],
                    },
                }
            )
        )
    with pytest.raises(ValidationError):
        ServerEnvelope.model_validate_json(
            json.dumps(
                {
                    "schema_version": "1",
                    "message_id": "msg",
                    "correlation_id": None,
                    "sequence": 0,
                    "kind": "schema_handshake",
                    "payload": {
                        "contract_version": "1",
                        "supported_commands": ["bogus"],
                    },
                }
            )
        )
    with pytest.raises(ValidationError):
        ServerEnvelope.model_validate_json(
            json.dumps(
                {
                    "schema_version": "1",
                    "message_id": "msg",
                    "correlation_id": None,
                    "sequence": 0,
                    "kind": "cancelled",
                    "payload": {"simulation_id": "sim-1", "extra": True},
                }
            )
        )
    with pytest.raises(ValidationError):
        ServerEnvelope(
            schema_version="1",
            message_id="msg",
            correlation_id=None,
            sequence=0,
            kind="cancelled",
            payload=handshake.payload,
        )

    assert isinstance(EmptyPayload(), EmptyPayload)
    with pytest.raises(ValidationError):
        EmptyPayload.model_validate_json(
            json.dumps({"unexpected": True})
        )
