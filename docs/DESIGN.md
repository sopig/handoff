# Design

Standard library only, no daemon and no index. Each command reads the stores
that the agents already keep and writes only when asked.

## Layout

```
handoff/
  cli.py          argparse surface, one function per verb
  model.py        normalized session shape, time/text helpers, view window (`trim`)
  paths.py        where things live: ~/.handoff, ~/.codex, opencode.db
  stores.py       discovery, id resolution, `agent[:ref]` lookup
  search.py       ripgrep + SQLite scan, snippet extraction, stats
  artifacts.py    transfer, export, archive, delete, resume
  tui.py          curses panel (state machine + renderer)
  readers/        one adapter per agent: GLOB, peek, session_id, read, resume
  writers/        one module per target format: opencode, claude, codex, markdown
```

Dependencies point one way: `cli` -> everything, `artifacts`/`tui` -> readers +
writers, `stores` -> readers, `readers` -> `model`/`paths`, `writers` ->
`model`/`paths`. `readers` never imports `stores`, which keeps discovery and
parsing independent.

Every adapter implements the same protocol, documented in
`handoff/readers/__init__.py`; adding an agent means adding one module and one
registry entry.

## Data model

Every reader produces the same shape:

```json
{
  "source": {
    "agent": "claude", "id": "464371a0-...", "path": "/Users/me/.claude/projects/.../464371a0-....jsonl",
    "cwd": "/Users/me/dev/app", "title": "first user line", "model": "claude-sonnet-4-5",
    "created": 1796282089127, "updated": 1796812345678,
    "compacted_at": 1794192645168,
    "failures": [{"name": "Bash", "error": "PreToolUse hook error"}],
    "warnings": ["compacted at 2026-11-09T10:50:45+08:00"]
  },
  "messages": [
    {"role": "user", "text": "...", "reasoning": "", "ts": 1796282089127,
     "tools": []},
    {"role": "assistant", "text": "...", "reasoning": "...", "ts": 1796282090000,
     "tools": [{"name": "Read", "input": "{\"file_path\":\"...\"}",
                "output": "file body", "error": ""}]}
  ]
}
```

`messages` holds human-visible turns. Tool calls ride along on the message that
issued them, with their output kept separately so a writer can drop it. Thinking
traces live in `reasoning` and are dropped by default.

The IR is a wire format, not a storage format. It is never persisted except by
`export --format jsonl`.

## Readers

| Agent | Store | Notes |
|---|---|---|
| `claude` | `~/.claude/projects/*/*.jsonl` | skips `isSidechain` and `isMeta` records |
| `codex` | `~/.codex/sessions/*/*/*/rollout-*.jsonl` | message items plus `function_call` / `function_call_output` |
| `opencode` | `~/.local/share/opencode/opencode.db` | SQLite, read-only URI |
| `gemini` | `~/.gemini/tmp/*/chats/*.json` | unverified |
| `magent` | `~/.magent/sessions/*/*/chat_history.jsonl` | skips `synthetic_reason` injections |

Reader contract:

1. Treat every field as untrusted data. Never execute, follow, or replay it.
2. Drop bookkeeping records — attachments, API request shapes, prompt snapshots,
   hook chatter. They duplicate conversation text and inflate search counts.
3. Keep failures: a tool result flagged as an error becomes `source.failures`
   with the tool name, so the handoff says what already broke.
4. Record a compaction boundary when the agent wrote one. `--since-compact`
   slices there.
5. Never fail a whole command because one record is malformed. Skip it.

## Writers

Three tiers, chosen by what the target actually supports.

### Claude Code — native transcript

`claude --resume <absolute path>` loads any transcript file, so the writer
generates one under `~/.handoff/` and prints the resume command with
`--fork-session`. Records are `{parentUuid, sessionId, uuid, type, timestamp,
cwd, version, message}` chained by `uuid`; tool calls are flattened into text so
no assistant turn has a `tool_use` block without its matching `tool_result`.

### Codex — rollout plus a metadata row

Codex needs two writes:

1. a rollout under `~/.codex/sessions/YYYY/MM/DD/`, containing `session_meta`,
   then per turn `task_started`, `response_item` messages and `item_completed`
   events, then `task_complete`;
2. one row in `state_N.sqlite` `threads` with `rollout_path`, `cwd`, `preview`
   and the other NOT NULL columns.

`item_completed` is the projection source. A rollout with only `response_item`
records produces turns with zero items — the session lists but its transcript is
empty. The writer emits both.

The schema is discovered with `pragma table_info`. If a NOT NULL column without
a default is missing from the values the writer knows, it deletes the rollout it
just wrote and exits, rather than leaving a half-written session.

