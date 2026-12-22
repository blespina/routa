"""Shared rolling-horizon runner without file I/O."""

from __future__ import annotations

import math
import platform
import socket
import time
from dataclasses import dataclass
from typing import Optional

from routa.io.contracts.audit import (
    AuditRecordDTO,
    HostObservationDTO,
    RuntimeObservationDTO,
    RuntimeStatisticDTO,
)
from routa.io.contracts.enums import StepOutcome
from routa.io.contracts.snapshot import SimulationPayloadDTO
from routa.io.mapping.audit import audit_record_to_dto
from routa.io.mapping.step import (
    solve_snapshot_detailed,
    step_result_from_internal_error,
)
from routa.runner.protocol import ResultSink
from routa.schemas.solution import RoutingSolution
from routa.solvers.base import BaseSolver

_HARD_FAILURE_OUTCOMES = frozenset(
    {
        StepOutcome.DOMAIN_REJECTED,
        StepOutcome.INTERNAL_ERROR,
        StepOutcome.MALFORMED_INPUT,
    }
)
_PLAN_OUTCOMES = frozenset({StepOutcome.VALID_PLAN, StepOutcome.INFEASIBLE})


@dataclass(frozen=True)
class RunSpec:
    """Description of one rolling-horizon run.

    Parameters
    ----------
    run_id : str
        Stable run identifier.
    payload : SimulationPayloadDTO
        Snapshot payload solved at every epoch.
    epochs : tuple[float, ...]
        Non-negative strictly ascending epoch timestamps in seconds.
    """

    run_id: str
    payload: SimulationPayloadDTO
    epochs: tuple[float, ...]


@dataclass(frozen=True)
class RunSummary:
    """Summary counters for a completed rolling-horizon run.

    Parameters
    ----------
    run_id : str
        Stable run identifier.
    steps : int
        Number of steps that emitted ``on_step``.
    plans_emitted : int
        Number of schedule plans emitted.
    audits_emitted : int
        Number of audit records emitted.
    hard_failures : int
        Number of hard step failures encountered.
    final_outcome : StepOutcome | None
        Outcome of the last processed step, if any.
    """

    run_id: str
    steps: int
    plans_emitted: int
    audits_emitted: int
    hard_failures: int
    final_outcome: Optional[StepOutcome]


class RollingHorizonRunner:
    """Solve one payload across epochs and emit results through a sink.

    Parameters
    ----------
    solver : BaseSolver
        Solver implementing the domain solver interface.
    """

    def __init__(self, solver: BaseSolver) -> None:
        self._solver = solver

    def run(self, spec: RunSpec, sink: ResultSink) -> RunSummary:
        """Run the rolling-horizon epoch loop.

        Parameters
        ----------
        spec : RunSpec
            Run identifier, snapshot payload, and ordered epoch times.
        sink : ResultSink
            Callback target receiving step, plan, and audit records.

        Returns
        -------
        RunSummary
            Counters and final outcome for the run.

        Raises
        ------
        ValueError
            If epoch times are non-finite, negative, or not strictly
            ascending.
        """
        self._validate_epochs(spec.epochs)

        steps = 0
        plans_emitted = 0
        audits_emitted = 0
        hard_failures = 0
        final_outcome: Optional[StepOutcome] = None

        for step, epoch_time in enumerate(spec.epochs):
            epoch_time = float(epoch_time)
            wall_start = time.perf_counter()
            execution = solve_snapshot_detailed(spec.payload, self._solver)
            wall_clock_seconds = max(0.0, time.perf_counter() - wall_start)
            result = execution.result
            solution = execution.solution
            audit: Optional[AuditRecordDTO] = None

            if result.outcome in _PLAN_OUTCOMES:
                if solution is None:
                    result = step_result_from_internal_error()
                else:
                    try:
                        runtime = _build_runtime_observation(
                            step=step,
                            epoch_time=epoch_time,
                            wall_clock_seconds=wall_clock_seconds,
                            solution=solution,
                        )
                        audit = audit_record_to_dto(
                            spec.payload, solution, runtime
                        )
                    except Exception:
                        result = step_result_from_internal_error()
                        audit = None

            sink.on_step(step, epoch_time, result)
            steps += 1
            final_outcome = result.outcome

            if audit is not None and result.plan is not None:
                sink.on_plan(step, result.plan)
                plans_emitted += 1
                sink.on_audit(step, audit)
                audits_emitted += 1

            if result.outcome in _HARD_FAILURE_OUTCOMES:
                hard_failures += 1
                break

        return RunSummary(
            run_id=spec.run_id,
            steps=steps,
            plans_emitted=plans_emitted,
            audits_emitted=audits_emitted,
            hard_failures=hard_failures,
            final_outcome=final_outcome,
        )

    @staticmethod
    def _validate_epochs(epochs: tuple[float, ...]) -> None:
        """Validate finite, non-negative, strictly ascending epochs."""
        previous: Optional[float] = None
        for epoch in epochs:
            if isinstance(epoch, bool) or not isinstance(epoch, (int, float)):
                raise ValueError("epoch times must be finite numbers")
            value = float(epoch)
            if not math.isfinite(value):
                raise ValueError("epoch times must be finite")
            if value < 0.0:
                raise ValueError("epoch times must be non-negative")
            if previous is not None and value <= previous:
                raise ValueError("epoch times must be strictly ascending")
            previous = value


def _build_runtime_observation(
    *,
    step: int,
    epoch_time: float,
    wall_clock_seconds: float,
    solution: RoutingSolution,
) -> RuntimeObservationDTO:
    """Build runtime observations for one solved step.

    Parameters
    ----------
    step : int
        Zero-based epoch step index.
    epoch_time : float
        Epoch timestamp in seconds.
    wall_clock_seconds : float
        Wall-clock duration around the solve.
    solution : RoutingSolution
        Evaluated domain solution.

    Returns
    -------
    RuntimeObservationDTO
        Runtime observations with scalar statistics.
    """
    metrics = solution.metrics
    stats = (
        RuntimeStatisticDTO(name="step", value=int(step)),
        RuntimeStatisticDTO(name="epoch_time", value=float(epoch_time)),
        RuntimeStatisticDTO(
            name="objective_value", value=float(metrics.objective_value)
        ),
        RuntimeStatisticDTO(
            name="total_distance", value=float(metrics.total_distance)
        ),
        RuntimeStatisticDTO(
            name="deferred_count", value=int(metrics.deferred_count)
        ),
        RuntimeStatisticDTO(
            name="is_feasible", value=bool(metrics.is_feasible)
        ),
        RuntimeStatisticDTO(
            name="used_greedy_fallback",
            value=bool(solution.algorithm_stats.get("fallback_to_greedy", False)),
        ),
    )
    host = HostObservationDTO(
        hostname=socket.gethostname() or "unknown",
        platform=platform.platform() or "unknown",
        python_version=platform.python_version() or "unknown",
    )
    return RuntimeObservationDTO(
        wall_clock_seconds=float(wall_clock_seconds),
        host=host,
        statistics=stats,
    )
