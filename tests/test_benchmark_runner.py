"""Tests for benchmark runner isolation, aggregation, writers, and CLI."""

import csv
import json

import pytest

from routa.benchmark import cli as benchmark_cli
from routa.benchmark import runner as benchmark_runner
from routa.benchmark.instances import FAMILIES, generate_instance
from routa.benchmark.runner import (
    BenchmarkConfig,
    BenchmarkRecord,
    Outcome,
    SolveTimeoutError,
    _child_result_for_spec,
    aggregate_summary,
    compute_gaps,
    resolve_suite_families,
    run_benchmark,
    run_from_args,
    solve_one,
    write_outputs,
)


def _ok_payload(objective: float, *, optimal: bool = False) -> dict:
    """Build a successful child payload."""
    return {
        "status": "ok",
        "feasible": True,
        "objective": objective,
        "deferral_cost": 1.0,
        "travel_cost": objective - 2.0,
        "reassignment_cost": 1.0,
        "wall_clock_s": 0.05,
        "computation_time_s": 0.04,
        "phase_timings": {
            "model_build_s": 0.01,
            "highs_solve_s": 0.02,
            "validation_s": 0.005,
        },
        "termination_condition": "optimal" if optimal else None,
        "mip_gap": 0.0 if optimal else None,
        "solution_digest": f"sha256:{objective}",
    }


def test_solve_one_handles_ok_timeout_error_and_infeasible() -> None:
    """Executor outcomes map to distinct statuses without imputing zero."""
    descriptor = generate_instance("smoke", 101)

    def timeout_executor(payload, timeout):
        raise SolveTimeoutError("watchdog")

    timeout_record = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=timeout_executor,
    )
    assert timeout_record.status == "timeout"
    assert timeout_record.feasible is False
    assert timeout_record.objective is None
    assert "watchdog" in (timeout_record.error or "")

    def error_executor(payload, timeout):
        raise RuntimeError("child crashed")

    error_record = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=error_executor,
    )
    assert error_record.status == "error"
    assert error_record.objective is None
    assert "child crashed" in (error_record.error or "")

    infeasible_record = solve_one(
        descriptor,
        variant="greedy",
        time_limit_s=1.0,
        executor=lambda payload, timeout: {
            "status": "infeasible",
            "feasible": False,
            "wall_clock_s": 0.01,
        },
    )
    assert infeasible_record.status == "infeasible"
    assert infeasible_record.feasible is False
    assert infeasible_record.objective is None

    ok_record = solve_one(
        descriptor,
        variant="greedy",
        time_limit_s=1.0,
        executor=lambda payload, timeout: _ok_payload(12.0),
    )
    assert ok_record.status == "ok"
    assert ok_record.feasible is True
    assert ok_record.objective == pytest.approx(12.0)
    assert ok_record.phase_timings["model_build_s"] == pytest.approx(0.01)
    assert ok_record.solver == "GreedyHeuristicSolver"


def test_run_benchmark_aggregates_and_computes_gaps() -> None:
    """Aggregation separates statuses and computes optimal/best gaps."""
    calls = {"count": 0}

    def fake_executor(payload, timeout):
        calls["count"] += 1
        variant = payload["variant"]
        if variant == "exact":
            return _ok_payload(10.0, optimal=True)
        if variant == "greedy":
            if calls["count"] % 2 == 0:
                return _ok_payload(12.0)
            raise SolveTimeoutError("slow")
        if variant == "pipeline":
            return {"status": "infeasible", "feasible": False, "wall_clock_s": 0.02}
        return {"status": "error", "feasible": False, "wall_clock_s": 0.01, "error": "x"}

    config = BenchmarkConfig(
        suite="smoke",
        solvers=["greedy", "exact", "exact_warm", "pipeline"],
        time_limits=[1.0],
        repeats=2,
        seeds=[101],
        warmup=False,
        out_dir="unused",
    )
    report = run_benchmark(config, executor=fake_executor)

    assert len(report.records) == 8
    by_variant = {}
    for record in report.records:
        by_variant.setdefault(record.variant, []).append(record)
    assert [r.status for r in by_variant["exact"]] == ["ok", "ok"]
    assert by_variant["exact"][0].gap_to_optimal_pct == pytest.approx(0.0)
    assert by_variant["exact"][0].gap_to_best_pct == pytest.approx(0.0)
    assert sorted(r.status for r in by_variant["greedy"]) == ["ok", "timeout"]
    assert all(r.objective is None for r in by_variant["greedy"] if r.status == "timeout")
    assert all(r.status == "infeasible" for r in by_variant["pipeline"])
    assert all(r.status == "error" for r in by_variant["exact_warm"])

    greedy_summary = [
        item for item in report.summary if item.variant == "greedy"
    ][0]
    assert greedy_summary.runs == 2
    assert greedy_summary.feasible_rate == pytest.approx(0.5)
    assert greedy_summary.timeout_count == 1
    assert greedy_summary.best_objective == pytest.approx(12.0)
    assert greedy_summary.median_gap_to_optimal_pct is None
    assert greedy_summary.median_gap_to_best_pct == pytest.approx(20.0)

    exact_summary = [
        item for item in report.summary if item.variant == "exact"
    ][0]
    assert exact_summary.best_objective == pytest.approx(10.0)
    assert exact_summary.median_phase_timings["model_build_s"] == pytest.approx(0.01)

    pipeline_summary = [
        item for item in report.summary if item.variant == "pipeline"
    ][0]
    assert pipeline_summary.infeasible_count == 2
    assert pipeline_summary.best_objective is None
    assert pipeline_summary.feasible_rate == 0.0


