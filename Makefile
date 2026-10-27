PY := .venv/bin/python

.PHONY: install api app review test lint format

install:
	python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt

api:     ## FinNova API fournie (port 8000)
	cd case && ../.venv/bin/uvicorn api.server:app --port 8000

app:     ## Console agent (port 8001)
	$(PY) -m uvicorn review.app:app --port 8001

review:  ## Revue des deux dossiers en ligne de commande -> out/
	$(PY) -m review

test:
	$(PY) -m pytest -q --cov --cov-fail-under=85

lint:
	.venv/bin/ruff check . && .venv/bin/ruff format --check .

format:
	.venv/bin/ruff format . && .venv/bin/ruff check --fix .
