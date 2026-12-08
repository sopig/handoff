import json
import os
import re
import time
from datetime import datetime

PEEK_BYTES = 96 * 1024


JUNK_PREFIXES = (
    "<command-name>",
    "<command-message>",
    "<command-args>",
    "<local-command-stdout>",
    "<local-command-caveat>",
    "<user_info>",
    "<rules>",
    "<project_rules>",
    "<environment_context>",
    "<permissions instructions>",
    "<skills_instructions>",
)


def to_ms(ts):
    if ts is None:
        return int(time.time() * 1000)
    if isinstance(ts, (int, float)):
        return int(ts if ts > 1e11 else ts * 1000)
    try:
        return int(datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return int(time.time() * 1000)


def iso(ms):
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def clip(s, n):
    return s if n <= 0 or len(s) <= n else s[:n] + "…"


def clean(text):
    if not text:
        return ""
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S).strip()
    if not text or text.startswith(JUNK_PREFIXES):
        return ""
    return text


def msg(role, text="", reasoning="", tools=None, ts=None):
    return {
        "role": role,
        "text": clean(text),
        "reasoning": (reasoning or "").strip(),
        "tools": tools or [],
        "ts": ts,
    }


def session(agent, sid, path, cwd, **extra):
    return {
        "source": {
            "agent": agent,
            "id": sid,
            "path": path,
            "cwd": cwd or ".",
            "title": extra.get("title") or "",
            "model": extra.get("model") or "",
            "created": extra.get("created"),
            "updated": extra.get("updated"),
            "compacted_at": extra.get("compacted_at"),
            "failures": extra.get("failures") or [],
            "warnings": extra.get("warnings") or [],
        },
        "messages": [],
    }


def same_cwd(a, b):
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except OSError:
        return a == b


def head_lines(path, limit=PEEK_BYTES):
    with open(path, "rb") as fh:
        raw = fh.read(limit)
    text = raw.decode("utf-8", errors="replace")
    if len(raw) == limit and "\n" in text:
        text = text[: text.rfind("\n")]
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def first_user_text(messages):
    for m in messages:
        if m["role"] == "user" and m["text"]:
            return clip(m["text"].replace("\n", " "), 60)
    return ""


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            c.get("text", "")
            for c in content
            if isinstance(c, dict) and c.get("type") in ("text", "input_text", "output_text")
        )
    return ""


def fmt_when(ms):
    return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000)) if ms else "?"


def trim(messages, compacted_at=None, max_messages=0, with_reasoning=False):
    """Apply the view/transfer window: compaction boundary, message cap, reasoning."""
    msgs = messages
    if compacted_at:
        msgs = [m for m in msgs if (m["ts"] or 0) > compacted_at]
    if max_messages:
        msgs = msgs[-max_messages:]
    if not with_reasoning:
        msgs = [dict(m, reasoning="") for m in msgs]
    return msgs


def load_json(path):
    """Parse a whole JSON file, tolerating undecodable bytes."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        return json.load(fh)


def iter_jsonl(path):
    """Yield parsed JSON records, skipping blank and malformed lines."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue
