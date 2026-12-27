"""Unit tests for the JSON envelope router and error pairing."""

import asyncio
import json
import threading

from routa.io.contracts import ErrorCode
from routa.schemas.instance import RoutingInstance
from routa.schemas.solution import RoutingSolution, SolverConfig
from routa.server.errors import ServerErrorCode
from routa.server.router import EnvelopeRouter
from routa.server.session import Session
from routa.solvers.base import BaseSolver
from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver


def _message(
    kind,
    payload,
    *,
    message_id="client-1",
    correlation_id=None,
    sequence=0,
    schema_version="1",
):
    """Serialize a client message for router tests."""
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


def _start_message(
    payload_factory,
    *,
    message_id="start-1",
    epochs=(0.0, 1.0),
    simulation_id=None,
):
    """Serialize a start_simulation command from a payload fixture."""
    payload = payload_factory(simulation_id=simulation_id or "sim-1")
    return _message(
        "start_simulation",
        {
            "payload": payload.model_dump(mode="json"),
            "epochs": list(epochs),
        },
        message_id=message_id,
    )


def _drain(session: Session):
    """Drain all currently queued server envelopes."""
    frames = []
    while True:
        try:
            frames.append(session.out_queue.get_nowait())
        except asyncio.QueueEmpty:
            return frames


def _assert_error_pair(
    frames,
    *,
    local_code: ServerErrorCode,
    public_code: ErrorCode,
    correlation_id,
    path=None,
    expected_sequence=None,
):
    """Assert two frames are a correlated validation/public error pair."""
    assert len(frames) == 2
    local, public = frames
    assert local.kind == "validation_error"
    assert public.kind == "public_error"
    assert local.correlation_id == public.correlation_id == correlation_id
    assert public.sequence == local.sequence + 1
    if expected_sequence is not None:
        assert local.sequence == expected_sequence
    assert local.payload.code is local_code
    assert local.payload.path == path
    assert public.payload.code is public_code
    assert public.payload == local.payload.to_public_error()


class BlockingSolver(BaseSolver):
    """Test solver blocking on a gate before delegating to greedy."""

    def __init__(
        self,
        gate: threading.Event,
        entered: threading.Event | None = None,
    ) -> None:
        self.gate = gate
        self.entered = entered
        self.calls = 0

    def solve(
        self, instance: RoutingInstance, config: SolverConfig
    ) -> RoutingSolution:
        """Record the call, wait for the gate, then solve."""
        self.calls += 1
        if self.entered is not None:
            self.entered.set()
        self.gate.wait(timeout=5.0)
        return GreedyHeuristicSolver().solve(instance, config)


