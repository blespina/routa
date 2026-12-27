"""Subprocess-isolated solver benchmark runner, aggregation, and writers."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import platform
import signal
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from pydantic import BaseModel, Field, model_validator

from routa.benchmark.instances import (
    DEFAULT_SEEDS,
    FAMILIES,
    BenchmarkInstance,
    generate_suite,
    suite_manifest,
)
from routa.benchmark.objective import (
    calculate_objective_breakdown,
    gap_to_best_pct,
    gap_to_optimal_pct,
    solution_digest,
)
from routa.schemas.instance import RoutingInstance
from routa.schemas.solution import RoutingSolution, SolverConfig
from routa.utils.objective import calculate_solution_objective
from routa.utils.validator import verify_solution_feasibility

SOLVER_VARIANTS: Tuple[str, ...] = ("greedy", "exact", "exact_warm", "pipeline")
VARIANT_SOLVER_NAMES: Dict[str, str] = {
    "greedy": "GreedyHeuristicSolver",
    "exact": "BranchAndCutSolver",
    "exact_warm": "BranchAndCutSolver",
    "pipeline": "GreedyThenExactSolver",
}
PHASE_TIMING_KEYS: Tuple[str, ...] = (
    "model_build_s",
    "highs_solve_s",
    "validation_s",
    "greedy_time_s",
    "exact_time_s",
)


class Outcome(str, Enum):
    """Diagnostic outcome taxonomy for one benchmark run.

    Values are lowercase snake_case labels so that Markdown, JSON, and CSV
    artifacts remain stable and readable.
    """

    PROVEN_OPTIMAL = "proven_optimal"
    TIME_LIMIT_INCUMBENT = "time_limit_incumbent"
    HEURISTIC_FEASIBLE = "heuristic_feasible"
    WATCHDOG_TIMEOUT = "watchdog_timeout"
    PROVEN_INFEASIBLE = "proven_infeasible"
    HEURISTIC_INFEASIBLE = "heuristic_infeasible"
    INVALID_EXTRACTION = "invalid_extraction"
    SOLVER_ERROR = "solver_error"
    TIME_LIMIT_NO_INCUMBENT = "time_limit_no_incumbent"

    @classmethod
    def _missing_(cls, value: object) -> "Outcome | None":
        """Map legacy or enum-name strings to their canonical member."""
        if isinstance(value, str):
            if value == "invalid_solution":
                return cls.INVALID_EXTRACTION
            try:
                return cls[value.upper()]
            except KeyError:
                return None
        return None

    def __str__(self) -> str:
        """Return the lowercase snake_case outcome label."""
        return self.value


OUTCOMES: Tuple[str, ...] = (
    Outcome.PROVEN_OPTIMAL.value,
    Outcome.TIME_LIMIT_INCUMBENT.value,
    Outcome.HEURISTIC_FEASIBLE.value,
    Outcome.PROVEN_INFEASIBLE.value,
    Outcome.TIME_LIMIT_NO_INCUMBENT.value,
    Outcome.INVALID_EXTRACTION.value,
    Outcome.WATCHDOG_TIMEOUT.value,
    Outcome.SOLVER_ERROR.value,
    Outcome.HEURISTIC_INFEASIBLE.value,
)

_CHILD_MARKER = "__ROUTA_BENCHMARK_RESULT__:"


class SolveTimeoutError(TimeoutError):
    """Raised when a solver child process exceeds its watchdog budget."""


class BenchmarkConfig(BaseModel):
    """Configuration for one benchmark invocation.

    Parameters
    ----------
    suite : str, optional
        Named suite or comma-separated families.
    solvers : List[str], optional
        Solver variants to benchmark.
    time_limits : List[float], optional
        Time limit tiers in seconds.
    repeats : int, optional
        Number of repeated runs per configuration.
    mip_rel_gap : float, optional
        Relative MIP gap tolerance passed to exact solvers.
    random_seed : int, optional
        Solver random seed.
    grace_s : float, optional
        Watchdog grace seconds added to each time limit.
    out_dir : str, optional
        Output directory for benchmark artifacts.
    output_format : str, optional
        Artifact format selector.
    quick : bool, optional
        Use the quick smoke configuration.
    warmup : bool, optional
        Run a warm-up subprocess before measuring solves.
    seeds : List[int], optional
        Instance generator seed list.
    """

    suite: str = "full"
    solvers: List[str] = Field(
        default_factory=lambda: list(SOLVER_VARIANTS)
    )
    time_limits: List[float] = Field(default_factory=lambda: [1.0, 5.0, 20.0])
    repeats: int = 3
    mip_rel_gap: float = 1e-4
    random_seed: int = 42
    grace_s: float = 10.0
    out_dir: str = "benchmark_runs/latest"
    output_format: str = "both"
    quick: bool = False
    warmup: bool = True
    seeds: List[int] = Field(default_factory=lambda: list(DEFAULT_SEEDS))


class BenchmarkRecord(BaseModel):
    """Per-run benchmark record."""

    instance_id: str
    family: str
    n_customers: int
    n_vehicles: int
    n_depots: int
    features: Dict[str, bool]
    solver: str
    variant: str
    time_limit_s: float
    mip_rel_gap: float
    repeat: int
    status: str
    outcome: Outcome = Outcome.HEURISTIC_FEASIBLE
    feasible: bool
    invalid_solution: bool = False
    extraction_invalid: bool = False
    objective: Optional[float] = None
    deferral_cost: Optional[float] = None
    travel_cost: Optional[float] = None
    reassignment_cost: Optional[float] = None
    gap_to_optimal_pct: Optional[float] = None
    gap_to_best_pct: Optional[float] = None
    wall_clock_s: float = 0.0
    computation_time_s: Optional[float] = None
    phase_timings: Dict[str, float] = Field(default_factory=dict)
    termination_condition: Optional[str] = None
    mip_gap: Optional[float] = None
    warm_start_used: Optional[bool] = None
    fallback_to_greedy: Optional[bool] = None
    greedy_feasible: Optional[bool] = None
    mip_dual_bound: Optional[float] = None
    mip_node_count: Optional[int] = None
    instance_digest: str
    solution_digest: Optional[str] = None
    error: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _drop_empty_outcome(cls, data: Any) -> Any:
        """Treat legacy empty/None outcomes as missing for reclassification."""
        if isinstance(data, dict) and data.get("outcome") in (None, ""):
            cleaned = dict(data)
            cleaned.pop("outcome", None)
            return cleaned
        return data

    @model_validator(mode="after")
    def _populate_outcome(self) -> "BenchmarkRecord":
        """Populate a missing outcome from status and solver diagnostics."""
        if self.extraction_invalid and not self.invalid_solution:
            self.invalid_solution = True
        if "outcome" not in self.model_fields_set:
            self.outcome = classify_outcome(self)
        return self


class SummaryRecord(BaseModel):
    """Aggregated benchmark summary for one configuration group."""

    instance_id: str
    family: str
    solver: str
    variant: str
    time_limit_s: float
    runs: int
    feasible_rate: float
    best_objective: Optional[float] = None
    median_objective: Optional[float] = None
    mean_objective: Optional[float] = None
    std_objective: Optional[float] = None
    median_wall_clock_s: float = 0.0
    p95_wall_clock_s: float = 0.0
    max_wall_clock_s: float = 0.0
    median_gap_to_optimal_pct: Optional[float] = None
    median_gap_to_best_pct: Optional[float] = None
    termination_condition: Optional[str] = None
    median_mip_gap: Optional[float] = None
    median_warm_start_used: Optional[float] = None
    median_fallback_to_greedy: Optional[float] = None
    median_greedy_feasible: Optional[float] = None
    median_mip_dual_bound: Optional[float] = None
    median_mip_node_count: Optional[float] = None
    timeout_count: int = 0
    error_count: int = 0
    infeasible_count: int = 0
    outcome_proven_optimal_count: int = 0
    outcome_time_limit_incumbent_count: int = 0
    outcome_heuristic_feasible_count: int = 0
    outcome_proven_infeasible_count: int = 0
    outcome_time_limit_no_incumbent_count: int = 0
    outcome_invalid_extraction_count: int = 0
    outcome_invalid_solution_count: int = 0
    outcome_watchdog_timeout_count: int = 0
    outcome_solver_error_count: int = 0
    outcome_heuristic_infeasible_count: int = 0
    saturated_count: int = 0
    saturated_time_share: float = 0.0
    median_phase_timings: Dict[str, float] = Field(default_factory=dict)


@dataclass
class BenchmarkReport:
    """Complete benchmark output bundle."""

    environment: Dict[str, Any]
    config: BenchmarkConfig
    suite_manifest: List[Dict[str, Any]]
    records: List[BenchmarkRecord]
    summary: List[SummaryRecord]
    total_runtime_s: float


Executor = Callable[[Dict[str, Any], float], Dict[str, Any]]


def solve_variant(
    instance: RoutingInstance,
    variant: str,
    config: SolverConfig,
) -> RoutingSolution:
    """Solve one instance with the selected benchmark solver variant.

    Parameters
    ----------
    instance : RoutingInstance
        The routing instance to solve.
    variant : str
        Solver variant name.
    config : SolverConfig
        Solver configuration.

    Returns
    -------
    RoutingSolution
        The solver result.

    Raises
    ------
    ValueError
        If the variant is unknown.
    """
    if variant == "greedy":
        from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver

        return GreedyHeuristicSolver().solve(instance, config)
    if variant == "exact":
        from routa.solvers.branch_and_cut_solver import BranchAndCutSolver

        return BranchAndCutSolver().solve(instance, config)
    if variant == "exact_warm":
        from routa.solvers.branch_and_cut_solver import BranchAndCutSolver
        from routa.solvers.greedy_heuristic_solver import GreedyHeuristicSolver

        greedy_solution = GreedyHeuristicSolver().solve(instance, config)
        return BranchAndCutSolver().solve(
            instance, config, initial_solution=greedy_solution
        )
    if variant == "pipeline":
        from routa.solvers.greedy_then_exact_solver import GreedyThenExactSolver

        return GreedyThenExactSolver().solve(instance, config)
    raise ValueError(f"unknown solver variant: {variant}")


def _extract_phase_timings(solution: RoutingSolution) -> Dict[str, float]:
    """Extract phase timing values from algorithm statistics."""
    timings: Dict[str, float] = {}
    for key in PHASE_TIMING_KEYS:
        value = solution.algorithm_stats.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            numeric = float(value)
            if math.isfinite(numeric):
                timings[key] = numeric
    return timings


def _extract_termination_condition(solution: RoutingSolution) -> Optional[str]:
    """Extract a solver termination condition from algorithm statistics."""
    value = solution.algorithm_stats.get("termination_condition")
    if value is None:
        value = solution.algorithm_stats.get("termination")
    if value is None:
        return None
    return str(value)


def _extract_mip_gap(solution: RoutingSolution) -> Optional[float]:
    """Extract a finite MIP gap from algorithm statistics."""
    value = solution.algorithm_stats.get("mip_gap")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        numeric = float(value)
        if math.isfinite(numeric):
            return numeric
    return None


def _extract_bool_stat(
    solution: RoutingSolution, key: str
) -> Optional[bool]:
    """Extract an optional boolean algorithm statistic."""
    value = solution.algorithm_stats.get(key)
    if isinstance(value, bool):
        return value
    return None


def _extract_float_stat(
    solution: RoutingSolution, key: str
) -> Optional[float]:
    """Extract an optional finite float algorithm statistic."""
    value = solution.algorithm_stats.get(key)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        numeric = float(value)
        if math.isfinite(numeric):
            return numeric
    return None


def _extract_int_stat(
    solution: RoutingSolution, key: str
) -> Optional[int]:
    """Extract an optional finite integer algorithm statistic."""
    value = solution.algorithm_stats.get(key)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return None


def _optional_float(value: Any) -> Optional[float]:
    """Return a finite float from a raw payload value or ``None``."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        numeric = float(value)
    elif isinstance(value, str):
        try:
            numeric = float(value)
        except ValueError:
            return None
    else:
        return None
    return numeric if math.isfinite(numeric) else None


