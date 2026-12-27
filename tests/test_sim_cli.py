"""End-to-end tests for the local `routa sim` command."""

import json

from routa.cli import main
from routa.io.contracts import (
    AuditRecordDTO,
    SchedulePlanDTO,
    StepOutcome,
    StepResultDTO,
)


def _write_scenario(path, payload_factory, **overrides):
    """Write a scenario file for CLI tests."""
    data = {
        "scenario_version": "1",
        "run_id": "demo-001",
        "payload": payload_factory().model_dump(mode="json"),
        "epochs": [0.0, 30.0],
    }
    data.update(overrides)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_sim_cli_end_to_end_with_explicit_out(
    tmp_path, payload_factory, capsys
) -> None:
    """CLI runs the fixed greedy->exact pipeline without stdout output."""
    scenario_path = _write_scenario(tmp_path / "scenario.json", payload_factory)
    out_dir = tmp_path / "output"

    exit_code = main(
        ["sim", str(scenario_path), "--out", str(out_dir)]
    )

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    assert captured.err == ""

    run_dir = out_dir / "demo-001"
    assert sorted(path.name for path in run_dir.iterdir()) == [
        "audit.json",
        "plan.json",
        "trace.jsonl",
    ]
    trace_lines = (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(trace_lines) == 2
    results = [
        StepResultDTO.model_validate_json(
            json.dumps(json.loads(line)["result"])
        )
        for line in trace_lines
    ]
    assert all(result.outcome is StepOutcome.VALID_PLAN for result in results)
    plan = SchedulePlanDTO.model_validate_json(
        (run_dir / "plan.json").read_text(encoding="utf-8")
    )
    audit = AuditRecordDTO.model_validate_json(
        (run_dir / "audit.json").read_text(encoding="utf-8")
    )
    assert plan.plan_id.startswith("sha256:")
    assert audit.reproducible.solver.name == "GreedyThenExactSolver"


def test_sim_cli_default_out_directory(
    tmp_path, payload_factory, capsys, monkeypatch
) -> None:
    """Omitting --out writes under the default runs directory."""
    monkeypatch.chdir(tmp_path)
    scenario_path = _write_scenario(tmp_path / "scenario.json", payload_factory)

    exit_code = main(["sim", str(scenario_path)])

    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == ""
    run_dir = tmp_path / "runs" / "demo-001"
    assert (run_dir / "trace.jsonl").exists()
    assert (run_dir / "plan.json").exists()
    assert (run_dir / "audit.json").exists()


def test_sim_cli_invalid_scenario_exits_two(tmp_path, capsys) -> None:
    """Invalid scenario input exits 2 with one concise stderr line."""
    bad_path = tmp_path / "bad.json"
    bad_path.write_text("{not json", encoding="utf-8")

    exit_code = main(["sim", str(bad_path), "--out", str(tmp_path / "out")])
    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1
    assert captured.err.strip()

    missing_exit = main(
        ["sim", str(tmp_path / "missing.json"), "--out", str(tmp_path / "out")]
    )
    captured = capsys.readouterr()
    assert missing_exit == 2
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1


def test_sim_cli_unknown_scenario_field_exits_two(
    tmp_path, payload_factory, capsys
) -> None:
    """Strict scenario validation failures map to exit code 2."""
    scenario_path = _write_scenario(
        tmp_path / "scenario.json", payload_factory, solver="greedy"
    )

    exit_code = main(["sim", str(scenario_path), "--out", str(tmp_path / "out")])

    captured = capsys.readouterr()
    assert exit_code == 2
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1


def test_sim_cli_hard_step_failure_exits_one(
    tmp_path, payload_factory, capsys
) -> None:
    """A domain-rejected step stops the run and exits 1."""
    payload_data = payload_factory().model_dump(mode="json")
    payload_data["nodes"].append(dict(payload_data["nodes"][1]))
    scenario_path = _write_scenario(
        tmp_path / "scenario.json", payload_factory, payload=payload_data
    )
    out_dir = tmp_path / "out"

    exit_code = main(["sim", str(scenario_path), "--out", str(out_dir)])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1
    run_dir = out_dir / "demo-001"
    lines = (run_dir / "trace.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    result = StepResultDTO.model_validate_json(
        json.dumps(json.loads(lines[0])["result"])
    )
    assert result.outcome is StepOutcome.DOMAIN_REJECTED
    assert not (run_dir / "plan.json").exists()
    assert not (run_dir / "audit.json").exists()
