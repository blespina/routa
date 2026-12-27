"""Thread-safe result sink bridging the runner to a WebSocket session queue."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from routa.io.contracts.audit import AuditRecordDTO
from routa.io.contracts.plan import SchedulePlanDTO
from routa.io.contracts.results import StepResultDTO
from routa.server.envelope import EnvelopeFactory
from routa.server.protocol import ServerEnvelope, ServerKind

if TYPE_CHECKING:
    from routa.server.session import RunHandle


def _put_nowait_drop(queue: "asyncio.Queue[ServerEnvelope]", envelope: ServerEnvelope) -> None:
    """Insert an envelope into a bounded queue, dropping when full."""
    try:
        queue.put_nowait(envelope)
    except asyncio.QueueFull:
        return


def enqueue_threadsafe(handle: "RunHandle", envelope: ServerEnvelope) -> None:
    """Schedule an envelope insertion on the owning event loop.

    Parameters
    ----------
    handle : RunHandle
        Active run handle carrying the event loop and bounded output queue.
    envelope : ServerEnvelope
        Server envelope to enqueue.
    """
    try:
        handle.loop.call_soon_threadsafe(
            _put_nowait_drop, handle.out_queue, envelope
        )
    except RuntimeError:
        return


class WebSocketSink:
    """Result sink that enqueues envelopes from a worker thread.

    The sink never touches a WebSocket directly. It drops callbacks once the
    run handle is cancelled and schedules bounded queue insertions onto the
    owning event loop.

    Parameters
    ----------
    handle : RunHandle
        Active run handle owning the loop, queue, and correlation identity.
    envelopes : EnvelopeFactory
        Shared per-connection envelope factory assigning ordered sequences.
    """

    def __init__(self, handle: "RunHandle", envelopes: EnvelopeFactory) -> None:
        self._handle = handle
        self._envelopes = envelopes

    def _is_cancelled(self) -> bool:
        """Return whether the run handle has been cancelled."""
        return bool(
            self._handle.cancelled or self._handle.cancel_event.is_set()
        )

    def _emit(self, kind: ServerKind, payload: Any) -> None:
        """Build and schedule one envelope when the run is not cancelled."""
        if self._is_cancelled():
            return
        envelope = self._envelopes.build(
            kind,
            payload,
            correlation_id=self._handle.correlation_id,
        )
        enqueue_threadsafe(self._handle, envelope)

    def on_step(
        self, step: int, epoch_time: float, result: StepResultDTO
    ) -> None:
        """Schedule a step result frame.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        epoch_time : float
            Epoch timestamp in seconds.
        result : StepResultDTO
            Public step result payload.
        """
        del step, epoch_time
        self._emit("step_result", result)

    def on_plan(self, step: int, plan: SchedulePlanDTO) -> None:
        """Schedule a schedule plan frame.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        plan : SchedulePlanDTO
            Public schedule plan payload.
        """
        del step
        self._emit("schedule_plan", plan)

    def on_audit(self, step: int, audit: AuditRecordDTO) -> None:
        """Schedule an audit record frame.

        Parameters
        ----------
        step : int
            Zero-based epoch step index.
        audit : AuditRecordDTO
            Public audit record payload.
        """
        del step
        self._emit("audit_record", audit)


__all__ = ["WebSocketSink", "enqueue_threadsafe"]
