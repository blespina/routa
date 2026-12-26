"""Tests for the stateless WebSocket client and envelope factory."""

import asyncio
import copy
import json
import threading
import time

import pytest

websockets = pytest.importorskip("websockets")

from routa.io.canonical import canonical_json_text  # noqa: E402
from routa.schemas.instance import RoutingInstance  # noqa: E402
from routa.schemas.solution import (  # noqa: E402
    RouteAssignment as DomainRouteAssignment,
)
from routa.schemas.solution import (  # noqa: E402
    RoutingSolution,
    SolutionMetrics,
    SolverConfig,
)
from routa.server.envelope import EnvelopeFactory  # noqa: E402
from routa.server.errors import ServerErrorCode, make_validation_error  # noqa: E402
from routa.server.protocol import (  # noqa: E402
    SUPPORTED_COMMANDS,
    CancelPayload,
    EmptyPayload,
)
from routa.server.serve import serving  # noqa: E402
from routa.sim.scenario import parse_scenario  # noqa: E402
from routa.solvers.base import BaseSolver  # noqa: E402
from routa.ui.sample_scenario import DEFAULT_SCENARIO_DICT  # noqa: E402
from routa.ui.ws_client import (  # noqa: E402
    ClientEnvelopeFactory,
    ClientErrorEntry,
    WsClient,
)


def _scenario(epochs=None) -> object:
    """Build a scenario from the default document, overriding epochs."""
    document = copy.deepcopy(DEFAULT_SCENARIO_DICT)
    if epochs is not None:
        document["epochs"] = epochs
    return parse_scenario(json.dumps(document))


def _fake_solution() -> RoutingSolution:
    """Build a minimal valid routing solution."""
    return RoutingSolution(
        instance_id="sim-1",
        routes=[
            DomainRouteAssignment(
                vehicle_id=1,
                route=[0, 1, 0],
                arrival_times=[0.0, 5.0, 10.0],
                departure_times=[0.0, 6.0, 10.0],
            )
        ],
        metrics=SolutionMetrics(
            total_distance=10.0,
            total_travel_time=10.0,
            total_wait_time=0.0,
            is_feasible=True,
            computation_time=0.1,
            objective_value=12.0,
            deferred_count=0,
        ),
        solver_name="FakeSolver",
    )


class FakeSolver(BaseSolver):
    """Immediate fake solver returning a fixed solution."""

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Return the fixed fake solution."""
        return _fake_solution()


class BlockingSolver(BaseSolver):
    """Solver that blocks in the first solve until the gate is set."""

    def __init__(self) -> None:
        """Initialize the entered and gate events."""
        self.entered = threading.Event()
        self.gate = threading.Event()

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Block until the gate is set, then return the fake solution."""
        self.entered.set()
        assert self.gate.wait(timeout=5.0)
        return _fake_solution()


class FakeWebSocket:
    """Fake WebSocket that replays scripted frames."""

    def __init__(self, frames: list) -> None:
        """Store the scripted frames."""
        self._frames = list(frames)

    async def recv(self):
        """Return the next scripted frame or block forever."""
        if self._frames:
            return self._frames.pop(0)
        await asyncio.Event().wait()


def test_client_envelope_factory_sequence_starts_at_zero() -> None:
    """Client envelope sequences are monotonic and start at zero."""
    factory = ClientEnvelopeFactory()
    assert factory.sequence == 0
    first = factory.build("schema_handshake", {})
    second = factory.build("schema_handshake", {})
    assert first.sequence == 0
    assert second.sequence == 1
    assert factory.sequence == 2
    assert first.message_id != second.message_id


def test_client_envelope_factory_payload_conversion() -> None:
    """Client envelope payloads are converted to their strict models."""
    factory = ClientEnvelopeFactory()
    handshake = factory.build("schema_handshake", {})
    assert isinstance(handshake.payload, EmptyPayload)
    cancel = factory.build(
        "cancel",
        CancelPayload(simulation_id="sim-1"),
    )
    assert isinstance(cancel.payload, CancelPayload)
    assert cancel.payload.simulation_id == "sim-1"


def test_client_envelope_factory_correlation_id() -> None:
    """correlation_id is tracked on client envelopes."""
    factory = ClientEnvelopeFactory()
    envelope = factory.build(
        "cancel",
        CancelPayload(simulation_id="sim-1"),
        correlation_id="msg-1",
    )
    assert envelope.correlation_id == "msg-1"


