"""End-to-end WebSocket tests for the stateless server track."""

import asyncio
import json
import threading

import pytest

websockets = pytest.importorskip("websockets")

from websockets.asyncio.client import connect  # noqa: E402
from websockets.exceptions import ConnectionClosed  # noqa: E402

from routa.schemas.instance import RoutingInstance  # noqa: E402
from routa.schemas.solution import RoutingSolution, SolverConfig  # noqa: E402
from routa.server.protocol import ServerEnvelope  # noqa: E402
from routa.server.serve import serving  # noqa: E402
from routa.solvers.base import BaseSolver  # noqa: E402
from routa.solvers.greedy_heuristic_solver import (  # noqa: E402
    GreedyHeuristicSolver,
)


def _message(
    kind,
    payload,
    *,
    message_id="client-1",
    correlation_id=None,
    sequence=0,
    schema_version="1",
):
    """Serialize a client message for WebSocket tests."""
    return json.dumps(
        {
            "schema_version": schema_version,
            "message_id": message_id,
            "correlation_id": correlation_id,
            "sequence": sequence,
            "kind": kind,
            "payload": payload,
        }
    )


def _start(payload_factory, *, message_id="start-1", epochs=(0.0,)):
    """Serialize a start_simulation command."""
    payload = payload_factory(simulation_id="sim-1")
    return _message(
        "start_simulation",
        {
            "payload": payload.model_dump(mode="json"),
            "epochs": list(epochs),
        },
        message_id=message_id,
    )


class Controller:
    """Shared controls for the switchable blocking test solver."""

    def __init__(self) -> None:
        self.block = False
        self.entered = threading.Event()
        self.gate = threading.Event()


class ControlledSolver(BaseSolver):
    """Solver that blocks on a gate only while the controller enables it."""

    def __init__(self, controller: Controller) -> None:
        self.controller = controller

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Optionally block, then solve with the greedy heuristic."""
        if self.controller.block:
            self.controller.entered.set()
            self.controller.gate.wait(timeout=5.0)
        return GreedyHeuristicSolver().solve(instance, config)


def test_websocket_end_to_end_results_cancel_and_validation_pairs(
    payload_factory,
) -> None:
    """Real server handles handshake, errors, results, and cancel."""

    async def scenario() -> None:
        controller = Controller()
        async with serving(
            port=0,
            solver_factory=lambda: ControlledSolver(controller),
        ) as server:
            port = server.sockets[0].getsockname()[1]
            uri = f"ws://127.0.0.1:{port}"
            last_sequence = -1
            message_ids = set()

            async with connect(uri, proxy=None) as websocket:
                async def receive():
                    nonlocal last_sequence
                    raw = await asyncio.wait_for(
                        websocket.recv(), timeout=5.0
                    )
                    envelope = ServerEnvelope.model_validate_json(raw)
                    assert envelope.schema_version == "1"
                    assert envelope.sequence == last_sequence + 1
                    last_sequence = envelope.sequence
                    assert envelope.message_id not in message_ids
                    message_ids.add(envelope.message_id)
                    return envelope

                await websocket.send(
                    _message("schema_handshake", {}, message_id="h-1")
                )
                handshake = await receive()
                assert handshake.kind == "schema_handshake"
                assert handshake.correlation_id == "h-1"
                assert handshake.payload.contract_version == "1"
                assert handshake.payload.supported_commands == (
                    "start_simulation",
                    "inject_event",
                    "cancel",
                )

                await websocket.send("{not json")
                local = await receive()
                public = await receive()
                assert (local.kind, public.kind) == (
                    "validation_error",
                    "public_error",
                )
                assert public.sequence == local.sequence + 1
                assert local.payload.code.value == "malformed_json"
                assert public.payload.code.value == "malformed_json"
                assert local.correlation_id is None

                await websocket.send(
                    _message(
                        "schema_handshake",
                        {},
                        message_id="bad-version",
                        schema_version="2",
                    )
                )
                local = await receive()
                public = await receive()
                assert (local.kind, public.kind) == (
                    "validation_error",
                    "public_error",
                )
                assert public.sequence == local.sequence + 1
                assert local.payload.code.value == (
                    "unsupported_schema_version"
                )
                assert public.payload.code.value == (
                    "unsupported_contract_version"
                )
                assert local.correlation_id == "bad-version"
                assert public.correlation_id == "bad-version"

                await websocket.send(
                    _start(payload_factory, message_id="start-fast")
                )
                first_run = [await receive() for _ in range(4)]
                assert [frame.kind for frame in first_run] == [
                    "step_result",
                    "schedule_plan",
                    "audit_record",
                    "completed",
                ]
                assert all(
                    frame.correlation_id == "start-fast"
                    for frame in first_run
                )
                assert first_run[0].payload.outcome.value == "valid_plan"
                assert first_run[3].payload.simulation_id == "sim-1"

                await asyncio.sleep(0.05)
                controller.block = True
                controller.entered.clear()
                controller.gate.clear()
                await websocket.send(
                    _start(
                        payload_factory,
                        message_id="start-slow",
                        epochs=(0.0, 1.0),
                    )
                )
                deadline = asyncio.get_running_loop().time() + 2.0
                while not controller.entered.is_set():
                    assert asyncio.get_running_loop().time() < deadline
                    await asyncio.sleep(0.01)

                await websocket.send(
                    _message(
                        "cancel",
                        {"simulation_id": "sim-1"},
                        message_id="cancel-1",
                    )
                )
                # A follow-up command confirms the cancel was processed before
                # the blocked worker is released.
                await websocket.send(
                    _message(
                        "inject_event",
                        {
                            "simulation_id": "sim-1",
                            "event_kind": "new_request",
                            "event": {"id": 1},
                        },
                        message_id="sync-1",
                    )
                )
                local = await receive()
                public = await receive()
                assert local.kind == "validation_error"
                assert public.kind == "public_error"
                assert local.payload.code.value == "unsupported_event"
                controller.gate.set()
                cancelled = await receive()
                assert cancelled.kind == "cancelled"
                assert cancelled.payload.simulation_id == "sim-1"
                assert cancelled.correlation_id == "cancel-1"

    asyncio.run(scenario())


def test_websocket_handshake_failure_closes_with_policy_violation() -> None:
    """Malformed pre-handshake messages flush errors then close with 1008."""

    async def scenario() -> None:
        async with serving(port=0) as server:
            port = server.sockets[0].getsockname()[1]
            uri = f"ws://127.0.0.1:{port}"
            async with connect(uri, proxy=None) as websocket:
                await websocket.send("{bad json")
                raw_local = await asyncio.wait_for(
                    websocket.recv(), timeout=5.0
                )
                raw_public = await asyncio.wait_for(
                    websocket.recv(), timeout=5.0
                )
                local = ServerEnvelope.model_validate_json(raw_local)
                public = ServerEnvelope.model_validate_json(raw_public)
                assert local.kind == "validation_error"
                assert public.kind == "public_error"
                assert local.sequence == 0
                assert public.sequence == 1

                with pytest.raises(ConnectionClosed) as closed:
                    while True:
                        await asyncio.wait_for(
                            websocket.recv(), timeout=2.0
                        )
                assert closed.value.rcvd is not None
                assert closed.value.rcvd.code == 1008

    asyncio.run(scenario())
