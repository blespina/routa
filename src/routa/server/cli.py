"""Command-line interface for the stateless ``routa serve`` server."""

from __future__ import annotations

import argparse
import asyncio
import sys

from routa.server import serve as serve_module
from routa.server.serve import DEFAULT_HOST, DEFAULT_MAX_SIZE, DEFAULT_PORT


def add_serve_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``serve`` subcommand parser.

    Parameters
    ----------
    subparsers : argparse._SubParsersAction
        Parent subparser action receiving the serve command.
    """
    parser = subparsers.add_parser(
        "serve", help="Run the stateless WebSocket simulation server."
    )
    parser.add_argument(
        "--host",
        default=DEFAULT_HOST,
        help=f"Bind host (default: {DEFAULT_HOST})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_PORT,
        help=f"Bind port (default: {DEFAULT_PORT})",
    )
    parser.add_argument(
        "--max-size",
        type=int,
        default=DEFAULT_MAX_SIZE,
        help=f"Maximum incoming message size in bytes (default: {DEFAULT_MAX_SIZE})",
    )
    parser.set_defaults(
        _handler=lambda args: run_serve(
            host=args.host,
            port=args.port,
            max_size=args.max_size,
        )
    )


def run_serve(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    max_size: int = DEFAULT_MAX_SIZE,
) -> int:
    """Run the WebSocket server until interrupted.

    Parameters
    ----------
    host : str, optional
        Bind host, by default ``"127.0.0.1"``.
    port : int, optional
        Bind port, by default ``8765``.
    max_size : int, optional
        Maximum incoming message size in bytes, by default ``1048576``.

    Returns
    -------
    int
        Process exit code: ``0`` for graceful shutdown, ``1`` for startup
        errors.
    """
    try:
        asyncio.run(
            serve_module.serve_forever(
                host=host,
                port=port,
                max_size=max_size,
            )
        )
    except KeyboardInterrupt:
        return 0
    except ImportError:
        print(
            "error: websockets is required; install routa[serve]",
            file=sys.stderr,
        )
        return 1
    except OSError as exc:
        print(
            f"error: cannot start server: {_single_line(str(exc))}",
            file=sys.stderr,
        )
        return 1
    return 0


def _single_line(message: str) -> str:
    """Collapse text to a single line."""
    return " ".join(message.split())


__all__ = ["add_serve_subparser", "run_serve"]
