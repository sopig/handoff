import json
import os
import sqlite3
from typing import Optional

from ..model import Row, Session, Tool, clip, iso, msg, session
from ..paths import opencode_db


def read_opencode(session_id: str) -> Optional[Session]:
    db = opencode_db()
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        row = con.execute(
            "select directory,title,model,time_compacting from session where id=?", (session_id,)
        ).fetchone()
        if not row:
            return None
        cwd, title, model, compacting = row
        try:
            model_name = (json.loads(model) or {}).get("id", "")
        except (TypeError, ValueError):
            model_name = ""
        out = session(
            "opencode", session_id, db, cwd, title=title, model=model_name, compacted_at=compacting
        )
        for mid, data in con.execute(
            "select id,data from message where session_id=? order by time_created", (session_id,)
        ):
            info = json.loads(data)
            if info.get("role") not in ("user", "assistant"):
                continue
            text: list[str] = []
            reasoning: list[str] = []
            tools: list[Tool] = []
            for (pdata,) in con.execute(
                "select data from part where message_id=? order by time_created", (mid,)
            ):
                p = json.loads(pdata)
                kind = p.get("type")
                if kind == "text":
                    text.append(p.get("text", ""))
                elif kind == "reasoning":
                    reasoning.append(p.get("text", ""))
                elif kind == "tool":
                    state = p.get("state") or {}
                    tool: Tool = {
                        "name": p.get("tool", "?"),
                        "input": json.dumps(state.get("input", {}), ensure_ascii=False),
                        "output": str(state.get("output") or ""),
                        "error": str(state.get("error") or ""),
                    }
                    tools.append(tool)
                    if state.get("status") == "error":
                        out["source"]["failures"].append(
                            {"name": p.get("tool", "?"), "error": clip(tool["error"], 200)}
                        )
            m = msg(
                info["role"],
                "\n".join(text),
                "\n".join(reasoning),
                tools,
                (info.get("time") or {}).get("created"),
            )
            if m["text"] or m["reasoning"] or m["tools"]:
                out["messages"].append(m)
        if compacting:
            out["source"]["warnings"].append(f"compacted at {iso(compacting)}")
        return out
    finally:
        con.close()


NAME = "opencode"
GLOB = None
PATH_MARKER = None
RESUME_TEMPLATE = "opencode -s {ref}"
RESUME_REF = "id"
LIST_LIMIT = 200


def list_rows() -> list[Row]:
    """Newest sessions from the SQLite store."""
    if not os.path.exists(opencode_db()):
        return []
    con = sqlite3.connect(f"file:{opencode_db()}?mode=ro", uri=True)
    try:
        return [
            {
                "agent": NAME,
                "id": sid,
                "ref": sid,
                "updated": updated,
                "title": title,
                "cwd": directory,
            }
            for sid, directory, title, updated in con.execute(
                "select id, directory, title, time_updated from session "
                "where time_archived is null order by time_updated desc limit ?",
                (LIST_LIMIT,),
            )
        ]
    finally:
        con.close()


# Adapter protocol: stores.load() dispatches through `read`.
read = read_opencode