def test_outputs_roundtrip_json_csv_markdown(tmp_path) -> None:
    """All benchmark artifacts are written and JSON/CSV round-trip."""
    descriptor = generate_instance("smoke", 101)
    record = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=lambda payload, timeout: _ok_payload(10.0, optimal=True),
    )
    config = BenchmarkConfig(
        suite="smoke",
        solvers=["exact"],
        time_limits=[1.0],
        repeats=1,
        seeds=[101],
        warmup=False,
        out_dir=str(tmp_path),
    )
    report = run_benchmark(
        config,
        executor=lambda payload, timeout: _ok_payload(10.0, optimal=True),
    )
    assert record.status == "ok"
    written = write_outputs(report, tmp_path, "both")
    assert set(written) == {
        "benchmark_json",
        "results_csv",
        "summary_csv",
        "report_md",
    }

    payload = json.loads((tmp_path / "benchmark.json").read_text(encoding="utf-8"))
    assert set(payload) == {
        "environment",
        "config",
        "suite_manifest",
        "records",
        "summary",
        "total_runtime_s",
    }
    assert len(payload["records"]) == 1
    assert payload["records"][0]["status"] == "ok"
    assert payload["summary"][0]["best_objective"] == pytest.approx(10.0)
    assert "pyomo" in payload["environment"]
    assert "git_sha" in payload["environment"]

    with (tmp_path / "results.csv").open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 1
    assert rows[0]["status"] == "ok"
    assert rows[0]["outcome"] == "proven_optimal"
    assert rows[0]["extraction_invalid"] == "false"
    assert "mip_node_count" in rows[0]
    assert "mip_dual_bound" in rows[0]
    assert json.loads(rows[0]["features"])
    assert json.loads(rows[0]["phase_timings"])["highs_solve_s"] == pytest.approx(0.02)

    with (tmp_path / "summary.csv").open(encoding="utf-8") as handle:
        summary_rows = list(csv.DictReader(handle))
    assert len(summary_rows) == 1
    assert float(summary_rows[0]["best_objective"]) == pytest.approx(10.0)
    assert float(summary_rows[0]["median_model_build_s"]) == pytest.approx(0.01)

    markdown = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "# Routa Solver Benchmark Report" in markdown
    assert "exact" in markdown
    assert "Diagnostics Summary" in markdown
    assert "Performance Saturation" in markdown
    assert "mip_node_count" in markdown


def test_cli_run_from_args_writes_artifacts(tmp_path) -> None:
    """The benchmark CLI handler parses arguments and writes artifacts."""
    parser = benchmark_cli.build_parser()
    args = parser.parse_args(
        [
            "--suite",
            "smoke",
            "--solvers",
            "greedy",
            "--time-limits",
            "1",
            "--repeats",
            "1",
            "--seeds",
            "101",
            "--no-warmup",
            "--out",
            str(tmp_path / "out"),
        ]
    )
    exit_code = run_from_args(
        args,
        executor=lambda payload, timeout: _ok_payload(10.0),
    )
    assert exit_code == 0
    for name in ("benchmark.json", "results.csv", "summary.csv", "report.md"):
        assert (tmp_path / "out" / name).exists()


