"""The normalized session shape shared by every reader, writer and view."""

import json
import os
import re
import time
from collections.abc import Iterator
from datetime import datetime
from typing import Any, Optional, TypedDict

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


class Tool(TypedDict):
    """One tool call, with whatever the transcript recorded for it."""

    name: str
    input: str
    output: str
    error: str


class Message(TypedDict):
    role: str
    text: str
    reasoning: str
    tools: list[Tool]
    ts: Optional[int]


class Failure(TypedDict):
    name: str
    error: str


class Source(TypedDict):
    agent: str
    id: str
    path: str
    cwd: str
    title: str
    model: str
    created: Optional[int]
    updated: Optional[int]
    compacted_at: Optional[int]
    failures: list[Failure]
    warnings: list[str]


class Session(TypedDict):
    source: Source
    messages: list[Message]


class Row(TypedDict):
    """One entry of the discovery listing."""

    agent: str
    id: str
    ref: str
    updated: int
    title: str
    cwd: Optional[str]


def to_ms(ts: Any) -> int:
    if ts is None:
        return int(time.time() * 1000)
    if isinstance(ts, (int, float)):
        return int(ts if ts > 1e11 else ts * 1000)
    try:
        return int(datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return int(time.time() * 1000)


def iso(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000).astimezone().isoformat(timespec="seconds")


def clip(s: str, n: int) -> str:
    return s if n <= 0 or len(s) <= n else s[:n] + "…"


def clean(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"<system-reminder>.*?</system-reminder>", "", text, flags=re.S).strip()
    if not text or text.startswith(JUNK_PREFIXES):
        return ""
    return text


def msg(
    role: str,
    text: str = "",
    reasoning: str = "",
    tools: Optional[list[Tool]] = None,
    ts: Optional[int] = None,
) -> Message:
    return {
        "role": role,
        "text": clean(text),
        "reasoning": (reasoning or "").strip(),
        "tools": tools or [],
        "ts": ts,
    }


def session(
    agent: str,
    sid: str,
    path: str,
    cwd: Optional[str],
    *,
    title: str = "",
    model: str = "",
    created: Optional[int] = None,
    updated: Optional[int] = None,
    compacted_at: Optional[int] = None,
    failures: Optional[list[Failure]] = None,
    warnings: Optional[list[str]] = None,
) -> Session:
    return {
        "source": {
            "agent": agent,
            "id": sid,
            "path": path,
            "cwd": cwd or ".",
            "title": title,
            "model": model,
            "created": created,
            "updated": updated,
            "compacted_at": compacted_at,
            "failures": failures or [],
            "warnings": warnings or [],
        },
        "messages": [],
    }


def same_cwd(a: str, b: str) -> bool:
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except OSError:
        return a == b


def head_lines(path: str, limit: int = PEEK_BYTES) -> Iterator[dict[str, Any]]:
    """Parsed JSON lines from a bounded prefix; the trailing partial line is dropped."""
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


def first_user_text(messages: list[Message]) -> str:
    for message in messages:
        if message["role"] == "user" and message["text"]:
            return clip(message["text"].replace("\n", " "), 60)
    return ""


def text_of(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            block.get("text", "")
            for block in content
            if isinstance(block, dict)
            and block.get("type") in ("text", "input_text", "output_text")
        )
    return ""


def fmt_when(ms: Optional[int]) -> str:
    return time.strftime("%m-%d %H:%M", time.localtime(ms / 1000)) if ms else "?"


def trim(
    messages: list[Message],
    compacted_at: Optional[int] = None,
    max_messages: int = 0,
    with_reasoning: bool = False,
) -> list[Message]:
    """Apply the view/transfer window: compaction boundary, message cap, reasoning."""
    msgs = messages
    if compacted_at:
        msgs = [m for m in msgs if (m["ts"] or 0) > compacted_at]
    if max_messages:
        msgs = msgs[-max_messages:]
    if not with_reasoning:
        msgs = [
            Message(role=m["role"], text=m["text"], reasoning="", tools=m["tools"], ts=m["ts"])
            for m in msgs
        ]
        # A message that only carried a thinking trace has nothing left to transfer.
        msgs = [m for m in msgs if m["text"] or m["tools"]]
    return msgs


def load_json(path: str) -> Any:
    """Parse a whole JSON file, tolerating undecodable bytes."""
    with open(path, encoding="utf-8", errors="replace") as fh:
        return json.load(fh)


def iter_jsonl(path: str) -> Iterator[dict[str, Any]]:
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
