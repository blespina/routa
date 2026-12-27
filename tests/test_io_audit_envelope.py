"""Tests for audit records and typed WebSocket envelopes."""

import json

import pytest
from pydantic import ValidationError

from routa.io.canonical import canonical_digest
from routa.io.contracts import (
    AuditRecordDTO,
    AuditRecordEnvelopeDTO,
    ErrorCategory,
    ErrorCode,
    HostObservationDTO,
    PublicErrorDTO,
    PublicErrorEnvelopeDTO,
    RuntimeObservationDTO,
    RuntimeStatisticDTO,
    SchedulePlanEnvelopeDTO,
    SimulationPayloadEnvelopeDTO,
    StepOutcome,
    StepResultDTO,
    StepResultEnvelopeDTO,
    WsEnvelope,
)
from routa.io.mapping import (
    MappingError,
    audit_record_to_dto,
    payload_to_domain,
    plan_to_dto,
    reproducible_audit_digest,
)
from routa.solvers.alns_solver import ALNSSolver


def _runtime(wall_clock: float, iteration: int = 1) -> RuntimeObservationDTO:
    """Create a runtime observation fixture."""
    return RuntimeObservationDTO(
        wall_clock_seconds=wall_clock,
        host=HostObservationDTO(
            hostname="worker-1", platform="linux", python_version="3.14"
        ),
        statistics=(RuntimeStatisticDTO(name="iterations", value=iteration),),
    )


def test_runtime_observations_do_not_change_identity(payload_factory) -> None:
    """Changing runtime observations changes neither plan nor audit identity."""
    payload = payload_factory(max_iterations=3)
    mapped = payload_to_domain(payload)
    solution = ALNSSolver().solve(mapped.instance, mapped.config)
    plan = plan_to_dto(solution)

    first = audit_record_to_dto(payload, solution, _runtime(0.25, 3))
    second = audit_record_to_dto(payload, solution, _runtime(9.5, 99))

    assert first.reproducible == second.reproducible
    assert first.runtime != second.runtime
    assert canonical_digest(first) != canonical_digest(second)
    assert reproducible_audit_digest(first) == reproducible_audit_digest(second)
    assert first.reproducible.input_digest == canonical_digest(payload)
    assert first.reproducible.solver.config_digest == canonical_digest(
        payload.solver_config
    )
    assert first.reproducible.seed == payload.solver_config.random_seed
    assert first.reproducible.contract_version == "1"
    assert plan.plan_id == plan_to_dto(solution).plan_id


def test_audit_mapping_fails_on_mismatched_solution_identity(
    payload_factory, domain_solution_factory
) -> None:
    """Audit mapping refuses to attach observations to a foreign solution."""
    payload = payload_factory()
    foreign = domain_solution_factory(instance_id="other-sim")
    with pytest.raises(MappingError):
        audit_record_to_dto(payload, foreign, _runtime(1.0))


def test_ws_envelope_accepts_every_typed_payload_variant(
    payload_factory, domain_solution_factory
) -> None:
    """Every envelope variant carries one published payload schema."""
    payload = payload_factory()
    mapped = payload_to_domain(payload)
    solution = ALNSSolver().solve(mapped.instance, mapped.config)
    plan = plan_to_dto(solution)
    step = StepResultDTO(
        contract_version="1",
        outcome=StepOutcome.VALID_PLAN,
        plan=plan,
        error=None,
    )
    audit = AuditRecordDTO(
        reproducible=audit_record_to_dto(
            payload, solution, _runtime(1.0)
        ).reproducible,
        runtime=_runtime(1.0),
    )
    error = PublicErrorDTO(
        category=ErrorCategory.DOMAIN_REJECTION,
        code=ErrorCode.UNKNOWN_DEPOT,
        message="Unknown depot.",
    )
    variants = [
        SimulationPayloadEnvelopeDTO(kind="simulation_payload", payload=payload),
        SchedulePlanEnvelopeDTO(kind="schedule_plan", payload=plan),
        StepResultEnvelopeDTO(kind="step_result", payload=step),
        AuditRecordEnvelopeDTO(kind="audit_record", payload=audit),
        PublicErrorEnvelopeDTO(kind="public_error", payload=error),
    ]

    for index, variant in enumerate(variants):
        envelope = WsEnvelope(
            contract_version="1",
            message_id=f"msg-{index}",
            correlation_id=None if index == 0 else f"msg-{index - 1}",
            sequence=index,
            payload=variant,
        )
        encoded = envelope.model_dump_json()
        decoded = WsEnvelope.model_validate_json(encoded)
        assert decoded == envelope
        assert decoded.payload.kind == variant.kind


def test_ws_envelope_rejects_unknown_discriminator_and_extra_fields(
    payload_factory,
) -> None:
    """Envelopes reject untyped payloads, unknown kinds, and extra metadata."""
    payload = payload_factory()
    envelope = WsEnvelope(
        contract_version="1",
        message_id="m-1",
        correlation_id=None,
        sequence=1,
        payload=SimulationPayloadEnvelopeDTO(
            kind="simulation_payload", payload=payload
        ),
    )
    data = envelope.model_dump(mode="json")

    extra = json.loads(json.dumps(data))
    extra["metadata"] = {"untyped": True}
    with pytest.raises(ValidationError):
        WsEnvelope.model_validate_json(json.dumps(extra))

    unknown = json.loads(json.dumps(data))
    unknown["payload"]["kind"] = "unknown_kind"
    with pytest.raises(ValidationError):
        WsEnvelope.model_validate_json(json.dumps(unknown))

    missing_correlation = json.loads(json.dumps(data))
    del missing_correlation["correlation_id"]
    with pytest.raises(ValidationError):
        WsEnvelope.model_validate_json(json.dumps(missing_correlation))

    wrong_payload = json.loads(json.dumps(data))
    wrong_payload["payload"]["payload"] = {"not": "payload"}
    with pytest.raises(ValidationError):
        WsEnvelope.model_validate_json(json.dumps(wrong_payload))


def test_ws_envelope_schema_has_discriminated_payload_variants() -> None:
    """Each envelope variant resolves to exactly one payload schema."""
    from routa.io.schema import build_contract_schema

    defs = build_contract_schema()["$defs"]
    variants = [
        "SimulationPayloadEnvelopeDTO",
        "SchedulePlanEnvelopeDTO",
        "StepResultEnvelopeDTO",
        "AuditRecordEnvelopeDTO",
        "PublicErrorEnvelopeDTO",
    ]
    for name in variants:
        assert defs[name]["properties"]["kind"]["const"] in {
            "simulation_payload",
            "schedule_plan",
            "step_result",
            "audit_record",
            "public_error",
        }
        assert "$ref" in defs[name]["properties"]["payload"]
    assert "payload" in defs["WsEnvelope"]["properties"]
