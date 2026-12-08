import argparse
import contextlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from typing import Any, Optional

from .model import clean, clip, text_of
from .paths import opencode_db
from .stores import discover, path_session, store_files

NON_CONVERSATION = {
    "attachment",
    "api-request",
    "api-request-blob",
    "api-request-shape",
    "last-prompt",
    "cost-state",
    "queue-operation",
    "atis-latch",
    "mode",
    "permission-mode",
    "tools-used",
    "file-history-snapshot",
    "file-history-delta",
    "ai-title",
    "system",
    "turn_context",
    "session_meta",
    "event_msg",
    "tool_result",
    "reasoning",
    "info",
}


def collect_text(obj: Any, depth: int = 0) -> str:
    if depth > 5 or obj is None:
        return ""
    if isinstance(obj, str):
        return obj
    if isinstance(obj, (int, float, bool)):
        return ""
    if isinstance(obj, list):
        return "\n".join(part for part in (collect_text(v, depth + 1) for v in obj) if part)
    if isinstance(obj, dict):
        for key in ("text", "content", "output", "message"):
            if key in obj:
                got = collect_text(obj[key], depth + 1)
                if got:
                    return got
        for key in ("arguments", "input"):
            if key in obj:
                val = obj[key]
                return val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)
    return ""


def snippet_of(raw: str) -> Optional[str]:
    """Readable conversation text for a matched store line, or None for bookkeeping records."""
    raw = raw.strip()
    try:
        d = json.loads(raw)
    except json.JSONDecodeError:
        return clip(" ".join(raw.split()), 200)
    if not isinstance(d, dict):
        return clip(" ".join(raw.split()), 200)
    if d.get("type") in NON_CONVERSATION:
        return None
    raw_payload = d.get("payload")
    payload: dict[str, Any] = raw_payload if isinstance(raw_payload, dict) else {}
    source = (
        d.get("message")
        or d.get("content")
        or payload.get("content")
        or payload.get("message")
        or payload.get("text")
        or payload
        or d.get("text")
    )
    body = clean(collect_text(source))
    if not body:
        return None
    return clip(" ".join(body.split()), 200)


def find_hits(
    words: list[str], agent: Optional[str] = None, per: int = 2
) -> dict[tuple[str, str], dict[str, Any]]:
    """{(agent, id): {"count": n, "lines": [...]}} across every store."""
    pattern = "|".join(re.escape(w) for w in words)
    hits: dict[tuple[str, str], dict[str, Any]] = {}
    files = store_files(agent)
    if files:
        r = subprocess.run(
            ["rg", "--json", "-i", "-m", "40", "-e", pattern, *files],
            capture_output=True,
            text=True,
        )
        for line in r.stdout.splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") != "match":
                continue
            d = ev["data"]
            snippet = snippet_of((d.get("lines") or {}).get("text") or "")
            if snippet is None:
                continue
            key = path_session(d["path"]["text"])
            rec = hits.setdefault(key, {"count": 0, "lines": []})
            rec["count"] += 1
            if len(rec["lines"]) < per:
                rec["lines"].append(snippet)
    if agent in (None, "opencode") and os.path.exists(opencode_db()):
        con = sqlite3.connect(f"file:{opencode_db()}?mode=ro", uri=True)
        try:
            for data, sid in con.execute(
                "select data, session_id from part where data like ? limit 4000", (f"%{words[0]}%",)
            ):
                if all(w.lower() in data.lower() for w in words):
                    rec = hits.setdefault(("opencode", sid), {"count": 0, "lines": []})
                    rec["count"] += 1
                    if len(rec["lines"]) < per:
                        try:
                            rec["lines"].append(
                                clip(
                                    " ".join(clean(text_of(json.loads(data).get("text"))).split()),
                                    200,
                                )
                            )
                        except (json.JSONDecodeError, AttributeError):
                            rec["lines"].append(clip(data, 200))
            for sid, _title in con.execute(
                "select id, title from session where lower(title) like ?",
                (f"%{words[0].lower()}%",),
            ):
                hits.setdefault(("opencode", sid), {"count": 1, "lines": []})
        finally:
            con.close()
    return hits