def _optional_int(value: Any) -> Optional[int]:
    """Return an integer from a raw payload value or ``None``."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value.is_integer() else None
    if isinstance(value, str):
        try:
            numeric = float(value)
        except ValueError:
            return None
        if math.isfinite(numeric) and numeric.is_integer():
            return int(numeric)
    return None


def _extract_solver_diagnostics(solution: RoutingSolution) -> Dict[str, Any]:
    """Extract benchmark diagnostics from solver algorithm statistics."""
    return {
        "warm_start_used": _extract_bool_stat(solution, "warm_start_used"),
        "fallback_to_greedy": _extract_bool_stat(solution, "fallback_to_greedy"),
        "greedy_feasible": _extract_bool_stat(solution, "greedy_feasible"),
        "mip_dual_bound": _extract_float_stat(solution, "mip_dual_bound"),
        "mip_node_count": _extract_int_stat(solution, "mip_node_count"),
    }


def _child_result_for_spec(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Execute one solver solve inside the child process."""
    instance = RoutingInstance.model_validate(payload["instance"])
    variant = str(payload["variant"])
    config = SolverConfig(
        time_limit=float(payload["time_limit_s"]),
        mip_rel_gap=float(payload["mip_rel_gap"]),
        random_seed=int(payload["random_seed"]),
    )
    start = time.perf_counter()
    try:
        solution = solve_variant(instance, variant, config)
    except Exception as exc:
        wall_clock_s = time.perf_counter() - start
        return {
            "status": "error",
            "feasible": False,
            "wall_clock_s": wall_clock_s,
            "error": f"{type(exc).__name__}: {exc}",
        }
    wall_clock_s = time.perf_counter() - start

    phase_timings = _extract_phase_timings(solution)
    termination_condition = _extract_termination_condition(solution)
    mip_gap = _extract_mip_gap(solution)
    diagnostics = _extract_solver_diagnostics(solution)
    computation_time_s = float(solution.metrics.computation_time)
    extraction_invalid = bool(
        solution.algorithm_stats.get("extraction_invalid", False)
    )
    try:
        feasible = bool(solution.metrics.is_feasible) and bool(
            verify_solution_feasibility(instance, solution)
        )
    except Exception as exc:
        return {
            "status": "error",
            "feasible": False,
            "wall_clock_s": wall_clock_s,
            "computation_time_s": computation_time_s,
            "phase_timings": phase_timings,
            "termination_condition": termination_condition,
            "mip_gap": mip_gap,
            "extraction_invalid": extraction_invalid,
            **diagnostics,
            "error": f"validation failed: {type(exc).__name__}: {exc}",
        }

    if not feasible:
        term = (termination_condition or "").lower()
        claims_optimal = "optimal" in term and "infeasible" not in term
        invalid_solution = bool(
            extraction_invalid
            or solution.metrics.is_feasible
            or claims_optimal
        )
        return {
            "status": "infeasible",
            "feasible": False,
            "invalid_solution": invalid_solution,
            "extraction_invalid": extraction_invalid,
            "wall_clock_s": wall_clock_s,
            "computation_time_s": computation_time_s,
            "phase_timings": phase_timings,
            "termination_condition": termination_condition,
            "mip_gap": mip_gap,
            **diagnostics,
            "solution_digest": solution_digest(solution),
        }

    breakdown = calculate_objective_breakdown(instance, solution)
    objective = calculate_solution_objective(instance, solution)
    return {
        "status": "ok",
        "feasible": True,
        "objective": objective,
        "deferral_cost": breakdown.deferral_cost,
        "travel_cost": breakdown.travel_cost,
        "reassignment_cost": breakdown.reassignment_cost,
        "wall_clock_s": wall_clock_s,
        "computation_time_s": computation_time_s,
        "phase_timings": phase_timings,
        "termination_condition": termination_condition,
        "mip_gap": mip_gap,
        "extraction_invalid": extraction_invalid,
        **diagnostics,
        "solution_digest": solution_digest(solution),
    }


