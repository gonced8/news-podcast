# news-podcast Makefile
# Use: make install-dev then make format, make lint, make run, etc.

PYTHON := .venv/bin/python
PIP := .venv/bin/pip

.PHONY: install install-dev format lint run clean help

help:
	@echo "Targets:"
	@echo "  install     - pip install -e . (runtime deps only)"
	@echo "  install-dev - pip install -e .[dev] (adds black, isort, ruff)"
	@echo "  format     - isort + black on src/"
	@echo "  lint       - ruff check src/"
	@echo "  run        - news-podcast run (full pipeline)"
	@echo "  clean      - remove __pycache__, build, dist, *.egg-info"

install:
	$(PIP) install -e .

install-dev:
	$(PIP) install -e ".[dev]"

format:
	.venv/bin/isort src/
	.venv/bin/black src/

lint:
	.venv/bin/ruff check src/

run:
	.venv/bin/news-podcast run

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf build dist *.egg-info src/*.egg-info
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
