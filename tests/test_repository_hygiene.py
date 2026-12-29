"""Repository hygiene and release-sanitization invariants."""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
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
PRIVATE_OWNER = "private-owner"
PRIVATE_NAME = "routa"
PRIVATE_REPO = f"{PRIVATE_OWNER}/{PRIVATE_NAME}"
PUBLIC_OWNER = "test-owner"
PUBLIC_NAME = "routa-public"
PUBLIC_REPO = f"{PUBLIC_OWNER}/{PUBLIC_NAME}"


def _make_release_tree(path: Path) -> Path:
    """Create a minimal public-release fixture tree under ``path``."""
    tree = path / "work"
    tree.mkdir(parents=True)
    (tree / "README.md").write_text(
        "ghcr.io/<owner>/<repo> and %3Cowner%3E/%3Crepo%3E\n", encoding="utf-8"
    )
    (tree / "docs").mkdir()
    (tree / "docs" / "index.md").write_text("# Docs\n", encoding="utf-8")
    (tree / ".github" / "workflows").mkdir(parents=True)
    (tree / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI\n", encoding="utf-8"
    )
    (tree / ".github" / "scripts").mkdir(parents=True)
    (tree / ".github" / "scripts" / "sanitize_mirror.sh").write_text(
        "#!/usr/bin/env bash\n", encoding="utf-8"
    )
    (tree / ".github" / "public_mirror").mkdir(parents=True)
    (tree / ".github" / "public_mirror" / "cd.yaml").write_text(
        "private template\n", encoding="utf-8"
    )
    return tree


