PY ?= python3
UV ?= uv
SKILLS ?= $(HOME)/.agents/skills

.PHONY: test lint check install install-skill dev clean

test:
	$(PY) -m unittest discover -s tests -v

lint:
	$(PY) -m compileall -q handoff tests
	$(PY) -c "import handoff, handoff.cli, handoff.tui"

check: lint test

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
