"""Tests for the file-I/O-free rolling-horizon runner."""

import math

import pytest

from routa.io.contracts import StepOutcome
from routa.io.mapping import payload_to_domain, reproducible_audit_digest
from routa.runner import (
    ResultSink,
    RollingHorizonRunner,
    RunSpec,
    RunSummary,
)
from routa.runner import runner as runner_module
from routa.schemas.solution import (
    RouteAssignment,
    RoutingSolution,
    SolutionMetrics,
)
from routa.solvers.base import BaseSolver


class _RecordingSink:
    """Recording result sink capturing callback order and payloads."""

    def __init__(self) -> None:
        self.events = []
        self.steps = []
        self.plans = []
        self.audits = []

    def on_step(self, step, epoch_time, result) -> None:
        """Record a step callback."""
        self.events.append(("step", step))
        self.steps.append((step, epoch_time, result))

    def on_plan(self, step, plan) -> None:
        """Record a plan callback."""
        self.events.append(("plan", step))
        self.plans.append((step, plan))

    def on_audit(self, step, audit) -> None:
        """Record an audit callback."""
        self.events.append(("audit", step))
        self.audits.append((step, audit))


class _ConfiguredSolver(BaseSolver):
    """Solver stub returning a fixed feasibility state and recording calls."""

    def __init__(self, *, feasible: bool = True, fail_at: int | None = None) -> None:
        self.feasible = feasible
        self.fail_at = fail_at
        self.calls = []

    def solve(self, instance, config):
        """Return a solution with the instance identity, or raise."""
        self.calls.append((instance, config))
        if self.fail_at is not None and len(self.calls) - 1 == self.fail_at:
            raise RuntimeError("configured solver failure")
        return RoutingSolution(
            instance_id=instance.instance_id,
            routes=[
                RouteAssignment(
                    vehicle_id=1,
                    route=[0, 1, 0],
                    arrival_times=[0.0, 5.0, 10.0],
                    departure_times=[0.0, 7.0, 10.0],
                )
            ],
            metrics=SolutionMetrics(
                total_distance=10.0,
                total_travel_time=10.0,
                total_wait_time=0.0,
                is_feasible=self.feasible,
                computation_time=0.01,
                objective_value=12.0,
                deferred_count=0,
            ),
            solver_name="StubSolver",
            algorithm_stats={"fallback_to_greedy": True},
        )


def test_result_sink_protocol_runtime_check() -> None:
    """Recording sink satisfies the runtime-checkable ResultSink protocol."""
    assert isinstance(_RecordingSink(), ResultSink)


def test_callback_order_and_summary_for_valid_plan(payload_factory) -> None:
    """Each epoch emits step, plan, then audit in order."""
    payload = payload_factory()
    sink = _RecordingSink()
    solver = _ConfiguredSolver(feasible=True)
    spec = RunSpec(run_id="run-1", payload=payload, epochs=(0.0, 30.0))

    summary = RollingHorizonRunner(solver).run(spec, sink)

    assert summary == RunSummary(
        run_id="run-1",
        steps=2,
        plans_emitted=2,
        audits_emitted=2,
        hard_failures=0,
        final_outcome=StepOutcome.VALID_PLAN,
    )
    assert sink.events == [
        ("step", 0),
        ("plan", 0),
        ("audit", 0),
        ("step", 1),
        ("plan", 1),
        ("audit", 1),
    ]
    assert [step for step, _, _ in sink.steps] == [0, 1]
    assert [epoch for _, epoch, _ in sink.steps] == [0.0, 30.0]
    assert [step for step, _ in sink.plans] == [0, 1]
    assert [step for step, _ in sink.audits] == [0, 1]


def test_each_epoch_solves_unchanged_payload(payload_factory) -> None:
    """The same payload is mapped and solved once per epoch."""
    payload = payload_factory()
    sink = _RecordingSink()
    solver = _ConfiguredSolver(feasible=True)
    spec = RunSpec(run_id="run-unchanged", payload=payload, epochs=(0.0, 10.0, 20.0))

    RollingHorizonRunner(solver).run(spec, sink)

    expected_instance = payload_to_domain(payload).instance
    assert len(solver.calls) == 3
    for instance, _config in solver.calls:
        assert instance == expected_instance


def test_infeasible_steps_emit_plan_and_audit_and_continue(payload_factory) -> None:
    """Infeasible outcomes emit records and do not stop later epochs."""
    payload = payload_factory()
    sink = _RecordingSink()
    spec = RunSpec(run_id="run-infeasible", payload=payload, epochs=(0.0, 1.0))

    summary = RollingHorizonRunner(_ConfiguredSolver(feasible=False)).run(
        spec, sink
    )

    assert summary.steps == 2
    assert summary.plans_emitted == 2
    assert summary.audits_emitted == 2
    assert summary.hard_failures == 0
    assert summary.final_outcome is StepOutcome.INFEASIBLE
    assert all(result.outcome is StepOutcome.INFEASIBLE for _, _, result in sink.steps)


