# OptiProject

Modular scientific Python project designed for numerical computation and optimization under an Ubuntu environment. It features an architecture driven by an autonomous agent following a strict TDD methodology.

## Project Structure

```text
.
├── src/             # Source code modules (business logic, models)
├── tests/           # Targeted unit tests (pytest)
├── docs/            # Technical documentation, API references and UML diagrams (MkDocs + Mermaid)
├── AGENTS.md        # Operational directives for the autonomous agent
├── pyproject.toml   # Ruff configuration (linter, NumPy docstrings) and metadata
├── opencode.json    # Inference configuration for the local agent
├── mkdocs.yml       # MkDocs documentation configuration with mkdocstrings & Mermaid.js
├── Dockerfile       # Isolated Ubuntu container environment
└── Makefile         # Utility project commands
```

## Key Commands

The project uses `Make` to simplify running common tasks:

- **Run unit tests:**
  ```bash
  make test
  ```
- **Check linting (Ruff & NumPy style):**
  ```bash
  make lint
  ```
- **Build documentation (strict validation):**
  ```bash
  make docs-build
  ```
- **Serve documentation locally:**
  ```bash
  make docs-serve
  ```
- **Clean temporary compilation files:**
  ```bash
  make clean
  ```
