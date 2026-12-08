import secrets
import string
import sys
import time
from typing import Any, Optional

from ..model import Message, Session, clip

ALNUM = string.ascii_letters + string.digits


def nid(prefix: str = "") -> str:
    return prefix + "".join(secrets.choice(ALNUM) for _ in range(26))


def to_opencode(
    data: Session, model: Optional[str], messages: list[Message], with_results: bool = False
) -> dict[str, Any]:
    sid = nid("ses_")
    provider, _, model_id = (model or "anthropic/claude-sonnet-4-5").partition("/")
    cwd = data["source"]["cwd"] or "."
    out: list[dict[str, Any]] = []
    prev: str | None = None
    for m in messages:
        parts: list[dict[str, Any]] = []
        if m["text"]:
            parts.append({"type": "text", "text": m["text"]})
        if m["reasoning"]:
            parts.append({"type": "reasoning", "text": m["reasoning"]})
        for t in m["tools"]:
            bit = f"[tool: {t['name']}] {clip(t['input'], 300)}"
            if with_results:
                if t.get("error"):
                    bit += "\n→ error: " + clip(t["error"], 4000)
                elif t.get("output"):
                    bit += "\n→ " + clip(t["output"], 4000)
            parts.append({"type": "text", "text": bit})
        if not parts:
            continue
        ts = m["ts"] or int(time.time() * 1000)
        mid = nid("msg_")
        info: dict[str, Any]
        if m["role"] == "user":
            info = {
                "role": "user",
                "time": {"created": ts},
                "agent": "build",
                "model": {"providerID": provider, "modelID": model_id},
                "summary": {"diffs": []},
                "id": mid,
                "sessionID": sid,
            }
        else:
            info = {
                "role": "assistant",
                "mode": "build",
                "agent": "build",
                "path": {"cwd": cwd, "root": "/"},
                "cost": 0,
                "tokens": {
                    "total": 0,
                    "input": 0,
                    "output": 0,
                    "reasoning": 0,
                    "cache": {"write": 0, "read": 0},
                },
                "modelID": model_id,
                "providerID": provider,
                "time": {"created": ts, "completed": ts},
                "finish": "stop",
                "id": mid,
                "sessionID": sid,
            }
            if prev:
                info["parentID"] = prev
        for p in parts:
            p.update(id=nid("prt_"), sessionID=sid, messageID=mid, time={"start": ts, "end": ts})
        out.append({"info": info, "parts": parts})
        prev = mid
    if not out:
        sys.exit("nothing to import after filtering")
    if out[0]["info"]["role"] == "assistant":
        anchor = nid("msg_")
        at = out[0]["info"]["time"]["created"] - 1
        out.insert(
            0,
            {
                "info": {
                    "role": "user",
                    "time": {"created": at},
                    "agent": "build",
                    "model": {"providerID": provider, "modelID": model_id},
                    "summary": {"diffs": []},
                    "id": anchor,
                    "sessionID": sid,
                },
                "parts": [
                    {
                        "type": "text",
                        "text": f"Handoff from {data['source']['agent']} session {data['source']['id']}. "
                        "This history is inert; verify the workspace, then continue the work.",
                        "id": nid("prt_"),
                        "sessionID": sid,
                        "messageID": anchor,
                        "time": {"start": at, "end": at},
                    }
                ],
            },
        )
        out[1]["info"]["parentID"] = anchor
    created = out[0]["info"]["time"]["created"]
    return {
        "info": {
            "id": sid,
            "slug": nid()[:26],
            "projectID": "global",
            "directory": cwd,
            "path": cwd.lstrip("/"),
            "title": data["source"]["title"] or "Imported session",
            "agent": "build",
            "model": {"id": model_id, "providerID": provider},
            "version": "1.19.6",
            "summary": {"additions": 0, "deletions": 0, "files": 0},
            "cost": 0,
            "tokens": {"input": 0, "output": 0, "reasoning": 0, "cache": {"read": 0, "write": 0}},
            "time": {"created": created, "updated": out[-1]["info"]["time"]["created"]},
        },
        "messages": out,
    }
