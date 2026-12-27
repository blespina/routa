"""Unit tests for offloaded worker execution and cooperative cancellation."""

import asyncio
import json
import os
import threading
from contextlib import suppress

from routa.io.contracts import StepOutcome
from routa.schemas.instance import RoutingInstance
from routa.schemas.solution import RoutingSolution, SolverConfig
from routa.server.router import EnvelopeRouter
from routa.server.session import Session
from routa.solvers.base import BaseSolver
from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver
from routa.solvers.greedy_then_exact_solver import GreedyThenExactSolver


def _message(kind, payload, *, message_id="m-1", sequence=0):
    """Serialize a client message for execution tests."""
    return json.dumps(
        {
            "schema_version": "1",
            "message_id": message_id,
            "correlation_id": None,
            "sequence": sequence,
            "kind": kind,
            "payload": payload,
        }
    )


def _start(payload_factory, *, message_id="start-1", epochs=(0.0, 1.0)):
    """Serialize a start_simulation command."""
    payload = payload_factory()
    return _message(
        "start_simulation",
        {
            "payload": payload.model_dump(mode="json"),
            "epochs": list(epochs),
        },
        message_id=message_id,
    )


def _drain(session: Session):
    """Drain available outbound envelopes."""
    frames = []
    while True:
        try:
            frames.append(session.out_queue.get_nowait())
        except asyncio.QueueEmpty:
            return frames


class RecordingSolver(BaseSolver):
    """Test solver recording execution thread and blocking on a gate."""

    def __init__(self, gate: threading.Event, entered: threading.Event) -> None:
        self.gate = gate
        self.entered = entered
        self.calls = 0
        self.thread_ids: list[int] = []

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Record call metadata, wait for the gate, then solve greedily."""
        self.calls += 1
        self.thread_ids.append(threading.get_ident())
        self.entered.set()
        self.gate.wait(timeout=5.0)
        return GreedyHeuristicSolver().solve(instance, config)


class InstantGreedySolver(BaseSolver):
    """Test solver returning an immediate deterministic feasible solution."""

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Delegate immediately to the greedy heuristic."""
        return GreedyHeuristicSolver().solve(instance, config)


def test_worker_thread_keeps_event_loop_responsive(
    payload_factory,
) -> None:
    """Blocking compute runs off-loop and streams ordered epoch frames."""

    async def scenario() -> None:
        gate = threading.Event()
        entered = threading.Event()
        solver = RecordingSolver(gate, entered)
        main_thread = threading.get_ident()
        session = Session(solver_factory=lambda: solver)
        router = EnvelopeRouter(session)
        await router.handle_text(_message("schema_handshake", {}))
        _drain(session)
        await router.handle_text(
            _start(payload_factory, epochs=(0.0, 1.0))
        )
        wait_deadline = asyncio.get_running_loop().time() + 2.0
        while not entered.is_set():
            assert asyncio.get_running_loop().time() < wait_deadline
            await asyncio.sleep(0.01)

        ticks = 0
        done = False

        async def ticker() -> None:
            nonlocal ticks
            while not done:
                await asyncio.sleep(0.01)
                ticks += 1

        ticker_task = asyncio.create_task(ticker())
        try:
            await asyncio.sleep(0.06)
            assert ticks >= 2
            assert solver.thread_ids
            assert solver.thread_ids[0] != main_thread
            gate.set()
            await session.wait_for_run()
        finally:
            done = True
            ticker_task.cancel()
            with suppress(asyncio.CancelledError):
                await ticker_task

        assert solver.calls == 2
        frames = _drain(session)
        assert [frame.kind for frame in frames] == [
            "step_result",
            "schedule_plan",
            "audit_record",
            "step_result",
            "schedule_plan",
            "audit_record",
            "completed",
        ]
        assert [frame.sequence for frame in frames] == list(range(1, 8))
        assert all(
            frame.correlation_id == "start-1" for frame in frames
        )
        step_frames = [
            frame for frame in frames if frame.kind == "step_result"
        ]
        assert all(
            frame.payload.outcome is StepOutcome.VALID_PLAN
            for frame in step_frames
        )

    asyncio.run(scenario())


def test_cancellation_stops_later_epochs_and_emits_cancelled(
    payload_factory,
) -> None:
    """Cancellation bounds work at the next epoch boundary."""

    async def scenario() -> None:
        gate = threading.Event()
        entered = threading.Event()
        solver = RecordingSolver(gate, entered)
        session = Session(solver_factory=lambda: solver)
        router = EnvelopeRouter(session)
        await router.handle_text(_message("schema_handshake", {}))
        _drain(session)
        await router.handle_text(
            _start(payload_factory, epochs=(0.0, 1.0, 2.0))
        )
        wait_deadline = asyncio.get_running_loop().time() + 2.0
        while not entered.is_set():
            assert asyncio.get_running_loop().time() < wait_deadline
            await asyncio.sleep(0.01)

        await router.handle_text(
            _message(
                "cancel",
                {"simulation_id": "sim-1"},
                message_id="cancel-1",
            )
        )
        assert session.active_run is not None
        assert session.active_run.cancelled is True
        gate.set()
        await session.wait_for_run()

        assert solver.calls == 1
        frames = _drain(session)
        assert [frame.kind for frame in frames] == ["cancelled"]
        assert frames[0].payload.simulation_id == "sim-1"
        assert frames[0].correlation_id == "cancel-1"
        assert session.active_run is None

    asyncio.run(scenario())


def test_server_execution_writes_no_files(
    tmp_path, payload_factory, monkeypatch
) -> None:
    """Stateless server execution creates no files in the working directory."""
    monkeypatch.chdir(tmp_path)
    before = set(os.listdir(tmp_path))

    async def scenario() -> None:
        session = Session(
            solver_factory=lambda: GreedyThenExactSolver()
        )
        router = EnvelopeRouter(session)
        await router.handle_text(_message("schema_handshake", {}))
        _drain(session)
        await router.handle_text(_start(payload_factory, epochs=(0.0,)))
        await session.wait_for_run()
        frames = _drain(session)
        assert len(frames) == 4
        assert [frame.kind for frame in frames] == [
            "step_result",
            "schedule_plan",
            "audit_record",
            "completed",
        ]

    asyncio.run(scenario())
    assert set(os.listdir(tmp_path)) == before
