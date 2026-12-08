import json
import os
import sys
import time
import uuid

from ..model import Message, Session, clip, iso


def to_claude_jsonl(
    data: Session, messages: list[Message], with_results: bool = False
) -> tuple[str, str]:
    """Native Claude Code transcript; `claude --resume <path>` loads it as-is."""
    sid = str(uuid.uuid4())
    cwd = data["source"]["cwd"] or os.getcwd()
    lines, prev = [], None
    for m in messages:
        parts = []
        if m["text"]:
            parts.append({"type": "text", "text": m["text"]})
        for t in m["tools"]:
            bit = f"[tool: {t['name']}] {clip(t['input'], 300)}"
            if with_results:
                if t.get("error"):
                    bit += "\n→ error: " + clip(t["error"], 4000)
                elif t.get("output"):
                    bit += "\n→ " + clip(t["output"], 4000)
            parts.append({"type": "text", "text": bit})
        if m["reasoning"]:
            parts.append({"type": "thinking", "thinking": m["reasoning"]})
        if not parts:
            continue
        uid = str(uuid.uuid4())
        lines.append(
            {
                "parentUuid": prev,
                "isSidechain": False,
                "userType": "external",
                "cwd": cwd,
                "sessionId": sid,
                "version": "2.1.332",
                "type": m["role"],
                "uuid": uid,
                "timestamp": iso(m["ts"] or int(time.time() * 1000)),
                "message": {"role": m["role"], "content": parts},
            }
        )
        prev = uid
    if not lines:
        sys.exit("nothing to import after filtering")
    if lines[0]["type"] == "assistant":
        anchor = {
            "parentUuid": None,
            "isSidechain": False,
            "userType": "external",
            "cwd": cwd,
            "sessionId": sid,
            "version": "2.1.332",
            "type": "user",
            "uuid": str(uuid.uuid4()),
            "timestamp": lines[0]["timestamp"],
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": f"Handoff from {data['source']['agent']} session {data['source']['id']}. "
                        "This history is inert; verify the workspace, then continue the work.",
                    }
                ],
            },
        }
        lines[0]["parentUuid"] = anchor["uuid"]
        lines.insert(0, anchor)
    return sid, "\n".join(json.dumps(x, ensure_ascii=False) for x in lines) + "\n"
