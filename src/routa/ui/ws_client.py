"""Stateless WebSocket client for the ``routa serve`` server."""

from __future__ import annotations

import asyncio
import threading
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

from websockets.asyncio.client import connect as ws_connect
from websockets.exceptions import ConnectionClosed

from routa.io.canonical import canonical_json_text
from routa.io.contracts import PublicErrorDTO
from routa.io.contracts.audit import AuditRecordDTO
from routa.io.contracts.plan import SchedulePlanDTO
from routa.io.contracts.results import StepResultDTO
from routa.server.errors import ValidationErrorDTO
from routa.server.protocol import (
    SCHEMA_VERSION,
    CancelPayload,
    ClientEnvelope,
    HandshakeResponsePayload,
    ServerEnvelope,
    StartSimulationPayload,
)
from routa.sim.scenario import Scenario

DEFAULT_WS_URL = "ws://127.0.0.1:8765"


def _default_message_id() -> str:
    """Return a fresh client message identifier."""
    return f"client-{uuid.uuid4().hex}"


def _enum_value(value: Any) -> str:
    """Return the string value of an enum member or the value itself."""
    if hasattr(value, "value"):
        return str(value.value)
    return str(value)


@dataclass
class ClientErrorEntry:
    """Collapsed local/public error pair for one correlation.

    Parameters
    ----------
    code : str
        Local server error code.
    path : str | None
        Dotted path from the local validation error, if available.
    category : str
        Public error category.
    public_code : str
        Public error code.
    """

    code: str
    path: Optional[str]
    category: str
    public_code: str


@dataclass
class ClientSnapshot:
    """Plain snapshot of the frames received from the server.

    Parameters
    ----------
    handshake : HandshakeResponsePayload | None
        Handshake acknowledgement payload, if received.
    supported_commands : tuple[str, ...]
        Commands advertised by the server.
    active_simulation_id : str | None
        Identifier of the active simulation run, if any.
    step_results : list[StepResultDTO]
        Decoded step result payloads.
    plans : list[SchedulePlanDTO]
        Decoded schedule plan payloads.
    audits : list[AuditRecordDTO]
        Decoded audit record payloads.
    errors : list[ClientErrorEntry]
        Collapsed validation/public error pairs.
    cancelled : bool
        Whether a cancellation was observed.
    connection_error : str | None
        Safe connection error message, if any.
    disconnected : bool
        Whether the WebSocket has disconnected.
    """

    handshake: Optional[HandshakeResponsePayload] = None
    supported_commands: Tuple[str, ...] = ()
    active_simulation_id: Optional[str] = None
    step_results: List[StepResultDTO] = field(default_factory=list)
    plans: List[SchedulePlanDTO] = field(default_factory=list)
    audits: List[AuditRecordDTO] = field(default_factory=list)
    errors: List[ClientErrorEntry] = field(default_factory=list)
    cancelled: bool = False
    connection_error: Optional[str] = None
    disconnected: bool = False


