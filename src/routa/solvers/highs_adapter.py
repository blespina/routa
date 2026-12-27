"""Solver-owned Pyomo/HiGHS adapter for primitive diagnostics and warm-up."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class HighsDiagnostics:
    """Typed primitive diagnostics extracted from a Pyomo/HiGHS solve.

    Parameters
    ----------
    termination_condition : str | None, optional
        Solver termination condition text when available, by default ``None``.
    mip_gap : float | None, optional
        Finite relative MIP gap when available, by default ``None``.
    mip_dual_bound : float | None, optional
        Finite MIP dual bound when available, by default ``None``.
    mip_node_count : int | None, optional
        Branch-and-bound node count when available, by default ``None``.
    """

    termination_condition: Optional[str] = None
    mip_gap: Optional[float] = None
    mip_dual_bound: Optional[float] = None
    mip_node_count: Optional[int] = None


def _read_attribute(obj: object, name: str) -> object:
    """Read an attribute defensively, returning ``None`` on failure.

    Parameters
    ----------
    obj : object
        Object to inspect.
    name : str
        Attribute name to read.

    Returns
    -------
    object
        Attribute value, or ``None`` when unavailable.
    """
    try:
        return getattr(obj, name)
    except Exception:
        return None


def _finite_float(value: object) -> Optional[float]:
    """Convert a value to a finite float or ``None``.

    Parameters
    ----------
    value : object
        Candidate numeric value.

    Returns
    -------
    float | None
        Finite converted float, or ``None`` when conversion fails.
    """
    if value is None:
        return None
    try:
        converted = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(converted):
        return None
    return converted


def _highs_info(opt: object) -> object:
    """Return the HiGHS info object from a Pyomo solver handle if present.

    Parameters
    ----------
    opt : object
        Pyomo solver object, or ``None``.

    Returns
    -------
    object
        HiGHS info object, or ``None`` when unavailable.
    """
    if opt is None:
        return None
    solver_model = getattr(opt, "_solver_model", None)
    if solver_model is None:
        return None
    try:
        return solver_model.getInfo()
    except Exception:
        return None


_HIGHS_STATUS_TERMINATION = {
    "kOptimal": "optimal",
    "kInfeasible": "infeasible",
    "kUnbounded": "unbounded",
    "kUnboundedOrInfeasible": "unbounded",
    "kTimeLimit": "maxTimeLimit",
    "kIterationLimit": "maxIterations",
    "kSolutionLimit": "maxIterations",
    "kInterrupt": "maxTimeLimit",
    "kUnknown": "unknown",
}


def _highs_model_status_termination(opt: object) -> Optional[str]:
    """Read a Pyomo-style termination condition from HiGHS model status.

    Parameters
    ----------
    opt : object
        Pyomo solver object, or ``None``.

    Returns
    -------
    str | None
        Mapped termination condition, or ``None`` when unavailable.
    """
    solver_model = getattr(opt, "_solver_model", None)
    if solver_model is None:
        return None
    try:
        status = solver_model.getModelStatus()
    except Exception:
        return None
    name = getattr(status, "name", None)
    if not isinstance(name, str):
        name = str(status).rsplit(".", 1)[-1]
    return _HIGHS_STATUS_TERMINATION.get(name)


def extract_highs_diagnostics(
    *,
    opt: object,
    results: object,
) -> HighsDiagnostics:
    """Extract finite primitive diagnostics from a Pyomo/HiGHS solve.

    This adapter confines private Pyomo/HiGHS solver-handle access inside the
    solver layer and returns only a typed DTO of primitives.

    Parameters
    ----------
    opt : object
        Pyomo solver instance, or ``None`` on solver failure.
    results : object
        Pyomo solver results, or ``None`` on solver failure.

    Returns
    -------
    HighsDiagnostics
        Typed primitive diagnostics with unavailable fields set to ``None``.
    """
    termination_condition: Optional[str] = None
    if results is not None:
        try:
            termination_condition = str(results.solver.termination_condition)
        except Exception:
            termination_condition = None
    if termination_condition is None:
        termination_condition = _highs_model_status_termination(opt)

    mip_gap: Optional[float] = None
    mip_dual_bound: Optional[float] = None
    mip_node_count: Optional[int] = None

    info = _highs_info(opt)
    if info is not None:
        mip_gap = _finite_float(_read_attribute(info, "mip_gap"))
        mip_dual_bound = _finite_float(_read_attribute(info, "mip_dual_bound"))
        raw_node_count = _read_attribute(info, "mip_node_count")
        if raw_node_count is not None:
            try:
                mip_node_count = int(raw_node_count)  # type: ignore[arg-type]
            except (TypeError, ValueError, OverflowError):
                mip_node_count = None

    lower_bound: Optional[float] = None
    upper_bound: Optional[float] = None
    if results is not None:
        try:
            raw_lower = results.problem.lower_bound
            raw_upper = results.problem.upper_bound
        except Exception:
            raw_lower = None
            raw_upper = None
        lower_bound = _finite_float(raw_lower)
        upper_bound = _finite_float(raw_upper)

    if mip_dual_bound is None and lower_bound is not None:
        mip_dual_bound = lower_bound
    if (
        mip_gap is None
        and lower_bound is not None
        and upper_bound is not None
        and abs(upper_bound) > 1e-12
    ):
        gap = abs(upper_bound - lower_bound) / abs(upper_bound)
        if math.isfinite(gap):
            mip_gap = gap

    return HighsDiagnostics(
        termination_condition=termination_condition,
        mip_gap=mip_gap,
        mip_dual_bound=mip_dual_bound,
        mip_node_count=mip_node_count,
    )


def run_highs_warmup() -> bool:
    """Warm up Pyomo/HiGHS native libraries with a tiny solve.

    Returns
    -------
    bool
        ``True`` when the warm-up solve completed, ``False`` otherwise.
    """
    try:
        import pyomo.environ as pyo
    except Exception:
        return False
    try:
        model = pyo.ConcreteModel()
        model.x = pyo.Var(bounds=(0.0, 10.0))
        model.objective = pyo.Objective(expr=model.x)
        model.constraint = pyo.Constraint(expr=model.x >= 1.0)
        solver = pyo.SolverFactory("highs")
        solver.solve(model, tee=False)
    except Exception:
        return False
    return True


__all__ = [
    "HighsDiagnostics",
    "extract_highs_diagnostics",
    "run_highs_warmup",
]
