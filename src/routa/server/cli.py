"""Command-line interface for the ``routa serve`` command group."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Optional

from routa.server import daemon as daemon_module
from routa.server import serve as serve_module
from routa.server.serve import DEFAULT_HOST, DEFAULT_MAX_SIZE, DEFAULT_PORT


def add_server_arguments(parser: argparse.ArgumentParser) -> None:
    """Add the shared server arguments to a parser.

    Parameters
    ----------
    parser : argparse.ArgumentParser
        Parser receiving the ``--host``, ``--port``, and ``--max-size``
        options.
    """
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


def add_serve_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``serve`` command group.

    Parameters
    ----------
    subparsers : argparse._SubParsersAction
        Parent subparser action receiving the serve command.
    """
    parser = subparsers.add_parser(
        "serve", help="Manage the stateless WebSocket server."
    )
    serve_subparsers = parser.add_subparsers(dest="serve_action")

    start_parser = serve_subparsers.add_parser(
        "start", help="Start the server in the background."
    )
    add_server_arguments(start_parser)
    start_parser.set_defaults(
        _handler=lambda args: run_serve_start(
            host=args.host,
            port=args.port,
            max_size=args.max_size,
        )
    )

    stop_parser = serve_subparsers.add_parser(
        "stop", help="Stop the background server."
    )
    stop_parser.set_defaults(_handler=lambda args: run_serve_stop())

    status_parser = serve_subparsers.add_parser(
        "status", help="Show whether the background server is running."
    )
    status_parser.set_defaults(_handler=lambda args: run_serve_status())

    def _print_usage(_args: argparse.Namespace) -> int:
        """Print the serve usage and report success."""
        parser.print_help()
        return 0

    parser.set_defaults(_handler=_print_usage)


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


def run_serve_start(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    max_size: int = DEFAULT_MAX_SIZE,
    state_path: Optional[Path] = None,
) -> int:
    """Start the server as a background daemon process.

    Parameters
    ----------
    host : str, optional
        Bind host, by default ``"127.0.0.1"``.
    port : int, optional
        Bind port, by default ``8765``.
    max_size : int, optional
        Maximum incoming message size in bytes, by default ``1048576``.
    state_path : Path | None, optional
        Daemon state file path, by default the shared default.

    Returns
    -------
    int
        Process exit code.
    """
    return daemon_module.start(
        host=host,
        port=port,
        max_size=max_size,
        state_path=state_path,
    )


def run_serve_stop(state_path: Optional[Path] = None) -> int:
    """Stop the background server daemon.

    Parameters
    ----------
    state_path : Path | None, optional
        Daemon state file path, by default the shared default.

    Returns
    -------
    int
        Process exit code.
    """
    return daemon_module.stop(state_path=state_path)


def run_serve_status(state_path: Optional[Path] = None) -> int:
    """Report whether the background server daemon is running.

    Parameters
    ----------
    state_path : Path | None, optional
        Daemon state file path, by default the shared default.

    Returns
    -------
    int
        Process exit code.
    """
    return daemon_module.status(state_path=state_path)


def _single_line(message: str) -> str:
    """Collapse text to a single line."""
    return " ".join(message.split())


__all__ = [
    "add_server_arguments",
    "add_serve_subparser",
    "run_serve",
    "run_serve_start",
    "run_serve_status",
    "run_serve_stop",
]