class ClientEnvelopeFactory:
    """Build ordered client envelopes for one connection.

    Parameters
    ----------
    message_id_factory : Callable[[], str] | None, optional
        Callable returning fresh message identifiers; defaults to
        UUID-based identifiers prefixed with ``client-``.
    """

    def __init__(
        self,
        *,
        message_id_factory: Optional[Callable[[], str]] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._sequence = 0
        self._message_id_factory = message_id_factory or _default_message_id

    @property
    def sequence(self) -> int:
        """Return the next client sequence number."""
        with self._lock:
            return self._sequence

    def build(
        self,
        kind: str,
        payload: Any,
        *,
        correlation_id: Optional[str] = None,
    ) -> ClientEnvelope:
        """Build one client envelope with the next sequence number.

        Parameters
        ----------
        kind : str
            Client command kind.
        payload : Any
            Payload model or mapping matching ``kind``.
        correlation_id : str | None, optional
            Correlation identifier, by default ``None``.

        Returns
        -------
        ClientEnvelope
            Frozen strict client envelope.
        """
        with self._lock:
            sequence = self._sequence
            self._sequence += 1
            return ClientEnvelope(
                schema_version=SCHEMA_VERSION,
                message_id=self._message_id_factory(),
                correlation_id=correlation_id,
                sequence=sequence,
                kind=kind,
                payload=payload,
            )


class WsClient:
    """Stateless WebSocket client for one ``routa serve`` session.

    Parameters
    ----------
    url : str, optional
        WebSocket server URL, by default ``"ws://127.0.0.1:8765"``.
    max_size : int, optional
        Maximum incoming message size in bytes, by default ``1048576``.
    message_id_factory : Callable[[], str] | None, optional
        Callable returning fresh message identifiers.
    """

    def __init__(
        self,
        url: str = DEFAULT_WS_URL,
        *,
        max_size: int = 1_048_576,
        message_id_factory: Optional[Callable[[], str]] = None,
    ) -> None:
        self._url = url
        self._max_size = max_size
        self._factory: Optional[ClientEnvelopeFactory] = None
        self._websocket: Any = None
        self._snapshot = ClientSnapshot()
        self._receive_task: Optional["asyncio.Task[None]"] = None
        self._active_simulation_id: Optional[str] = None
        self._handshake_complete = False
        self._pending_validation: Dict[Any, ValidationErrorDTO] = {}

    @property
    def snapshot(self) -> ClientSnapshot:
        """Return the current client state snapshot."""
        return self._snapshot

    async def connect(self) -> None:
        """Connect, handshake, and start the inbound receiver task."""
        self._websocket = await ws_connect(
            self._url,
            max_size=self._max_size,
        )
        self._factory = ClientEnvelopeFactory()
        handshake_envelope = self._factory.build("schema_handshake", {})
        await self._send(handshake_envelope)
        envelope = await self._receive_envelope()
        if envelope.kind != "schema_handshake":
            raise ValueError(
                f"expected schema_handshake response, got {envelope.kind}"
            )
        payload = envelope.payload
        if not isinstance(payload, HandshakeResponsePayload):
            raise ValueError("handshake response payload is invalid")
        if payload.contract_version != SCHEMA_VERSION:
            raise ValueError(
                f"unsupported handshake contract version: {payload.contract_version}"
            )
        self._snapshot.handshake = payload
        self._snapshot.supported_commands = tuple(payload.supported_commands)
        self._handshake_complete = True
        self._receive_task = self.receive_loop()

    async def start_simulation(self, scenario: Scenario) -> None:
        """Start one simulation run for the connected scenario.

        Parameters
        ----------
        scenario : Scenario
            Validated scenario to run.

        Raises
        ------
        RuntimeError
            If the handshake has not completed or a simulation is
            already active.
        """
        if not self._handshake_complete:
            raise RuntimeError("handshake required")
        if self._active_simulation_id is not None:
            raise RuntimeError("a simulation is already running")
        if self._factory is None:
            raise RuntimeError("client envelope factory is not initialized")
        payload = StartSimulationPayload(
            payload=scenario.payload,
            epochs=tuple(scenario.epochs),
        )
        envelope = self._factory.build("start_simulation", payload)
        self._active_simulation_id = scenario.payload.simulation_id
        self._snapshot.active_simulation_id = self._active_simulation_id
        await self._send(envelope)

    async def cancel(self) -> None:
        """Cancel the active simulation, if any."""
        if self._active_simulation_id is None:
            return
        if self._factory is None:
            raise RuntimeError("client envelope factory is not initialized")
        payload = CancelPayload(simulation_id=self._active_simulation_id)
        envelope = self._factory.build("cancel", payload)
        await self._send(envelope)

    async def disconnect(self) -> None:
        """Close the WebSocket and stop the receiver task."""
        if self._websocket is not None:
            await self._websocket.close()
        if self._receive_task is not None:
            self._receive_task.cancel()
        self._websocket = None
        self._handshake_complete = False
        self._reset_run_state()

    def receive_loop(self) -> "asyncio.Task[None]":
        """Return a task running the inbound frame receiver.

        Returns
        -------
        asyncio.Task[None]
            Task processing inbound server frames.
        """
        return asyncio.create_task(self._receive_loop())

    async def _receive_loop(self) -> None:
        """Receive and dispatch inbound frames until the connection closes."""
        websocket = self._websocket
        if websocket is None:
            return
        try:
            while True:
                raw = await websocket.recv()
                try:
                    envelope = ServerEnvelope.model_validate_json(raw)
                except Exception:
                    self._snapshot.connection_error = "malformed inbound frame"
                    continue
                self._dispatch_frame(envelope)
        except ConnectionClosed:
            pass
        finally:
            self._snapshot.disconnected = True
            self._reset_run_state()

    def _dispatch_frame(self, envelope: ServerEnvelope) -> None:
        """Apply one decoded server frame to the snapshot."""
        kind = envelope.kind
        payload = envelope.payload
        if kind == "schema_handshake":
            if isinstance(payload, HandshakeResponsePayload):
                self._snapshot.handshake = payload
                self._snapshot.supported_commands = tuple(
                    payload.supported_commands
                )
        elif kind == "step_result":
            if isinstance(payload, StepResultDTO):
                self._snapshot.step_results.append(payload)
        elif kind == "schedule_plan":
            if isinstance(payload, SchedulePlanDTO):
                self._snapshot.plans.append(payload)
        elif kind == "audit_record":
            if isinstance(payload, AuditRecordDTO):
                self._snapshot.audits.append(payload)
        elif kind == "validation_error":
            if isinstance(payload, ValidationErrorDTO):
                self._pending_validation[envelope.correlation_id] = payload
        elif kind == "public_error":
            if isinstance(payload, PublicErrorDTO):
                self._add_error_pair(envelope.correlation_id, payload)
        elif kind == "cancelled":
            self._snapshot.cancelled = True
            self._snapshot.active_simulation_id = None
            self._active_simulation_id = None

    def _add_error_pair(
        self,
        correlation_id: Optional[str],
        public: PublicErrorDTO,
    ) -> None:
        """Collapse a validation_error/public_error pair."""
        local = self._pending_validation.pop(correlation_id, None)
        if local is not None:
            self._snapshot.errors.append(
                ClientErrorEntry(
                    code=_enum_value(local.code),
                    path=local.path,
                    category=_enum_value(public.category),
                    public_code=_enum_value(public.code),
                )
            )
        else:
            self._snapshot.errors.append(
                ClientErrorEntry(
                    code=_enum_value(public.code),
                    path=None,
                    category=_enum_value(public.category),
                    public_code=_enum_value(public.code),
                )
            )

    async def _send(self, envelope: ClientEnvelope) -> None:
        """Send one client envelope as canonical JSON text."""
        if self._websocket is None:
            raise RuntimeError("client is not connected")
        if self._factory is None:
            raise RuntimeError("client envelope factory is not initialized")
        text = canonical_json_text(envelope)
        await self._websocket.send(text)

    async def _receive_envelope(self) -> ServerEnvelope:
        """Receive and decode one server envelope frame."""
        raw = await self._websocket.recv()
        return ServerEnvelope.model_validate_json(raw)

    def _reset_run_state(self) -> None:
        """Reset the active run state."""
        self._active_simulation_id = None
        self._snapshot.active_simulation_id = None


__all__ = [
    "ClientEnvelopeFactory",
    "ClientErrorEntry",
    "ClientSnapshot",
    "DEFAULT_WS_URL",
    "WsClient",
]
