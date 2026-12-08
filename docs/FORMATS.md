# Store formats

What each agent writes to disk, and the fields that matter when reading or
writing it. Field shapes below were copied from real files on macOS in December
2026; versions tested are listed per agent.

## Claude Code

Version tested: 2.1.332.

```
~/.claude/projects/<cwd with separators replaced by '-'>/<session-id>.jsonl
```

One JSON object per line. Records that matter:

| `type` | Meaning | Handling |
|---|---|---|
| `user`, `assistant` | conversation turns | read |
| `attachment` | skill listings, hook output, MCP deltas | skip |
| `api-request`, `api-request-blob`, `api-request-shape` | full request snapshots | skip |
| `last-prompt`, `cost-state`, `queue-operation`, `mode`, `permission-mode`, `ai-title` | bookkeeping | skip |
| `system` + `subtype: compact_boundary` | compaction | record the boundary |

Message bodies follow the Anthropic block format:

```json
{"type": "assistant",
 "message": {"role": "assistant", "model": "claude-sonnet-4-5",
             "content": [{"type": "thinking", "thinking": "..."},
                         {"type": "tool_use", "id": "toolu_01...", "name": "Bash",
                          "input": {"command": "ls"}}]}}
```

`tool_result` blocks arrive in the following `user` record and reference
`tool_use_id`. `is_error: true` marks a failed call.

Compaction record:

```json
{"type": "system", "subtype": "compact_boundary",
 "compactMetadata": {"trigger": "manual", "preTokens": 907883, "postTokens": 34368,
                     "cumulativeDroppedTokens": 873515,
                     "preservedSegment": {"headUuid": "...", "anchorUuid": "...", "tailUuid": "..."}}}
```

Turns after the boundary index are what the session actually still knows.

Resuming: `claude --resume <session-id>` or `claude --resume <absolute path>`,
plus `--fork-session` to branch. A hand-written transcript is accepted — it was
verified by generating three records and resuming them (`subtype: success`, and
the returned `session_id` matched the generated one).

## Codex

Version tested: 0.163.0 (`mccodex` provider).

```
~/.codex/sessions/YYYY/MM/DD/rollout-<local iso>-<uuidv7>.jsonl
~/.codex/state_N.sqlite                       # threads, migration state, receipts
~/.codex/thread_history_N.sqlite              # paginated turns and items
```

Rollout records (`type` + `payload.type`):

| Record | Key fields |
|---|---|
| `session_meta` | `session_id`, `id`, `timestamp`, `cwd`, `originator`, `source`, `model_provider`, `base_instructions` |
| `event_msg: task_started` | `turn_id`, `root_turn_id`, `started_at`, `model_context_window` |
| `response_item: message` | `role` (`user`/`assistant`/`developer`), `content[]` of `input_text` / `output_text` |
| `response_item: function_call` | `call_id`, `name`, `arguments` |
| `response_item: function_call_output` | `call_id`, `output` |
| `response_item: reasoning` | encrypted, not portable |
| `event_msg: item_completed` | `thread_id`, `turn_id`, `item{type, id, content}`, `completed_at_ms` |
| `event_msg: task_complete` | `turn_id`, `last_agent_message` |

`item_completed` is what the projector turns into `thread_turns` / `thread_items`.
Its `item.type` is PascalCase in the rollout (`UserMessage`, `AgentMessage`) and
camelCase in SQLite (`userMessage`, `agentMessage`). A rollout with messages but
no `item_completed` events yields completed turns with zero items — the session
appears in the picker and opens empty. This was observed, not inferred.

`threads` requires, among others: `id`, `rollout_path`, `created_at`,
`updated_at`, `source`, `model_provider`, `cwd`, `title`, `sandbox_policy`,
`approval_mode`, `tokens_used`, `has_user_event`, `archived`, `cli_version`,
`first_user_message`, `memory_mode`, `preview`, `recency_at`, `recency_at_ms`,
`history_mode`, `is_pinned`.

Resuming: `codex resume <uuid>` (or `codex fork <uuid>`), `codex exec resume
<uuid> "prompt"` non-interactively. Codex projects the rollout lazily on resume,
so `codex migrate-rollouts --apply` is not needed for a fresh write. Deleting:
`codex delete <uuid> --force` removes the thread rows, the items and the rollout.

## OpenCode

Version tested: 1.19.6.

```
~/.local/share/opencode/opencode.db      # SQLite
```

| Table | Columns that matter |
|---|---|
| `session` | `id` (`ses_...`), `directory`, `title`, `model`, `time_updated`, `time_compacting` |
| `message` | `id` (`msg_...`), `session_id`, `time_created`, `data` (JSON: `role`, `time`, `parentID`, `tokens`) |
| `part` | `id` (`prt_...`), `message_id`, `session_id`, `data` (JSON: `type`, `text`, `time`, `tool`, `state`) |

Part types: `text`, `reasoning`, `tool`, `step-start`, `step-finish`.

Import format is `opencode export <id>` output:

```json
{"info": {"id": "ses_...", "directory": "...", "title": "...", "model": {...}, "time": {...}},
 "messages": [{"info": {"role": "user", "time": {"created": 1796635621809}, ...},
               "parts": [{"type": "text", "text": "...", "time": {"start": 0, "end": 0}}]}]}
```

Two hard requirements, both discovered by failing imports:

1. every part needs `time: {"start", "end"}` — missing it fails with
   `Missing key at ["time"]`, with no hint about which object;
2. every assistant message needs `parentID` pointing at an earlier message.

Resuming: `opencode -s <id>`; forking: `opencode --session <id> --fork`.
Deleting: `opencode session delete <id>`.

## magent

```
~/.magent/sessions/<url-encoded cwd>/<session-uuid>/chat_history.jsonl
~/.magent/sessions/<url-encoded cwd>/<session-uuid>/summary.json
~/.magent/sessions/<url-encoded cwd>/prompt_history.jsonl
```

`chat_history.jsonl` record types:

| `type` | Handling |
|---|---|
| `system` | skip (agent system prompt) |
| `user` with `synthetic_reason` | skip — injected rules, skills, and environment |
| `user` with `prompt_index` | real user prompt |
| `assistant` | `content[]` text plus `tool_calls[]` with `function.name/arguments` |
| `tool_result` | `tool_call_id`, `content`, `is_error` |
| `reasoning` | `summary` plus `encrypted_content`; skip |

`summary.json` carries `info.cwd` and a short `session_summary`;
`prompt_history.jsonl` has the clean per-session prompts, so it is the better
title source. `sessions/*/prompt_history.jsonl` is shared by all sessions of that
project and filtered on `session_id`.

Resuming: `magent --resume <id>` (fork with `--fork-session`).

## Gemini CLI

```
~/.gemini/tmp/<project>/chats/session-*.json
```

```json
{"sessionId": "...", "startTime": "...", "lastUpdated": "...",
 "messages": [{"type": "user" | "gemini" | "info", "content": "...", "timestamp": "..."}]}
```

Reader implemented, unverified: the store on the development machine contained
only `info` records, and the local CLI fails to start
(`libllhttp.9.3.dylib` missing). No resume flag was confirmed.

## Cursor

Not implemented. `cursor-agent` was not installed and the desktop database
format was not studied. Prior art exists in
[catchup](https://github.com/wilbeibi/catchup), which reads CLI and desktop IDE
history (`ide:<id>`).
