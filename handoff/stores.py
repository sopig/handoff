"""Session discovery: what exists, where, and how to address it."""

import glob
import os
import sys
from typing import Optional

from .model import Row, Session, same_cwd
from .readers import ADAPTERS, AGENTS, FILE_ADAPTERS


def store_files(agent: Optional[str] = None) -> list[str]:
    """Every transcript file, optionally for one agent."""
    files = []
    for name in AGENTS:
        if agent and name != agent:
            continue
        pattern = ADAPTERS[name].GLOB
        if pattern:
            files.extend(glob.glob(os.path.expanduser(pattern)))
    return files


def path_session(path: str) -> tuple[str, str]:
    """(agent, id) for an absolute store path."""
    for name in FILE_ADAPTERS:
        marker = ADAPTERS[name].PATH_MARKER
        if marker and marker in path:
            return name, ADAPTERS[name].session_id(path)
    raise ValueError(f"not a known session store path: {path}")


def discover(
    agent: Optional[str] = None, cwd: Optional[str] = None, everything: bool = False
) -> list[Row]:
    """Session rows, newest first. `everything` disables the working-directory filter."""
    rows = []
    for name in AGENTS:
        if agent and name != agent:
            continue
        adapter = ADAPTERS[name]
        if not adapter.GLOB:
            rows.extend(adapter.list_rows())
            continue
        for path in glob.glob(os.path.expanduser(adapter.GLOB)):
            try:
                updated = int(os.path.getmtime(path) * 1000)
            except OSError:
                continue
            cwd_found, title = adapter.peek(path)
            rows.append(
                {
                    "agent": name,
                    "id": adapter.session_id(path),
                    "ref": path,
                    "updated": updated,
                    "title": title,
                    "cwd": cwd_found,
                }
            )
    if not everything and cwd:
        rows = [r for r in rows if r["cwd"] and same_cwd(r["cwd"], cwd)]
    return sorted(rows, key=lambda r: r["updated"] or 0, reverse=True)


def load(spec: str, cwd: str) -> Session:
    """Resolve `agent[:ref]` to a normalized session."""
    agent, _, ref = spec.partition(":")
    if agent not in AGENTS:
        sys.exit(f"unknown agent {agent!r}; pick one of {', '.join(AGENTS)}")
    adapter = ADAPTERS[agent]
    ref = ref or "latest"
    expanded = os.path.expanduser(ref)
    if os.path.exists(expanded) and adapter.GLOB:
        target = expanded
    else:
        rows = (
            discover(agent, cwd, everything=False)
            if ref == "latest"
            else [r for r in discover(agent, cwd, everything=True) if r["id"].startswith(ref)]
        )
        if ref == "latest" and not rows:
            rows = discover(agent, cwd, everything=True)
        if not rows:
            sys.exit(f"no {agent} session for {cwd}")
        if ref != "latest" and len(rows) > 1:
            sys.exit(
                f"{ref!r} matched {len(rows)} sessions:\n"
                + "\n".join(f"  {r['agent']}:{r['id']}  {r['title'][:50]}" for r in rows[:10])
            )
        target = rows[0]["ref"] if adapter.GLOB else rows[0]["id"]
    data: Session = adapter.read(target)
    if not data or not data["messages"]:
        sys.exit(f"{agent} session has no readable turns: {target}")
    return data
