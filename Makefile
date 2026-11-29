PYTHON ?= python3
VENV ?= .venv

.PHONY: help venv install lint format test coverage security build iso sim clean

help:
	@echo "Alvos:"
	@echo "  venv      cria .venv e instala dependências de desenvolvimento"
	@echo "  lint      ruff check + format --check"
	@echo "  format    aplica ruff format e ruff check --fix"
	@echo "  test      pytest"
	@echo "  coverage  pytest com cobertura (falha abaixo de 85%)"
	@echo "  security  bandit + pip-audit"
	@echo "  build     gera dist/validate-preinstall + tarball"
	@echo "  iso       gera ISO bootável (requer xorriso/squashfs-tools ou --docker)"
	@echo "  sim       simulação determinística de 1000 PCs"
	@echo "  clean     remove build/, dist/ e caches"

venv:
	$(PYTHON) -m venv $(VENV)
	$(VENV)/bin/pip install -U pip
	$(VENV)/bin/pip install -r requirements-dev.txt
	$(VENV)/bin/pip install -e . --no-deps

lint:
	ruff check .
	ruff format --check .
	mypy validator

format:
	ruff check --fix .
	ruff format .

test:
	pytest -q

coverage:
	pytest --cov=validator --cov-report=term-missing -q

security:
	bandit -q -c pyproject.toml -r validator scripts
	pip-audit -r requirements.txt

build:
	bash scripts/build_release.sh

iso:
	bash scripts/build_iso.sh --docker

sim:
	$(PYTHON) scripts/simulate_validation.py --pcs 1000 --seed 42 --output dist/simulation.json

clean:
	rm -rf build dist .pytest_cache .ruff_cache .coverage htmlcov
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
