"""Command-line entry point for ``routa ui``."""

from __future__ import annotations

import argparse
import sys

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8080
DEFAULT_SERVER_URL = "ws://127.0.0.1:8765"


def add_ui_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Register the ``ui`` subcommand parser.

    Parameters
    ----------
    subparsers : argparse._SubParsersAction
        Parent subparser action receiving the ui command.
    """
    parser = subparsers.add_parser(
        "ui",
        help="Run the NiceGUI HMI.",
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
        "--server-url",
        default=DEFAULT_SERVER_URL,
        help=f"WebSocket server URL (default: {DEFAULT_SERVER_URL})",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open a browser",
    )
    parser.set_defaults(
        _handler=lambda args: run_ui(
            host=args.host,
            port=args.port,
            server_url=args.server_url,
            show=not args.no_browser,
        )
    )


def run_ui(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    server_url: str = DEFAULT_SERVER_URL,
    show: bool = True,
    reload: bool = False,
) -> int:
    """Run the NiceGUI HMI page.

    Parameters
    ----------
    host : str, optional
        Bind host, by default ``"127.0.0.1"``.
    port : int, optional
        Bind port, by default ``8080``.
    server_url : str, optional
        WebSocket server URL, by default ``"ws://127.0.0.1:8765"``.
    show : bool, optional
        Open the browser, by default ``True``.
    reload : bool, optional
        Enable auto-reload, by default ``False``.

    Returns
    -------
    int
        Process exit code.
    """
    try:
        from nicegui import ui

        from routa.ui import page
    except ImportError:
        print(
            "error: nicegui is required; install routa[ui]",
            file=sys.stderr,
        )
        return 1
    ui.run(
        page.ui_page,
        host=host,
        port=port,
        reload=reload,
        show=show,
    )
    return 0


__all__ = ["DEFAULT_HOST", "DEFAULT_PORT", "DEFAULT_SERVER_URL", "add_ui_subparser", "run_ui"]
