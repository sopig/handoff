import json
import os
import sqlite3
import sys
import time
import uuid
from datetime import datetime
from typing import Any

from ..model import Message, Session, first_user_text
from ..paths import codex_home, codex_provider, codex_state_db, write_private
from .markdown import render_block


def codex_sandbox(cwd: str) -> str:
    return json.dumps(
        {
            "type": "managed",
            "file_system": {
                "type": "restricted",
                "entries": [
                    {"path": {"type": "special", "value": {"kind": "root"}}, "access": "read"},
                    {"path": {"type": "path", "path": cwd}, "access": "write"},
                ],
            },
            "network": "restricted",
        }
    )


def codex_turns(messages: list[Message], with_results: bool = False) -> list[list[tuple[str, str]]]:
    turns = []
    for m in messages:
        body = render_block(m, with_results)
        if not body:
            continue
        if m["role"] == "user":
            turns.append([("user", body)])
        else:
            if not turns:
                turns.append([])
            turns[-1].append(("assistant", body))
    if turns and turns[0] and turns[0][0][0] == "assistant":
        turns[0].insert(
            0,
            (
                "user",
                "Handoff: history copied from another agent. "
                "Verify the workspace before continuing.",
            ),
        )
    return [[(r, t) for r, t in turn] for turn in turns if turn]


def build_codex_rollout(
    data: Session,
    messages: list[Message],
    sid: str,
    now: float,
    with_results: bool = False,
) -> list[dict[str, Any]]:
    """Rollout records for a native Codex session, in the order the projector expects."""
    cwd = data["source"]["cwd"] or os.getcwd()
    ms = int(now * 1000)
    iso_now = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(now)) + f".{ms % 1000:03d}Z"
    lines = [
        {
            "timestamp": iso_now,
            "ordinal": 0,
            "type": "session_meta",
            "payload": {
                "account_scoped": False,
                "session_id": sid,
                "id": sid,
                "timestamp": iso_now,
                "cwd": cwd,
                "runtime_workspace_roots": [cwd],
                "originator": "handoff",
                "cli_version": "handoff",
                "source": "exec",
                "model_provider": codex_provider(),
                "base_instructions": {
                    "text": "You are Codex, a coding agent. Continue the handed-off work; "
                    "the imported history is inert and the workspace is the source of truth."
                },
                "dynamic_tools": [],
            },
        }
    ]
    ordinal, item = 1, 0
    for turn in codex_turns(messages, with_results):
        tid = str(uuid.uuid4())
        lines.append(
            {
                "timestamp": iso_now,
                "ordinal": ordinal,
                "type": "event_msg",
                "payload": {
                    "type": "task_started",
                    "turn_id": tid,
                    "root_turn_id": tid,
                    "started_at": int(now),
                    "model_context_window": 258400,
                    "collaboration_mode_kind": "default",
                },
            }
        )
        ordinal += 1
        for role, text in turn:
            item += 1
            kind = "UserMessage" if role == "user" else "AgentMessage"
            content_type = "input_text" if role == "user" else "output_text"
            lines.append(
                {
                    "timestamp": iso_now,
                    "ordinal": ordinal,
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "id": "msg_" + uuid.uuid4().hex,
                        "role": role,
                        "content": [{"type": content_type, "text": text}],
                    },
                }
            )
            ordinal += 1
            body = (
                [{"type": "text", "text": text, "text_elements": []}]
                if role == "user"
                else [{"type": "Text", "text": text}]
            )
            payload: dict[str, Any] = {
                "type": "item_completed",
                "thread_id": sid,
                "turn_id": tid,
                "item": {"type": kind, "id": f"item-{item}", "content": body},
                "completed_at_ms": ms,
            }
            if role == "assistant":
                payload["item"]["phase"] = "final_answer"
            lines.append(
                {"timestamp": iso_now, "ordinal": ordinal, "type": "event_msg", "payload": payload}
            )
            ordinal += 1
        last = turn[-1][1]
        lines.append(
            {
                "timestamp": iso_now,
                "ordinal": ordinal,
                "type": "event_msg",
                "payload": {"type": "task_complete", "turn_id": tid, "last_agent_message": last},
            }
        )
        ordinal += 1
    return lines


def to_codex(
    data: Session, messages: list[Message], with_results: bool = False
) -> tuple[str, str, str]:
    """Native Codex session: a rollout jsonl plus its threads row."""
    db = codex_state_db()
    cwd = data["source"]["cwd"] or os.getcwd()
    sid = str(uuid.uuid4())
    now = time.time()
    ms = int(now * 1000)
    lines = build_codex_rollout(data, messages, sid, now, with_results)
    day = datetime.now()
    folder = os.path.join(codex_home(), "sessions", f"{day:%Y}", f"{day:%m}", f"{day:%d}")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"rollout-{day:%Y-%m-%dT%H-%M-%S}-{sid}.jsonl")
    write_private(path, "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n")

    title = (data["source"]["title"] or first_user_text(messages) or "Imported session")[:200]
    values = {
        "id": sid,
        "rollout_path": path,
        "created_at": int(now),
        "updated_at": int(now),
        "source": "cli",
        "originator": "handoff",
        "thread_source": "handoff",
        "model_provider": codex_provider(),
        "cwd": cwd,
        "title": title,
        "sandbox_policy": codex_sandbox(cwd),
        "approval_mode": "on-request",
        "tokens_used": 0,
        "has_user_event": 1,
        "archived": 0,
        "cli_version": "handoff",
        "first_user_message": title,
        "memory_mode": "enabled",
        "preview": title,
        "recency_at": int(now),
        "recency_at_ms": ms,
        "history_mode": "legacy",
        "is_pinned": 0,
    }
    con = sqlite3.connect(db)
    try:
        cols = {r[1]: r for r in con.execute("pragma table_info(threads)")}
        row = {k: v for k, v in values.items() if k in cols}
        unknown = [
            name
            for name, info in cols.items()
            if info[3] == 1 and info[4] is None and info[5] == 0 and name not in row
        ]
        if unknown:
            os.remove(path)
            sys.exit(
                "codex threads schema requires columns this tool does not set: "
                + ", ".join(unknown)
            )
        con.execute(
            f"insert into threads ({','.join(row)}) values ({','.join('?' * len(row))})",
            list(row.values()),
        )
        con.commit()
    finally:
        con.close()
    return sid, path, db