def _run_child_subprocess(payload: Dict[str, Any], timeout_s: float) -> Dict[str, Any]:
    """Run one child solve with a hard process-group watchdog."""
    command = [sys.executable, "-m", "routa.benchmark.runner", "--child"]
    process = subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(
            json.dumps(payload), timeout=timeout_s
        )
    except subprocess.TimeoutExpired as exc:
        try:
            os.killpg(os.getpgid(process.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            try:
                process.kill()
            except ProcessLookupError:
                pass
        try:
            process.communicate(timeout=5.0)
        except Exception:
            pass
        raise SolveTimeoutError(
            f"child solve exceeded watchdog timeout {timeout_s:.3f}s"
        ) from exc

    if process.returncode != 0:
        raise RuntimeError(
            f"benchmark child exited with code {process.returncode}: {stderr.strip()}"
        )
    result_line = None
    for line in stdout.splitlines():
        if line.startswith(_CHILD_MARKER):
            result_line = line[len(_CHILD_MARKER):]
    if result_line is None:
        raise RuntimeError(
            f"benchmark child returned no result payload: {stderr.strip()}"
        )
    return json.loads(result_line)


def _warmup_subprocess(timeout_s: float = 120.0) -> bool:
    """Run a warm-up subprocess to absorb import and library init costs."""
    command = [sys.executable, "-m", "routa.benchmark.runner", "--warmup"]
    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=timeout_s,
            check=False,
        )
    except Exception:
        return False
    return completed.returncode == 0


def _record_from_child_payload(
    descriptor: BenchmarkInstance,
    variant: str,
    time_limit_s: float,
    mip_rel_gap: float,
    repeat: int,
    payload: Dict[str, Any],
) -> BenchmarkRecord:
    """Build a benchmark record from a child result payload."""
    status = str(payload.get("status", "error"))
    if status not in {"ok", "infeasible", "timeout", "error"}:
        status = "error"
    extraction_invalid = bool(payload.get("extraction_invalid", False))
    invalid_solution = (
        bool(payload.get("invalid_solution", False)) or extraction_invalid
    )
    if status == "ok" and (extraction_invalid or invalid_solution):
        status = "infeasible"
    feasible = bool(payload.get("feasible", False)) and status == "ok"
    mip_gap = _optional_float(payload.get("mip_gap"))
    mip_dual_bound = _optional_float(payload.get("mip_dual_bound"))
    mip_node_count = _optional_int(payload.get("mip_node_count"))
    return BenchmarkRecord(
        instance_id=descriptor.instance_id,
        family=descriptor.family,
        n_customers=descriptor.n_customers,
        n_vehicles=descriptor.n_vehicles,
        n_depots=descriptor.n_depots,
        features=dict(descriptor.features),
        solver=VARIANT_SOLVER_NAMES.get(variant, variant),
        variant=variant,
        time_limit_s=float(time_limit_s),
        mip_rel_gap=float(mip_rel_gap),
        repeat=int(repeat),
        status=status,
        feasible=feasible,
        invalid_solution=invalid_solution,
        extraction_invalid=extraction_invalid,
        objective=payload.get("objective") if status == "ok" else None,
        deferral_cost=payload.get("deferral_cost") if status == "ok" else None,
        travel_cost=payload.get("travel_cost") if status == "ok" else None,
        reassignment_cost=payload.get("reassignment_cost") if status == "ok" else None,
        wall_clock_s=float(payload.get("wall_clock_s", 0.0)),
        computation_time_s=payload.get("computation_time_s"),
        phase_timings={
            str(key): float(value)
            for key, value in dict(payload.get("phase_timings", {})).items()
        },
        termination_condition=payload.get("termination_condition"),
        mip_gap=mip_gap,
        warm_start_used=payload.get("warm_start_used"),
        fallback_to_greedy=payload.get("fallback_to_greedy"),
        greedy_feasible=payload.get("greedy_feasible"),
        mip_dual_bound=mip_dual_bound,
        mip_node_count=mip_node_count,
        instance_digest=descriptor.instance_digest,
        solution_digest=payload.get("solution_digest"),
        error=payload.get("error"),
    )


def solve_one(
    descriptor: BenchmarkInstance,
    *,
    variant: str,
    time_limit_s: float,
    mip_rel_gap: float = 1e-4,
    random_seed: int = 42,
    repeat: int = 1,
    grace_s: float = 10.0,
    executor: Optional[Executor] = None,
) -> BenchmarkRecord:
    """Execute one solver benchmark run with isolation and watchdog handling.

    Parameters
    ----------
    descriptor : BenchmarkInstance
        Instance descriptor to solve.
    variant : str
        Solver variant name.
    time_limit_s : float
        Solver time limit in seconds.
    mip_rel_gap : float, optional
        Relative MIP gap tolerance.
    random_seed : int, optional
        Solver random seed.
    repeat : int, optional
        Repeat index for the record.
    grace_s : float, optional
        Watchdog grace seconds.
    executor : Executor | None, optional
        Custom child executor, primarily for tests.

    Returns
    -------
    BenchmarkRecord
        Per-run record with status, metrics, and timing.
    """
    if variant not in SOLVER_VARIANTS:
        raise ValueError(f"unknown solver variant: {variant}")
    spec_payload = {
        "instance": descriptor.instance.model_dump(mode="json"),
        "variant": variant,
        "time_limit_s": float(time_limit_s),
        "mip_rel_gap": float(mip_rel_gap),
        "random_seed": int(random_seed),
    }
    runner = executor if executor is not None else _run_child_subprocess
    timeout_s = float(time_limit_s) + float(grace_s)
    started = time.perf_counter()
    try:
        child_payload = runner(spec_payload, timeout_s)
    except SolveTimeoutError as exc:
        elapsed = time.perf_counter() - started
        return _record_from_child_payload(
            descriptor,
            variant,
            time_limit_s,
            mip_rel_gap,
            repeat,
            {
                "status": "timeout",
                "feasible": False,
                "wall_clock_s": elapsed,
                "error": str(exc),
            },
        )
    except Exception as exc:
        elapsed = time.perf_counter() - started
        return _record_from_child_payload(
            descriptor,
            variant,
            time_limit_s,
            mip_rel_gap,
            repeat,
            {
                "status": "error",
                "feasible": False,
                "wall_clock_s": elapsed,
                "error": f"{type(exc).__name__}: {exc}",
            },
        )
    return _record_from_child_payload(
        descriptor,
        variant,
        time_limit_s,
        mip_rel_gap,
        repeat,
        child_payload,
    )


def _is_proven_optimal(record: BenchmarkRecord) -> bool:
    """Return whether a record has a proven optimal termination status."""
    if record.status != "ok" or record.objective is None:
        return False
    term = (record.termination_condition or "").lower()
    if "optimal" in term and "infeasible" not in term and "time" not in term:
        return True
    if (
        record.mip_gap is not None
        and record.mip_gap <= record.mip_rel_gap + 1e-9
        and "time" not in term
        and "limit" not in term
    ):
        return True
    return False


def classify_outcome(record: BenchmarkRecord) -> Outcome:
    """Derive the diagnostic outcome category for a benchmark record.

    Parameters
    ----------
    record : BenchmarkRecord
        Benchmark record with status and solver diagnostics.

    Returns
    -------
    Outcome
        Outcome label distinguishing optimal proofs, incumbents, infeasible
        heuristics, timeouts, invalid extractions, and solver errors.
    """
    if record.status == "timeout":
        return Outcome.WATCHDOG_TIMEOUT
    if record.status == "error":
        return Outcome.SOLVER_ERROR
    term = (record.termination_condition or "").lower()
    is_time_limited = "time" in term or "limit" in term
    if record.status == "infeasible":
        if record.invalid_solution or record.extraction_invalid:
            return Outcome.INVALID_EXTRACTION
        if is_time_limited:
            return Outcome.TIME_LIMIT_NO_INCUMBENT
        if "infeasible" in term or "optimal" in term:
            return Outcome.PROVEN_INFEASIBLE
        return Outcome.HEURISTIC_INFEASIBLE
    if record.status == "ok":
        if record.invalid_solution or record.extraction_invalid:
            return Outcome.INVALID_EXTRACTION
        if _is_proven_optimal(record):
            return Outcome.PROVEN_OPTIMAL
        if is_time_limited or record.mip_gap is not None:
            return Outcome.TIME_LIMIT_INCUMBENT
        return Outcome.HEURISTIC_FEASIBLE
    return Outcome.SOLVER_ERROR


def _is_saturated(record: BenchmarkRecord) -> bool:
    """Return whether a run consumed its wall-time budget."""
    if record.status == "timeout":
        return True
    return record.time_limit_s > 0 and (
        record.wall_clock_s >= record.time_limit_s
    )


def compute_gaps(records: Sequence[BenchmarkRecord]) -> List[BenchmarkRecord]:
    """Populate optimal and best-feasible gaps on benchmark records.

    ``gap_to_optimal_pct`` is populated only for proven-optimal runs. It
    intentionally remains ``None`` for time-limited incumbents and heuristic
    results; use ``gap_to_best_pct`` and the per-run ``mip_gap`` diagnostics
    instead.

    Parameters
    ----------
    records : Sequence[BenchmarkRecord]
        Raw benchmark records.

    Returns
    -------
    List[BenchmarkRecord]
        Records with gap fields populated in place and returned.
    """
    best_by_instance: Dict[str, float] = {}
    optimal_by_instance: Dict[str, float] = {}
    for record in records:
        if record.status != "ok" or record.objective is None:
            continue
        current_best = best_by_instance.get(record.instance_id)
        if current_best is None or record.objective < current_best:
            best_by_instance[record.instance_id] = record.objective
        if _is_proven_optimal(record):
            current_optimal = optimal_by_instance.get(record.instance_id)
            if current_optimal is None or record.objective < current_optimal:
                optimal_by_instance[record.instance_id] = record.objective

    for record in records:
        if record.status == "ok" and record.objective is not None:
            if _is_proven_optimal(record):
                record.gap_to_optimal_pct = gap_to_optimal_pct(
                    record.objective, optimal_by_instance.get(record.instance_id)
                )
            else:
                record.gap_to_optimal_pct = None
            record.gap_to_best_pct = gap_to_best_pct(
                record.objective, best_by_instance.get(record.instance_id)
            )
        else:
            record.gap_to_optimal_pct = None
            record.gap_to_best_pct = None
    return list(records)


def _median_or_none(values: Sequence[float]) -> Optional[float]:
    """Return the median of a sequence or None when empty."""
    if not values:
        return None
    return float(statistics.median(values))


def _percentile(values: Sequence[float], fraction: float) -> float:
    """Return a nearest-rank percentile of a non-empty sequence."""
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1))
    return float(ordered[index])


