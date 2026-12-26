"""Per-connection in-memory session state and offloaded simulation execution."""

from __future__ import annotations

import asyncio
import threading
from dataclasses import dataclass
from typing import Any, Callable, Optional

from routa.io.contracts.snapshot import SimulationPayloadDTO
from routa.runner import RollingHorizonRunner, RunSpec
from routa.schemas.instance import RoutingInstance
from routa.schemas.solution import RoutingSolution, SolverConfig
from routa.server.envelope import EnvelopeFactory
from routa.server.errors import ServerErrorCode, make_validation_error
from routa.server.protocol import CancelledDTO, CompletedDTO, ServerEnvelope
from routa.server.sink import WebSocketSink, enqueue_threadsafe
from routa.solvers.base import BaseSolver
from routa.solvers.greedy_then_exact_solver import GreedyThenExactSolver


class _RunCancelled(BaseException):
    """Internal control-flow signal raised between epochs on cancellation."""


class _CancellableSolver(BaseSolver):
    """Solver wrapper checking cancellation before each epoch solve.

    Parameters
    ----------
    inner : BaseSolver
        Wrapped fixed-pipeline solver.
    cancel_event : threading.Event
        Cooperative cancellation flag checked between solves.
    """

    def __init__(self, inner: BaseSolver, cancel_event: threading.Event) -> None:
        self._inner = inner
        self._cancel_event = cancel_event

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Solve once unless cancellation was requested between epochs.

        Parameters
        ----------
        instance : RoutingInstance
            Domain routing instance.
        config : SolverConfig
            Domain solver configuration.

        Returns
        -------
        RoutingSolution
            Solver result from the wrapped pipeline.

        Raises
        ------
        _RunCancelled
            If cancellation was requested before this epoch began.
        """
        if self._cancel_event.is_set():
            raise _RunCancelled()
        return self._inner.solve(instance, config)


@dataclass
class RunHandle:
    """State for one active per-connection simulation run.

    Parameters
    ----------
    simulation_id : str
        Identifier of the running simulation.
    correlation_id : str
        Client message identifier that started the simulation.
    cancel_event : threading.Event
        Cooperative cancellation flag shared with the worker thread.
    out_queue : asyncio.Queue
        Bounded per-connection outbound envelope queue.
    loop : asyncio.AbstractEventLoop
        Event loop owning the queue and sender task.
    cancelled : bool, optional
        Whether cancellation has been requested, by default ``False``.
    cancel_correlation_id : str | None, optional
        Client message identifier of the accepted cancel command.
    task : asyncio.Task | None, optional
        Asyncio task wrapping the offloaded worker execution.
    cancelled_emitted : bool, optional
        Whether the worker has emitted the cancelled frame.
    """

    simulation_id: str
    correlation_id: str
    cancel_event: threading.Event
    out_queue: "asyncio.Queue[ServerEnvelope]"
    loop: asyncio.AbstractEventLoop
    cancelled: bool = False
    cancel_correlation_id: Optional[str] = None
    task: Optional["asyncio.Task[None]"] = None
    cancelled_emitted: bool = False


def _execute_run(
    handle: RunHandle,
    payload: SimulationPayloadDTO,
    epochs: tuple[float, ...],
    solver_factory: Callable[[], BaseSolver],
    envelopes: EnvelopeFactory,
) -> bool:
    """Execute one runner pipeline in a worker thread.

    Cancellation is checked between epoch solves; a CPU-bound solve already in
    progress cannot be preempted mid-call by a thread.

    Parameters
    ----------
    handle : RunHandle
        Active run handle.
    payload : SimulationPayloadDTO
        Snapshot simulation payload.
    epochs : tuple[float, ...]
        Ordered epoch timestamps.
    solver_factory : Callable[[], BaseSolver]
        Factory producing the fixed solver pipeline for this run.
    envelopes : EnvelopeFactory
        Shared per-connection envelope factory.

    Returns
    -------
    bool
        True if the run completed all epochs successfully, False otherwise.
    """
    sink = WebSocketSink(handle, envelopes)
    solver = _CancellableSolver(solver_factory(), handle.cancel_event)
    runner = RollingHorizonRunner(solver)
    spec = RunSpec(
        run_id=handle.simulation_id,
        payload=payload,
        epochs=epochs,
    )
    try:
        runner.run(spec, sink)
    except _RunCancelled:
        return False
    except Exception:
        error = make_validation_error(ServerErrorCode.INTERNAL_ERROR)
        for envelope in envelopes.build_validation_pair(
            error, correlation_id=handle.correlation_id
        ):
            enqueue_threadsafe(handle, envelope)
        return False
    if handle.cancel_event.is_set():
        return False
    envelope = envelopes.build(
        "completed",
        CompletedDTO(simulation_id=handle.simulation_id),
        correlation_id=handle.correlation_id,
    )
    enqueue_threadsafe(handle, envelope)
    return True


class Session:
    """Per-connection state, outbound queue, and offloaded execution control.

    Parameters
    ----------
    max_queue_size : int, optional
        Maximum number of queued outbound envelopes, by default ``256``.
    solver_factory : Callable[[], BaseSolver] | None, optional
        Factory producing the solver pipeline; defaults to the fixed
        :class:`GreedyThenExactSolver` pipeline.
    envelopes : EnvelopeFactory | None, optional
        Shared envelope factory; defaults to a fresh per-connection factory.
    """

    def __init__(
        self,
        *,
        max_queue_size: int = 256,
        solver_factory: Optional[Callable[[], BaseSolver]] = None,
        envelopes: Optional[EnvelopeFactory] = None,
    ) -> None:
        if max_queue_size < 1:
            raise ValueError("max_queue_size must be positive")
        self.out_queue: "asyncio.Queue[ServerEnvelope]" = asyncio.Queue(
            maxsize=max_queue_size
        )
        self.envelopes = envelopes or EnvelopeFactory()
        self.handshaken = False
        self.active_run: Optional[RunHandle] = None
        self._solver_factory = solver_factory or GreedyThenExactSolver

    async def emit_error(
        self,
        code: ServerErrorCode,
        *,
        correlation_id: Optional[str],
        path: Optional[str] = None,
    ) -> None:
        """Enqueue paired validation_error and public_error frames.

        Parameters
        ----------
        code : ServerErrorCode
            Authoritative server-local error code.
        correlation_id : str | None
            Triggering client message identifier.
        path : str | None, optional
            Dotted structural error path, by default ``None``.
        """
        error = make_validation_error(code, path=path)
        for envelope in self.envelopes.build_validation_pair(
            error, correlation_id=correlation_id
        ):
            await self.out_queue.put(envelope)

    def start_run(
        self,
        payload: SimulationPayloadDTO,
        epochs: tuple[float, ...],
        *,
        correlation_id: str,
    ) -> RunHandle:
        """Start one offloaded simulation task for this connection.

        Parameters
        ----------
        payload : SimulationPayloadDTO
            Snapshot simulation payload.
        epochs : tuple[float, ...]
            Ordered epoch timestamps.
        correlation_id : str
            Client message identifier that triggered the run.

        Returns
        -------
        RunHandle
            Active run handle.

        Raises
        ------
        RuntimeError
            If a simulation is already active on this connection.
        """
        if self.active_run is not None:
            raise RuntimeError("a simulation is already running")
        loop = asyncio.get_running_loop()
        handle = RunHandle(
            simulation_id=payload.simulation_id,
            correlation_id=correlation_id,
            cancel_event=threading.Event(),
            out_queue=self.out_queue,
            loop=loop,
        )
        self.active_run = handle
        handle.task = asyncio.create_task(
            self._run_worker(handle, payload, epochs)
        )
        return handle

    async def _run_worker(
        self,
        handle: RunHandle,
        payload: SimulationPayloadDTO,
        epochs: tuple[float, ...],
    ) -> None:
        """Run the worker in a thread and clear active state on completion."""
        try:
            await asyncio.to_thread(
                _execute_run,
                handle,
                payload,
                epochs,
                self._solver_factory,
                self.envelopes,
            )
        finally:
            emit_cancelled = (
                handle.cancel_event.is_set()
                and not handle.cancelled_emitted
            )
            if emit_cancelled:
                handle.cancelled_emitted = True
            if self.active_run is handle:
                self.active_run = None
            if emit_cancelled:
                envelope = self.envelopes.build(
                    "cancelled",
                    CancelledDTO(simulation_id=handle.simulation_id),
                    correlation_id=(
                        handle.cancel_correlation_id
                        or handle.correlation_id
                    ),
                )
                await self.out_queue.put(envelope)

    async def wait_for_run(self) -> None:
        """Wait for the currently active simulation task to complete."""
        handle = self.active_run
        if handle is not None and handle.task is not None:
            await asyncio.gather(handle.task, return_exceptions=True)

    def request_cancel(self) -> None:
        """Signal cancellation for the active run without blocking."""
        handle = self.active_run
        if handle is not None:
            handle.cancelled = True
            handle.cancel_event.set()

    async def send_loop(self, websocket: Any) -> None:
        """Send queued envelopes over a WebSocket until cancelled.

        Parameters
        ----------
        websocket : Any
            Connected server WebSocket protocol object with an async ``send``.
        """
        while True:
            envelope = await self.out_queue.get()
            try:
                await websocket.send(self.envelopes.encode(envelope))
            finally:
                self.out_queue.task_done()


__all__ = ["RunHandle", "Session"]
