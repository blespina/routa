"""Server envelope factory with ordered sequences and canonical encoding."""

from __future__ import annotations

import threading
import uuid
from typing import Any, Callable, List, Optional

from routa.io.canonical import canonical_json_text
from routa.server.errors import ValidationErrorDTO
from routa.server.protocol import (
    CURRENT_CONTRACT_VERSION,
    SCHEMA_VERSION,
    ServerEnvelope,
    ServerKind,
)


def _default_message_id() -> str:
    """Return a fresh opaque server message identifier."""
    return f"msg-{uuid.uuid4().hex}"


class EnvelopeFactory:
    """Build ordered server envelopes for one connection.

    Parameters
    ----------
    message_id_factory : Callable[[], str] | None, optional
        Callable returning fresh message identifiers; defaults to UUID-based
        identifiers prefixed with ``msg-``.
    """

    def __init__(
        self,
        *,
        message_id_factory: Optional[Callable[[], str]] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._sequence = 0
        self._message_id_factory = (
            message_id_factory or _default_message_id
        )

    @property
    def sequence(self) -> int:
        """Return the next server sequence number."""
        with self._lock:
            return self._sequence

    def build(
        self,
        kind: ServerKind,
        payload: Any,
        *,
        correlation_id: Optional[str] = None,
    ) -> ServerEnvelope:
        """Build one server envelope with the next sequence number.

        Parameters
        ----------
        kind : ServerKind
            Server frame kind matching ``payload``.
        payload : Any
            Payload model or mapping matching ``kind``.
        correlation_id : str | None, optional
            Triggering client message identifier, by default ``None``.

        Returns
        -------
        ServerEnvelope
            Frozen strict server envelope.
        """
        with self._lock:
            sequence = self._sequence
            self._sequence += 1
            return ServerEnvelope(
                schema_version=SCHEMA_VERSION,
                message_id=self._message_id_factory(),
                correlation_id=correlation_id,
                sequence=sequence,
                kind=kind,
                payload=payload,
            )

    def build_validation_pair(
        self,
        error: ValidationErrorDTO,
        *,
        correlation_id: Optional[str] = None,
    ) -> List[ServerEnvelope]:
        """Build paired local and published error frames atomically.

        Parameters
        ----------
        error : ValidationErrorDTO
            Server-local validation error payload.
        correlation_id : str | None, optional
            Triggering client message identifier, by default ``None``.

        Returns
        -------
        list[ServerEnvelope]
            Consecutive ``validation_error`` then ``public_error`` frames.
        """
        with self._lock:
            local_sequence = self._sequence
            public_sequence = self._sequence + 1
            self._sequence += 2
            local = ServerEnvelope(
                schema_version=SCHEMA_VERSION,
                message_id=self._message_id_factory(),
                correlation_id=correlation_id,
                sequence=local_sequence,
                kind="validation_error",
                payload=error,
            )
            public = ServerEnvelope(
                schema_version=SCHEMA_VERSION,
                message_id=self._message_id_factory(),
                correlation_id=correlation_id,
                sequence=public_sequence,
                kind="public_error",
                payload=error.to_public_error(),
            )
        return [local, public]

    @staticmethod
    def encode(envelope: ServerEnvelope) -> str:
        """Serialize an envelope using canonical JSON text.

        Parameters
        ----------
        envelope : ServerEnvelope
            Server envelope to encode.

        Returns
        -------
        str
            Canonical JSON wire text.
        """
        return canonical_json_text(envelope)


__all__ = ["CURRENT_CONTRACT_VERSION", "EnvelopeFactory"]
