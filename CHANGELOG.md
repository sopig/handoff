# Changelog

All notable changes to this project. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.1] - 2026-12-08

### Fixed

- Markdown handoffs generated from tool-heavy sessions were unusable: empty
  headings for thinking-only turns, and no tool output at all. They now carry
  tool output by default; `--no-tool-results` keeps the lean form. Native
  targets still drop output unless `--with-tool-results`.
- Markdown handoffs open with an **At a glance** block: turn and tool counts,
  the last request, files touched, recent shell commands.
- Messages that render to nothing (thinking-only turns) are no longer emitted as
  empty headings; `trim` drops them when reasoning is stripped.
- Tool output is clipped per tool (4k) inside a bounded budget; unlimited
  exports and archives keep it whole.

## [0.1.0] - 2026-12-08

First release. Local-only; nothing leaves the machine.

### Added

- **Native transfer** into three targets: Claude Code (`claude --resume <path>
  --fork-session`), Codex (rollout + `threads` row, `codex resume`), OpenCode
  (`opencode import`). Markdown handoff with a seed prompt for Gemini and magent.
- **Readers** for Claude Code, Codex, OpenCode, Gemini and magent transcripts,
  normalized into one `Session` / `Message` / `Tool` shape.
- **`handoff search`** — full-text search across every store, including tool
  arguments, with bookkeeping records filtered out.
- **`handoff stats`**, **`list`**, **`show`**, **`export`** (`md`/`jsonl`/`raw`),
  **`archive`** (transcript + raw copy + manifest with sha256), **`rm`**
  (archive-first, `--force` required), **`resume`**.
- **`handoff tui`** — curses panel with project grouping, title filter, live
  search with hit counts, transcript viewer, and archive/export/delete actions.
- `--since-compact` to start after the agent's last compaction boundary.
- Credential redaction on transfer, 0600 artifacts, 0700 data directory.

### Verified

- Claude Code 2.1.332, Codex 0.163.0, OpenCode 1.19.6 on macOS.
- 147 tests, 76% line coverage; ruff, mypy and coverage gated in CI across
  Python 3.9–3.13.

### Known limits

- Gemini CLI support is a reader only and unverified; the local CLI was broken.
- Cursor is not implemented.
- Native state (permissions, MCP servers, background jobs) does not cross agents.
