.PHONY: test lint clean docs-build docs-serve pdf schema schema-check benchmark ui

BENCH_ARGS ?= --suite smoke --quick --format both

DOCS_DIR := docs
TEX_SRC  := $(DOCS_DIR)/math_formulation.tex
PDF_OUT  := $(DOCS_DIR)/math_formulation.pdf
SCHEMA_FILE := schemas/transport-v1.schema.json

test:
	pytest

lint:
	ruff check src/ tests/

pdf: $(PDF_OUT)

$(PDF_OUT): $(TEX_SRC)
	mkdir -p $(DOCS_DIR)
	pdflatex -interaction=nonstopmode -output-directory=$(DOCS_DIR) $<

docs-build:
	mkdocs build --strict

docs-serve:
	mkdocs serve

benchmark:
	python -m routa.benchmark $(BENCH_ARGS)

schema:
	python -m routa.io.schema --output $(SCHEMA_FILE)

ui:
	routa ui

schema-check:
	python -m routa.io.schema --check --output $(SCHEMA_FILE)

clean:
	latexmk -C -outdir=$(DOCS_DIR) $(TEX_SRC) 2>/dev/null || rm -f $(DOCS_DIR)/*.aux $(DOCS_DIR)/*.log $(DOCS_DIR)/*.fls $(DOCS_DIR)/*.fdb_latexmk $(DOCS_DIR)/*.out $(PDF_OUT)
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	find . -type d -name "*.egg-info" -exec rm -rf {} +
	rm -rf build/ dist/ *.egg eggs/ .pytest_cache/ .ruff_cache/ .coverage htmlcov/ site/