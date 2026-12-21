"""Unit tests for deterministic JSON Schema publication."""

from pathlib import Path

from routa.io.schema import (
    build_contract_schema,
    render_contract_schema,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = REPO_ROOT / "schemas" / "transport-v1.schema.json"


def test_schema_generation_is_deterministic() -> None:
    """Schema generation is deterministic across runs."""
    first = build_contract_schema()
    second = build_contract_schema()
    assert first == second
    assert render_contract_schema() == render_contract_schema()


def test_checked_in_schema_artifact_is_current() -> None:
    """Regeneration leaves the checked-in schema artifact unchanged."""
    assert SCHEMA_PATH.exists()
    assert SCHEMA_PATH.read_text(encoding="utf-8") == render_contract_schema()


def test_schema_publishes_roots_discriminators_and_structural_rules() -> None:
    """Published schema exposes roots, typed payload variants, and strictness."""
    schema = build_contract_schema()
    assert schema["$schema"] == "https://json-schema.org/draft/2020-12/schema"
    defs = schema["$defs"]
    for name in (
        "SimulationPayloadDTO",
        "SchedulePlanDTO",
        "StepResultDTO",
        "AuditRecordDTO",
        "WsEnvelope",
    ):
        assert name in defs
    for variant in (
        "SimulationPayloadEnvelopeDTO",
        "SchedulePlanEnvelopeDTO",
        "StepResultEnvelopeDTO",
        "AuditRecordEnvelopeDTO",
        "PublicErrorEnvelopeDTO",
    ):
        assert variant in defs
    assert defs["NodeDTO"]["additionalProperties"] is False
    assert defs["NodeDTO"]["required"]
    rendered = render_contract_schema()
    assert '"discriminator"' in rendered
    assert '"oneOf"' in rendered or '"anyOf"' in rendered
