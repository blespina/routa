"""Background daemon management for the ``routa serve`` command."""

from __future__ import annotations

import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from routa.server.serve import DEFAULT_HOST, DEFAULT_MAX_SIZE, DEFAULT_PORT

STATE_FILENAME = "routa-serve.pid"
DEFAULT_STATE_PATH = Path(tempfile.gettempdir()) / STATE_FILENAME
STOP_TIMEOUT_SECONDS = 5.0

__all__ = [
    "DEFAULT_STATE_PATH",
    "STATE_FILENAME",
    "child_argv",
    "pid_is_running",
    "read_record",
    "start",
    "status",
    "stop",
    "write_record",
]


def state_path_of(state_path: Optional[Path] = None) -> Path:
    """Resolve the daemon state file path.

    Parameters
    ----------
    state_path : Path | None, optional
        Explicit state path, or None to use the shared default.

    Returns
    -------
    Path
        The resolved state file path.
    """
    if state_path is not None:
        return Path(state_path)
    return DEFAULT_STATE_PATH


def read_record(state_path: Path) -> Optional[Dict[str, Any]]:
    """Read the daemon record from the state file.

    Parameters
    ----------
    state_path : Path
        Path of the daemon state file.

    Returns
    -------
    dict | None
        Recorded daemon configuration, or None when absent or unreadable.
    """
    try:
        text = Path(state_path).read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        record = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(record, dict) or not isinstance(record.get("pid"), int):
        return None
    return record


def pid_is_running(pid: int) -> bool:
    """Return whether a process with the given pid is alive.

    Parameters
    ----------
    pid : int
        Process identifier to check.

    Returns
    -------
    bool
        True when the pid exists; false otherwise.
    """
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def write_record(
    state_path: Path,
    *,
    pid: int,
    host: str,
    port: int,
    max_size: int,
) -> None:
    """Write the daemon record to the state file.

    Parameters
    ----------
    state_path : Path
        Path of the daemon state file.
    pid : int
        Process identifier to record.
    host : str
        Bind host of the daemon.
    port : int
        Bind port of the daemon.
    max_size : int
        Maximum incoming message size in bytes of the daemon.
    """
    path = Path(state_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    record: Dict[str, Any] = {
        "pid": pid,
        "host": host,
        "port": port,
        "max_size": max_size,
    }
    path.write_text(json.dumps(record) + "\n", encoding="utf-8")


def remove_state_file(state_path: Path) -> None:
    """Remove the state file if it exists."""
    try:
        Path(state_path).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        pass


def child_argv(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    max_size: int = DEFAULT_MAX_SIZE,
) -> List[str]:
    """Build the child process argv that runs the server in the foreground.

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
    List[str]
        Command-line arguments for ``python -m routa.server``.
    """
    return [
        sys.executable,
        "-m",
        "routa.server",
        "--host",
        host,
        "--port",
        str(port),
        "--max-size",
        str(max_size),
    ]


def terminate_process(pid: int, timeout: float = STOP_TIMEOUT_SECONDS) -> None:
    """Terminate a pid with SIGTERM and escalate to SIGKILL after a timeout.

    Parameters
    ----------
    pid : int
        Process identifier to terminate.
    timeout : float, optional
        Seconds to wait for a graceful exit before sending SIGKILL.
    """
    try:
        os.kill(pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not pid_is_running(pid):
            return
        time.sleep(0.05)
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def _websockets_available() -> bool:
    """Return whether the optional ``serve`` websockets API is importable.

    Returns
    -------
    bool
        True when the required ``websockets`` package and submodules resolve;
        false when the package is missing, partial, or fails to resolve.
    """
    required = (
        "websockets",
        "websockets.asyncio.server",
        "websockets.exceptions",
    )
    try:
        return all(
            importlib.util.find_spec(name) is not None for name in required
        )
    except (ImportError, ValueError, AttributeError):
        return False


def start(
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    max_size: int = DEFAULT_MAX_SIZE,
    state_path: Optional[Path] = None,
) -> int:
    """Start the server as a background process.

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
        Process exit code: ``0`` on success (including when a daemon is
        already running), ``1`` when the optional ``serve`` dependency is
        missing or the child cannot be spawned.
    """
    path = state_path_of(state_path)
    record = read_record(path)
    if record is not None and pid_is_running(int(record["pid"])):
        print(
            f"routa serve is already running "
            f"(pid {record['pid']}, port {record['port']})"
        )
        return 0
    if not _websockets_available():
        print(
            "error: websockets is required; install routa[serve]",
            file=sys.stderr,
        )
        return 1
    argv = child_argv(host=host, port=port, max_size=max_size)
    try:
        process = subprocess.Popen(argv, start_new_session=True)
    except OSError as exc:
        print(
            f"error: cannot start server: {_single_line(str(exc))}",
            file=sys.stderr,
        )
        return 1
    write_record(
        path,
        pid=process.pid,
        host=host,
        port=port,
        max_size=max_size,
    )
    print(f"routa serve started (pid {process.pid}, port {port})")
    return 0


def stop(state_path: Optional[Path] = None) -> int:
    """Stop the background server daemon.

    Parameters
    ----------
    state_path : Path | None, optional
        Daemon state file path, by default the shared default.

    Returns
    -------
    int
        Process exit code: ``0`` when a running daemon was stopped,
        ``1`` when no daemon is running.
    """
    path = state_path_of(state_path)
    record = read_record(path)
    if record is None or not pid_is_running(int(record["pid"])):
        remove_state_file(path)
        print("routa serve is not running", file=sys.stderr)
        return 1
    pid = int(record["pid"])
    terminate_process(pid)
    remove_state_file(path)
    print(f"routa serve stopped (pid {pid}, port {record['port']})")
    return 0


def status(state_path: Optional[Path] = None) -> int:
    """Report whether the background server daemon is running.

    Parameters
    ----------
    state_path : Path | None, optional
        Daemon state file path, by default the shared default.

    Returns
    -------
    int
        Process exit code: ``0`` when a daemon is running,
        ``1`` otherwise.
    """
    path = state_path_of(state_path)
    record = read_record(path)
    if record is not None and pid_is_running(int(record["pid"])):
        print(
            f"routa serve is running "
            f"(pid {record['pid']}, port {record['port']})"
        )
        return 0
    print("routa serve is not running")
    return 1


def _single_line(message: str) -> str:
    """Collapse text to a single line."""
    return " ".join(message.split())