def test_handshake_gating_and_all_validation_failures_emit_dual_frames(
    payload_factory,
) -> None:
    """Every gated failure emits local and public error frames."""

    async def scenario() -> None:
        session = Session()
        router = EnvelopeRouter(session)

        malformed = await router.handle_text("{not json")
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.MALFORMED_JSON,
            public_code=ErrorCode.MALFORMED_JSON,
            correlation_id=None,
            path=None,
            expected_sequence=0,
        )
        assert malformed.close_code == 1008

        session = Session()
        router = EnvelopeRouter(session)
        version = await router.handle_text(
            _message(
                "schema_handshake",
                {},
                message_id="v-1",
                schema_version="2",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.UNSUPPORTED_SCHEMA_VERSION,
            public_code=ErrorCode.UNSUPPORTED_CONTRACT_VERSION,
            correlation_id="v-1",
        )
        assert version.close_code == 1008

        session = Session()
        router = EnvelopeRouter(session)
        bad_handshake = await router.handle_text(
            _message(
                "schema_handshake",
                {"extra": True},
                message_id="h-bad",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.SCHEMA_VIOLATION,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="h-bad",
            path="extra",
        )
        assert bad_handshake.close_code == 1008

        session = Session()
        router = EnvelopeRouter(session)
        before = await router.handle_text(
            _start_message(payload_factory, message_id="early")
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.HANDSHAKE_REQUIRED,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="early",
        )
        assert before.close_code is None

        session = Session()
        router = EnvelopeRouter(session)
        await router.handle_text(
            _message("schema_handshake", {}, message_id="h-1")
        )
        handshake_frames = _drain(session)
        assert len(handshake_frames) == 1
        response = handshake_frames[0]
        assert response.kind == "schema_handshake"
        assert response.sequence == 0
        assert response.correlation_id == "h-1"
        assert response.payload.contract_version == "1"
        assert response.payload.supported_commands == (
            "start_simulation",
            "inject_event",
            "cancel",
        )

        second = await router.handle_text(
            _message("schema_handshake", {}, message_id="h-2")
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.UNEXPECTED_HANDSHAKE,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="h-2",
            expected_sequence=1,
        )
        assert second.close_code == 1008

        session = Session()
        router = EnvelopeRouter(session)
        await router.handle_text(
            _message("schema_handshake", {}, message_id="h-1")
        )
        _drain(session)
        unknown = await router.handle_text(
            _message("bogus_command", {}, message_id="u-1")
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.UNSUPPORTED_COMMAND,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="u-1",
        )
        assert unknown.close_code is None

        session = Session()
        router = EnvelopeRouter(session)
        await router.handle_text(
            _message("schema_handshake", {}, message_id="h-1")
        )
        _drain(session)
        payload_data = payload_factory().model_dump(mode="json")
        payload_data["nodes"][1]["demand"] = -1.0
        await router.handle_text(
            _message(
                "start_simulation",
                {"payload": payload_data, "epochs": [0.0]},
                message_id="bad-start",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.SCHEMA_VIOLATION,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="bad-start",
            path="payload.nodes.1.demand",
            expected_sequence=1,
        )

    asyncio.run(scenario())


def test_commands_duplicate_start_mismatch_event_and_cancel(
    payload_factory,
) -> None:
    """Router handles all four commands with local error mapping."""

    async def scenario() -> None:
        gate = threading.Event()
        entered = threading.Event()
        solver = BlockingSolver(gate, entered)
        session = Session(solver_factory=lambda: solver)
        router = EnvelopeRouter(session)

        await router.handle_text(
            _message("schema_handshake", {}, message_id="h-1")
        )
        _drain(session)

        await router.handle_text(
            _start_message(
                payload_factory,
                message_id="start-1",
                epochs=(0.0, 1.0),
            )
        )
        assert session.active_run is not None
        assert session.active_run.simulation_id == "sim-1"

        await router.handle_text(
            _start_message(payload_factory, message_id="start-2")
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.SIMULATION_ALREADY_RUNNING,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="start-2",
            expected_sequence=1,
        )

        await router.handle_text(
            _message(
                "inject_event",
                {
                    "simulation_id": "other",
                    "event_kind": "new_request",
                    "event": {"id": 1},
                },
                message_id="inject-mismatch",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.SIMULATION_ID_MISMATCH,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="inject-mismatch",
        )

        await router.handle_text(
            _message(
                "inject_event",
                {
                    "simulation_id": "sim-1",
                    "event_kind": "new_request",
                    "event": {"id": 1},
                },
                message_id="inject-ok",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.UNSUPPORTED_EVENT,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="inject-ok",
        )

        await router.handle_text(
            _message(
                "cancel",
                {"simulation_id": "other"},
                message_id="cancel-mismatch",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.SIMULATION_ID_MISMATCH,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="cancel-mismatch",
        )

        await asyncio.to_thread(entered.wait, 2.0)
        await router.handle_text(
            _message(
                "cancel",
                {"simulation_id": "sim-1"},
                message_id="cancel-ok",
            )
        )
        assert _drain(session) == []
        gate.set()
        await session.wait_for_run()
        frames = _drain(session)
        assert len(frames) == 1
        cancelled = frames[0]
        assert cancelled.kind == "cancelled"
        assert cancelled.payload.simulation_id == "sim-1"
        assert cancelled.correlation_id == "cancel-ok"
        assert session.active_run is None

        await router.handle_text(
            _message(
                "inject_event",
                {
                    "simulation_id": "sim-1",
                    "event_kind": "new_request",
                    "event": {},
                },
                message_id="inject-idle",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.SIMULATION_NOT_RUNNING,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="inject-idle",
        )

        await router.handle_text(
            _message(
                "cancel",
                {"simulation_id": "sim-1"},
                message_id="cancel-idle",
            )
        )
        frames = _drain(session)
        _assert_error_pair(
            frames,
            local_code=ServerErrorCode.SIMULATION_NOT_RUNNING,
            public_code=ErrorCode.SCHEMA_VIOLATION,
            correlation_id="cancel-idle",
        )

    asyncio.run(scenario())


def test_router_failure_pairs_share_correlation_and_sequence_in_queue(
    payload_factory,
) -> None:
    """Sequences are consecutive across repeated failure pairs."""

    async def scenario() -> None:
        session = Session()
        router = EnvelopeRouter(session)
        await router.handle_text(
            _message("schema_handshake", {}, message_id="h-1")
        )
        _drain(session)
        for index in range(2):
            message_id = f"bad-{index}"
            await router.handle_text(
                _message(
                    "cancel",
                    {},
                    message_id=message_id,
                )
            )
            frames = _drain(session)
            _assert_error_pair(
                frames,
                local_code=ServerErrorCode.SCHEMA_VIOLATION,
                public_code=ErrorCode.SCHEMA_VIOLATION,
                correlation_id=message_id,
                path="simulation_id",
                expected_sequence=1 + index * 2,
            )

    asyncio.run(scenario())
