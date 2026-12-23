"""Allow running the ``routa serve`` server with ``python -m routa.server``."""

from __future__ import annotations

import argparse
from typing import Sequence

from routa.server.cli import add_server_arguments, run_serve


def main(argv: Sequence[str] | None = None) -> int:
    """Run the WebSocket server in the foreground for the daemon child.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Command-line arguments.

    Returns
    -------
    int
        Process exit code.
    """
    parser = argparse.ArgumentParser(prog="routa serve")
    add_server_arguments(parser)
    args = parser.parse_args(argv)
    return run_serve(host=args.host, port=args.port, max_size=args.max_size)


if __name__ == "__main__":
    raise SystemExit(main())
