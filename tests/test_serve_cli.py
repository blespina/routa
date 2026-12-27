"""Unit tests for the ``routa serve`` CLI parser and wiring."""

import pytest

from routa.cli import main
from routa.server import cli as serve_cli
from routa.server import serve as serve_module
from routa.server.serve import DEFAULT_HOST, DEFAULT_MAX_SIZE, DEFAULT_PORT


def test_serve_without_subcommand_prints_usage(capsys) -> None:
    """Bare ``routa serve`` prints usage and exits 0."""
    assert main(["serve"]) == 0
    captured = capsys.readouterr()
    assert "usage: routa serve" in captured.out
    assert "{start,stop,status}" in captured.out


def test_serve_help_lists_subcommands(capsys) -> None:
    """``routa serve --help`` documents the serve subcommands."""
    with pytest.raises(SystemExit) as exited:
        main(["serve", "--help"])
    assert exited.value.code == 0
    captured = capsys.readouterr()
    assert "usage: routa serve" in captured.out
    assert "{start,stop,status}" in captured.out


def test_serve_start_dispatches_with_defaults(monkeypatch) -> None:
    """``routa serve start`` forwards default host, port, and max_size."""
    calls = {}

    def fake_run_serve_start(*, host, port, max_size) -> int:
        calls.update(host=host, port=port, max_size=max_size)
        return 0

    monkeypatch.setattr(serve_cli, "run_serve_start", fake_run_serve_start)
    assert main(["serve", "start"]) == 0
    assert calls == {
        "host": DEFAULT_HOST,
        "port": DEFAULT_PORT,
        "max_size": DEFAULT_MAX_SIZE,
    }


def test_serve_start_forwards_overrides(monkeypatch) -> None:
    """``routa serve start --host ...`` forwards the overrides."""
    calls = {}

    def fake_run_serve_start(*, host, port, max_size) -> int:
        calls.update(host=host, port=port, max_size=max_size)
        return 0

    monkeypatch.setattr(serve_cli, "run_serve_start", fake_run_serve_start)
    assert (
        main(
            [
                "serve",
                "start",
                "--host",
                "0.0.0.0",
                "--port",
                "9000",
                "--max-size",
                "512",
            ]
        )
        == 0
    )
    assert calls == {"host": "0.0.0.0", "port": 9000, "max_size": 512}


def test_serve_stop_dispatches(monkeypatch) -> None:
    """``routa serve stop`` dispatches to run_serve_stop."""
    called = {}

    def fake_run_serve_stop() -> int:
        called["called"] = True
        return 0

    monkeypatch.setattr(serve_cli, "run_serve_stop", fake_run_serve_stop)
    assert main(["serve", "stop"]) == 0
    assert called == {"called": True}


def test_serve_status_dispatches(monkeypatch) -> None:
    """``routa serve status`` dispatches to run_serve_status."""
    called = {}

    def fake_run_serve_status() -> int:
        called["called"] = True
        return 0

    monkeypatch.setattr(serve_cli, "run_serve_status", fake_run_serve_status)
    assert main(["serve", "status"]) == 0
    assert called == {"called": True}


def test_run_serve_wires_arguments(capsys, monkeypatch) -> None:
    """run_serve forwards host, port, max_size to async server loop."""
    calls = []

    async def fake_serve_forever(**kwargs) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(
        serve_module, "serve_forever", fake_serve_forever
    )
    exit_code = serve_cli.run_serve(
        host="127.0.0.1",
        port=9999,
        max_size=1024,
    )
    captured = capsys.readouterr()
    assert exit_code == 0
    assert calls == [
        {"host": "127.0.0.1", "port": 9999, "max_size": 1024}
    ]
    assert captured.out == ""
    assert captured.err == ""


def test_run_serve_startup_errors_are_concise(capsys, monkeypatch) -> None:
    """Startup failures print one concise stderr line and exit nonzero."""

    async def fail_bind(**kwargs) -> None:
        del kwargs
        raise OSError("address already in use")

    monkeypatch.setattr(
        serve_module, "serve_forever", fail_bind
    )
    assert serve_cli.run_serve() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1
    assert "address already in use" in captured.err

    async def fail_import(**kwargs) -> None:
        del kwargs
        raise ImportError("No module named 'websockets'")

    monkeypatch.setattr(
        serve_module, "serve_forever", fail_import
    )
    assert serve_cli.run_serve() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1
    assert "websockets" in captured.err


def test_run_serve_keyboard_interrupt_is_graceful(
    capsys, monkeypatch
) -> None:
    """KeyboardInterrupt produces exit code 0 and no output."""

    async def interrupted(**kwargs) -> None:
        del kwargs
        raise KeyboardInterrupt()

    monkeypatch.setattr(
        serve_module, "serve_forever", interrupted
    )
    assert serve_cli.run_serve() == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
