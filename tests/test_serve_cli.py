"""Unit tests for the ``routa serve`` CLI parser and wiring."""

import pytest

from routa.cli import build_parser, main
from routa.server import cli as serve_cli
from routa.server import serve as serve_module
from routa.server.serve import DEFAULT_HOST, DEFAULT_MAX_SIZE, DEFAULT_PORT


def test_parser_defaults_and_overrides() -> None:
    """Serve subcommand exposes defaults and accepts overrides."""
    parser = build_parser()
    defaults = parser.parse_args(["serve"])
    assert defaults.command == "serve"
    assert defaults.host == DEFAULT_HOST == "127.0.0.1"
    assert defaults.port == DEFAULT_PORT == 8765
    assert defaults.max_size == DEFAULT_MAX_SIZE == 1_048_576

    parsed = parser.parse_args(
        [
            "serve",
            "--host",
            "0.0.0.0",
            "--port",
            "9000",
            "--max-size",
            "2048",
        ]
    )
    assert parsed.host == "0.0.0.0"
    assert parsed.port == 9000
    assert parsed.max_size == 2048


def test_serve_help_exits_zero(capsys) -> None:
    """``routa serve --help`` documents all options without serving."""
    with pytest.raises(SystemExit) as exited:
        main(["serve", "--help"])
    assert exited.value.code == 0
    captured = capsys.readouterr()
    assert "usage: routa serve" in captured.out
    assert "--host" in captured.out
    assert "--port" in captured.out
    assert "--max-size" in captured.out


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


def test_main_serve_dispatches_through_handler(capsys, monkeypatch) -> None:
    """Top-level CLI routes serve arguments through run_serve."""
    calls = {}

    def fake_run_serve(*, host, port, max_size) -> int:
        calls.update(host=host, port=port, max_size=max_size)
        return 0

    monkeypatch.setattr(serve_cli, "run_serve", fake_run_serve)
    assert (
        main(
            [
                "serve",
                "--host",
                "127.0.0.1",
                "--port",
                "9001",
                "--max-size",
                "512",
            ]
        )
        == 0
    )
    captured = capsys.readouterr()
    assert calls == {
        "host": "127.0.0.1",
        "port": 9001,
        "max_size": 512,
    }
    assert captured.out == ""
    assert captured.err == ""


def test_run_serve_startup_errors_are_concise(capsys, monkeypatch) -> None:
    """Startup failures print one concise stderr line and exit nonzero."""

    async def fail_bind(**kwargs) -> None:
        del kwargs
        raise OSError("address already in use")

    monkeypatch.setattr(serve_module, "serve_forever", fail_bind)
    assert serve_cli.run_serve() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert len(captured.err.strip().splitlines()) == 1
    assert "address already in use" in captured.err

    async def fail_import(**kwargs) -> None:
        del kwargs
        raise ImportError("No module named 'websockets'")

    monkeypatch.setattr(serve_module, "serve_forever", fail_import)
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

    monkeypatch.setattr(serve_module, "serve_forever", interrupted)
    assert serve_cli.run_serve() == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ""
