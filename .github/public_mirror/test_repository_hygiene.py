"""Repository hygiene invariants."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RELEASE_HEADING = "## [1.0.0]"


def _pid_is_gone(pid: int, timeout: float = 2.0) -> bool:
    """Wait up to ``timeout`` seconds for a process to disappear."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.05)
    return False


def test_gitignore_blocks_env_caches_and_scratch() -> None:
    """Local environment overrides, outputs, caches, and scratch stay untracked."""
    patterns = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    expected = (
        ".env",
        ".env.*",
        "!.env.example",
        ".envrc",
        "benchmark_runs/",
        "__pycache__/",
        ".pytest_cache/",
        ".ruff_cache/",
        "scratch/",
    )
    for pattern in expected:
        assert pattern in patterns


def test_dockerignore_blocks_env_and_generated_paths() -> None:
    """Docker build context excludes environment files, outputs, and caches."""
    patterns = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    expected = (
        ".env",
        "**/.env.*",
        "!.env.example",
        "!**/.env.example",
        "benchmark_runs/",
        "site/",
        "__pycache__/",
        "**/__pycache__/",
        "**/.pytest_cache/",
        "**/scratch/",
    )
    for pattern in expected:
        assert pattern in patterns


def test_pyproject_license_metadata_is_pep639_compatible() -> None:
    """Package metadata declares MIT via PEP 639 without legacy classifier."""
    with (ROOT / "pyproject.toml").open("rb") as handle:
        project = tomllib.load(handle)["project"]
    assert project["license"] == "MIT"
    assert project["license-files"] == ["LICENSE"]
    assert not any(c.startswith("License ::") for c in project["classifiers"])
    license_text = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert license_text.startswith("MIT License")


