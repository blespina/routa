.PHONY: test lint clean docs-build docs-serve pdf

TEX = math_formulation.tex
PDF = math_formulation.pdf

test:
	pytest

lint:
	ruff check src/ tests/




pdf: $(PDF)

$(PDF): $(TEX)
	latexmk -pdf -interaction=nonstopmode -halt-on-error $(TEX)

docs-build:
	mkdocs build --strict

docs-serve:
	mkdocs serve

clean:
	latexmk -C $(TEX) 2>/dev/null || rm -f *.aux *.log *.fls *.fdb_latexmk *.out $(PDF)
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	rm -rf site/