def aggregate_summary(
    records: Sequence[BenchmarkRecord],
) -> List[SummaryRecord]:
    """Aggregate raw records per instance, solver, variant, and time limit.

    Parameters
    ----------
    records : Sequence[BenchmarkRecord]
        Benchmark records to aggregate.

    Returns
    -------
    List[SummaryRecord]
        Deterministically ordered summary records.
    """
    groups: Dict[Tuple[str, str, str, float], List[BenchmarkRecord]] = {}
    for record in records:
        key = (
            record.instance_id,
            record.solver,
            record.variant,
            float(record.time_limit_s),
        )
        groups.setdefault(key, []).append(record)

    summary: List[SummaryRecord] = []
    for key in sorted(groups):
        instance_id, solver, variant, time_limit_s = key
        group = groups[key]
        ok_records = [
            record
            for record in group
            if record.status == "ok" and record.objective is not None
        ]
        objectives = [float(record.objective) for record in ok_records]
        wall_times = [float(record.wall_clock_s) for record in group]
        gaps_optimal = [
            float(record.gap_to_optimal_pct)
            for record in ok_records
            if record.gap_to_optimal_pct is not None
        ]
        gaps_best = [
            float(record.gap_to_best_pct)
            for record in ok_records
            if record.gap_to_best_pct is not None
        ]
        phase_values: Dict[str, List[float]] = {}
        for record in ok_records:
            for phase_key, value in record.phase_timings.items():
                phase_values.setdefault(phase_key, []).append(float(value))
        median_phase_timings = {
            phase_key: float(statistics.median(values))
            for phase_key, values in sorted(phase_values.items())
            if values
        }
        terminations = sorted(
            {
                record.termination_condition
                for record in group
                if record.termination_condition
            }
        )
        mip_gaps = [
            float(record.mip_gap)
            for record in group
            if record.mip_gap is not None
        ]
        bool_stat_values: Dict[str, List[float]] = {
            "warm_start_used": [],
            "fallback_to_greedy": [],
            "greedy_feasible": [],
        }
        for record in group:
            for stat_key in bool_stat_values:
                value = getattr(record, stat_key)
                if value is not None:
                    bool_stat_values[stat_key].append(1.0 if value else 0.0)
        dual_bounds = [
            float(record.mip_dual_bound)
            for record in group
            if record.mip_dual_bound is not None
        ]
        node_counts = [
            float(record.mip_node_count)
            for record in group
            if record.mip_node_count is not None
        ]
        outcome_counts = {
            outcome: 0 for outcome in OUTCOMES
        }
        for record in group:
            outcome = record.outcome or classify_outcome(record)
            outcome_label = str(outcome)
            if outcome_label == "invalid_solution":
                outcome_label = Outcome.INVALID_EXTRACTION.value
            outcome_counts[outcome_label] = outcome_counts.get(outcome_label, 0) + 1
        saturated_records = [record for record in group if _is_saturated(record)]
        total_wall_time = sum(wall_times)
        saturated_time = sum(
            float(record.wall_clock_s) for record in saturated_records
        )
        saturated_time_share = (
            saturated_time / total_wall_time if total_wall_time > 0 else 0.0
        )
        outcome_fields = {
            f"outcome_{outcome}_count": outcome_counts.get(outcome, 0)
            for outcome in OUTCOMES
        }
        outcome_fields["outcome_invalid_solution_count"] = outcome_counts.get(
            Outcome.INVALID_EXTRACTION.value, 0
        )
        summary.append(
            SummaryRecord(
                instance_id=instance_id,
                family=group[0].family,
                solver=solver,
                variant=variant,
                time_limit_s=time_limit_s,
                runs=len(group),
                feasible_rate=len(ok_records) / len(group) if group else 0.0,
                best_objective=min(objectives) if objectives else None,
                median_objective=_median_or_none(objectives),
                mean_objective=(
                    float(statistics.mean(objectives)) if objectives else None
                ),
                std_objective=(
                    float(statistics.stdev(objectives))
                    if len(objectives) >= 2
                    else (0.0 if objectives else None)
                ),
                median_wall_clock_s=(
                    float(statistics.median(wall_times)) if wall_times else 0.0
                ),
                p95_wall_clock_s=_percentile(wall_times, 0.95),
                max_wall_clock_s=max(wall_times) if wall_times else 0.0,
                median_gap_to_optimal_pct=_median_or_none(gaps_optimal),
                median_gap_to_best_pct=_median_or_none(gaps_best),
                termination_condition=", ".join(terminations) if terminations else None,
                median_mip_gap=_median_or_none(mip_gaps),
                median_warm_start_used=_median_or_none(
                    bool_stat_values["warm_start_used"]
                ),
                median_fallback_to_greedy=_median_or_none(
                    bool_stat_values["fallback_to_greedy"]
                ),
                median_greedy_feasible=_median_or_none(
                    bool_stat_values["greedy_feasible"]
                ),
                median_mip_dual_bound=_median_or_none(dual_bounds),
                median_mip_node_count=_median_or_none(node_counts),
                timeout_count=sum(1 for r in group if r.status == "timeout"),
                error_count=sum(1 for r in group if r.status == "error"),
                infeasible_count=sum(
                    1 for r in group if r.status == "infeasible"
                ),
                saturated_count=len(saturated_records),
                saturated_time_share=saturated_time_share,
                median_phase_timings=median_phase_timings,
                **outcome_fields,
            )
        )
    return summary