def test_cli_rejects_unknown_solver(tmp_path, capsys) -> None:
    """Invalid CLI solver selections return exit code 2."""
    parser = benchmark_cli.build_parser()
    args = parser.parse_args(
        [
            "--suite",
            "smoke",
            "--solvers",
            "nope",
            "--no-warmup",
            "--out",
            str(tmp_path / "out"),
        ]
    )
    assert run_from_args(args) == 2
    assert "unknown solver" in capsys.readouterr().err


def test_real_subprocess_greedy_smoke() -> None:
    """Default subprocess executor runs a real greedy smoke solve."""
    descriptor = generate_instance("smoke", 101)
    record = solve_one(
        descriptor,
        variant="greedy",
        time_limit_s=1.0,
        repeat=1,
    )
    assert record.status == "ok"
    assert record.feasible is True
    assert record.objective is not None
    assert record.objective > 0.0
    assert record.solution_digest is not None
    assert record.wall_clock_s > 0.0


def test_aggregate_summary_handles_empty_and_unsorted() -> None:
    """Empty records aggregate to an empty summary."""
    assert aggregate_summary([]) == []


def test_suite_resolution_rules() -> None:
    """Quick mode resolves to smoke and unknown suites fail."""
    assert resolve_suite_families("full", quick=False) == list(FAMILIES)
    assert resolve_suite_families("full", quick=True) == ["smoke"]
    assert resolve_suite_families("smoke,tight_tw") == ["smoke", "tight_tw"]
    with pytest.raises(ValueError):
        resolve_suite_families("unknown-family")


@pytest.mark.parametrize(
    ("payload", "expected_outcome"),
    [
        (
            {
                "status": "ok",
                "feasible": True,
                "objective": 10.0,
                "termination_condition": "optimal",
                "mip_gap": 0.0,
            },
            "proven_optimal",
        ),
        (
            {
                "status": "ok",
                "feasible": True,
                "objective": 10.0,
                "termination_condition": "maxTimeLimit",
                "mip_gap": 0.25,
            },
            "time_limit_incumbent",
        ),
        (
            {
                "status": "ok",
                "feasible": True,
                "objective": 10.0,
            },
            "heuristic_feasible",
        ),
        (
            {
                "status": "infeasible",
                "feasible": False,
                "termination_condition": "infeasible",
            },
            "proven_infeasible",
        ),
        (
            {
                "status": "infeasible",
                "feasible": False,
                "termination_condition": "maxTimeLimit",
                "mip_gap": 0.3,
            },
            "time_limit_no_incumbent",
        ),
        (
            {
                "status": "infeasible",
                "feasible": False,
                "termination_condition": "optimal",
                "invalid_solution": True,
            },
            "invalid_extraction",
        ),
        (
            {
                "status": "infeasible",
                "feasible": False,
                "termination_condition": "optimal",
                "extraction_invalid": True,
            },
            "invalid_extraction",
        ),
        (
            {
                "status": "infeasible",
                "feasible": False,
                "termination_condition": "optimal",
            },
            "proven_infeasible",
        ),
        (
            {
                "status": "infeasible",
                "feasible": False,
            },
            "heuristic_infeasible",
        ),
        (
            {
                "status": "timeout",
                "feasible": False,
                "wall_clock_s": 2.0,
            },
            "watchdog_timeout",
        ),
        (
            {
                "status": "error",
                "feasible": False,
                "error": "boom",
            },
            "solver_error",
        ),
    ],
)
def test_outcome_classification_taxonomy(payload, expected_outcome) -> None:
    """Every outcome category is derived from status and solver diagnostics."""
    descriptor = generate_instance("smoke", 101)
    record = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=lambda request, timeout: dict(payload),
    )
    assert isinstance(record.outcome, Outcome)
    assert record.outcome is Outcome(expected_outcome)
    assert record.outcome == expected_outcome


