"""Unit tests for the ``routa serve`` daemon start/stop/status commands."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest

from routa.server import daemon


@pytest.fixture(autouse=True)
def _websockets_installed(monkeypatch) -> None:
    """Default daemon tests to a complete websockets installation."""
    monkeypatch.setattr(
        daemon.importlib.util,
        "find_spec",
        lambda name: object(),
    )


class FakePopen:
    """Stand-in for ``subprocess.Popen`` that records the call."""

    def __init__(self, args: List[str], **kwargs: Any) -> None:
        """Store the call arguments and a fake pid."""
        self.args = args
        self.kwargs = kwargs
        self.pid = 4242


def write_record(
    path: Path,
    *,
    pid: int,
    host: str = "127.0.0.1",
    port: int = 8765,
    max_size: int = 1_048_576,
) -> None:
    """Write a daemon record to the state file path."""
    record: Dict[str, Any] = {
        "pid": pid,
        "host": host,
        "port": port,
        "max_size": max_size,
    }
    path.write_text(json.dumps(record), encoding="utf-8")


def test_start_spawns_child_and_records_pid(tmp_path, monkeypatch, capsys) -> None:
    """``daemon.start`` spawns the module entry point and records the pid."""
    spawned: List[FakePopen] = []

    def fake_popen(args: List[str], **kwargs: Any) -> FakePopen:
        instance = FakePopen(args, **kwargs)
        spawned.append(instance)
        return instance

    monkeypatch.setattr(daemon.subprocess, "Popen", fake_popen)
    state = tmp_path / "routa-serve.pid"
    exit_code = daemon.start(
        host="127.0.0.1",
        port=9000,
        max_size=2048,
        state_path=state,
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == "routa serve started (pid 4242, port 9000)\n"
    assert captured.err == ""
    assert json.loads(state.read_text(encoding="utf-8")) == {
        "pid": 4242,
        "host": "127.0.0.1",
        "port": 9000,
        "max_size": 2048,
    }
    assert len(spawned) == 1
    assert spawned[0].args == daemon.child_argv(
        host="127.0.0.1", port=9000, max_size=2048
    )
    assert spawned[0].kwargs == {"start_new_session": True}


def test_start_is_idempotent_when_already_running(tmp_path, monkeypatch, capsys) -> None:
    """``daemon.start`` does not spawn when a live pid is already recorded."""
    state = tmp_path / "routa-serve.pid"
    write_record(state, pid=os.getpid(), port=8765)

    def fail_popen(*args: Any, **kwargs: Any) -> FakePopen:
        raise AssertionError("Popen must not be called")

    monkeypatch.setattr(daemon.subprocess, "Popen", fail_popen)
    exit_code = daemon.start(state_path=state)
    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == f"routa serve is already running (pid {os.getpid()}, port 8765)\n"
    assert captured.err == ""


def test_start_reports_spawn_failure(tmp_path, monkeypatch, capsys) -> None:
    """``daemon.start`` reports a concise stderr line and exit code 1."""

    def fail_popen(*args: Any, **kwargs: Any) -> FakePopen:
        raise OSError("spawn failed")

    monkeypatch.setattr(daemon.subprocess, "Popen", fail_popen)
    state = tmp_path / "routa-serve.pid"
    exit_code = daemon.start(state_path=state)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "error: cannot start server: spawn failed" in captured.err
    assert not state.exists()


def test_start_reports_missing_websockets(tmp_path, monkeypatch, capsys) -> None:
    """``daemon.start`` fails cleanly when the ``serve`` extra is missing."""

    def fail_popen(*args: Any, **kwargs: Any) -> FakePopen:
        raise AssertionError("Popen must not be called")

    monkeypatch.setattr(daemon, "_websockets_available", lambda: False)
    monkeypatch.setattr(daemon.subprocess, "Popen", fail_popen)
    state = tmp_path / "routa-serve.pid"
    exit_code = daemon.start(state_path=state)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert captured.out == ""
    assert captured.err == (
        "error: websockets is required; install routa[serve]\n"
    )
    assert not state.exists()


def test_websockets_available_requires_submodules(monkeypatch) -> None:
    """Partial websockets installs are rejected before spawning."""

    def fake_find_spec(name: str) -> object | None:
        return object() if name == "websockets" else None

    monkeypatch.setattr(daemon.importlib.util, "find_spec", fake_find_spec)
    assert daemon._websockets_available() is False


def test_websockets_available_handles_find_spec_errors(monkeypatch) -> None:
    """Broken module specs are treated as a missing dependency."""

    def fail_find_spec(name: str) -> object | None:
        del name
        raise ValueError("websockets.__spec__ is None")

    monkeypatch.setattr(daemon.importlib.util, "find_spec", fail_find_spec)
    assert daemon._websockets_available() is False


def test_stop_stops_recorded_process(tmp_path, capsys) -> None:
    """``daemon.stop`` terminates the recorded process and removes the state file."""
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"]
    )
    state = tmp_path / "routa-serve.pid"
    write_record(state, pid=process.pid, port=18765)
    exit_code = daemon.stop(state_path=state)
    captured = capsys.readouterr()
    assert exit_code == 0
    assert captured.out == f"routa serve stopped (pid {process.pid}, port 18765)\n"
    assert captured.err == ""
    assert not state.exists()
    process.wait(timeout=5)
    assert process.returncode is not None


def test_stop_reports_not_running(tmp_path, capsys) -> None:
    """``daemon.stop`` reports a not-running message on stderr and exit code 1."""
    state = tmp_path / "routa-serve.pid"
    exit_code = daemon.stop(state_path=state)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "routa serve is not running" in captured.err


def test_stop_removes_stale_state_file(tmp_path, capsys) -> None:
    """``daemon.stop`` removes a state file whose pid is no longer alive."""
    state = tmp_path / "routa-serve.pid"
    write_record(state, pid=999999, port=8765)
    exit_code = daemon.stop(state_path=state)
    assert exit_code == 1
    assert not state.exists()
    captured = capsys.readouterr()
    assert "routa serve is not running" in captured.err


def test_status_reports_running(tmp_path, capsys) -> None:
    """``daemon.status`` reports a live pid and port, and exit code 0."""
    process = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)"]
    )
    state = tmp_path / "routa-serve.pid"
    write_record(state, pid=process.pid, port=18765)
    exit_code = daemon.status(state_path=state)
    captured = capsys.readouterr()
    assert exit_code == 0
    assert f"routa serve is running (pid {process.pid}, port 18765)" in captured.out


def test_status_reports_not_running(tmp_path, capsys) -> None:
    """``daemon.status`` reports not running and exit code 1."""
    state = tmp_path / "routa-serve.pid"
    exit_code = daemon.status(state_path=state)
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "routa serve is not running" in captured.out


def test_child_argv_runs_module_entry() -> None:
    """``daemon.child_argv`` targets ``python -m routa.server`` with server options."""
    argv = daemon.child_argv(host="0.0.0.0", port=9000, max_size=512)
    assert argv == [
        sys.executable,
        "-m",
        "routa.server",
        "--host",
        "0.0.0.0",
        "--port",
        "9000",
        "--max-size",
        "512",
    ]


def test_module_entry_help() -> None:
    """``python -m routa.server --help`` documents the server options."""
    result = subprocess.run(
        [sys.executable, "-m", "routa.server", "--help"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0
    assert "usage:" in result.stdout
