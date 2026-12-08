import json
import os
import re
from typing import Optional

from ..model import (
    Session,
    Tool,
    clean,
    clip,
    first_user_text,
    head_lines,
    iter_jsonl,
    msg,
    session,
    text_of,
    to_ms,
)


def read_codex(path: str) -> Optional[Session]:
    meta, messages, names, by_id = None, [], {}, {}
    for d in iter_jsonl(path):
        kind, pay = d.get("type"), d.get("payload") or {}
        if kind == "session_meta":
            meta = pay
        elif (
            kind == "response_item"
            and pay.get("type") == "message"
            and pay.get("role") in ("user", "assistant")
        ):
            messages.append(
                msg(pay["role"], text_of(pay.get("content")), ts=to_ms(d.get("timestamp")))
            )
        elif kind == "response_item" and pay.get("type") == "function_call" and messages:
            key = pay.get("call_id") or pay.get("id")
            names[key] = pay.get("name", "?")
            tool: Tool = {
                "name": pay.get("name", "?"),
                "input": pay.get("arguments", ""),
                "output": "",
                "error": "",
            }
            messages[-1]["tools"].append(tool)
            by_id[key] = tool
        elif kind == "response_item" and pay.get("type") == "function_call_output":
            matched = by_id.get(pay.get("call_id"))
            if matched is not None:
                body = pay.get("output")
                matched["output"] = (
                    body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
                )
    if not messages:
        return None
    meta = meta or {}
    out = session(
        "codex",
        meta.get("id") or os.path.basename(path)[:-6],
        path,
        meta.get("cwd"),
        model=meta.get("model_provider") or "",
    )
    out["messages"] = messages
    out["source"]["title"] = first_user_text(messages)
    out["source"]["created"] = messages[0]["ts"]
    out["source"]["updated"] = messages[-1]["ts"]
    return out


UUID_RE = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.jsonl$")

NAME = "codex"
GLOB = "~/.codex/sessions/*/*/*/rollout-*.jsonl"
PATH_MARKER = "/.codex/sessions/"
RESUME_TEMPLATE = "codex resume {ref}"
RESUME_REF = "id"
# Developer messages can run past 96 KB before the first user turn.
PEEK_LIMIT = 1024 * 1024


def session_id(path: str) -> str:
    return codex_id(path)


def codex_id(path: str) -> str:
    match = UUID_RE.search(path)
    return match.group(1) if match else os.path.basename(path)[:-6]


def peek(path: str) -> tuple[Optional[str], str]:
    cwd = ""
    try:
        for d in head_lines(path, PEEK_LIMIT):
            pay = d.get("payload") or {}
            if d.get("type") == "session_meta":
                cwd = pay.get("cwd", "")
            if pay.get("type") == "message" and pay.get("role") == "user":
                text = clean(text_of(pay.get("content")))
                if text:
                    return cwd, clip(text.replace("\n", " "), 60)
    except OSError:
        pass
    return cwd, ""


# Adapter protocol: stores.load() dispatches through `read`.
read = read_codex