### OpenCode — import JSON

`opencode import <file>` takes `{info, messages: [{info, parts}]}`. Two
requirements cost the most debugging time:

- every part needs `time: {start, end}`;
- every assistant message needs `parentID`.

When a trimmed transcript starts with an assistant turn, the writer inserts a
synthetic user message as the anchor instead of discarding the content.

### Everything else — Markdown

`gemini` and `magent` have no importer. The writer emits a Markdown handoff: a
header (agent, session, cwd, model, compaction), an **At a glance** block (turn
and tool counts, the last request, files touched, recent commands), the failed
steps, then the transcript under a size budget that keeps the newest messages.

A Markdown handoff carries tool output by default, clipped per tool and counted
against the budget. For a session that is mostly tool calls, the output is the
substance; a briefing with the results stripped is unreadable. Native targets
(Claude, Codex, OpenCode) stay lean and take `--with-tool-results` when the
receiver needs the raw results.

Messages that render to nothing are skipped, so a transcript with thinking-only
turns does not produce a wall of empty headings.

## Discovery

`discover()` lists sessions without loading them. For each file it reads a
bounded prefix (`PEEK_BYTES`, 1 MB for Codex because developer messages can
precede the first user turn) and extracts cwd and title.

Session ids follow what the target's own resume command accepts:

| Agent | id |
|---|---|
| `claude` | transcript filename without extension |
| `codex` | the UUID inside the rollout filename |
| `opencode` | `ses_...` primary key |
| `magent` | the directory name (a UUID) |
| `gemini` | chat filename without extension |

## Search

No index. `rg --json` over the raw stores, plus one SQL scan of OpenCode's part
table. Each matched line is parsed and reduced to conversation text: `text`,
`content`, `output`, `message`, `arguments`, `input` are collected recursively,
and bookkeeping record types are discarded. A match that only exists in an
attachment does not count.

That keeps results honest with the files on disk at the cost of a ~1 s scan per
query at 331 sessions. At ten times that volume, move to SQLite FTS5.

## TUI

`curses` with a two-pane state machine — no third-party dependencies, no
rendering framework:

```
groups (projects)  ->  sessions (filtered, ranked)  ->  viewer (full transcript)
```

`Tui` holds the rows once, groups them by real cwd, and derives the visible
session list from three inputs: selected project, title filter, search hits.
Rendering is stateless: every redraw recomputes the window offsets, so scrolling
cannot drift from the selection.

The panel's decisions live in module-level pure functions — `group_rows`,
`filter_rows`, `rank_by_hits`, `follow` (scroll window), `wrap_lines` — so the
selection, scrolling and wrapping logic is tested without a terminal. `draw`
and `draw_view` are exercised against a fake screen object, which is why the
interactive module still has meaningful coverage.

Deletion inside the TUI requires typing `y`, and archives first. Resume calls
`endwin()` and `execvp` so the agent gets the terminal.

## Testing

`tests/` mirrors the package with `unittest` modules: `test_model.py`,
`test_redact.py`, `test_readers.py`, `test_stores.py`, `test_search.py`,
`test_writers.py`, `test_artifacts.py`, `test_cli.py`, `test_tui.py`. They cover
the normalized shape, credential patterns, adapter ids and resume commands,
discovery and id resolution, snippet extraction, Markdown budgeting, the record
order each writer must emit, export/archive/delete on a temporary tree,
OpenCode's SQLite store, Gemini's JSON chats, the magent session directory
(including its injected-rule records), the Markdown summary block, and the CLI
surface. 171 tests, no fixtures outside `tests/fixtures/`.

Gates: `ruff check` and `ruff format --check` (E, F, W, I, B, UP, C4, SIM, RET,
ARG, RUF), `mypy` with `disallow_untyped_defs`, `check_untyped_defs`,
`warn_return_any` and `disallow_any_generics`, and coverage with a 76% line
floor measured by the CI job (local runs on a newer interpreter report a little
higher). `handoff/__main__.py` is omitted: it is a process entry point that only
`python -m handoff` executes. The floor ratchets up as tests land; lowering it
needs a review comment, not an edit.

The IR is typed: `model.Session`, `Message`, `Tool`, `Source`, `Failure` are
`TypedDict`s, and `Row` describes a discovery listing. Readers return
`Optional[Session]`; writers accept it. That is what lets mypy reject a writer
that invents a field or a reader that forgets one.

The interactive layer is smoke-tested separately by driving `handoff tui`
through a pseudo-terminal: navigation, filter, search, viewer, archive, and the
delete confirmation, asserting exit status and absence of tracebacks.
