"""Strict session envelopes, command payloads, and validation error contracts."""

from __future__ import annotations

import json
import math
from enum import Enum
from typing import Any, Dict, Literal, Optional, Tuple, Union

from pydantic import ValidationError, field_validator, model_validator
from typing_extensions import TypeAliasType

from routa.io.contracts.audit import AuditRecordDTO
from routa.io.contracts.base import (
    CURRENT_CONTRACT_VERSION,
    ContractModel,
    ContractVersion,
    NonEmptyStr,
    NonNegativeFiniteFloat,
    NonNegativeInt,
)
from routa.io.contracts.errors import (
    ErrorCode,
    PublicErrorDTO,
    error_category_for_code,
    public_error,
)
from routa.io.contracts.plan import SchedulePlanDTO
from routa.io.contracts.results import StepResultDTO
from routa.io.contracts.snapshot import SimulationPayloadDTO

SCHEMA_VERSION: Literal["1"] = "1"

ClientCommandKind = Literal[
    "schema_handshake",
    "start_simulation",
    "inject_event",
    "cancel",
]
ServerKind = Literal[
    "schema_handshake",
    "validation_error",
    "public_error",
    "step_result",
    "schedule_plan",
    "audit_record",
    "cancelled",
    "completed",
]
SupportedCommand = Literal["start_simulation", "inject_event", "cancel"]

SUPPORTED_COMMANDS: Tuple[SupportedCommand, ...] = (
    "start_simulation",
    "inject_event",
    "cancel",
)

EventValue = TypeAliasType(
    "EventValue",
    Union[
        None,
        bool,
        int,
        float,
        str,
        Tuple["EventValue", ...],
    ],
)


class ServerErrorCode(str, Enum):
    """Authoritative server-local validation error codes."""

    MALFORMED_JSON = "malformed_json"
    SCHEMA_VIOLATION = "schema_violation"
    INTERNAL_ERROR = "internal_error"
    UNSUPPORTED_SCHEMA_VERSION = "unsupported_schema_version"
    HANDSHAKE_REQUIRED = "handshake_required"
    UNEXPECTED_HANDSHAKE = "unexpected_handshake"
    UNSUPPORTED_COMMAND = "unsupported_command"
    UNSUPPORTED_EVENT = "unsupported_event"
    SIMULATION_ALREADY_RUNNING = "simulation_already_running"
    SIMULATION_NOT_RUNNING = "simulation_not_running"
    SIMULATION_ID_MISMATCH = "simulation_id_mismatch"


