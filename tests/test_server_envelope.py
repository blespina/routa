"""Unit tests for server envelope factory sequencing and serialization."""

import threading

from routa.io.canonical import canonical_json_text
from routa.server.envelope import EnvelopeFactory
from routa.server.errors import ServerErrorCode, make_validation_error
from routa.server.protocol import (
    CURRENT_CONTRACT_VERSION,
    SUPPORTED_COMMANDS,
    CancelledDTO,
    HandshakeResponsePayload,
    ServerEnvelope,
)


def _ids():
    """Return a deterministic message id factory."""
    counter = {"value": 0}

    def next_id() -> str:
        value = counter["value"]
        counter["value"] += 1
        return f"msg-{value}"

    return next_id


def test_sequence_ids_correlation_and_canonical_encoding() -> None:
    """Factory assigns fresh ids, monotonic sequences, and canonical JSON."""
    factory = EnvelopeFactory(message_id_factory=_ids())
    assert factory.sequence == 0

    first = factory.build(
        "schema_handshake",
        HandshakeResponsePayload(
            contract_version=CURRENT_CONTRACT_VERSION,
            supported_commands=SUPPORTED_COMMANDS,
        ),
        correlation_id="client-1",
    )
    second = factory.build(
        "cancelled",
        CancelledDTO(simulation_id="sim-1"),
        correlation_id="client-2",
    )

    assert (first.sequence, second.sequence) == (0, 1)
    assert (first.message_id, second.message_id) == ("msg-0", "msg-1")
    assert first.correlation_id == "client-1"
    assert second.correlation_id == "client-2"
    assert factory.sequence == 2
    assert first.payload.supported_commands == SUPPORTED_COMMANDS

    encoded = factory.encode(first)
    assert encoded == canonical_json_text(first)
    assert ServerEnvelope.model_validate_json(encoded) == first


def test_validation_pair_has_consecutive_sequences_and_shared_correlation() -> None:
    """Dual error frames share correlation and consecutive sequence numbers."""
    factory = EnvelopeFactory(message_id_factory=_ids())
    error = make_validation_error(
        ServerErrorCode.HANDSHAKE_REQUIRED, path="simulation_id"
    )
    frames = factory.build_validation_pair(error, correlation_id="client-9")
    assert len(frames) == 2
    local, public = frames
    assert local.kind == "validation_error"
    assert public.kind == "public_error"
    assert local.payload == error
    assert public.payload == error.to_public_error()
    assert local.correlation_id == public.correlation_id == "client-9"
    assert public.sequence == local.sequence + 1
    assert local.sequence == 0
    assert local.message_id != public.message_id
    assert factory.sequence == 2


def test_factory_sequences_are_unique_and_monotonic_across_threads() -> None:
    """Concurrent builds receive unique consecutive sequence numbers."""
    factory = EnvelopeFactory(message_id_factory=_ids())
    frames = []
    lock = threading.Lock()

    def build_many() -> None:
        local = []
        for _ in range(25):
            local.append(
                factory.build(
                    "cancelled",
                    CancelledDTO(simulation_id="sim-1"),
                )
            )
        with lock:
            frames.extend(local)

    threads = [threading.Thread(target=build_many) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(frames) == 100
    assert sorted(frame.sequence for frame in frames) == list(range(100))
    assert len({frame.message_id for frame in frames}) == 100
