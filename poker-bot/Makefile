PYTHON ?= python3
VENV := .venv
VENV_PYTHON := $(VENV)/bin/python
RUFF := $(VENV_PYTHON) -m ruff

.DEFAULT_GOAL := check
.PHONY: setup check lint format format-check test

setup:
	$(PYTHON) -m venv $(VENV)
	$(VENV_PYTHON) -m pip install -r requirements-dev.txt

check: lint format-check test

lint:
	$(RUFF) check .

format-check:
	$(RUFF) format --check .

format:
	$(RUFF) check --select I --fix .
	$(RUFF) format .

test:
	$(PYTHON) -m unittest discover -s tests
