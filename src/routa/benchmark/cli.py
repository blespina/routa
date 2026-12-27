"""Benchmark CLI subcommand and standalone entry point."""

from __future__ import annotations

import argparse
from typing import Sequence

from routa.benchmark.runner import (
    configure_benchmark_parser,
    run_from_args,
)


def add_benchmark_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``benchmark`` subcommand parser.

    Parameters
    ----------
    subparsers : argparse._SubParsersAction
        Parent subparser action receiving the benchmark command.
    """
    parser = subparsers.add_parser(
        "benchmark", help="Run the deterministic solver benchmark suite."
    )
    configure_benchmark_parser(parser)
    parser.set_defaults(_handler=lambda args: run_from_args(args))


def build_parser() -> argparse.ArgumentParser:
    """Build the standalone benchmark CLI parser.

    Returns
    -------
    argparse.ArgumentParser
        Configured parser for ``python -m routa.benchmark``.
    """
    parser = argparse.ArgumentParser(prog="routa benchmark")
    configure_benchmark_parser(parser)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the standalone benchmark CLI.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Command-line arguments.

    Returns
    -------
    int
        Process exit code.
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    return run_from_args(args)
