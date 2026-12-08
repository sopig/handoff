PY ?= python3
PREFIX ?= $(HOME)/.local
SKILLS ?= $(HOME)/.agents/skills

.PHONY: test lint install install-skill check

test:
	$(PY) -m unittest discover -s tests -v

lint:
	$(PY) -m py_compile handoff.py
	$(PY) -m compileall -q tests

check: lint test

install:
	install -d $(PREFIX)/bin
	install -m 755 handoff.py $(PREFIX)/bin/handoff

install-skill:
	install -d $(SKILLS)/handoff
	install -m 644 skills/handoff/SKILL.md $(SKILLS)/handoff/SKILL.md
