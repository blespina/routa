#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PUBLIC_MIRROR_DIR="$SCRIPT_DIR/../public_mirror"

if [ "$#" -ne 3 ]; then
    echo "Usage: $0 <work_dir> <private_repo> <public_repo>" >&2
    echo "  Repositories must be in <owner>/<name> form." >&2
    exit 2
fi

WORK_DIR="$1"
PRIVATE_REPO="$2"
PUBLIC_REPO="$3"

validate_repo() {
    local label="$1"
    local repo="$2"
    local owner name
    case "$repo" in
        */*)
            owner="${repo%%/*}"
            name="${repo#*/}"
            ;;
        *)
            echo "Error: invalid ${label} (expected <owner>/<name>): $repo" >&2
            exit 1
            ;;
    esac
    if [[ ! "$owner" =~ ^[A-Za-z0-9]+(-[A-Za-z0-9]+)*$ ]]; then
        echo "Error: invalid ${label} owner: $owner" >&2
        exit 1
    fi
    if [ "${#owner}" -gt 39 ]; then
        echo "Error: invalid ${label} owner (too long): $owner" >&2
        exit 1
    fi
    if [ "${#name}" -gt 100 ]; then
        echo "Error: invalid ${label} name (too long): $name" >&2
        exit 1
    fi
    if [[ ! "$name" =~ ^[A-Za-z0-9._-]+$ ]] || [[ "$name" == -* ]] \
        || [[ "$name" == *. ]] || [[ "$name" == *..* ]] \
        || [[ "${name,,}" == *.git ]]; then
        echo "Error: invalid ${label} name: $name" >&2
        exit 1
    fi
}

if [ ! -d "$WORK_DIR" ]; then
    echo "Error: work directory not found: $WORK_DIR" >&2
    exit 1
fi
validate_repo "private repository" "$PRIVATE_REPO"
validate_repo "public repository" "$PUBLIC_REPO"

if [ "${PRIVATE_REPO,,}" = "${PUBLIC_REPO,,}" ]; then
    echo "Error: private and public repositories must differ: $PRIVATE_REPO" >&2
    exit 1
fi

PRIVATE_OWNER="${PRIVATE_REPO%%/*}"
PRIVATE_NAME="${PRIVATE_REPO#*/}"
PUBLIC_OWNER="${PUBLIC_REPO%%/*}"
PUBLIC_NAME="${PUBLIC_REPO#*/}"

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

# Replace private ignore rules, hygiene tests, and CD workflow with public-safe templates
for template in gitignore dockerignore test_repository_hygiene.py cd.yaml; do
    if [ ! -f "$PUBLIC_MIRROR_DIR/$template" ]; then
        echo "Error: missing public mirror template: $template" >&2
        exit 1
    fi
done
mkdir -p "$WORK_DIR/tests" "$WORK_DIR/.github/workflows"
cp "$PUBLIC_MIRROR_DIR/gitignore" "$WORK_DIR/.gitignore"
cp "$PUBLIC_MIRROR_DIR/dockerignore" "$WORK_DIR/.dockerignore"
cp "$PUBLIC_MIRROR_DIR/test_repository_hygiene.py" \
    "$WORK_DIR/tests/test_repository_hygiene.py"
cp "$PUBLIC_MIRROR_DIR/cd.yaml" "$WORK_DIR/.github/workflows/cd.yaml"

# Remove private-only release tooling from the public export
rm -f "$WORK_DIR/.github/scripts/sanitize_mirror.sh"
rmdir "$WORK_DIR/.github/scripts" 2>/dev/null || true
rm -rf "$WORK_DIR/.github/public_mirror"

# Render public repository identity into public README (GitHub Markdown cannot
# evaluate expressions), rewriting any private repo URLs to the public repo.
if [ ! -f "$WORK_DIR/README.md" ]; then
    echo "Error: README.md missing from release archive" >&2
    exit 1
fi
escape_regex_literal() {
    printf '%s' "$1" | sed -e 's/\./\\./g'
}
PRIVATE_REPO_PATTERN="$(escape_regex_literal "$PRIVATE_REPO")"
PRIVATE_OWNER_PATTERN="$(escape_regex_literal "$PRIVATE_OWNER")"
PRIVATE_NAME_PATTERN="$(escape_regex_literal "$PRIVATE_NAME")"
export PUBLIC_OWNER PUBLIC_NAME PUBLIC_REPO PRIVATE_REPO PRIVATE_OWNER PRIVATE_NAME
while IFS= read -r -d '' md_file; do
    perl -pi -e '
        s/%3Cowner%3E/$ENV{PUBLIC_OWNER}/gi;
        s/<owner>/$ENV{PUBLIC_OWNER}/gi;
        s/%3Crepo%3E/$ENV{PUBLIC_NAME}/gi;
        s/<repo>/$ENV{PUBLIC_NAME}/gi;
        s{(?<![A-Za-z0-9._-])\Q$ENV{PRIVATE_REPO}\E(\.git)?(\.)?(?![A-Za-z0-9._-])}{$ENV{PUBLIC_REPO} . ($1 // "") . ($2 // "")}gei;
        s{(?<![A-Za-z0-9._-])\Q$ENV{PRIVATE_OWNER}\E\.github\.io/\Q$ENV{PRIVATE_NAME}\E(\.)?(?![A-Za-z0-9._-])}{$ENV{PUBLIC_OWNER} . ".github.io/" . $ENV{PUBLIC_NAME} . ($1 // "")}gei;
    ' "$md_file"
done < <(find "$WORK_DIR" -type f -name '*.md' -print0)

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
    local grep_flags="${3:-}"
    local -a scan_files=()
    local file file_list
    if ! file_list="$(cd "$WORK_DIR" && find . -type f \
        ! -path './.git/*')"; then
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
    output="$(cd "$WORK_DIR" && grep -E $grep_flags "$pattern" "${scan_files[@]}")"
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
assert_no_matches "unrendered public placeholder" \
    "%3C(owner|repo)%3E|<(owner|repo)>" "-i"
assert_no_matches "private repository reference" \
    "(^|[^A-Za-z0-9._-])(${PRIVATE_REPO_PATTERN}(\\.git)?(\\.)?|${PRIVATE_OWNER_PATTERN}\\.github\\.io/${PRIVATE_NAME_PATTERN}(\\.)?)([^A-Za-z0-9._-]|$)" "-i"
assert_no_matches "private path or secret reference" \
    "/home/|/Users/|[A-Za-z]:\\\\|GEMINI_API_KEY|OPENAI_API_KEY|MIRROR_DEPLOY_TOKEN|private_notes|interview_notes"
assert_no_matches "credential-shaped literal" \
    "BEGIN [A-Z ]*PRIVATE KEY|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}"
