"""Top-level ``routa`` console entry point."""

from __future__ import annotations

import argparse
from typing import Sequence

from routa.benchmark.cli import add_benchmark_subparser
from routa.server.cli import add_serve_subparser
from routa.sim.cli import add_sim_subparser


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level command-line parser.

    Returns
    -------
    argparse.ArgumentParser
        Configured parser with the ``sim``, ``benchmark``, and ``serve``
        subcommands.
    """
    parser = argparse.ArgumentParser(prog="routa")
    subparsers = parser.add_subparsers(dest="command", required=True)
    add_sim_subparser(subparsers)
    add_benchmark_subparser(subparsers)
    add_serve_subparser(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``routa`` command-line interface.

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
    handler = getattr(args, "_handler", None)
    if handler is None:
        parser.error("missing command")
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
