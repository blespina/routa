"""Compatibility re-exports for session wire contracts.

The authoritative session envelopes and command payloads live in
:mod:`routa.io.contracts.session` so UI and server layers share one contract.
"""

from routa.io.contracts.session import (
    CURRENT_CONTRACT_VERSION,
    SCHEMA_VERSION,
    SUPPORTED_COMMANDS,
    CancelledDTO,
    CancelPayload,
    ClientCommandKind,
    ClientEnvelope,
    ClientPayload,
    CompletedDTO,
    EmptyPayload,
    EventValue,
    HandshakeResponsePayload,
    InjectEventPayload,
    ServerEnvelope,
    ServerKind,
    ServerPayload,
    StartSimulationPayload,
    SupportedCommand,
)

__all__ = [
    "CURRENT_CONTRACT_VERSION",
    "ClientCommandKind",
    "ClientEnvelope",
    "ClientPayload",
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
    "ServerKind",
    "ServerPayload",
    "StartSimulationPayload",
    "SupportedCommand",
]
