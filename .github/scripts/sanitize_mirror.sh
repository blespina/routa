#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 2 ]; then
    echo "Usage: $0 <work_dir> <repository_owner>" >&2
    exit 2
fi

WORK_DIR="$1"
OWNER="$2"

if [ ! -d "$WORK_DIR" ]; then
    echo "Error: work directory not found: $WORK_DIR" >&2
    exit 1
fi
if [ -z "$OWNER" ]; then
    echo "Error: repository owner is empty" >&2
    exit 1
fi
case "$OWNER" in
    *[!A-Za-z0-9-]*)
        echo "Error: invalid repository owner: $OWNER" >&2
        exit 1
        ;;
esac

if [ -n "$(find "$WORK_DIR" -type l -print -quit)" ]; then
    echo "Sanitization failed: symbolic link present" >&2
    exit 1
fi

# Remove generated/build outputs and toolchain state at the root
rm -rf \
    "$WORK_DIR/site" \
    "$WORK_DIR/SHA256SUMS" \
    "$WORK_DIR/RELEASE_NOTES.md" \
    "$WORK_DIR/venv" \
    "$WORK_DIR/.venv" \
    "$WORK_DIR/.vscode" \
    "$WORK_DIR/.idea" \
    "$WORK_DIR/build" \
    "$WORK_DIR/dist" \
    "$WORK_DIR/eggs" \
    "$WORK_DIR/htmlcov" \
    "$WORK_DIR/docs/"*.pdf \
    "$WORK_DIR/docs/"*.aux \
    "$WORK_DIR/docs/"*.fdb_latexmk \
    "$WORK_DIR/docs/"*.fls \
    "$WORK_DIR/docs/"*.log \
    "$WORK_DIR/docs/"*.out \
    "$WORK_DIR/docs/"*.synctex.gz

# Recursively remove private configs, local outputs, caches, and scratch artifacts
find "$WORK_DIR" -type d \
    \( -name '__pycache__' -o -name '.pytest_cache' -o -name '.ruff_cache' \
       -o -name '.mypy_cache' -o -name '.tox' -o -name 'htmlcov' \
       -o -name '*.egg-info' -o -name 'runs' -o -name 'benchmark_runs' \
       -o -name 'scratch' -o -name 'site' -o -name 'venv' -o -name '.venv' \
       -o -name '.vscode' -o -name '.idea' -o -name 'build' -o -name 'dist' \
       -o -name 'eggs' -o -name 'private_notes*' -o -name 'interview_notes*' \) \
    -prune -exec rm -rf {} +
find "$WORK_DIR" \
    \( -name 'AGENTS.md' -o -name 'agent.py' -o -name 'opencode.json' \
       -o -name 'open_code.json' \) \
    -prune -exec rm -rf {} +
find "$WORK_DIR" -type f \
    \( -name '*.pyc' -o -name '*.pyo' -o -name '*.log' -o -name '*.tmp' \
       -o -name '*.bak' -o -name '*.orig' -o -name '.DS_Store' \
       -o -name 'private_notes*' -o -name 'interview_notes*' \) \
    -delete
find "$WORK_DIR" \( -name '.env*' ! -name '.env.example' \) -prune -exec rm -rf {} +
if [ -d "$WORK_DIR/docs" ]; then
    find "$WORK_DIR/docs" -type f \
        \( -name '*.pdf' -o -name '*.aux' -o -name '*.fdb_latexmk' -o -name '*.fls' \
           -o -name '*.log' -o -name '*.out' -o -name '*.synctex.gz' \) \
        -delete
fi

# Render repository owner into public README (GitHub Markdown cannot evaluate expressions)
if [ ! -f "$WORK_DIR/README.md" ]; then
    echo "Error: README.md missing from release archive" >&2
    exit 1
fi
sed -i \
    -e "s/%3Cowner%3E/${OWNER}/g" \
    -e "s/<owner>/${OWNER}/g" \
    "$WORK_DIR/README.md"

# Abort before any public push if forbidden files, private paths, or secrets remain
if [ -n "$(find "$WORK_DIR" \
    \( -name 'AGENTS.md' -o -name 'agent.py' -o -name 'opencode.json' -o -name 'open_code.json' \) \
    -print -quit)" ]; then
    echo "Sanitization failed: forbidden internal file present" >&2
    exit 1
fi
if [ -n "$(find "$WORK_DIR" -type d \
    \( -name 'runs' -o -name 'benchmark_runs' -o -name 'scratch' -o -name 'site' \
       -o -name 'build' -o -name 'dist' -o -name 'eggs' \
       -o -name '__pycache__' -o -name '.pytest_cache' -o -name '.ruff_cache' \
       -o -name '.mypy_cache' -o -name 'private_notes*' -o -name 'interview_notes*' \) \
    -print -quit)" ]; then
    echo "Sanitization failed: forbidden directory present" >&2
    exit 1
fi
if [ -n "$(find "$WORK_DIR" \
    \( -name '.env*' ! \( -name '.env.example' -type f \) \) -print -quit)" ]; then
    echo "Sanitization failed: environment file present" >&2
    exit 1
fi
if [ -d "$WORK_DIR/docs" ] && [ -n "$(find "$WORK_DIR/docs" -type f \
    \( -name '*.pdf' -o -name '*.aux' -o -name '*.fdb_latexmk' -o -name '*.fls' \
       -o -name '*.log' -o -name '*.out' -o -name '*.synctex.gz' \) \
    -print -quit)" ]; then
    echo "Sanitization failed: generated documentation artifact present" >&2
    exit 1
fi

assert_no_matches() {
    local description="$1"
    local pattern="$2"
    local -a scan_files=()
    local file file_list
    if ! file_list="$(cd "$WORK_DIR" && find . -type f \
        ! -path './.git/*' \
        ! -path './.gitignore' \
        ! -path './.dockerignore' \
        ! -path './.github/workflows/cd.yaml' \
        ! -path './.github/scripts/sanitize_mirror.sh')"; then
        echo "Sanitization failed: file scan error" >&2
        exit 1
    fi
    while IFS= read -r file; do
        if [ -n "$file" ]; then
            scan_files+=("$file")
        fi
    done <<< "$file_list"
    if [ "${#scan_files[@]}" -eq 0 ]; then
        return 0
    fi
    local output status
    set +e
    output="$(cd "$WORK_DIR" && grep -E "$pattern" "${scan_files[@]}")"
    status=$?
    set -e
    if [ "$status" -eq 0 ]; then
        echo "Sanitization failed: ${description} found:" >&2
        echo "$output" >&2
        exit 1
    fi
    if [ "$status" -gt 1 ]; then
        echo "Sanitization failed: ${description} scan error:" >&2
        echo "$output" >&2
        exit 1
    fi
}

assert_no_matches "forbidden internal reference" \
    "AGENTS\.md|opencode\.json|open_code\.json"
assert_no_matches "private path or secret reference" \
    "/home/|/Users/|[A-Za-z]:\\\\|GEMINI_API_KEY|OPENAI_API_KEY|MIRROR_DEPLOY_TOKEN|private_notes|interview_notes"
assert_no_matches "credential-shaped literal" \
    "BEGIN [A-Z ]*PRIVATE KEY|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
