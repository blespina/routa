"""Tests for the local file-based ResultSink implementation."""

import json

import pytest

from routa.io.canonical import canonical_json_text
from routa.io.contracts import (
    AuditRecordDTO,
    HostObservationDTO,
    RuntimeObservationDTO,
    RuntimeStatisticDTO,
    SchedulePlanDTO,
    StepOutcome,
)
from routa.io.mapping import plan_to_dto
from routa.sim.local_sink import LocalFileSink


def _plan(domain_solution_factory) -> SchedulePlanDTO:
    """Build a plan DTO fixture."""
    return plan_to_dto(domain_solution_factory(feasible=True))


def _audit(payload_factory, domain_solution_factory) -> AuditRecordDTO:
    """Build an audit DTO fixture."""
    from routa.io.mapping import audit_record_to_dto

    payload = payload_factory()
    solution = domain_solution_factory(feasible=True)
    runtime = RuntimeObservationDTO(
        wall_clock_seconds=0.1,
        host=HostObservationDTO(
            hostname="host", platform="linux", python_version="3.14"
        ),
        statistics=(RuntimeStatisticDTO(name="step", value=0),),
    )
    return audit_record_to_dto(payload, solution, runtime)


def _step_result(plan, outcome=StepOutcome.VALID_PLAN):
    """Build a step result DTO fixture."""
    from routa.io.contracts import StepResultDTO

    return StepResultDTO(
        contract_version="1",
        outcome=outcome,
        plan=plan,
        error=None,
    )


def test_layout_and_canonical_dto_round_trips(
    tmp_path, payload_factory, domain_solution_factory
) -> None:
    """Sink writes trace, latest plan, and latest audit under run directory."""
    plan = _plan(domain_solution_factory)
    audit = _audit(payload_factory, domain_solution_factory)
    result = _step_result(plan)
    sink = LocalFileSink(tmp_path, "run-1")

    with sink:
        sink.on_step(1, 30.0, result)
        sink.on_plan(1, plan)
        sink.on_audit(1, audit)

    run_dir = tmp_path / "run-1"
    trace_path = run_dir / "trace.jsonl"
    plan_path = run_dir / "plan.json"
    audit_path = run_dir / "audit.json"
    assert trace_path.exists()
    assert plan_path.exists()
    assert audit_path.exists()

    expected_trace = (
        canonical_json_text({"epoch_time": 30.0, "result": result, "step": 1})
        + "\n"
    )
    assert trace_path.read_text(encoding="utf-8") == expected_trace
    line = json.loads(trace_path.read_text(encoding="utf-8").splitlines()[0])
    assert line["step"] == 1
    assert line["epoch_time"] == 30.0

    assert plan_path.read_bytes() == canonical_json_text(plan).encode("utf-8")
    assert audit_path.read_bytes() == canonical_json_text(audit).encode("utf-8")

    from routa.io.contracts import AuditRecordDTO, SchedulePlanDTO, StepResultDTO

    assert SchedulePlanDTO.model_validate_json(plan_path.read_text()) == plan
    assert AuditRecordDTO.model_validate_json(audit_path.read_text()) == audit
    decoded_line = json.loads(trace_path.read_text().splitlines()[0])
    assert (
        StepResultDTO.model_validate_json(
            json.dumps(decoded_line["result"])
        ).canonical_dict()
        == result.canonical_dict()
    )

    assert sorted(path.name for path in run_dir.iterdir()) == [
        "audit.json",
        "plan.json",
        "trace.jsonl",
    ]


def test_absent_plan_and_audit_and_rerun_replacement_policy(
    tmp_path, payload_factory, domain_solution_factory
) -> None:
    """Rerun replaces owned files, truncates trace, preserves unrelated files."""
    plan = _plan(domain_solution_factory)
    audit = _audit(payload_factory, domain_solution_factory)
    result = _step_result(plan)
    run_dir = tmp_path / "run-2"

    with LocalFileSink(tmp_path, "run-2") as sink:
        sink.on_step(0, 0.0, result)
        sink.on_plan(0, plan)
        sink.on_audit(0, audit)
    keep_file = run_dir / "notes.txt"
    keep_file.write_text("keep me", encoding="utf-8")

    with LocalFileSink(tmp_path, "run-2") as sink:
        sink.on_step(0, 5.0, result)

    assert keep_file.read_text(encoding="utf-8") == "keep me"
    lines = (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["epoch_time"] == 5.0
    assert not (run_dir / "plan.json").exists()
    assert not (run_dir / "audit.json").exists()


def test_no_plan_or_audit_leaves_files_absent(
    tmp_path, domain_solution_factory
) -> None:
    """A trace-only run leaves plan and audit files absent."""
    plan = _plan(domain_solution_factory)
    result = _step_result(plan)

    with LocalFileSink(tmp_path, "trace-only") as sink:
        sink.on_step(0, 0.0, result)

    run_dir = tmp_path / "trace-only"
    assert (run_dir / "trace.jsonl").exists()
    assert not (run_dir / "plan.json").exists()
    assert not (run_dir / "audit.json").exists()


def test_close_behavior_is_idempotent_and_rejects_writes(
    tmp_path, domain_solution_factory
) -> None:
    """Closing is idempotent and prevents writes after close."""
    result = _step_result(_plan(domain_solution_factory))
    sink = LocalFileSink(tmp_path, "close-test")

    with pytest.raises(RuntimeError):
        sink.on_step(0, 0.0, result)

    with sink:
        sink.on_step(0, 0.0, result)
    sink.close()
    sink.close()

    with pytest.raises(RuntimeError):
        sink.on_step(1, 1.0, result)