def cmd_search(a: argparse.Namespace) -> None:
    words = [w for w in a.words if w]
    if not words:
        sys.exit("give at least one word")
    pattern = "|".join(re.escape(w) for w in words)
    hits: dict[tuple[str, str], dict[str, Any]] = {}
    files = store_files(a.agent)
    if files:
        r = subprocess.run(
            ["rg", "--json", "-i", "-m", "40", "-e", pattern, *files],
            capture_output=True,
            text=True,
        )
        for line in r.stdout.splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if ev.get("type") != "match":
                continue
            d = ev["data"]
            snippet = snippet_of((d.get("lines") or {}).get("text") or "")
            if snippet is None:
                continue
            key = path_session(d["path"]["text"])
            rec = hits.setdefault(key, {"count": 0, "lines": []})
            rec["count"] += 1
            if len(rec["lines"]) < a.per:
                rec["lines"].append(snippet)
    if a.agent in (None, "opencode") and os.path.exists(opencode_db()):
        con = sqlite3.connect(f"file:{opencode_db()}?mode=ro", uri=True)
        try:
            for data, sid in con.execute(
                "select data, session_id from part where data like ? limit 4000", (f"%{words[0]}%",)
            ):
                if all(w.lower() in data.lower() for w in words):
                    rec = hits.setdefault(("opencode", sid), {"count": 0, "lines": []})
                    rec["count"] += 1
                    if len(rec["lines"]) < a.per:
                        try:
                            rec["lines"].append(
                                clip(
                                    " ".join(clean(text_of(json.loads(data).get("text"))).split()),
                                    200,
                                )
                            )
                        except (json.JSONDecodeError, AttributeError):
                            rec["lines"].append(clip(data, 200))
            for sid, _title in con.execute(
                "select id, title from session where lower(title) like ?",
                (f"%{words[0].lower()}%",),
            ):
                hits.setdefault(("opencode", sid), {"count": 1, "lines": []})
        finally:
            con.close()

    if not hits:
        print("no matches")
        return
    meta = {(r["agent"], r["id"]): r for r in discover(None, None, True)}
    order = sorted(hits.items(), key=lambda kv: -kv[1]["count"])[: a.n]
    if a.json:
        payload = [
            {
                "agent": k[0],
                "id": k[1],
                "hits": v["count"],
                "title": meta[k]["title"] if k in meta else "",
                "snippets": v["lines"],
            }
            for k, v in order
        ]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    for (agent, sid), rec in order:
        found = meta.get((agent, sid))
        when = (
            time.strftime("%m-%d %H:%M", time.localtime(found["updated"] / 1000))
            if found and found["updated"]
            else "?"
        )
        title = found["title"] if found else ""
        print(f"\n{agent}:{sid[:34]}  {when}  {rec['count']} hits  {clip(title, 70)}")
        for snippet in rec["lines"]:
            print(f"    {snippet}")


def cmd_stats(a: argparse.Namespace) -> None:
    rows = discover(None, None, True)
    per: dict[str, dict[str, Any]] = {}
    for r in rows:
        e = per.setdefault(r["agent"], {"n": 0, "bytes": 0, "old": None, "new": 0})
        e["n"] += 1
        if r["agent"] != "opencode":
            with contextlib.suppress(OSError):
                e["bytes"] += os.path.getsize(r["ref"])
        t = r["updated"] or 0
        e["old"] = t if e["old"] is None else min(e["old"], t)
        e["new"] = max(e["new"], t)
    if os.path.exists(opencode_db()):
        e = per.setdefault("opencode", {"n": 0, "bytes": 0, "old": None, "new": 0})
        e["bytes"] += os.path.getsize(opencode_db())
    if a.json:
        print(
            json.dumps(
                {
                    "agents": per,
                    "sessions": sum(v["n"] for v in per.values()),
                    "bytes": sum(v["bytes"] for v in per.values()),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    print(f"{'AGENT':9} {'SESSIONS':>9} {'DISK':>10} {'NEWEST':16} {'OLDEST':16}")
    for name in sorted(per, key=lambda k: -per[k]["n"]):
        e = per[name]
        new = time.strftime("%m-%d %H:%M", time.localtime(e["new"] / 1000)) if e["new"] else "?"
        old = time.strftime("%m-%d %H:%M", time.localtime(e["old"] / 1000)) if e["old"] else "?"
        print(f"{name:9} {e['n']:>9} {e['bytes'] / 1e6:>9.1f}M {new:16} {old:16}")
    total_n = sum(v["n"] for v in per.values())
    total_b = sum(v["bytes"] for v in per.values())
    print(f"{'total':9} {total_n:>9} {total_b / 1e6:>9.1f}M")