def _package_version(package: str) -> Optional[str]:
    """Return an installed package version if available."""
    try:
        import importlib.metadata as metadata

        return metadata.version(package)
    except Exception:
        return None


def _git_sha() -> Optional[str]:
    """Return the current repository commit SHA when available."""
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
    except Exception:
        return None
    if completed.returncode != 0:
        return None
    sha = completed.stdout.strip()
    return sha or None


def collect_environment() -> Dict[str, Any]:
    """Collect environment and dependency versions for the benchmark report.

    Returns
    -------
    Dict[str, Any]
        Environment metadata.
    """
    return {
        "git_sha": _git_sha(),
        "python": sys.version,
        "platform": platform.platform(),
        "pyomo": _package_version("pyomo"),
        "highspy": _package_version("highspy"),
        "highs": _package_version("highspy"),
        "pydantic": _package_version("pydantic"),
        "routa": _package_version("routa"),
    }


def resolve_suite_families(suite: str, quick: bool = False) -> List[str]:
    """Resolve a suite name or comma-separated family list.

    Parameters
    ----------
    suite : str
        Suite name (``full``, ``all``, family, or comma-separated families).
    quick : bool, optional
        When true, restrict to the smoke family.

    Returns
    -------
    List[str]
        Ordered family names.

    Raises
    ------
    ValueError
        If a family name is unknown.
    """
    if quick:
        return ["smoke"]
    if suite.strip().lower() in {"full", "all"}:
        return list(FAMILIES)
    families = [part.strip() for part in suite.split(",") if part.strip()]
    unknown = [family for family in families if family not in FAMILIES]
    if unknown:
        raise ValueError(f"unknown benchmark family/families: {unknown}")
    return families


