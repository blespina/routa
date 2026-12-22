"""Strict server-local session envelopes and command payloads."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, Literal, Optional, Tuple, Union

from pydantic import field_validator, model_validator

from routa.io.contracts.audit import AuditRecordDTO
from routa.io.contracts.base import (
    CURRENT_CONTRACT_VERSION,
    ContractModel,
    ContractVersion,
    NonEmptyStr,
    NonNegativeFiniteFloat,
    NonNegativeInt,
)
from routa.io.contracts.errors import PublicErrorDTO
from routa.io.contracts.plan import SchedulePlanDTO
from routa.io.contracts.results import StepResultDTO
from routa.io.contracts.snapshot import SimulationPayloadDTO
from routa.server.errors import ValidationErrorDTO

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
]
SupportedCommand = Literal["start_simulation", "inject_event", "cancel"]

SUPPORTED_COMMANDS: Tuple[SupportedCommand, ...] = (
    "start_simulation",
    "inject_event",
    "cancel",
)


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


def _validate_event_value(value: Any) -> None:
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
    event : dict[str, Any]
        Event body containing finite JSON scalars or arrays only.
    """

    simulation_id: NonEmptyStr
    event_kind: NonEmptyStr
    event: Dict[str, Any]

    @field_validator("event")
    @classmethod
    def _validate_event(cls, value: Dict[str, Any]) -> Dict[str, Any]:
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
    "SUPPORTED_COMMANDS",
    "SCHEMA_VERSION",
    "CancelPayload",
    "CancelledDTO",
    "ClientCommandKind",
    "ClientEnvelope",
    "EmptyPayload",
    "HandshakeResponsePayload",
    "InjectEventPayload",
    "ServerEnvelope",
    "ServerKind",
    "StartSimulationPayload",
    "SupportedCommand",
    "CURRENT_CONTRACT_VERSION",
]