def _run_sanitizer(
    tree: Path,
    private_repo: str = PRIVATE_REPO,
    public_repo: str = PUBLIC_REPO,
) -> subprocess.CompletedProcess[str]:
    """Run the release sanitizer against a fixture tree."""
    return subprocess.run(
        ["bash", str(SANITIZER), str(tree), private_repo, public_repo],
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
    """CD builds artifacts, validates mirror export, then pushes public artifacts."""
    workflow = (ROOT / ".github" / "workflows" / "cd.yaml").read_text(
        encoding="utf-8"
    )
    assert ".github/scripts/sanitize_mirror.sh" in workflow
    assert '"${PRIVATE_REPO}" "${PUBLIC_REPO}"' in workflow
    assert "index($0, heading) == 1" in workflow
    assert "steps.mirror_export.outputs.work_dir" in workflow
    assert "IMAGE_NAME: ${{ github.repository }}" in workflow
    assert (
        "PUBLIC_REPO: ${{ vars.PUBLIC_MIRROR_REPO || "
        "format('{0}/routa-public', github.repository_owner) }}"
    ) in workflow
    step_names = [
        line.strip().removeprefix("- name: ")
        for line in workflow.splitlines()
        if line.lstrip().startswith("- name: ")
    ]
    docs_build = step_names.index("Build MkDocs site and PDF specification")
    packages = step_names.index("Build Python distribution packages")
    checksums = step_names.index("Generate release checksums")
    mirror = step_names.index("Build and validate sanitized public mirror snapshot")
    notes = step_names.index("Extract and validate release notes from CHANGELOG.md")
    docker = step_names.index("Build and push serve/UI Docker image + capture digest")
    push = step_names.index("Push sanitized snapshot to public mirror")
    assert docs_build < checksums
    assert packages < checksums
    assert checksums < mirror
    assert mirror < docker
    assert notes < docker
    assert docker < push
    assert "Publish release assets to public mirror" not in step_names
    assert (
        'if ! git diff --cached --quiet; then\n'
        '            git commit -m "Release ${GITHUB_REF_NAME}"\n'
        "          fi\n"
        '          git tag -f "${GITHUB_REF_NAME}"\n'
        "          git push origin HEAD --force\n"
        '          git push origin "refs/tags/${GITHUB_REF_NAME}" --force'
    ) in workflow
    assert (
        'gh release edit "${GITHUB_REF_NAME}" \\\n'
        '              --title "Routa ${GITHUB_REF_NAME}" \\\n'
        "              --notes-file /tmp/release_notes.md \\\n"
        "              --draft=false\n"
        '            gh release upload "${GITHUB_REF_NAME}"'
    ) in workflow
    assert "--clobber" in workflow


def test_public_mirror_workflow_template_is_self_contained() -> None:
    """Public CD template builds/publishes release assets without private tooling."""
    workflow = (ROOT / ".github" / "public_mirror" / "cd.yaml").read_text(
        encoding="utf-8"
    )
    assert "IMAGE_NAME: ${{ github.repository }}" in workflow
    assert "gh release create" in workflow
    assert (
        'gh release edit "${GITHUB_REF_NAME}" \\\n'
        '              --title "Routa ${GITHUB_REF_NAME}" \\\n'
        "              --notes-file /tmp/release_notes.md \\\n"
        "              --draft=false\n"
        '            gh release upload "${GITHUB_REF_NAME}"'
    ) in workflow
    assert "--clobber" in workflow
    assert "docs/math_formulation.pdf" in workflow
    assert "SHA256SUMS" in workflow
    assert "sha256sum docs/math_formulation.pdf dist/* > SHA256SUMS" in workflow
    assert "dist/*" in workflow
    assert "needs: [verify, check_tag_on_main]" in workflow
    assert "contents: write" in workflow
    assert "packages: write" in workflow
    assert workflow.count("${{ github.ref_name }}") == 1
    assert "tags: |" in workflow
    assert '"${GITHUB_REF_NAME}"' in workflow
    for forbidden in (
        "sanitize_mirror.sh",
        "MIRROR_DEPLOY_TOKEN",
        "MIRROR_REPO",
        "routa-public",
        "git push",
        "rsync",
    ):
        assert forbidden not in workflow


def test_sanitizer_rejects_invalid_repository_identifiers(tmp_path: Path) -> None:
    """Repository arguments must be distinct and valid <owner>/<name> pairs."""
    tree = _make_release_tree(tmp_path)
    for private_repo, public_repo, expected in (
        ("onlyname", PUBLIC_REPO, "invalid"),
        ("/routa", PUBLIC_REPO, "invalid"),
        (PRIVATE_REPO, "owner/", "invalid"),
        ("bad owner/routa", PUBLIC_REPO, "invalid"),
        (PRIVATE_REPO, "owner/bad name", "invalid"),
        ("owner/a/b", PUBLIC_REPO, "invalid"),
        ("owner/..", PUBLIC_REPO, "invalid"),
        ("owner/...", PUBLIC_REPO, "invalid"),
        ("owner/-rf", PUBLIC_REPO, "invalid"),
        ("owner/repo.", PUBLIC_REPO, "invalid"),
        ("owner/repo.git", PUBLIC_REPO, "invalid"),
        ("owner/repo.GIT", PUBLIC_REPO, "invalid"),
        ("a--b/routa", PUBLIC_REPO, "invalid"),
        ("a" * 40 + "/routa", PUBLIC_REPO, "invalid"),
        (f"owner/{'r' * 101}", PUBLIC_REPO, "invalid"),
        ("", PUBLIC_REPO, "invalid"),
        (PRIVATE_REPO, PRIVATE_REPO, "must differ"),
        ("Owner/Repo", "owner/repo", "must differ"),
    ):
        result = _run_sanitizer(tree, private_repo, public_repo)
        assert result.returncode != 0
        assert expected in result.stderr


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
    assert readme == f"ghcr.io/{PUBLIC_REPO} and {PUBLIC_REPO}\n"


def test_sanitizer_rewrites_private_repo_urls_to_public_repo(tmp_path: Path) -> None:
    """README URLs referencing the private repo are rewritten to the public one."""
    tree = _make_release_tree(tmp_path)
    (tree / "README.md").write_text(
        "\n".join(
            (
                f"https://github.com/{PRIVATE_REPO}/releases/tag/v1.0.0",
                f"https://{PRIVATE_OWNER}.github.io/{PRIVATE_NAME}/",
                f"ghcr.io/{PRIVATE_REPO}:v1.0.0",
                f"https://raw.githubusercontent.com/{PRIVATE_REPO}/main/README.md",
                f"https://img.shields.io/github/v/release/{PRIVATE_REPO}?label=release",
                f"git@github.com:{PRIVATE_REPO}.git",
                f"https://github.com/{PRIVATE_REPO}2/releases/tag/v1.0.0",
                f"https://github.com/{PRIVATE_REPO}.foo/releases/tag/v1.0.0",
                f"clone {PRIVATE_REPO} today",
                f"See {PRIVATE_REPO}.",
                f"https://{PRIVATE_OWNER}.github.io/{PRIVATE_NAME}.",
                f"https://github.com/{PRIVATE_OWNER.title()}/{PRIVATE_NAME.title()}/releases",
                f"evil{PRIVATE_REPO}",
                f"{PRIVATE_REPO} {PRIVATE_REPO}",
                f"https://{PRIVATE_OWNER}.github.io/{PRIVATE_NAME} "
                f"https://{PRIVATE_OWNER}.github.io/{PRIVATE_NAME}",
                "lowercase %3cowner%3e/%3crepo%3e and <Owner>/<Repo>",
                "",
            )
        ),
        encoding="utf-8",
    )
    (tree / "docs" / "other.md").write_text(
        "docs <owner>/<repo> and %3Cowner%3E\n", encoding="utf-8"
    )

    result = _run_sanitizer(tree)
    assert result.returncode == 0, result.stderr
    readme = (tree / "README.md").read_text(encoding="utf-8")
    assert f"https://github.com/{PUBLIC_REPO}/releases/tag/v1.0.0" in readme
    assert f"https://{PUBLIC_OWNER}.github.io/{PUBLIC_NAME}/" in readme
    assert f"ghcr.io/{PUBLIC_REPO}:v1.0.0" in readme
    assert f"https://raw.githubusercontent.com/{PUBLIC_REPO}/main/README.md" in readme
    assert f"https://img.shields.io/github/v/release/{PUBLIC_REPO}?label=release" in readme
    assert f"git@github.com:{PUBLIC_REPO}.git" in readme
    assert f"clone {PUBLIC_REPO} today" in readme
    assert f"See {PUBLIC_REPO}." in readme
    assert f"https://{PUBLIC_OWNER}.github.io/{PUBLIC_NAME}." in readme
    assert f"https://github.com/{PUBLIC_REPO}/releases" in readme
    assert f"lowercase {PUBLIC_REPO} and {PUBLIC_REPO}" in readme
    # Longer repository names sharing the prefix must not be rewritten.
    assert f"https://github.com/{PRIVATE_REPO}2/releases/tag/v1.0.0" in readme
    assert f"https://github.com/{PRIVATE_REPO}.foo/releases/tag/v1.0.0" in readme
    assert f"evil{PRIVATE_REPO}" in readme
    assert f"{PUBLIC_REPO} {PUBLIC_REPO}" in readme
    assert (
        f"https://{PUBLIC_OWNER}.github.io/{PUBLIC_NAME} "
        f"https://{PUBLIC_OWNER}.github.io/{PUBLIC_NAME}"
    ) in readme
    docs = (tree / "docs" / "other.md").read_text(encoding="utf-8")
    assert docs == f"docs {PUBLIC_REPO} and {PUBLIC_OWNER}\n"


def test_sanitizer_emits_public_safe_ignore_files_and_hygiene_tests(
    tmp_path: Path,
) -> None:
    """Export replaces private ignore rules, tests, and CD with public-safe templates."""
    tree = _make_release_tree(tmp_path)
    (tree / ".gitignore").write_text(
        "\n".join(PRIVATE_CONFIG_FILES) + "\n", encoding="utf-8"
    )
    (tree / ".dockerignore").write_text(
        "\n".join(PRIVATE_NOTE_PATTERNS) + "\n", encoding="utf-8"
    )
    (tree / "tests").mkdir()
    (tree / "tests" / "test_repository_hygiene.py").write_text(
        "AGENTS" + ".md\n", encoding="utf-8"
    )
    (tree / ".github" / "workflows" / "cd.yaml").write_text(
        "MIRROR_DEPLOY_TOKEN\n", encoding="utf-8"
    )

    result = _run_sanitizer(tree)
    assert result.returncode == 0, result.stderr

    templates = ROOT / ".github" / "public_mirror"
    for exported, template in (
        (tree / ".gitignore", templates / "gitignore"),
        (tree / ".dockerignore", templates / "dockerignore"),
        (
            tree / "tests" / "test_repository_hygiene.py",
            templates / "test_repository_hygiene.py",
        ),
        (tree / ".github" / "workflows" / "cd.yaml", templates / "cd.yaml"),
    ):
        assert exported.read_text(encoding="utf-8") == template.read_text(
            encoding="utf-8"
        )

    exported_text = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (
            tree / ".gitignore",
            tree / ".dockerignore",
            tree / "tests" / "test_repository_hygiene.py",
            tree / ".github" / "workflows" / "cd.yaml",
        )
    )
    for token in (*PRIVATE_CONFIG_FILES, *PRIVATE_NOTE_PATTERNS):
        assert token not in exported_text

    assert not (tree / ".github" / "scripts" / "sanitize_mirror.sh").exists()
    assert not (tree / ".github" / "public_mirror").exists()


