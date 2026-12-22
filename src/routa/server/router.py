"""JSON envelope router for handshakes, simulation commands, and errors."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

from pydantic import ValidationError

from routa.server.errors import (
    ServerErrorCode,
    validation_error_from_pydantic,
)
from routa.server.protocol import (
    CURRENT_CONTRACT_VERSION,
    SUPPORTED_COMMANDS,
    CancelPayload,
    ClientEnvelope,
    HandshakeResponsePayload,
    InjectEventPayload,
    StartSimulationPayload,
)
from routa.server.session import Session

_CLIENT_KINDS = frozenset(
    {"schema_handshake", "start_simulation", "inject_event", "cancel"}
)
_POLICY_VIOLATION = 1008


@dataclass(frozen=True)
class RouteOutcome:
    """Router result describing optional connection closure.

    Parameters
    ----------
    close_code : int | None, optional
        WebSocket close code requested by the router, or ``None`` to keep the
        connection open.
    """

    close_code: Optional[int] = None


def _extract_correlation(parsed: Any) -> Optional[str]:
    """Return a usable client message identifier for error correlation."""
    if isinstance(parsed, dict):
        value = parsed.get("message_id")
        if isinstance(value, str) and value:
            return value
    return None


class EnvelopeRouter:
    """Route strict JSON session envelopes for one connection.

    Parameters
    ----------
    session : Session
        Per-connection session state and outbound queue.
    """

    def __init__(self, session: Session) -> None:
        self.session = session

    async def handle_text(self, raw_text: str | bytes) -> RouteOutcome:
        """Parse and dispatch one raw JSON client message.

        Parameters
        ----------
        raw_text : str | bytes
            Raw WebSocket text or binary JSON payload.

        Returns
        -------
        RouteOutcome
            Outcome, including a policy-violation close code when the initial
            handshake fails.
        """
        try:
            parsed = json.loads(raw_text)
        except (ValueError, TypeError):
            close = (
                _POLICY_VIOLATION if not self.session.handshaken else None
            )
            await self._fail(
                ServerErrorCode.MALFORMED_JSON,
                correlation_id=None,
            )
            return RouteOutcome(close_code=close)

        if not isinstance(parsed, dict):
            close = (
                _POLICY_VIOLATION if not self.session.handshaken else None
            )
            await self._fail(
                ServerErrorCode.SCHEMA_VIOLATION,
                correlation_id=None,
            )
            return RouteOutcome(close_code=close)

        correlation_id = _extract_correlation(parsed)

        if (
            "schema_version" in parsed
            and parsed.get("schema_version") != CURRENT_CONTRACT_VERSION
        ):
            close = (
                _POLICY_VIOLATION if not self.session.handshaken else None
            )
            await self._fail(
                ServerErrorCode.UNSUPPORTED_SCHEMA_VERSION,
                correlation_id=correlation_id,
            )
            return RouteOutcome(close_code=close)

        kind = parsed.get("kind")
        if isinstance(kind, str) and kind not in _CLIENT_KINDS:
            await self._fail(
                ServerErrorCode.UNSUPPORTED_COMMAND,
                correlation_id=correlation_id,
            )
            return RouteOutcome()

        try:
            envelope = ClientEnvelope.model_validate_json(raw_text)
        except ValidationError as exc:
            local = validation_error_from_pydantic(exc)
            close = None
            if not self.session.handshaken and (
                kind is None or kind == "schema_handshake"
            ):
                close = _POLICY_VIOLATION
            await self._fail(
                ServerErrorCode.SCHEMA_VIOLATION,
                correlation_id=correlation_id,
                path=local.path,
            )
            return RouteOutcome(close_code=close)

        if (
            not self.session.handshaken
            and envelope.kind != "schema_handshake"
        ):
            await self._fail(
                ServerErrorCode.HANDSHAKE_REQUIRED,
                correlation_id=envelope.message_id,
            )
            return RouteOutcome()

        if self.session.handshaken and envelope.kind == "schema_handshake":
            close = _POLICY_VIOLATION
            await self._fail(
                ServerErrorCode.UNEXPECTED_HANDSHAKE,
                correlation_id=envelope.message_id,
            )
            return RouteOutcome(close_code=close)

        if envelope.kind == "schema_handshake":
            self.session.handshaken = True
            response = self.session.envelopes.build(
                "schema_handshake",
                HandshakeResponsePayload(
                    contract_version=CURRENT_CONTRACT_VERSION,
                    supported_commands=SUPPORTED_COMMANDS,
                ),
                correlation_id=envelope.message_id,
            )
            await self.session.out_queue.put(response)
            return RouteOutcome()

        if envelope.kind == "start_simulation":
            await self._handle_start(envelope)
        elif envelope.kind == "inject_event":
            await self._handle_inject(envelope)
        else:
            await self._handle_cancel(envelope)
        return RouteOutcome()

    async def _handle_start(self, envelope: ClientEnvelope) -> None:
        """Handle a validated start_simulation command."""
        payload = envelope.payload
        if not isinstance(payload, StartSimulationPayload):
            raise TypeError("payload does not match start_simulation")
        if self.session.active_run is not None:
            await self._fail(
                ServerErrorCode.SIMULATION_ALREADY_RUNNING,
                correlation_id=envelope.message_id,
            )
            return
        self.session.start_run(
            payload.payload,
            payload.epochs,
            correlation_id=envelope.message_id,
        )

    async def _handle_inject(self, envelope: ClientEnvelope) -> None:
        """Handle a validated inject_event command."""
        payload = envelope.payload
        if not isinstance(payload, InjectEventPayload):
            raise TypeError("payload does not match inject_event")
        active = self.session.active_run
        if active is None:
            await self._fail(
                ServerErrorCode.SIMULATION_NOT_RUNNING,
                correlation_id=envelope.message_id,
            )
            return
        if payload.simulation_id != active.simulation_id:
            await self._fail(
                ServerErrorCode.SIMULATION_ID_MISMATCH,
                correlation_id=envelope.message_id,
            )
            return
        await self._fail(
            ServerErrorCode.UNSUPPORTED_EVENT,
            correlation_id=envelope.message_id,
        )

    async def _handle_cancel(self, envelope: ClientEnvelope) -> None:
        """Handle a validated cancel command."""
        payload = envelope.payload
        if not isinstance(payload, CancelPayload):
            raise TypeError("payload does not match cancel")
        active = self.session.active_run
        if active is None:
            await self._fail(
                ServerErrorCode.SIMULATION_NOT_RUNNING,
                correlation_id=envelope.message_id,
            )
            return
        if payload.simulation_id != active.simulation_id:
            await self._fail(
                ServerErrorCode.SIMULATION_ID_MISMATCH,
                correlation_id=envelope.message_id,
            )
            return
        active.cancel_correlation_id = envelope.message_id
        active.cancelled = True
        active.cancel_event.set()

    async def _fail(
        self,
        code: ServerErrorCode,
        *,
        correlation_id: Optional[str],
        path: Optional[str] = None,
    ) -> None:
        """Emit paired local and published validation error frames."""
        await self.session.emit_error(
            code, correlation_id=correlation_id, path=path
        )


__all__ = ["EnvelopeRouter", "RouteOutcome"]
