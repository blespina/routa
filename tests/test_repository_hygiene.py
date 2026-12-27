"""Repository hygiene and release-sanitization invariants."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SANITIZER = ROOT / ".github" / "scripts" / "sanitize_mirror.sh"
PRIVATE_CONFIG_FILES = (
    "AGENTS" + ".md",
    "agent" + ".py",
    "opencode" + ".json",
    "open_code" + ".json",
)
PRIVATE_NOTE_PATTERNS = ("private" + "_notes", "interview" + "_notes")
RELEASE_HEADING = "## [1.0.0]"
PUBLIC_OWNER = "test-owner"


def _make_release_tree(path: Path) -> Path:
    """Create a minimal public-release fixture tree under ``path``."""
    tree = path / "work"
    tree.mkdir(parents=True)
    (tree / "README.md").write_text(
        "ghcr.io/<owner>/routa and %3Cowner%3E\n", encoding="utf-8"
    )
    (tree / "docs").mkdir()
    (tree / "docs" / "index.md").write_text("# Docs\n", encoding="utf-8")
    (tree / ".github" / "workflows").mkdir(parents=True)
    (tree / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\n", encoding="utf-8"
    )
    return tree


def _run_sanitizer(tree: Path, owner: str = PUBLIC_OWNER) -> subprocess.CompletedProcess[str]:
    """Run the release sanitizer against a fixture tree."""
    return subprocess.run(
        ["bash", str(SANITIZER), str(tree), owner],
        capture_output=True,
        text=True,
        check=False,
    )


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


def test_gitignore_blocks_secrets_caches_and_scratch() -> None:
    """Local secrets, outputs, caches, and agent configs stay untracked."""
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
        *(pattern + "*" for pattern in PRIVATE_NOTE_PATTERNS),
        *PRIVATE_CONFIG_FILES,
    )
    for pattern in expected:
        assert pattern in patterns


def test_dockerignore_blocks_private_and_generated_paths() -> None:
    """Docker build context excludes secrets, configs, outputs, and caches."""
    patterns = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    expected = (
        ".env",
        "**/.env.*",
        "!.env.example",
        "!**/.env.example",
        "AGENTS" + ".md",
        "**/AGENTS" + ".md",
        "opencode" + ".json",
        "benchmark_runs/",
        "site/",
        "__pycache__/",
        "**/__pycache__/",
        "**/.pytest_cache/",
        "**/scratch/",
        *(pattern + "*" for pattern in PRIVATE_NOTE_PATTERNS),
    )
    for pattern in expected:
        assert pattern in patterns


def test_public_docs_do_not_reference_internal_configs() -> None:
    """README, docs, and changelog never mention private agent configs."""
    public_docs = [
        ROOT / "README.md",
        ROOT / "CHANGELOG.md",
        *sorted((ROOT / "docs").rglob("*.md")),
    ]
    for path in public_docs:
        text = path.read_text(encoding="utf-8")
        for token in PRIVATE_CONFIG_FILES:
            assert token not in text, f"{token} leaked into {path}"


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


def test_cd_workflow_orders_sanitization_before_publication() -> None:
    """CD validates notes and mirror export before pushing public artifacts."""
    workflow = (ROOT / ".github" / "workflows" / "cd.yaml").read_text(
        encoding="utf-8"
    )
    assert ".github/scripts/sanitize_mirror.sh" in workflow
    assert "index($0, heading) == 1" in workflow
    assert "steps.mirror_export.outputs.work_dir" in workflow
    step_names = [
        line.strip().removeprefix("- name: ")
        for line in workflow.splitlines()
        if line.lstrip().startswith("- name: ")
    ]
    mirror = step_names.index("Build and validate sanitized public mirror snapshot")
    notes = step_names.index("Extract and validate release notes from CHANGELOG.md")
    docker = step_names.index("Build and push serve/UI Docker image + capture digest")
    push = step_names.index("Push sanitized snapshot to public mirror")
    assert mirror < docker
    assert notes < docker
    assert docker < push


def test_sanitizer_removes_private_paths_and_renders_owner(tmp_path: Path) -> None:
    """Cleanup removes blocked paths recursively, keeps templates, renders owner."""
    tree = _make_release_tree(tmp_path)
    for name in PRIVATE_CONFIG_FILES:
        (tree / name).write_text("private\n", encoding="utf-8")
    for pattern in PRIVATE_NOTE_PATTERNS:
        (tree / f"{pattern}.md").write_text("notes\n", encoding="utf-8")
        (tree / "docs" / f"{pattern}.txt").write_text("notes\n", encoding="utf-8")
    for directory in (
        "benchmark_runs",
        "runs",
        "scratch",
        "site",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "venv",
    ):
        target = tree / directory
        target.mkdir(exist_ok=True)
        (target / "artifact.txt").write_text("local\n", encoding="utf-8")
    (tree / "sub").mkdir()
    (tree / "sub" / ".env.local").write_text("SECRET=1\n", encoding="utf-8")
    (tree / ".env.example").write_text("EXAMPLE=1\n", encoding="utf-8")
    (tree / "docs" / "math_formulation.pdf").write_text("pdf\n", encoding="utf-8")

    result = _run_sanitizer(tree)
    assert result.returncode == 0, result.stderr
    for name in PRIVATE_CONFIG_FILES:
        assert not (tree / name).exists()
    for directory in (
        "benchmark_runs",
        "runs",
        "scratch",
        "site",
        "__pycache__",
        ".pytest_cache",
        ".ruff_cache",
        ".mypy_cache",
        "venv",
    ):
        assert not (tree / directory).exists()
    assert not (tree / "sub" / ".env.local").exists()
    assert not (tree / "docs" / "math_formulation.pdf").exists()
    assert (tree / ".env.example").exists()
    readme = (tree / "README.md").read_text(encoding="utf-8")
    assert readme == f"ghcr.io/{PUBLIC_OWNER}/routa and {PUBLIC_OWNER}\n"


def test_sanitizer_removes_blocked_names_of_any_type_and_nested_artifacts(
    tmp_path: Path,
) -> None:
    """Directories named like secrets/configs and nested build artifacts are removed."""
    tree = _make_release_tree(tmp_path)
    env_dir = tree / ".env.local"
    env_dir.mkdir()
    (env_dir / "credentials.txt").write_text("SECRET=1\n", encoding="utf-8")
    forbidden_dir = tree / PRIVATE_CONFIG_FILES[0]
    forbidden_dir.mkdir()
    (forbidden_dir / "content.txt").write_text("private\n", encoding="utf-8")
    for directory in ("pkg/dist", "pkg/build", "pkg/eggs"):
        target = tree / directory
        target.mkdir(parents=True)
        (target / "out.txt").write_text("artifact\n", encoding="utf-8")
    nested_docs = tree / "docs" / "sub"
    nested_docs.mkdir()
    (nested_docs / "math_formulation.pdf").write_text("pdf\n", encoding="utf-8")

    result = _run_sanitizer(tree)
    assert result.returncode == 0, result.stderr
    assert not env_dir.exists()
    assert not forbidden_dir.exists()
    assert not (tree / "pkg" / "dist").exists()
    assert not (tree / "pkg" / "build").exists()
    assert not (tree / "pkg" / "eggs").exists()
    assert not (nested_docs / "math_formulation.pdf").exists()


def test_sanitizer_rejects_symlinks(tmp_path: Path) -> None:
    """Symlinks are rejected so they cannot escape the sanitized tree."""
    tree = _make_release_tree(tmp_path)
    (tree / "docs" / "link").symlink_to("/etc/hosts")
    result = _run_sanitizer(tree)
    assert result.returncode != 0
    assert "symbolic link" in result.stderr


def test_sanitizer_rejects_credentials_in_github_metadata(tmp_path: Path) -> None:
    """Credential-shaped literals are scanned even under .github."""
    credentials = (
        "AKIA" + "ABCDEFGHIJKLMNOPQRST",
        "sk-proj-" + "a" * 40,
        "ghp_" + "a" * 30,
        "github_pat_" + "A" * 30,
    )
    for index, credential in enumerate(credentials):
        tree = _make_release_tree(tmp_path / f"case{index}")
        (tree / ".github" / "workflows" / "extra.yml").write_text(
            f"token: {credential}\n", encoding="utf-8"
        )
        result = _run_sanitizer(tree)
        assert result.returncode != 0
        assert "credential-shaped literal" in result.stderr


def test_sanitizer_rejects_secret_names_in_other_github_files(tmp_path: Path) -> None:
    """Secret env names under .github are caught outside excluded release files."""
    tree = _make_release_tree(tmp_path)
    (tree / ".github" / "workflows" / "extra.yml").write_text(
        "OPENAI_" + "API_KEY=dummy\n", encoding="utf-8"
    )
    result = _run_sanitizer(tree)
    assert result.returncode != 0
    assert "private path or secret reference" in result.stderr


def test_sanitizer_rejects_symlinked_readme(tmp_path: Path) -> None:
    """A README.md symlink is rejected before it can be dereferenced."""
    tree = _make_release_tree(tmp_path)
    (tree / "README.md").unlink()
    target = tmp_path / "target.txt"
    target.write_text("secret-target\n", encoding="utf-8")
    (tree / "README.md").symlink_to(target)
    result = _run_sanitizer(tree)
    assert result.returncode != 0
    assert "symbolic link" in result.stderr


def test_sanitizer_scans_nested_files_named_cd_yaml(tmp_path: Path) -> None:
    """Files named cd.yaml in subdirectories are still scanned."""
    tree = _make_release_tree(tmp_path)
    (tree / "docs" / "cd.yaml").write_text(
        "token: " + "GEMINI" + "_API_KEY=x\n", encoding="utf-8"
    )
    result = _run_sanitizer(tree)
    assert result.returncode != 0
    assert "private path or secret reference" in result.stderr


def test_cd_workflow_does_not_interpolate_github_ref_name_into_shell() -> None:
    """github.ref_name must never be interpolated into shell run blocks."""
    workflow = (ROOT / ".github" / "workflows" / "cd.yaml").read_text(
        encoding="utf-8"
    )
    # The single allowed usage is the docker/build-push-action `tags:` input.
    assert workflow.count("${{ github.ref_name }}") == 1
    assert "tags: |" in workflow
    assert '"${GITHUB_REF_NAME}"' in workflow


def test_sanitizer_rejects_private_references_and_local_paths(tmp_path: Path) -> None:
    """Content scans abort on internal config names or absolute local paths."""
    for content, expected in (
        ("see " + PRIVATE_CONFIG_FILES[0] + "\n", "forbidden internal reference"),
        ("path=/ho" + "me/someone/project\n", "private path or secret reference"),
    ):
        case = tmp_path / expected.replace(" ", "_")
        tree = _make_release_tree(case)
        (tree / "docs" / "leak.md").write_text(content, encoding="utf-8")
        result = _run_sanitizer(tree)
        assert result.returncode != 0
        assert expected in result.stderr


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
