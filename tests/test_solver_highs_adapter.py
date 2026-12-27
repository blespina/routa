"""Tests for the solver-owned Pyomo/HiGHS diagnostics adapter."""

from routa.solvers.highs_adapter import (
    HighsDiagnostics,
    extract_highs_diagnostics,
    run_highs_warmup,
)


class _Info:
    """Fake HiGHS info object exposing optimizer statistics."""

    mip_gap = 0.02
    mip_dual_bound = 9.5
    mip_node_count = 12.0


class _SolverModel:
    """Fake private solver model exposing ``getInfo``."""

    def getInfo(self) -> _Info:
        """Return fake HiGHS information."""
        return _Info()


class _Opt:
    """Fake Pyomo solver object with a private model handle."""

    _solver_model = _SolverModel()


class _ResultsSolver:
    """Fake results solver holder."""

    termination_condition = "optimal"


class _Problem:
    """Fake results problem bounds."""

    lower_bound = 8.0
    upper_bound = 10.0


class _Results:
    """Fake Pyomo results exposing termination and problem bounds."""

    solver = _ResultsSolver()
    problem = _Problem()


class _FailingModel:
    """Fake solver model whose ``getInfo`` fails."""

    def getInfo(self) -> object:
        """Raise to emulate a missing native info handle."""
        raise RuntimeError("no info")


class _FailingOpt:
    """Fake solver object with a failing private model."""

    _solver_model = _FailingModel()


def test_adapter_extracts_typed_highs_primitives() -> None:
    """The adapter returns only primitive diagnostics in a typed record."""
    diagnostics = extract_highs_diagnostics(opt=_Opt(), results=_Results())

    assert isinstance(diagnostics, HighsDiagnostics)
    assert diagnostics == HighsDiagnostics(
        termination_condition="optimal",
        mip_gap=0.02,
        mip_dual_bound=9.5,
        mip_node_count=12,
    )


def test_adapter_falls_back_to_problem_bounds_when_info_unavailable() -> None:
    """Missing solver info falls back to results problem bounds."""
    diagnostics = extract_highs_diagnostics(
        opt=_FailingOpt(), results=_Results()
    )

    assert diagnostics.termination_condition == "optimal"
    assert diagnostics.mip_dual_bound == 8.0
    assert diagnostics.mip_gap is not None
    assert diagnostics.mip_gap == 0.2
    assert diagnostics.mip_node_count is None


def test_adapter_handles_missing_handles() -> None:
    """Missing solver objects produce an empty typed diagnostics record."""
    diagnostics = extract_highs_diagnostics(opt=None, results=None)

    assert diagnostics == HighsDiagnostics()


class _Status:
    """Fake HiGHS model status enum value."""

    name = "kTimeLimit"


class _StatusModel:
    """Fake solver model exposing ``getModelStatus``."""

    def getModelStatus(self) -> _Status:
        """Return a time-limit model status."""
        return _Status()


class _StatusOpt:
    """Fake Pyomo solver object without legacy results."""

    _solver_model = _StatusModel()


def test_adapter_maps_model_status_when_results_missing() -> None:
    """A non-feasible solve still exposes its HiGHS termination condition."""
    diagnostics = extract_highs_diagnostics(opt=_StatusOpt(), results=None)

    assert diagnostics.termination_condition == "maxTimeLimit"


def test_warmup_helper_returns_primitive_status() -> None:
    """The solver-owned warm-up helper reports success as a boolean."""
    assert isinstance(run_highs_warmup(), bool)
