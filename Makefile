# news-podcast Makefile
# Use: make install-dev then make format, make lint, make run, etc.
# With .venv use venv bins; without, use python -m so dev tools work after pip install -e .[dev].

PYTHON := $(or $(wildcard .venv/bin/python),python3)
PIP := $(or $(wildcard .venv/bin/pip),pip)
ISORT := $(or $(wildcard .venv/bin/isort),$(PYTHON) -m isort)
BLACK := $(or $(wildcard .venv/bin/black),$(PYTHON) -m black)
RUFF := $(or $(wildcard .venv/bin/ruff),$(PYTHON) -m ruff)
NEWS_PODCAST := $(or $(wildcard .venv/bin/news-podcast),news-podcast)

.PHONY: install install-dev format format-py format-md format-json format-xml lint run preview clean help

help:
	@echo "Targets:"
	@echo "  install     - pip install -e . (runtime deps only)"
	@echo "  install-dev - pip install -e .[dev] (adds black, isort, ruff, mdformat)"
	@echo "  format      - run all formatters (py + markdown + json + xml)"
	@echo "  format-py   - isort + black on src/"
	@echo "  format-md   - mdformat on markdown files"
	@echo "  format-json - normalize JSON formatting (indent=2, UTF-8)"
	@echo "  format-xml  - pretty-print XML files"
	@echo "  lint        - ruff check src/"
	@echo "  run         - news-podcast run (full pipeline)"
	@echo "  preview     - serve the docs/ site with Jekyll (http://localhost:4000)"
	@echo "  clean       - remove __pycache__, build, dist, *.egg-info"

install:
	$(PIP) install -e .

install-dev:
	$(PIP) install -e ".[dev]"

format: format-py format-md format-json format-xml

format-py:
	$(ISORT) src/
	$(BLACK) src/

format-md:
	$(PYTHON) -c "from pathlib import Path; import subprocess, sys; files=[str(p) for p in Path('.').glob('**/*.md') if '.venv' not in p.parts]; subprocess.check_call([sys.executable, '-m', 'mdformat', *files]) if files else None"

format-json:
	$(PYTHON) -c "from pathlib import Path; import json; [p.write_text(json.dumps(json.loads(p.read_text(encoding='utf-8')), indent=2, ensure_ascii=False) + '\n', encoding='utf-8') for p in Path('.').glob('**/*.json') if '.venv' not in p.parts]"

format-xml:
	$(PYTHON) -c "from pathlib import Path; import xml.etree.ElementTree as ET; ET.register_namespace('itunes', 'http://www.itunes.com/dtds/podcast-1.0.dtd'); ET.register_namespace('atom', 'http://www.w3.org/2005/Atom'); [ (lambda tree, p: (ET.indent(tree, space='  '), tree.write(p, encoding='utf-8', xml_declaration=True)))(ET.parse(str(p)), str(p)) for p in Path('.').glob('**/*.xml') if '.venv' not in p.parts]"

lint:
	$(RUFF) check src/

run:
	$(NEWS_PODCAST) run

preview:
	@cd docs && (bundle check >/dev/null 2>&1 || bundle install) && bundle exec jekyll serve

clean:
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	rm -rf build dist *.egg-info src/*.egg-info
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true
