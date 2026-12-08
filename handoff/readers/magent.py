import os
from typing import Optional

from ..model import (
    Session,
    Tool,
    clip,
    first_user_text,
    iter_jsonl,
    load_json,
    msg,
    session,
    text_of,
)


def read_magent(hist: str) -> Optional[Session]:
    d = os.path.dirname(hist)
    cwd, title = "", ""
    sp = os.path.join(d, "summary.json")
    if os.path.exists(sp):
        try:
            s = load_json(sp)
            cwd = (s.get("info") or {}).get("cwd", "")
            title = s.get("session_summary") or ""
        except (ValueError, OSError):
            pass
    out = session("magent", os.path.basename(d), hist, cwd, title=title)
    names, by_id = {}, {}
    for e in iter_jsonl(hist):
        kind = e.get("type")
        if kind == "user":
            if e.get("synthetic_reason"):
                continue
            out["messages"].append(msg("user", text_of(e.get("content"))))
        elif kind == "assistant":
            content = e.get("content") or []
            text = text_of(content) if isinstance(content, list) else str(content)
            tools: list[Tool] = []
            for t in e.get("tool_calls") or []:
                fn = t.get("function") or t
                key = t.get("id") or t.get("call_id")
                names[key] = fn.get("name", "?")
                tool: Tool = {
                    "name": fn.get("name", "?"),
                    "input": fn.get("arguments") or "",
                    "output": "",
                    "error": "",
                }
                tools.append(tool)
                by_id[key] = tool
            m = msg("assistant", text, tools=tools)
            if m["text"] or m["tools"]:
                out["messages"].append(m)
        elif kind == "tool_result":
            body = text_of(e.get("content")).strip()
            matched = by_id.get(e.get("tool_call_id"))
            if matched is not None:
                matched["error" if e.get("is_error") else "output"] = body
            if e.get("is_error"):
                out["source"]["failures"].append(
                    {"name": names.get(e.get("tool_call_id"), "?"), "error": clip(body, 200)}
                )
    if not out["messages"]:
        return None
    if not out["source"]["title"]:
        out["source"]["title"] = first_user_text(out["messages"])
    out["source"]["created"] = out["messages"][0]["ts"]
    out["source"]["updated"] = out["messages"][-1]["ts"]
    return out


NAME = "magent"
GLOB = "~/.magent/sessions/*/*/chat_history.jsonl"
PATH_MARKER = "/.magent/sessions/"
RESUME_TEMPLATE = "magent --resume {ref}"
RESUME_REF = "id"


def session_id(path: str) -> str:
    return os.path.basename(os.path.dirname(path))


def peek(path: str) -> tuple[Optional[str], str]:
    """summary.json has the cwd; prompt_history.jsonl has the clean prompt."""
    folder = os.path.dirname(path)
    cwd, title = "", ""
    summary = os.path.join(folder, "summary.json")
    try:
        if os.path.exists(summary):
            data = load_json(summary)
            cwd = (data.get("info") or {}).get("cwd", "")
            title = data.get("session_summary") or ""
        history = os.path.join(os.path.dirname(folder), "prompt_history.jsonl")
        if os.path.exists(history):
            for rec in iter_jsonl(history):
                if rec.get("session_id") == os.path.basename(folder) and rec.get("prompt"):
                    return cwd, clip(rec["prompt"].replace("\n", " "), 60)
    except (OSError, ValueError):
        pass
    return cwd, title


# Adapter protocol: stores.load() dispatches through `read`.
read = read_magent
