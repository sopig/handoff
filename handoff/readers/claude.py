import json
import os
from typing import Any, Optional

from ..model import (
    Session,
    Tool,
    clean,
    clip,
    first_user_text,
    head_lines,
    iso,
    iter_jsonl,
    msg,
    session,
    text_of,
    to_ms,
)


def read_claude(path: str) -> Optional[Session]:
    entries: list[dict[str, Any]] = []
    boundary: Optional[dict[str, Any]] = None
    for d in iter_jsonl(path):
        if d.get("type") == "system" and d.get("subtype") == "compact_boundary":
            boundary = {
                "index": len(entries),
                "at": to_ms(d.get("timestamp")),
                "meta": d.get("compactMetadata") or {},
            }
            continue
        if d.get("isSidechain") or d.get("isMeta"):
            continue
        if d.get("type") in ("user", "assistant"):
            entries.append(d)
    if not entries:
        return None
    out = session(
        "claude",
        os.path.basename(path)[:-6],
        path,
        next((e.get("cwd") for e in entries if e.get("cwd")), ""),
        model=(entries[-1].get("message") or {}).get("model") or "",
    )
    if boundary:
        out["source"]["compacted_at"] = boundary["at"]
        out["source"]["warnings"].append(
            f"compacted at {iso(boundary['at'])}: "
            f"{boundary['meta'].get('preTokens', 0)} → {boundary['meta'].get('postTokens', 0)} tokens"
        )
    names: dict[Any, str] = {}
    by_id: dict[Any, Tool] = {}
    for e in entries:
        content = (e.get("message") or {}).get("content")
        blocks = (
            [{"type": "text", "text": content}] if isinstance(content, str) else (content or [])
        )
        text: list[str] = []
        reasoning: list[str] = []
        tools: list[Tool] = []
        for b in blocks:
            if not isinstance(b, dict):
                continue
            kind = b.get("type")
            if kind == "text":
                text.append(b.get("text", ""))
            elif kind == "thinking":
                reasoning.append(b.get("thinking", ""))
            elif kind == "tool_use":
                names[b.get("id")] = b.get("name", "?")
                tool: Tool = {
                    "name": b.get("name", "?"),
                    "input": json.dumps(b.get("input", {}), ensure_ascii=False),
                    "output": "",
                    "error": "",
                }
                tools.append(tool)
                by_id[b.get("id")] = tool
            elif kind == "tool_result":
                body = text_of(b.get("content")).strip()
                matched = by_id.get(b.get("tool_use_id"))
                if matched is not None:
                    matched["error" if b.get("is_error") else "output"] = body
                if b.get("is_error"):
                    out["source"]["failures"].append(
                        {"name": names.get(b.get("tool_use_id"), "?"), "error": clip(body, 200)}
                    )
        m = msg(e["type"], "\n".join(text), "\n".join(reasoning), tools, to_ms(e.get("timestamp")))
        if m["text"] or m["reasoning"] or m["tools"]:
            out["messages"].append(m)
    out["source"]["title"] = first_user_text(out["messages"])
    out["source"]["created"] = out["messages"][0]["ts"]
    out["source"]["updated"] = out["messages"][-1]["ts"]
    return out


NAME = "claude"
GLOB = "~/.claude/projects/*/*.jsonl"
PATH_MARKER = "/.claude/projects/"
RESUME_TEMPLATE = "claude --resume {ref} --fork-session"
RESUME_REF = "path"


def session_id(path: str) -> str:
    return os.path.basename(path)[:-6]


def peek(path: str) -> tuple[Optional[str], str]:
    """Bounded (cwd, title) read; the transcript is not parsed in full."""
    cwd = ""
    try:
        for d in head_lines(path):
            if d.get("cwd"):
                cwd = cwd or d["cwd"]
            if d.get("type") == "user" and not d.get("isSidechain"):
                text = clean(text_of((d.get("message") or {}).get("content")))
                if text:
                    return cwd, clip(text.replace("\n", " "), 60)
    except OSError:
        pass
    return cwd, ""


# Adapter protocol: stores.load() dispatches through `read`.
read = read_claude
