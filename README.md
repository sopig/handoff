# handoff

[![test](https://github.com/sopig/handoff/actions/workflows/test.yml/badge.svg)](https://github.com/sopig/handoff/actions/workflows/test.yml)

Move conversation context between local coding agents, and keep every
transcript on the machine findable, exportable and resumable.

`handoff` reads the session stores that Claude Code, Codex, OpenCode, Gemini CLI
and magent already write to disk. It normalizes them into one shape, then either
writes a native session into another agent's store or produces a Markdown
handoff. Nothing leaves the machine.

```console
$ handoff stats
AGENT      SESSIONS       DISK NEWEST           OLDEST
claude          232     610.7M 12-08 18:30      11-09 09:41
opencode         57     179.0M 12-08 17:36      04-03 09:17
codex            21      13.7M 11-27 15:50      03-25 21:12
magent           19       6.7M 12-08 19:02      10-20 19:43
gemini            2       0.0M 04-21 20:07      04-02 10:02
total           331     810.0M
```

## Why

Agents store different things in incompatible formats, so no tool can rebuild
one agent's internal state inside another. What can cross is the conversation.
There are three transfer tiers, and which one you get depends on the target:

| Tier | Targets | Mechanism |
|---|---|---|
| Native transcript | `claude`, `codex`, `opencode` | write into the target's own store, then use its resume command |
| Markdown handoff | `gemini`, `magent` | one file plus a seed prompt; no importer exists upstream |
| Native resume | same agent | the agent's own `--resume` / `fork` |

## Install

Requires Python 3.9+. Standard library only, no runtime dependencies.

```console
$ uv tool install git+https://github.com/sopig/handoff   # or from a checkout: make install
```

Layout and responsibilities: [`docs/DESIGN.md`](docs/DESIGN.md). For development:

```console
$ make check     # ruff + mypy + tests + coverage floor
$ make test      # tests only
$ make coverage  # coverage report (fails under 70% on lines (CI measurement))
$ make hooks     # install the pre-commit hooks once per clone
$ make dev       # run from the checkout instead of the installed copy
$ python -m handoff
```

CI runs the tests on 3.10, 3.12, 3.13 and 3.9, and a separate quality job for
ruff (lint + format), mypy with `disallow_untyped_defs`, and coverage. The
pre-commit config runs the same ruff and mypy hooks locally.

## Commands

| Command | What it does |
|---|---|
| `handoff list [-q WORDS] [--all]` | sessions for the current directory, or all projects |
| `handoff search <words>...` | full-text search across every agent's transcripts |
| `handoff stats [--json]` | sessions, disk use and date range per agent |
| `handoff show <ref>` | one transcript as Markdown or `--json` |
| `handoff transfer <ref> --to <agent>` | hand the session to another agent |
| `handoff export <ref>` | complete, untruncated transcript (`md`, `jsonl`, `raw`) |
| `handoff archive <ref>` | full copy under `~/.handoff/archive` with a manifest |
| `handoff rm <ref> --force` | delete a session, archiving first by default |
| `handoff resume <ref>` | run the agent's own resume command |
| `handoff tui` | interactive panel: projects, sessions, transcript viewer |

`<ref>` is `agent:id`, an id prefix, a transcript path, or `agent` alone for the
newest session in the current directory.

```console
$ handoff transfer claude:464371a0 --to codex --max-messages 20
wrote ~/.codex/sessions/2026/12/08/rollout-...-7aa95904-....jsonl
      + threads row in ~/.codex/state_5.sqlite

next:  codex resume 7aa95904-c47d-4ae3-a0d6-264268b7d18d
       # undo: codex delete 7aa95904-c47d-4ae3-a0d6-264268b7d18d --force
```

## Verified behaviour

Checked against the versions installed on the development machine:

| Path | Evidence |
|---|---|
| Claude Code `--resume <path>` | hand-written 3-record transcript loads; `subtype: success`, `session_id` echoes the generated id |
| Codex native write | rollout + `threads` row; `codex exec resume <uuid>` resolves the session and loads history |
| OpenCode import | 31 messages imported, re-exported and field-checked; requires `part.time` and assistant `parentID` |
| `--since-compact` | Claude session trimmed 2209 → 330 messages at the compaction boundary |
| Full-text search | 331 sessions / 810 MB in 0.96 s |
| TUI | pty-driven: navigation, filter, search, viewer, archive, delete-confirm; no traceback |

## Limits

- Gemini support is a reader only, and unverified: the local CLI is broken
  (`libllhttp.9.3.dylib` missing), and the store held no real conversation.
- Cursor is not implemented. Its CLI was not installed.
- Cross-agent transfer carries the conversation. Native state — permission mode,
  tool caches, background jobs — stays behind.
- `handoff rm` on Claude is an `os.remove`. Archive covers it; there is no trash.
- `handoff search` reads the stores live on every call. At current volume that is
  under a second; a persistent index is not needed yet.

## Docs

- [`docs/DESIGN.md`](docs/DESIGN.md) — internal representation, readers, writers
- [`docs/FORMATS.md`](docs/FORMATS.md) — per-agent store layout and field quirks
- [`docs/SAFETY.md`](docs/SAFETY.md) — untrusted transcripts, redaction, deletion
- [`skills/handoff/SKILL.md`](skills/handoff/SKILL.md) — the agent-facing skill

## License

MIT. See [`LICENSE`](LICENSE).