def _start_without_handshake() -> None:
    """Verify that starting a simulation before the handshake raises."""

    async def body() -> None:
        client = WsClient()
        with pytest.raises(RuntimeError):
            await client.start_simulation(_scenario())

    asyncio.run(body())


def test_ws_client_start_simulation_requires_handshake() -> None:
    """Starting a simulation before the handshake raises."""
    _start_without_handshake()


async def _handshake_and_start() -> None:
    """Exercise handshake, start_simulation frames, concurrent start, and completion."""
    blocking = BlockingSolver()
    async with serving(port=0, solver_factory=lambda: blocking) as server:
        port = server.sockets[0].getsockname()[1]
        uri = f"ws://127.0.0.1:{port}"
        client = WsClient(uri)
        await client.connect()
        snapshot = client.snapshot
        assert snapshot.handshake is not None
        assert snapshot.supported_commands == SUPPORTED_COMMANDS
        scenario = _scenario(epochs=[0.0, 1.0])
        await client.start_simulation(scenario)
        deadline = time.monotonic() + 5.0
        while not blocking.entered.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert blocking.entered.is_set()
        assert snapshot.active_simulation_id == "sim-1"
        with pytest.raises(RuntimeError):
            await client.start_simulation(_scenario())
        blocking.gate.set()
        deadline = time.monotonic() + 5.0
        while snapshot.active_simulation_id is not None and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert snapshot.active_simulation_id is None
        await client.disconnect()


def test_ws_client_handshake_and_start() -> None:
    """Handshake is recorded and start_simulation frames arrive."""
    asyncio.run(_handshake_and_start())


async def _cancel_flow() -> None:
    """Cancel a blocked run and mark the snapshot cancelled."""
    blocking = BlockingSolver()

    async with serving(port=0, solver_factory=lambda: blocking) as server:
        port = server.sockets[0].getsockname()[1]
        uri = f"ws://127.0.0.1:{port}"
        client = WsClient(uri)
        await client.connect()
        scenario = _scenario(epochs=[0.0, 1.0])
        await client.start_simulation(scenario)
        deadline = time.monotonic() + 5.0
        while not blocking.entered.is_set() and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert blocking.entered.is_set()
        await client.cancel()
        blocking.gate.set()
        deadline = time.monotonic() + 5.0
        while not client.snapshot.cancelled and time.monotonic() < deadline:
            await asyncio.sleep(0.01)
        assert client.snapshot.cancelled
        assert client.snapshot.active_simulation_id is None
        await client.disconnect()


def test_ws_client_cancel_flow() -> None:
    """Cancel stops a blocked run and marks the snapshot cancelled."""
    asyncio.run(_cancel_flow())


async def _malformed_inbound_frame() -> None:
    """Verify that a malformed inbound frame sets a safe connection error."""
    client = WsClient()
    client._websocket = FakeWebSocket([b"not json"])
    client._factory = ClientEnvelopeFactory()
    task = client.receive_loop()
    await asyncio.sleep(0.1)
    assert client.snapshot.connection_error == "malformed inbound frame"
    task.cancel()


def test_ws_client_malformed_inbound_frame() -> None:
    """Verify that a malformed inbound frame sets a safe connection error."""
    asyncio.run(_malformed_inbound_frame())


async def _error_pair_frames() -> None:
    """Collapse a validation_error/public_error pair into one entry."""
    error = make_validation_error(
        ServerErrorCode.SCHEMA_VIOLATION,
        path="payload.nodes",
    )
    envelopes = EnvelopeFactory().build_validation_pair(
        error,
        correlation_id="corr-1",
    )
    raw_frames = [canonical_json_text(envelope) for envelope in envelopes]

    client = WsClient()
    client._websocket = FakeWebSocket(raw_frames)
    client._factory = ClientEnvelopeFactory()
    task = client.receive_loop()
    await asyncio.sleep(0.1)
    assert len(client.snapshot.errors) == 1
    entry = client.snapshot.errors[0]
    assert isinstance(entry, ClientErrorEntry)
    assert entry.code == "schema_violation"
    assert entry.path == "payload.nodes"
    assert entry.category == "malformed_message"
    assert entry.public_code == "schema_violation"
    task.cancel()


def test_ws_client_collapses_error_pair() -> None:
    """Collapse a validation_error/public_error pair into one entry."""
    asyncio.run(_error_pair_frames())
