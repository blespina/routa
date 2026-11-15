.PHONY: test lint clean docs-build docs-serve

test:
	pytest

lint:
	ruff check src/ tests/

docs-build:
	mkdocs build --strict

docs-serve:
	mkdocs serve

clean:
	find . -type f -name "*.pyc" -delete
	find . -type d -name "__pycache__" -delete
	rm -rf site/
