.PHONY: help release-check test lint clean docs-build docs-serve pdf schema schema-check benchmark ui

PYTHON     ?= python
BENCH_ARGS ?= --suite smoke --quick --format both

DOCS_DIR    := docs
TEX_SRC     := $(DOCS_DIR)/math_formulation.tex
PDF_OUT     := $(DOCS_DIR)/math_formulation.pdf
SCHEMA_FILE := schemas/transport-v1.schema.json

help:
	@echo "Targets (mapped to pyproject.toml extras):"
	@echo "  release-check       - Run lint, test, and schema-check (dev extra)"
	@echo "  test                - Run pytest suite (dev extra)"
	@echo "  lint                - Run ruff on src/ and tests/ (dev extra)"
	@echo "  schema              - Export JSON schema to $(SCHEMA_FILE)"
	@echo "  schema-check        - Verify $(SCHEMA_FILE) matches DTO contract"
	@echo "  benchmark           - Run benchmark suite (BENCH_ARGS=$(BENCH_ARGS))"
	@echo "  docs-build          - Build MkDocs site strictly (docs extra)"
	@echo "  docs-serve          - Serve MkDocs site locally (docs extra)"
	@echo "  pdf                 - Compile $(PDF_OUT) via latexmk/pdflatex (requires TeX)"
	@echo "  ui                  - Launch NiceGUI HMI via routa ui (ui extra)"
	@echo "  clean               - Remove build/cache/LaTeX artifacts (keeps fixtures)"

release-check: lint test schema-check

test:
	$(PYTHON) -m pytest

lint:
	ruff check src/ tests/

pdf: $(PDF_OUT)

$(PDF_OUT): $(TEX_SRC)
	@command -v pdflatex >/dev/null 2>&1 || { echo "Error: pdflatex not found in PATH" >&2; exit 1; }
	mkdir -p $(DOCS_DIR)
	@if command -v latexmk >/dev/null 2>&1; then \
		latexmk -pdf -interaction=nonstopmode -outdir=$(DOCS_DIR) $(TEX_SRC); \
	else \
		pdflatex -interaction=nonstopmode -output-directory=$(DOCS_DIR) $(TEX_SRC); \
		pdflatex -interaction=nonstopmode -output-directory=$(DOCS_DIR) $(TEX_SRC); \
	fi

docs-build:
	mkdocs build --strict

docs-serve:
	mkdocs serve

benchmark:
	$(PYTHON) -m routa.benchmark $(BENCH_ARGS)

schema:
	$(PYTHON) -m routa.io.schema --output $(SCHEMA_FILE)

ui:
	routa ui

schema-check:
	$(PYTHON) -m routa.io.schema --check --output $(SCHEMA_FILE)

clean:
	latexmk -C -outdir=$(DOCS_DIR) $(TEX_SRC) 2>/dev/null || rm -f $(DOCS_DIR)/*.aux $(DOCS_DIR)/*.log $(DOCS_DIR)/*.fls $(DOCS_DIR)/*.fdb_latexmk $(DOCS_DIR)/*.out $(PDF_OUT)
	find src tests -type f -name "*.pyc" -delete 2>/dev/null || true
	find src tests -type d -name "__pycache__" -delete 2>/dev/null || true
	find . -maxdepth 2 -type d -name "*.egg-info" -exec rm -rf {} +
	rm -rf build/ dist/ *.egg eggs/ .pytest_cache/ .ruff_cache/ .coverage htmlcov/ site/