def test_public_mirror_export_passes_public_hygiene_tests(tmp_path: Path) -> None:
    """Simulated public export passes every exported public hygiene test."""
    tree = _make_release_tree(tmp_path)
    for relative in (
        "Dockerfile",
        "docker-entrypoint.sh",
        "pyproject.toml",
        "LICENSE",
        "CHANGELOG.md",
        ".github/workflows/ci.yml",
    ):
        target = tree / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    (tree / "README.md").write_text(
        (ROOT / "README.md").read_text(encoding="utf-8"), encoding="utf-8"
    )

    result = _run_sanitizer(tree)
    assert result.returncode == 0, result.stderr

    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_repository_hygiene.py", "-q"],
        cwd=tree,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr


def test_public_mirror_hygiene_template_is_lint_clean() -> None:
    """The public hygiene test template is Ruff-clean before export."""
    template = ROOT / ".github" / "public_mirror" / "test_repository_hygiene.py"
    result = subprocess.run(
        [sys.executable, "-m", "ruff", "check", str(template)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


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


def test_sanitizer_rejects_unrendered_placeholders_and_private_refs_in_other_files(
    tmp_path: Path,
) -> None:
    """Non-Markdown files cannot leak placeholders or private repository refs."""
    cases = (
        (f"see {PRIVATE_REPO}.\n", "private repository reference"),
        (
            f"see {PRIVATE_OWNER}.github.io/{PRIVATE_NAME}.\n",
            "private repository reference",
        ),
        ("see <OWNER>/<REPO>\n", "unrendered public placeholder"),
        ("see %3COWNER%3E\n", "unrendered public placeholder"),
    )
    for index, (content, expected) in enumerate(cases):
        tree = _make_release_tree(tmp_path / f"case{index}")
        (tree / "docs" / "leak.txt").write_text(content, encoding="utf-8")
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