def run_benchmark(
    config: BenchmarkConfig,
    *,
    executor: Optional[Executor] = None,
) -> BenchmarkReport:
    """Run the configured benchmark experiment matrix.

    Parameters
    ----------
    config : BenchmarkConfig
        Benchmark configuration.
    executor : Executor | None, optional
        Custom child executor, primarily for tests.

    Returns
    -------
    BenchmarkReport
        Environment, config, manifest, raw records, and aggregated summary.
    """
    started = time.perf_counter()
    families = resolve_suite_families(config.suite, config.quick)
    time_limits = [1.0] if config.quick else [float(value) for value in config.time_limits]
    variants = list(config.solvers)
    unknown_variants = [
        variant for variant in variants if variant not in SOLVER_VARIANTS
    ]
    if unknown_variants:
        raise ValueError(f"unknown solver variant(s): {unknown_variants}")
    if config.repeats < 1:
        raise ValueError("repeats must be >= 1")
    if not time_limits or any(limit <= 0 for limit in time_limits):
        raise ValueError("time limits must be positive")

    instances = generate_suite(families, seeds=tuple(config.seeds))
    if config.warmup and executor is None:
        _warmup_subprocess()

    records: List[BenchmarkRecord] = []
    for descriptor in instances:
        for time_limit_s in time_limits:
            for variant in variants:
                for repeat in range(1, config.repeats + 1):
                    records.append(
                        solve_one(
                            descriptor,
                            variant=variant,
                            time_limit_s=time_limit_s,
                            mip_rel_gap=config.mip_rel_gap,
                            random_seed=config.random_seed,
                            repeat=repeat,
                            grace_s=config.grace_s,
                            executor=executor,
                        )
                    )

    compute_gaps(records)
    summary = aggregate_summary(records)
    total_runtime_s = time.perf_counter() - started
    effective_updates: Dict[str, Any] = {"time_limits": time_limits}
    if config.quick:
        effective_updates["suite"] = "smoke"
    effective_config = config.model_copy(update=effective_updates)
    return BenchmarkReport(
        environment=collect_environment(),
        config=effective_config,
        suite_manifest=suite_manifest(instances),
        records=records,
        summary=summary,
        total_runtime_s=total_runtime_s,
    )