def test_changelog_release_section_is_extractable() -> None:
    """CD extracts the exact version heading prefix plus its release notes."""
    lines = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(RELEASE_HEADING))
    assert lines[start].startswith(RELEASE_HEADING)
    following = [
        line for line in lines[start + 1 :] if not line.startswith("## [")
    ]
    assert any(line.startswith("### ") for line in following)

    awk_path = shutil.which("awk")
    if awk_path is not None:
        result = subprocess.run(
            [
                awk_path,
                "-v",
                f"heading={RELEASE_HEADING}",
                'index($0, heading) == 1 { flag=1; next } '
                "/^## \\[/ { flag=0 } flag",
                str(ROOT / "CHANGELOG.md"),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        assert result.stdout.strip()
        assert "## [" not in result.stdout


def test_cd_workflow_does_not_interpolate_github_ref_name_into_shell() -> None:
    """github.ref_name must never be interpolated into shell run blocks."""
    workflow = (ROOT / ".github" / "workflows" / "cd.yaml").read_text(
        encoding="utf-8"
    )
    # The single allowed usage is the docker/build-push-action `tags:` input.
    assert workflow.count("${{ github.ref_name }}") == 1
    assert "tags: |" in workflow
    assert '"${GITHUB_REF_NAME}"' in workflow


def test_cd_workflow_publishes_release_assets_and_image() -> None:
    """Public CD builds artifacts, pushes GHCR, and publishes the release."""
    workflow = (ROOT / ".github" / "workflows" / "cd.yaml").read_text(
        encoding="utf-8"
    )
    assert "IMAGE_NAME: ${{ github.repository }}" in workflow
    assert "docs/math_formulation.pdf" in workflow
    assert "SHA256SUMS" in workflow
    assert "sha256sum docs/math_formulation.pdf dist/* > SHA256SUMS" in workflow
    assert "dist/*" in workflow
    assert "gh release create" in workflow
    assert 'gh release upload "${GITHUB_REF_NAME}"' in workflow
    assert "--clobber" in workflow
    for forbidden in (
        "sanitize_mirror.sh",
        "MIRROR_" + "DEPLOY_TOKEN",
        "MIRROR_" + "REPO",
        "routa" + "-public",
        "git push",
        "rsync",
    ):
        assert forbidden not in workflow


def test_dockerfile_and_entrypoint_contract() -> None:
    """Container image starts the HMI and server with only 8080 exposed."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert 'CMD ["/workspace/docker-entrypoint.sh"]' in dockerfile
    assert "EXPOSE 8080" in dockerfile
    assert "EXPOSE 8765" not in dockerfile
    assert 'pip install --no-cache-dir ".[serve,ui]"' in dockerfile
    assert "VIRTUAL_ENV=/opt/routa-venv" in dockerfile
    assert "AS builder" in dockerfile
    assert "USER routa" in dockerfile
    assert "HEALTHCHECK" in dockerfile
    assert "ARG " not in dockerfile

    entrypoint = (ROOT / "docker-entrypoint.sh").read_text(encoding="utf-8")
    assert "wait -n" in entrypoint
    assert "trap cleanup EXIT" in entrypoint
    assert "--no-browser" in entrypoint
    assert "--server-url" not in entrypoint
    assert "SERVER_PORT=8765" in entrypoint
    assert "UI_PORT=8080" in entrypoint


def test_dockerfile_copies_only_required_build_and_runtime_files() -> None:
    """Slim stages copy only build-time metadata, sources, and the entrypoint."""
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY pyproject.toml README.md LICENSE ./" in dockerfile
    assert "COPY src ./src" in dockerfile
    assert "COPY docker-entrypoint.sh /workspace/docker-entrypoint.sh" in dockerfile
    assert "chmod +x /workspace/docker-entrypoint.sh" in dockerfile
    assert "COPY . ." not in dockerfile
    assert "COPY . /workspace" not in dockerfile


def test_ci_workflow_builds_container_image() -> None:
    """CI builds the Docker image so Dockerfile regressions fail fast."""
    workflow = (ROOT / ".github" / "workflows" / "ci.yml").read_text(
        encoding="utf-8"
    )
    assert "docker build -t routa:ci ." in workflow


def test_readme_docker_quickstart_publishes_only_the_hmi() -> None:
    """The WebSocket client runs server-side; only the HMI port is published."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "-p 8080:8080" in readme
    assert "8765:8765" not in readme


def test_entrypoint_propagates_backend_failure_and_cleans_up_ui(
    tmp_path: Path,
) -> None:
    """A backend startup failure exits nonzero and stops the UI process."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    ui_pid_file = tmp_path / "ui.pid"

    python_stub = bin_dir / "python"
    python_stub.write_text(
        "#!/usr/bin/env bash\n"
        f"while [ ! -s {ui_pid_file} ]; do sleep 0.01; done\n"
        "exit 3\n",
        encoding="utf-8",
    )
    python_stub.chmod(0o755)

    routa_stub = bin_dir / "routa"
    routa_stub.write_text(
        "#!/usr/bin/env bash\n"
        f"echo $$ > {ui_pid_file}\n"
        "exec sleep 30\n",
        encoding="utf-8",
    )
    routa_stub.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    result = subprocess.run(
        ["bash", str(ROOT / "docker-entrypoint.sh")],
        env=env,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert result.returncode == 3
    assert ui_pid_file.exists()
    ui_pid = int(ui_pid_file.read_text(encoding="utf-8").strip())
    try:
        assert _pid_is_gone(ui_pid), "UI child survived entrypoint cleanup"
    finally:
        try:
            os.kill(ui_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def test_entrypoint_exits_promptly_on_sigterm_and_stops_children(
    tmp_path: Path,
) -> None:
    """SIGTERM to the entrypoint stops both children and returns 143."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    server_pid_file = tmp_path / "server.pid"
    ui_pid_file = tmp_path / "ui.pid"
    for name, pid_file in (("python", server_pid_file), ("routa", ui_pid_file)):
        stub = bin_dir / name
        stub.write_text(
            "#!/usr/bin/env bash\n"
            f"echo $$ > {pid_file}\n"
            "exec sleep 30\n",
            encoding="utf-8",
        )
        stub.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{bin_dir}:{env['PATH']}"
    process = subprocess.Popen(
        ["bash", str(ROOT / "docker-entrypoint.sh")],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    pids: list[int] = []
    try:
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if server_pid_file.exists() and ui_pid_file.exists():
                break
            time.sleep(0.02)
        assert server_pid_file.exists() and ui_pid_file.exists()
        pids = [
            int(server_pid_file.read_text(encoding="utf-8").strip()),
            int(ui_pid_file.read_text(encoding="utf-8").strip()),
        ]
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=5) == 143
        assert _pid_is_gone(pids[0]), "server child survived SIGTERM"
        assert _pid_is_gone(pids[1]), "UI child survived SIGTERM"
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        for pid in pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