def test_outcome_enum_accepts_legacy_labels_and_missing_values() -> None:
    """Legacy empty/None/name outcomes resolve to canonical enum members."""
    descriptor = generate_instance("smoke", 101)
    base = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=lambda request, timeout: _ok_payload(10.0, optimal=True),
    ).model_dump(mode="json")

    for legacy in ("", None):
        record = BenchmarkRecord.model_validate({**base, "outcome": legacy})
        assert record.outcome is Outcome.PROVEN_OPTIMAL

    legacy_label = BenchmarkRecord.model_validate(
        {**base, "outcome": "invalid_solution"}
    )
    assert legacy_label.outcome is Outcome.INVALID_EXTRACTION

    enum_name = BenchmarkRecord.model_validate(
        {**base, "outcome": "PROVEN_OPTIMAL"}
    )
    assert enum_name.outcome is Outcome.PROVEN_OPTIMAL


def test_ok_payload_with_invalid_extraction_is_reclassified() -> None:
    """An ok payload flagged extraction_invalid becomes an infeasible record."""
    descriptor = generate_instance("smoke", 101)
    record = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=lambda request, timeout: {
            "status": "ok",
            "feasible": True,
            "objective": 10.0,
            "wall_clock_s": 0.05,
            "termination_condition": "optimal",
            "extraction_invalid": True,
        },
    )
    assert record.status == "infeasible"
    assert record.feasible is False
    assert record.objective is None
    assert record.extraction_invalid is True
    assert record.invalid_solution is True
    assert record.outcome is Outcome.INVALID_EXTRACTION

    base = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=lambda request, timeout: _ok_payload(10.0, optimal=True),
    ).model_dump(mode="json")
    base.pop("outcome")
    direct = BenchmarkRecord.model_validate({**base, "extraction_invalid": True})
    assert direct.invalid_solution is True
    assert direct.outcome is Outcome.INVALID_EXTRACTION


def test_payload_diagnostic_string_values_are_parsed() -> None:
    """Numeric string diagnostics are coerced and finite-checked."""
    descriptor = generate_instance("smoke", 101)
    record = solve_one(
        descriptor,
        variant="exact",
        time_limit_s=1.0,
        executor=lambda request, timeout: {
            "status": "ok",
            "feasible": True,
            "objective": 10.0,
            "wall_clock_s": 0.05,
            "termination_condition": "maxTimeLimit",
            "mip_gap": "0.2",
            "mip_dual_bound": "9.5",
            "mip_node_count": "12.0",
        },
    )
    assert record.mip_gap == pytest.approx(0.2)
    assert record.mip_dual_bound == pytest.approx(9.5)
    assert record.mip_node_count == 12
    assert record.outcome is Outcome.TIME_LIMIT_INCUMBENT


def test_non_ok_records_preserve_diagnostics_and_render_them(tmp_path) -> None:
    """Termination condition and MIP gap survive non-ok payloads and report.md."""
    payload = {
        "status": "infeasible",
        "feasible": False,
        "wall_clock_s": 1.01,
        "termination_condition": "maxTimeLimit",
        "mip_gap": 0.1432,
        "invalid_solution": False,
    }
    config = BenchmarkConfig(
        suite="smoke",
        solvers=["exact"],
        time_limits=[1.0],
        repeats=1,
        seeds=[101],
        warmup=False,
        out_dir=str(tmp_path),
    )
    report = run_benchmark(
        config,
        executor=lambda request, timeout: dict(payload),
    )
    record = report.records[0]
    assert record.status == "infeasible"
    assert record.outcome == "time_limit_no_incumbent"
    assert record.termination_condition == "maxTimeLimit"
    assert record.mip_gap == pytest.approx(0.1432)
    assert report.summary[0].termination_condition == "maxTimeLimit"
    assert report.summary[0].median_mip_gap == pytest.approx(0.1432)

    write_outputs(report, tmp_path, "both")
    markdown = (tmp_path / "report.md").read_text(encoding="utf-8")
    assert "termination_condition" in markdown
    assert "maxTimeLimit" in markdown
    assert "1.0100" in markdown or "0.143" in markdown
    assert "0.1432" in markdown
    assert "time_limit_no_incumbent" in markdown
    assert "Runtime saturation" in markdown
    assert "Performance Saturation" in markdown
    assert "Diagnostics Summary" in markdown


