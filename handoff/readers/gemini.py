import os
from typing import Optional

from ..model import (
    Session,
    clean,
    clip,
    first_user_text,
    load_json,
    msg,
    session,
    text_of,
    to_ms,
)


def read_gemini(path: str) -> Optional[Session]:
    d = load_json(path)
    out = session(
        "gemini",
        d.get("sessionId") or os.path.basename(path)[:-5],
        path,
        "",
        created=to_ms(d.get("startTime")),
        updated=to_ms(d.get("lastUpdated")),
    )
    for m in d.get("messages") or []:
        role = {"user": "user", "gemini": "assistant", "model": "assistant"}.get(m.get("type"))
        if not role:
            continue
        out["messages"].append(msg(role, text_of(m.get("content")), ts=to_ms(m.get("timestamp"))))
    if not out["messages"]:
        return None
    out["source"]["title"] = first_user_text(out["messages"])
    out["source"]["warnings"].append(
        "gemini reader is unverified: no real gemini chat in this store"
    )
    return out


NAME = "gemini"
GLOB = "~/.gemini/tmp/*/chats/session-*.json"
PATH_MARKER = "/.gemini/tmp/"
RESUME_TEMPLATE = None
RESUME_REF = "id"


def session_id(path: str) -> str:
    return os.path.basename(path)[:-5]


def peek(path: str) -> tuple[Optional[str], str]:
    try:
        d = load_json(path)
        for m in d.get("messages") or []:
            if m.get("type") == "user":
                text = clean(text_of(m.get("content")))
                if text:
                    return "", clip(text.replace("\n", " "), 60)
    except (OSError, ValueError):
        pass
    return "", ""


# Adapter protocol: stores.load() dispatches through `read`.
read = read_gemini
