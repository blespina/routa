"""Local file-based simulation CLI subcommand."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from pydantic import ValidationError

from routa.runner import RollingHorizonRunner, RunSpec
from routa.sim.local_sink import LocalFileSink
from routa.sim.scenario import Scenario, load_scenario
from routa.solvers.greedy_then_exact_solver import GreedyThenExactSolver


def add_sim_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``sim`` subcommand parser.

    Parameters
    ----------
    subparsers : argparse._SubParsersAction
        Parent subparser action receiving the sim command.
    """
    parser = subparsers.add_parser(
        "sim", help="Run a local scenario.json simulation."
    )
    parser.add_argument("scenario", help="Path to scenario.json")
    parser.add_argument(
        "--out",
        default="runs",
        help="Output directory for run artifacts (default: runs)",
    )
    parser.set_defaults(_handler=lambda args: run_sim(args.scenario, args.out))


def run_sim(
    scenario_path: str | Path,
    out_dir: str | Path = "runs",
) -> int:
    """Execute the fixed local simulation pipeline for one scenario.

    Parameters
    ----------
    scenario_path : str | Path
        Path to the scenario JSON file.
    out_dir : str | Path, optional
        Output root directory, by default ``"runs"``.

    Returns
    -------
    int
        Process exit code: ``0`` success, ``1`` hard step failure, ``2``
        invalid scenario or I/O input.
    """
    try:
        scenario: Scenario = load_scenario(scenario_path)
    except ValidationError as exc:
        print(f"error: {_format_validation_error(exc)}", file=sys.stderr)
        return 2
    except (OSError, UnicodeError) as exc:
        print(
            f"error: cannot read scenario: {_single_line(str(exc))}",
            file=sys.stderr,
        )
        return 2
    except ValueError as exc:
        print(
            f"error: invalid scenario: {_single_line(str(exc))}",
            file=sys.stderr,
        )
        return 2

    spec = RunSpec(
        run_id=scenario.run_id,
        payload=scenario.payload,
        epochs=scenario.epochs,
    )
    runner = RollingHorizonRunner(GreedyThenExactSolver())
    try:
        with LocalFileSink(Path(out_dir), scenario.run_id) as sink:
            summary = runner.run(spec, sink)
    except (OSError, ValueError) as exc:
        print(f"error: {_single_line(str(exc))}", file=sys.stderr)
        return 2

    if summary.hard_failures:
        outcome = (
            summary.final_outcome.value
            if summary.final_outcome is not None
            else "unknown"
        )
        print(
            f"error: run '{spec.run_id}' failed with {outcome}",
            file=sys.stderr,
        )
        return 1
    return 0


def _format_validation_error(exc: ValidationError) -> str:
    """Format a scenario validation failure as one concise line."""
    details = exc.errors()
    if not details:
        return "invalid scenario"
    first = details[0]
    location = ".".join(str(part) for part in first.get("loc", ()))
    message = _single_line(str(first.get("msg", "validation error")))
    if location:
        return f"invalid scenario: {location}: {message}"
    return f"invalid scenario: {message}"


def _single_line(message: str) -> str:
    """Collapse text to a single line."""
    return " ".join(message.split())


def main(argv: Sequence[str] | None = None) -> int:
    """Run the sim subcommand as a standalone entry point.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Command-line arguments.

    Returns
    -------
    int
        Process exit code.
    """
    parser = argparse.ArgumentParser(prog="routa sim")
    parser.add_argument("scenario", help="Path to scenario.json")
    parser.add_argument(
        "--out",
        default="runs",
        help="Output directory for run artifacts (default: runs)",
    )
    args = parser.parse_args(argv)
    return run_sim(args.scenario, args.out)