def _csv_value(value: Any) -> Any:
    """Convert record values into flat CSV-friendly values."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True, separators=(",", ":"))
    return value


def write_results_csv(
    records: Sequence[BenchmarkRecord], path: str | Path
) -> Path:
    """Write raw benchmark records to CSV.

    Parameters
    ----------
    records : Sequence[BenchmarkRecord]
        Raw benchmark records.
    path : str | Path
        Destination CSV path.

    Returns
    -------
    Path
        The written path.
    """
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(BenchmarkRecord.model_fields.keys())
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in records:
            data = record.model_dump(mode="json")
            writer.writerow({key: _csv_value(data.get(key)) for key in fieldnames})
    return destination


def write_summary_csv(
    summary: Sequence[SummaryRecord], path: str | Path
) -> Path:
    """Write aggregated benchmark summary records to CSV.

    Parameters
    ----------
    summary : Sequence[SummaryRecord]
        Summary records.
    path : str | Path
        Destination CSV path.

    Returns
    -------
    Path
        The written path.
    """
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    base_fields = [
        key
        for key in SummaryRecord.model_fields.keys()
        if key != "median_phase_timings"
    ]
    phase_fields = [f"median_{key}" for key in PHASE_TIMING_KEYS]
    fieldnames = base_fields + phase_fields
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for item in summary:
            data = item.model_dump(mode="json")
            row = {key: _csv_value(data.get(key)) for key in base_fields}
            timings = data.get("median_phase_timings", {}) or {}
            for key in PHASE_TIMING_KEYS:
                row[f"median_{key}"] = _csv_value(timings.get(key))
            writer.writerow(row)
    return destination


def report_to_dict(report: BenchmarkReport) -> Dict[str, Any]:
    """Convert a benchmark report into a JSON-serializable dictionary.

    Parameters
    ----------
    report : BenchmarkReport
        Benchmark report to serialize.

    Returns
    -------
    Dict[str, Any]
        Serializable report payload.
    """
    return {
        "environment": report.environment,
        "config": report.config.model_dump(mode="json"),
        "suite_manifest": report.suite_manifest,
        "records": [record.model_dump(mode="json") for record in report.records],
        "summary": [item.model_dump(mode="json") for item in report.summary],
        "total_runtime_s": report.total_runtime_s,
    }


def write_benchmark_json(report: BenchmarkReport, path: str | Path) -> Path:
    """Write the full benchmark report JSON artifact.

    Parameters
    ----------
    report : BenchmarkReport
        Benchmark report to write.
    path : str | Path
        Destination JSON path.

    Returns
    -------
    Path
        The written path.
    """
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report_to_dict(report), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return destination


def _format_float(value: Optional[float], digits: int = 4) -> str:
    """Format an optional float for Markdown output."""
    if value is None:
        return "-"
    if not math.isfinite(float(value)):
        return "-"
    return f"{float(value):.{digits}f}"


def render_markdown_report(report: BenchmarkReport) -> str:
    """Render a human-readable Markdown benchmark report.

    Parameters
    ----------
    report : BenchmarkReport
        Benchmark report to render.

    Returns
    -------
    str
        Markdown text.
    """
    lines: List[str] = ["# Routa Solver Benchmark Report", ""]
    lines.append(
        f"- Git SHA: `{report.environment.get('git_sha') or 'unknown'}`"
    )
    lines.append(f"- Python: `{report.environment.get('python', '').splitlines()[0]}`")
    lines.append(f"- Platform: `{report.environment.get('platform', '')}`")
    lines.append(
        f"- Pyomo: `{report.environment.get('pyomo') or 'unknown'}`, "
        f"HiGHS: `{report.environment.get('highs') or 'unknown'}`"
    )
    lines.append(
        f"- Total runtime: {_format_float(report.total_runtime_s, 2)} s"
    )
    lines.append("")
    lines.append("## Configuration")
    lines.append("")
    config = report.config
    lines.append(f"- Suite: `{config.suite}`")
    lines.append(f"- Solvers: `{', '.join(config.solvers)}`")
    lines.append(
        f"- Time limits (s): `{', '.join(str(v) for v in config.time_limits)}`"
    )
    lines.append(f"- Repeats: {config.repeats}")
    lines.append(f"- MIP relative gap: {config.mip_rel_gap}")
    lines.append(f"- Random seed: {config.random_seed}")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    summary_columns = [
        "Instance",
        "Family",
        "Solver",
        "Variant",
        "Limit (s)",
        "Feasible",
        "Best obj",
        "Median obj",
        "Gap opt (%)",
        "Gap best (%)",
        "Median wall (s)",
        "p95 wall (s)",
        "termination_condition",
        "mip_gap",
        "mip_dual_bound",
        "mip_node_count",
        "Saturated",
        "Sat. time share",
        "Timeouts",
        "Errors",
    ]
    lines.append("| " + " | ".join(summary_columns) + " |")
    lines.append("| " + " | ".join("---" for _ in summary_columns) + " |")
    for item in report.summary:
        lines.append(
            "| "
            + " | ".join(
                [
                    item.instance_id,
                    item.family,
                    item.solver,
                    item.variant,
                    _format_float(item.time_limit_s, 2),
                    _format_float(item.feasible_rate, 3),
                    _format_float(item.best_objective, 4),
                    _format_float(item.median_objective, 4),
                    _format_float(item.median_gap_to_optimal_pct, 3),
                    _format_float(item.median_gap_to_best_pct, 3),
                    _format_float(item.median_wall_clock_s, 4),
                    _format_float(item.p95_wall_clock_s, 4),
                    item.termination_condition or "-",
                    _format_float(item.median_mip_gap, 4),
                    _format_float(item.median_mip_dual_bound, 4),
                    _format_float(item.median_mip_node_count, 2),
                    str(item.saturated_count),
                    _format_float(item.saturated_time_share, 4),
                    str(item.timeout_count),
                    str(item.error_count),
                ]
            )
            + " |"
        )
    lines.append("")

    outcome_totals: Dict[str, int] = {outcome: 0 for outcome in OUTCOMES}
    for record in report.records:
        outcome_label = str(record.outcome or classify_outcome(record))
        if outcome_label == "invalid_solution":
            outcome_label = Outcome.INVALID_EXTRACTION.value
        outcome_totals[outcome_label] = outcome_totals.get(outcome_label, 0) + 1
    lines.append("## Diagnostics Summary")
    lines.append("")
    lines.append("| Outcome | Count |")
    lines.append("| --- | --- |")
    for outcome in OUTCOMES:
        lines.append(f"| {outcome} | {outcome_totals.get(outcome, 0)} |")
    lines.append("")

    lines.append("## Outcomes by family")
    lines.append("")
    outcomes_by_family: Dict[str, Dict[str, int]] = {}
    for record in report.records:
        family_counts = outcomes_by_family.setdefault(record.family, {})
        outcome = str(record.outcome or classify_outcome(record))
        if outcome == "invalid_solution":
            outcome = Outcome.INVALID_EXTRACTION.value
        family_counts[outcome] = family_counts.get(outcome, 0) + 1
    lines.append("| Family | " + " | ".join(OUTCOMES) + " |")
    lines.append("| --- | " + " | ".join("---" for _ in OUTCOMES) + " |")
    for family in sorted(outcomes_by_family):
        counts = outcomes_by_family[family]
        lines.append(
            "| "
            + " | ".join(
                [family] + [str(counts.get(outcome, 0)) for outcome in OUTCOMES]
            )
            + " |"
        )
    lines.append("")
    lines.append("## Performance Saturation")
    lines.append("")
    total_runs = len(report.records)
    saturated_records = [
        record for record in report.records if _is_saturated(record)
    ]
    total_wall_time = sum(
        float(record.wall_clock_s) for record in report.records
    )
    saturated_wall_time = sum(
        float(record.wall_clock_s) for record in saturated_records
    )
    saturated_share = (
        saturated_wall_time / total_wall_time if total_wall_time > 0 else 0.0
    )
    lines.append(
        "Runtime saturation is visualized per family below; a run is saturated "
        "when its wall clock reaches the time limit or the watchdog fires."
    )
    lines.append("")
    family_runs: Dict[str, int] = {}
    family_saturated: Dict[str, int] = {}
    family_total_wall: Dict[str, float] = {}
    family_saturated_wall: Dict[str, float] = {}
    for record in report.records:
        family = record.family
        family_runs[family] = family_runs.get(family, 0) + 1
        family_total_wall[family] = family_total_wall.get(family, 0.0) + float(
            record.wall_clock_s
        )
        if _is_saturated(record):
            family_saturated[family] = family_saturated.get(family, 0) + 1
            family_saturated_wall[family] = family_saturated_wall.get(
                family, 0.0
            ) + float(record.wall_clock_s)
    lines.append("| Family | Saturated runs | Wall share | Saturation |")
    lines.append("| --- | --- | --- | --- |")
    for family in sorted(family_runs):
        runs = family_runs[family]
        saturated_count = family_saturated.get(family, 0)
        wall_time = family_total_wall.get(family, 0.0)
        share = (
            family_saturated_wall.get(family, 0.0) / wall_time
            if wall_time > 0
            else 0.0
        )
        bar = "#" * min(20, max(0, int(round(share * 20))))
        lines.append(
            f"| {family} | {saturated_count} / {runs} | "
            f"{_format_float(share, 4)} | {bar or '-'} |"
        )
    lines.append("")
    lines.append(
        f"- Saturated runs: {len(saturated_records)} / {total_runs}"
    )
    lines.append(
        f"- Saturated wall-time share: {_format_float(saturated_share, 4)}"
    )
    lines.append(
        f"- Total measured wall time: {_format_float(total_wall_time, 2)} s"
    )
    lines.append("")
    lines.append("## Raw Status Counts")
    lines.append("")
    status_counts: Dict[str, int] = {}
    for record in report.records:
        status_counts[record.status] = status_counts.get(record.status, 0) + 1
    for status in sorted(status_counts):
        lines.append(f"- `{status}`: {status_counts[status]}")
    lines.append("")
    return "\n".join(lines)


def write_markdown_report(report: BenchmarkReport, path: str | Path) -> Path:
    """Write the Markdown benchmark report artifact.

    Parameters
    ----------
    report : BenchmarkReport
        Benchmark report to write.
    path : str | Path
        Destination Markdown path.

    Returns
    -------
    Path
        The written path.
    """
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(render_markdown_report(report), encoding="utf-8")
    return destination


def write_outputs(
    report: BenchmarkReport,
    out_dir: str | Path,
    output_format: str = "both",
) -> Dict[str, Path]:
    """Write benchmark artifacts according to the requested format.

    Parameters
    ----------
    report : BenchmarkReport
        Benchmark report to write.
    out_dir : str | Path
        Output directory.
    output_format : str, optional
        One of ``json``, ``csv``, ``markdown``, ``both``, or ``all``.

    Returns
    -------
    Dict[str, Path]
        Mapping of artifact names to written paths.
    """
    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)
    normalized = output_format.lower()
    written: Dict[str, Path] = {}
    if normalized in {"json", "both", "all"}:
        written["benchmark_json"] = write_benchmark_json(
            report, destination / "benchmark.json"
        )
    if normalized in {"csv", "both", "all"}:
        written["results_csv"] = write_results_csv(
            report.records, destination / "results.csv"
        )
        written["summary_csv"] = write_summary_csv(
            report.summary, destination / "summary.csv"
        )
    if normalized in {"markdown", "md", "both", "all"}:
        written["report_md"] = write_markdown_report(
            report, destination / "report.md"
        )
    return written


def configure_benchmark_parser(parser: argparse.ArgumentParser) -> None:
    """Configure benchmark CLI arguments on a parser.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        Parser to configure.
    """
    parser.add_argument(
        "--suite",
        default="full",
        help="Named suite (full/all or a family) or comma-separated families.",
    )
    parser.add_argument(
        "--solvers",
        default=",".join(SOLVER_VARIANTS),
        help="Comma-separated solver variants to benchmark.",
    )
    parser.add_argument(
        "--time-limits",
        default="1,5,20",
        help="Comma-separated solver time limits in seconds.",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=None,
        help="Repeats per configuration (default: 3, or 1 with --quick).",
    )
    parser.add_argument(
        "--mip-rel-gap",
        type=float,
        default=1e-4,
        help="Relative MIP gap tolerance for exact solvers.",
    )
    parser.add_argument(
        "--random-seed",
        type=int,
        default=42,
        help="Solver random seed.",
    )
    parser.add_argument(
        "--grace",
        type=float,
        default=10.0,
        help="Watchdog grace seconds added to each time limit.",
    )
    parser.add_argument(
        "--out",
        default="benchmark_runs/latest",
        help="Output directory for benchmark artifacts.",
    )
    parser.add_argument(
        "--format",
        choices=["json", "csv", "markdown", "both", "all"],
        default="both",
        help="Artifact format selector.",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Use smoke suite with a 1 second time limit.",
    )
    parser.add_argument(
        "--no-warmup",
        action="store_true",
        help="Skip the warm-up subprocess.",
    )
    parser.add_argument(
        "--seeds",
        default="101,102,103",
        help="Comma-separated instance generator seeds.",
    )


def _parse_csv_list(value: str) -> List[str]:
    """Parse a comma-separated string into stripped non-empty tokens."""
    return [part.strip() for part in value.split(",") if part.strip()]


def config_from_args(args: argparse.Namespace) -> BenchmarkConfig:
    """Build a benchmark configuration from parsed CLI arguments.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed benchmark arguments.

    Returns
    -------
    BenchmarkConfig
        Validated benchmark configuration.
    """
    solvers = _parse_csv_list(args.solvers)
    time_limits = [float(value) for value in _parse_csv_list(args.time_limits)]
    seeds = [int(value) for value in _parse_csv_list(args.seeds)]
    repeats = args.repeats if args.repeats is not None else (1 if args.quick else 3)
    return BenchmarkConfig(
        suite=args.suite,
        solvers=solvers,
        time_limits=time_limits,
        repeats=repeats,
        mip_rel_gap=args.mip_rel_gap,
        random_seed=args.random_seed,
        grace_s=args.grace,
        out_dir=args.out,
        output_format=args.format,
        quick=args.quick,
        warmup=not args.no_warmup,
        seeds=seeds,
    )


def run_from_args(
    args: argparse.Namespace,
    *,
    executor: Optional[Executor] = None,
) -> int:
    """Run the benchmark CLI command from parsed arguments.

    Parameters
    ----------
    args : argparse.Namespace
        Parsed benchmark arguments.
    executor : Executor | None, optional
        Custom child executor, primarily for tests.

    Returns
    -------
    int
        Process exit code.
    """
    try:
        config = config_from_args(args)
        report = run_benchmark(config, executor=executor)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    written = write_outputs(
        report, config.out_dir, config.output_format
    )
    print(
        f"benchmark complete: {len(report.records)} runs, "
        f"{len(report.summary)} summary groups, {len(written)} artifacts in {config.out_dir}"
    )
    return 0


def _child_main() -> int:
    """Entry point for the benchmark child solver process."""
    payload = json.loads(sys.stdin.read())
    result = _child_result_for_spec(payload)
    sys.stdout.write(_CHILD_MARKER + json.dumps(result) + "\n")
    sys.stdout.flush()
    return 0


def _warmup_main() -> int:
    """Entry point for the benchmark warm-up child process."""
    try:
        from routa.solvers.highs_adapter import run_highs_warmup

        run_highs_warmup()
    except Exception:
        return 0
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Run the benchmark runner module entry point.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Command-line arguments.

    Returns
    -------
    int
        Process exit code.
    """
    args = list(sys.argv[1:] if argv is None else argv)
    if "--child" in args:
        return _child_main()
    if "--warmup" in args:
        return _warmup_main()
    from routa.benchmark.cli import main as benchmark_cli_main

    return benchmark_cli_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