_PUBLISHED_CODES: Dict[ServerErrorCode, ErrorCode] = {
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

_SERVER_MESSAGES: Dict[ServerErrorCode, str] = {
    ServerErrorCode.MALFORMED_JSON: "The message is not valid JSON.",
    ServerErrorCode.SCHEMA_VIOLATION: (
        "The message failed structural validation."
    ),
    ServerErrorCode.INTERNAL_ERROR: "An internal error occurred.",
    ServerErrorCode.UNSUPPORTED_SCHEMA_VERSION: "Unsupported schema version.",
    ServerErrorCode.HANDSHAKE_REQUIRED: (
        "A schema handshake is required before other commands."
    ),
    ServerErrorCode.UNEXPECTED_HANDSHAKE: (
        "A schema handshake was already completed."
    ),
    ServerErrorCode.UNSUPPORTED_COMMAND: "The command kind is not supported.",
    ServerErrorCode.UNSUPPORTED_EVENT: "Event application is not supported.",
    ServerErrorCode.SIMULATION_ALREADY_RUNNING: (
        "A simulation is already running."
    ),
    ServerErrorCode.SIMULATION_NOT_RUNNING: "No simulation is running.",
    ServerErrorCode.SIMULATION_ID_MISMATCH: (
        "Simulation identifier does not match the active simulation."
    ),
}


def server_error_message(code: ServerErrorCode) -> str:
    """Return the static server-local message for an error code.

    Parameters
    ----------
    code : ServerErrorCode
        Authoritative server-local error code.

    Returns
    -------
    str
        Static human-readable message without input or exception details.
    """
    return _SERVER_MESSAGES[code]


class ValidationErrorDTO(ContractModel):
    """Server-local validation failure payload.

    Parameters
    ----------
    code : ServerErrorCode
        Authoritative server-local error code.
    message : str
        Static human-readable message derived from ``code``.
    path : str | None
        Dotted structural error path, or explicit ``null`` when unavailable.
    """

    code: ServerErrorCode
    message: NonEmptyStr
    path: Optional[str] = None

    def to_public_error(self) -> PublicErrorDTO:
        """Translate this local error into the published public error DTO.

        Returns
        -------
        PublicErrorDTO
            Published error payload with stable category, code, and message.
        """
        published = _PUBLISHED_CODES[self.code]
        dto = public_error(published)
        expected_category = error_category_for_code(published)
        if dto.category is not expected_category:
            raise RuntimeError("public error category mismatch")
        return dto


def make_validation_error(
    code: ServerErrorCode,
    *,
    path: Optional[str] = None,
) -> ValidationErrorDTO:
    """Build a server-local validation error with a static message.

    Parameters
    ----------
    code : ServerErrorCode
        Authoritative server-local error code.
    path : str | None, optional
        Dotted structural error path, by default ``None``.

    Returns
    -------
    ValidationErrorDTO
        Validation error payload without exception or input excerpts.
    """
    return ValidationErrorDTO(
        code=code,
        message=server_error_message(code),
        path=path,
    )


def validation_error_from_pydantic(
    exc: ValidationError,
    *,
    code: ServerErrorCode = ServerErrorCode.SCHEMA_VIOLATION,
) -> ValidationErrorDTO:
    """Translate a Pydantic validation failure into a safe local error.

    Parameters
    ----------
    exc : ValidationError
        Pydantic validation failure to translate.
    code : ServerErrorCode, optional
        Local error code to report, by default ``schema_violation``.

    Returns
    -------
    ValidationErrorDTO
        Validation error carrying only the static message and first error
        path joined with dots.
    """
    details = exc.errors()
    if not details:
        return make_validation_error(code)
    location = details[0].get("loc") or ()
    path = ".".join(str(part) for part in location) if location else None
    return make_validation_error(code, path=path)


def to_public_error(error: ValidationErrorDTO) -> PublicErrorDTO:
    """Translate a server-local validation error to a public error.

    Parameters
    ----------
    error : ValidationErrorDTO
        Server-local validation error payload.

    Returns
    -------
    PublicErrorDTO
        Published public error payload.
    """
    return error.to_public_error()


class EmptyPayload(ContractModel):
    """Strict empty payload object used by the schema handshake."""


class StartSimulationPayload(ContractModel):
    """Client payload for starting one rolling-horizon simulation.

    Parameters
    ----------
    payload : SimulationPayloadDTO
        Strictly validated snapshot simulation payload.
    epochs : tuple[float, ...], optional
        Non-negative, finite, strictly ascending epoch times; defaults to
        ``(0.0,)``.
    """

    payload: SimulationPayloadDTO
    epochs: Tuple[NonNegativeFiniteFloat, ...] = (0.0,)

    @field_validator("epochs")
    @classmethod
    def _validate_epochs(
        cls, value: Tuple[float, ...]
    ) -> Tuple[float, ...]:
        """Validate non-empty, strictly ascending epoch times."""
        if not value:
            raise ValueError("epochs must contain at least one epoch")
        previous: Optional[float] = None
        for epoch in value:
            if previous is not None and epoch <= previous:
                raise ValueError("epochs must be strictly ascending")
            previous = epoch
        return value


def _validate_event_value(value: EventValue) -> None:
    """Validate finite JSON scalar or array event values recursively."""
    if value is None or isinstance(value, (bool, int, str)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("event values must be finite")
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _validate_event_value(item)
        return
    raise ValueError(
        "event values must be finite JSON scalars or arrays"
    )


class InjectEventPayload(ContractModel):
    """Client payload for an event injection command.

    Parameters
    ----------
    simulation_id : str
        Identifier of the target simulation.
    event_kind : str
        Non-empty event kind name.
    event : dict[str, EventValue]
        Event body containing finite JSON scalars or arrays only.
    """

    simulation_id: NonEmptyStr
    event_kind: NonEmptyStr
    event: Dict[str, EventValue]

    @field_validator("event")
    @classmethod
    def _validate_event(
        cls, value: Dict[str, EventValue]
    ) -> Dict[str, EventValue]:
        """Validate finite JSON scalars/arrays in event values."""
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError("event keys must be strings")
            _validate_event_value(item)
        return value


class CancelPayload(ContractModel):
    """Client payload for cancelling the active simulation.

    Parameters
    ----------
    simulation_id : str
        Identifier of the simulation to cancel.
    """

    simulation_id: NonEmptyStr


class HandshakeResponsePayload(ContractModel):
    """Server handshake acknowledgement payload.

    Parameters
    ----------
    contract_version : Literal["1"]
        Embedded transport data-plane contract version.
    supported_commands : tuple[str, ...]
        Command kinds supported by this server.
    """

    contract_version: ContractVersion
    supported_commands: Tuple[SupportedCommand, ...]


class CancelledDTO(ContractModel):
    """Server payload acknowledging a cancelled simulation.

    Parameters
    ----------
    simulation_id : str
        Identifier of the cancelled simulation.
    """

    simulation_id: NonEmptyStr


class CompletedDTO(ContractModel):
    """Server payload acknowledging a successfully completed simulation.

    Parameters
    ----------
    simulation_id : str
        Identifier of the completed simulation.
    """

    simulation_id: NonEmptyStr


ClientPayload = Union[
    EmptyPayload,
    StartSimulationPayload,
    InjectEventPayload,
    CancelPayload,
]
ServerPayload = Union[
    HandshakeResponsePayload,
    ValidationErrorDTO,
    PublicErrorDTO,
    StepResultDTO,
    SchedulePlanDTO,
    AuditRecordDTO,
    CancelledDTO,
    CompletedDTO,
]

_CLIENT_PAYLOAD_MODELS = {
    "schema_handshake": EmptyPayload,
    "start_simulation": StartSimulationPayload,
    "inject_event": InjectEventPayload,
    "cancel": CancelPayload,
}
_SERVER_PAYLOAD_MODELS = {
    "schema_handshake": HandshakeResponsePayload,
    "validation_error": ValidationErrorDTO,
    "public_error": PublicErrorDTO,
    "step_result": StepResultDTO,
    "schedule_plan": SchedulePlanDTO,
    "audit_record": AuditRecordDTO,
    "cancelled": CancelledDTO,
    "completed": CompletedDTO,
}


class ClientEnvelope(ContractModel):
    """Strict unified client-to-server session envelope.

    Parameters
    ----------
    schema_version : Literal["1"]
        Control-plane schema version.
    message_id : str
        Stable message identifier.
    correlation_id : str | None
        Correlation identifier or explicit ``null``.
    sequence : int
        Non-negative client sequence number.
    kind : str
        Discriminated client command kind.
    payload : ClientPayload
        Command payload matching ``kind``.
    """

    schema_version: Literal["1"]
    message_id: NonEmptyStr
    correlation_id: Optional[NonEmptyStr]
    sequence: NonNegativeInt
    kind: ClientCommandKind
    payload: ClientPayload

    @model_validator(mode="before")
    @classmethod
    def _decode_payload(cls, data: Any) -> Any:
        """Validate command payloads with the model selected by kind."""
        if isinstance(data, dict):
            kind = data.get("kind")
            payload = data.get("payload")
            if isinstance(kind, str) and isinstance(payload, dict):
                model = _CLIENT_PAYLOAD_MODELS.get(kind)
                if model is not None:
                    try:
                        text = json.dumps(payload)
                    except (TypeError, ValueError):
                        return data
                    converted = model.model_validate_json(text)
                    normalized = dict(data)
                    normalized["payload"] = converted
                    return normalized
        return data

    @model_validator(mode="after")
    def _validate_kind_payload(self) -> "ClientEnvelope":
        """Ensure the payload type matches the command kind."""
        expected = _CLIENT_PAYLOAD_MODELS[self.kind]
        if not isinstance(self.payload, expected):
            raise ValueError("payload does not match command kind")
        return self


class ServerEnvelope(ContractModel):
    """Strict unified server-to-client session envelope.

    Parameters
    ----------
    schema_version : Literal["1"]
        Control-plane schema version.
    message_id : str
        Stable message identifier.
    correlation_id : str | None
        Triggering client message identifier or explicit ``null``.
    sequence : int
        Non-negative per-connection server sequence number.
    kind : str
        Discriminated server payload kind.
    payload : ServerPayload
        Server payload matching ``kind``.
    """

    schema_version: Literal["1"]
    message_id: NonEmptyStr
    correlation_id: Optional[NonEmptyStr]
    sequence: NonNegativeInt
    kind: ServerKind
    payload: ServerPayload

    @model_validator(mode="before")
    @classmethod
    def _decode_payload(cls, data: Any) -> Any:
        """Validate server payloads with the model selected by kind."""
        if isinstance(data, dict):
            kind = data.get("kind")
            payload = data.get("payload")
            if isinstance(kind, str) and isinstance(payload, dict):
                model = _SERVER_PAYLOAD_MODELS.get(kind)
                if model is not None:
                    try:
                        text = json.dumps(payload)
                    except (TypeError, ValueError):
                        return data
                    converted = model.model_validate_json(text)
                    normalized = dict(data)
                    normalized["payload"] = converted
                    return normalized
        return data

    @model_validator(mode="after")
    def _validate_kind_payload(self) -> "ServerEnvelope":
        """Ensure the payload type matches the server frame kind."""
        expected = _SERVER_PAYLOAD_MODELS[self.kind]
        if not isinstance(self.payload, expected):
            raise ValueError("payload does not match server frame kind")
        return self


__all__ = [
    "CURRENT_CONTRACT_VERSION",
    "ClientCommandKind",
    "ClientEnvelope",
    "CancelPayload",
    "CancelledDTO",
    "CompletedDTO",
    "EmptyPayload",
    "EventValue",
    "HandshakeResponsePayload",
    "InjectEventPayload",
    "SCHEMA_VERSION",
    "SUPPORTED_COMMANDS",
    "ServerEnvelope",
    "ServerErrorCode",
    "ServerKind",
    "StartSimulationPayload",
    "SupportedCommand",
    "ValidationErrorDTO",
    "make_validation_error",
    "server_error_message",
    "to_public_error",
    "validation_error_from_pydantic",
]