def test_hard_failure_stops_later_epochs(payload_factory) -> None:
    """Internal errors emit only on_step, count a hard failure, and stop."""
    payload = payload_factory()
    sink = _RecordingSink()
    spec = RunSpec(run_id="run-fail", payload=payload, epochs=(0.0, 1.0, 2.0))

    summary = RollingHorizonRunner(
        _ConfiguredSolver(feasible=True, fail_at=1)
    ).run(spec, sink)

    assert summary.steps == 2
    assert summary.plans_emitted == 1
    assert summary.audits_emitted == 1
    assert summary.hard_failures == 1
    assert summary.final_outcome is StepOutcome.INTERNAL_ERROR
    assert sink.events == [
        ("step", 0),
        ("plan", 0),
        ("audit", 0),
        ("step", 1),
    ]
    assert sink.steps[-1][2].outcome is StepOutcome.INTERNAL_ERROR


def test_domain_rejected_stops_as_hard_failure(payload_factory) -> None:
    """Domain rejection emits only on_step and stops the run."""
    data = payload_factory().model_dump(mode="json")
    data["nodes"].append(dict(data["nodes"][1]))
    payload = type(payload_factory()).model_validate_json(
        __import__("json").dumps(data)
    )
    sink = _RecordingSink()
    spec = RunSpec(run_id="run-rejected", payload=payload, epochs=(0.0, 1.0))

    summary = RollingHorizonRunner(_ConfiguredSolver(feasible=True)).run(
        spec, sink
    )

    assert summary.steps == 1
    assert summary.plans_emitted == 0
    assert summary.audits_emitted == 0
    assert summary.hard_failures == 1
    assert summary.final_outcome is StepOutcome.DOMAIN_REJECTED
    assert sink.events == [("step", 0)]


def test_audit_mapping_failure_degrades_to_internal_error(payload_factory) -> None:
    """Unpaired plan emission is prevented when audit mapping fails."""

    class MismatchedSolver(BaseSolver):
        """Solver returning a plan for a foreign simulation identity."""

        def solve(self, instance, config):
            """Return a feasible solution with a mismatched instance id."""
            return RoutingSolution(
                instance_id="foreign-simulation",
                routes=[
                    RouteAssignment(
                        vehicle_id=1,
                        route=[0, 1, 0],
                        arrival_times=[0.0, 5.0, 10.0],
                        departure_times=[0.0, 6.0, 10.0],
                    )
                ],
                metrics=SolutionMetrics(
                    total_distance=10.0,
                    total_travel_time=10.0,
                    is_feasible=True,
                ),
                solver_name="MismatchedSolver",
            )

    payload = payload_factory()
    sink = _RecordingSink()
    spec = RunSpec(run_id="run-audit-fail", payload=payload, epochs=(0.0, 1.0))

    summary = RollingHorizonRunner(MismatchedSolver()).run(spec, sink)

    assert summary.steps == 1
    assert summary.plans_emitted == 0
    assert summary.audits_emitted == 0
    assert summary.hard_failures == 1
    assert summary.final_outcome is StepOutcome.INTERNAL_ERROR
    assert sink.events == [("step", 0)]
    assert sink.steps[0][2].outcome is StepOutcome.INTERNAL_ERROR


def test_reproducible_audit_digest_stable_while_runtime_differs(
    payload_factory, monkeypatch
) -> None:
    """Runtime observations differ across epochs without changing identity."""
    payload = payload_factory()
    sink = _RecordingSink()
    spec = RunSpec(run_id="run-audit", payload=payload, epochs=(0.0, 30.0))

    times = iter([1.0, 1.1, 2.0, 2.75])

    def fake_perf_counter() -> float:
        """Return a scripted wall-clock reading."""
        return next(times)

    monkeypatch.setattr(runner_module.time, "perf_counter", fake_perf_counter)

    RollingHorizonRunner(_ConfiguredSolver(feasible=True)).run(spec, sink)

    first = sink.audits[0][1]
    second = sink.audits[1][1]
    assert first.reproducible == second.reproducible
    assert reproducible_audit_digest(first) == reproducible_audit_digest(second)
    assert first.runtime != second.runtime

    stats = {stat.name: stat.value for stat in first.runtime.statistics}
    assert stats["step"] == 0
    assert stats["epoch_time"] == 0.0
    assert stats["objective_value"] == 12.0
    assert stats["total_distance"] == 10.0
    assert stats["deferred_count"] == 0
    assert stats["is_feasible"] is True
    assert stats["used_greedy_fallback"] is True
    assert math.isclose(first.runtime.wall_clock_seconds, 0.1)


@pytest.mark.parametrize(
    "epochs",
    [
        (-0.1,),
        (0.0, 0.0),
        (30.0, 0.0),
        (0.0, float("nan")),
        (0.0, float("inf")),
    ],
)
def test_epoch_order_validation(payload_factory, epochs) -> None:
    """Epochs must be finite, non-negative, and strictly ascending."""
    sink = _RecordingSink()
    spec = RunSpec(
        run_id="run-bad-epochs",
        payload=payload_factory(),
        epochs=epochs,
    )

    with pytest.raises(ValueError):
        RollingHorizonRunner(_ConfiguredSolver(feasible=True)).run(spec, sink)

    assert sink.events == []
