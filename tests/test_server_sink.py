"""Unit tests for the thread-safe WebSocket result sink."""

import asyncio
import threading

from routa.io.contracts import (
    AuditRecordDTO,
    HostObservationDTO,
    RuntimeObservationDTO,
    RuntimeStatisticDTO,
    StepResultDTO,
)
from routa.io.mapping import audit_record_to_dto, plan_to_dto
from routa.runner import ResultSink
from routa.runner.step import step_result_from_solution
from routa.server.envelope import EnvelopeFactory
from routa.server.session import RunHandle
from routa.server.sink import WebSocketSink


def _fixtures(payload_factory, domain_solution_factory):
    """Build step, plan, and audit DTO fixtures."""
    payload = payload_factory()
    solution = domain_solution_factory(feasible=True)
    plan = plan_to_dto(solution)
    result: StepResultDTO = step_result_from_solution(solution)
    runtime = RuntimeObservationDTO(
        wall_clock_seconds=0.1,
        host=HostObservationDTO(
            hostname="host", platform="linux", python_version="3.14"
        ),
        statistics=(RuntimeStatisticDTO(name="step", value=0),),
    )
    audit: AuditRecordDTO = audit_record_to_dto(payload, solution, runtime)
    return result, plan, audit


def _handle(loop):
    """Build a run handle tied to the current loop and a fresh queue."""
    counter = {"value": 0}

    def next_id() -> str:
        value = counter["value"]
        counter["value"] += 1
        return f"msg-{value}"

    factory = EnvelopeFactory(message_id_factory=next_id)
    handle = RunHandle(
        simulation_id="sim-1",
        correlation_id="client-start",
        cancel_event=threading.Event(),
        out_queue=asyncio.Queue(maxsize=16),
        loop=loop,
    )
    return handle, factory


def test_sink_is_result_sink_and_emits_in_runner_order(
    payload_factory, domain_solution_factory
) -> None:
    """Sink satisfies ResultSink and enqueues step, plan, audit in order."""
    result, plan, audit = _fixtures(
        payload_factory, domain_solution_factory
    )

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        handle, factory = _handle(loop)
        sink = WebSocketSink(handle, factory)
        assert isinstance(sink, ResultSink)

        await asyncio.to_thread(sink.on_step, 0, 0.0, result)
        await asyncio.to_thread(sink.on_plan, 0, plan)
        await asyncio.to_thread(sink.on_audit, 0, audit)

        frames = [
            await asyncio.wait_for(handle.out_queue.get(), timeout=1.0)
            for _ in range(3)
        ]
        assert [frame.kind for frame in frames] == [
            "step_result",
            "schedule_plan",
            "audit_record",
        ]
        assert [frame.sequence for frame in frames] == [0, 1, 2]
        assert all(
            frame.correlation_id == "client-start" for frame in frames
        )
        assert frames[0].payload == result
        assert frames[1].payload == plan
        assert frames[2].payload == audit
        assert len({frame.message_id for frame in frames}) == 3

    asyncio.run(scenario())


def test_sink_drops_callbacks_after_cancellation(
    payload_factory, domain_solution_factory
) -> None:
    """Cancelled handles drop all callbacks without enqueueing frames."""
    result, plan, audit = _fixtures(
        payload_factory, domain_solution_factory
    )

    async def scenario() -> None:
        loop = asyncio.get_running_loop()
        handle, factory = _handle(loop)
        sink = WebSocketSink(handle, factory)

        handle.cancelled = True
        sink.on_step(0, 0.0, result)
        sink.on_plan(0, plan)
        sink.on_audit(0, audit)
        await asyncio.sleep(0)
        assert handle.out_queue.empty()

        handle.cancelled = False
        handle.cancel_event.set()
        sink.on_step(0, 0.0, result)
        sink.on_plan(0, plan)
        sink.on_audit(0, audit)
        await asyncio.sleep(0)
        assert handle.out_queue.empty()

    asyncio.run(scenario())
