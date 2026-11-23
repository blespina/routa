# Agent Instructions & Development Guidelines (`AGENTS.md`)

## Build, Test & Lint Commands
- **Run Unit Tests:** `make test` (or selective testing with `pytest tests/test_target.py`)
- **Run Linter:** `make lint` (`ruff check src/ tests/`)
- **Build Docs (Strict):** `make docs-build` (`mkdocs build --strict`)

## Code Standards & Tooling
- **Docstrings:** NumPy style required (`[tool.ruff.lint.pydocstyle] convention = "numpy"`).
- **Linter Rules:** Ruff select `["E", "F", "I", "D"]`, target Python 3.10+, line length 120.
- **Type Hints:** Explicitly type-hint all function signatures and class attributes.
- **Commit Messages:** Follow Conventional Commits (`feat`, `fix`, `test`, `docs`, `refactor`, etc.).

## Development Workflow
1. **Plan First:** Analyze architecture (`src/`), Pydantic schemas, and unit test scenarios before implementation.
2. **Write Tests First:** Create or update unit tests under `tests/` before writing implementation logic.
3. **Selective Testing:** Run only impacted test files (`pytest tests/...`) during development to avoid overhead.
4. **Documentation Gate:** Ensure all documentation and Mermaid diagrams are synchronized and pass `mkdocs build --strict` prior to release delivery.
