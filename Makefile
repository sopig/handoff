PY ?= python3
UV ?= uv
SKILLS ?= $(HOME)/.agents/skills

.PHONY: test lint check coverage install install-skill dev hooks clean

RUN ?= $(UV) run --extra dev

test:
	$(PY) -m unittest discover -s tests -v

lint:
	$(RUN) ruff check handoff tests
	$(RUN) ruff format --check handoff tests
	$(RUN) mypy
	$(PY) -m compileall -q handoff tests

coverage:
	$(RUN) coverage run -m unittest discover -s tests
	$(RUN) coverage report

check: lint test coverage

hooks:
	$(UV) tool run pre-commit install

install:
	$(UV) tool install --force .

dev:
	$(PY) -m handoff

install-skill:
	install -d $(SKILLS)/handoff
	install -m 644 skills/handoff/SKILL.md $(SKILLS)/handoff/SKILL.md

clean:
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
	rm -rf build dist *.egg-info