def test_aggregate_summary_outcomes_and_saturation() -> None:
    """Summary counts outcomes and reports wall-time saturation metrics."""
    descriptor = generate_instance("smoke", 101)
    records = [
        solve_one(
            descriptor,
            variant="exact",
            time_limit_s=1.0,
            executor=lambda request, timeout: {
                "status": "ok",
                "feasible": True,
                "objective": 10.0,
                "wall_clock_s": 0.2,
                "termination_condition": "optimal",
                "mip_gap": 0.0,
            },
        ),
        solve_one(
            descriptor,
            variant="exact",
            time_limit_s=1.0,
            executor=lambda request, timeout: {
                "status": "ok",
                "feasible": True,
                "objective": 11.0,
                "wall_clock_s": 1.05,
                "termination_condition": "maxTimeLimit",
                "mip_gap": 0.2,
            },
        ),
        solve_one(
            descriptor,
            variant="exact",
            time_limit_s=1.0,
            executor=lambda request, timeout: {
                "status": "timeout",
                "feasible": False,
                "wall_clock_s": 1.5,
            },
        ),
    ]
    compute_gaps(records)
    summary = aggregate_summary(records)[0]

    assert summary.outcome_proven_optimal_count == 1
    assert summary.outcome_time_limit_incumbent_count == 1
    assert summary.outcome_watchdog_timeout_count == 1
    assert summary.outcome_solver_error_count == 0
    assert summary.saturated_count == 2
    assert summary.saturated_time_share == pytest.approx(2.55 / 2.75)


def test_child_payload_persists_algorithm_stats_diagnostics(
    monkeypatch,
) -> None:
    """Warm-start, fallback, and MIP diagnostics flow from child stats."""
    descriptor = generate_instance("smoke", 101)
    from routa.schemas.solution import RoutingSolution, SolutionMetrics

    def fake_solve(instance, variant, config):
        return RoutingSolution(
            instance_id=instance.instance_id,
            metrics=SolutionMetrics(
                is_feasible=True,
                computation_time=0.01,
                objective_value=10.0,
            ),
            solver_name="BranchAndCutSolver",
            algorithm_stats={
                "warm_start_used": False,
                "fallback_to_greedy": False,
                "greedy_feasible": False,
                "mip_dual_bound": 9.5,
                "mip_node_count": 12,
                "termination_condition": "maxTimeLimit",
                "mip_gap": 0.05,
            },
        )

    monkeypatch.setattr(benchmark_runner, "solve_variant", fake_solve)
    payload = _child_result_for_spec(
        {
            "instance": descriptor.instance.model_dump(mode="json"),
            "variant": "pipeline",
            "time_limit_s": 1.0,
            "mip_rel_gap": 1e-4,
            "random_seed": 42,
        }
    )
    assert payload["warm_start_used"] is False
    assert payload["fallback_to_greedy"] is False
    assert payload["greedy_feasible"] is False
    assert payload["mip_dual_bound"] == pytest.approx(9.5)
    assert payload["mip_node_count"] == 12

    record = solve_one(
        descriptor,
        variant="pipeline",
        time_limit_s=1.0,
        executor=lambda request, timeout: {
            "status": "ok",
            "feasible": True,
            "objective": 10.0,
            "wall_clock_s": 0.05,
            "phase_timings": {"model_build_s": 0.01},
            "warm_start_used": False,
            "fallback_to_greedy": False,
            "greedy_feasible": False,
            "mip_dual_bound": 9.5,
            "mip_node_count": 12,
            "termination_condition": "maxTimeLimit",
            "mip_gap": 0.05,
        },
    )
    assert record.warm_start_used is False
    assert record.fallback_to_greedy is False
    assert record.greedy_feasible is False
    assert record.mip_dual_bound == pytest.approx(9.5)
    assert record.mip_node_count == 12
    assert payload["extraction_invalid"] is False
    summary = aggregate_summary([record])[0]
    assert summary.median_mip_dual_bound == pytest.approx(9.5)
    assert summary.median_mip_node_count == pytest.approx(12.0)
    assert summary.outcome_time_limit_incumbent_count == 1


def test_real_subprocess_exact_warm_reports_warm_start() -> None:
    """Real subprocess exact_warm persists warm-start diagnostics."""
    descriptor = generate_instance("smoke", 101)
    record = solve_one(
        descriptor,
        variant="exact_warm",
        time_limit_s=2.0,
        repeat=1,
    )
    assert record.status == "ok"
    assert record.warm_start_used is True
    assert record.fallback_to_greedy is None or record.fallback_to_greedy is False
