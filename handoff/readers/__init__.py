"""Session store adapters.

Each adapter module exposes:

    NAME             the value used on the command line
    GLOB             path glob for file stores, None for database stores
    PATH_MARKER      substring that identifies the store in an absolute path
    RESUME_TEMPLATE  resume command template, or None when none exists
    RESUME_REF       "path" or "id" — what the template's {ref} means
    session_id(path) stable id accepted by the agent's own resume command
    peek(path)       (cwd, title) from a bounded prefix of the store
    read(ref)        normalized session dict, or None
"""

from typing import Any, Optional

from ..model import Session
from . import claude, codex, gemini, magent, opencode

ADAPTERS: dict[str, Any]

AGENTS = ("claude", "codex", "opencode", "gemini", "magent")

ADAPTERS = {
    "claude": claude,
    "codex": codex,
    "opencode": opencode,
    "gemini": gemini,
    "magent": magent,
}

FILE_ADAPTERS = tuple(name for name in AGENTS if ADAPTERS[name].GLOB)


def read_session(agent: str, ref: str) -> Optional[Session]:
    """Read one session. `ref` is a transcript path for file stores, an id otherwise."""
    session: Optional[Session] = ADAPTERS[agent].read(ref)
    return session


def resume_command(agent: str, session_id: str, path: Optional[str] = None) -> Optional[str]:
    """The agent's own resume command for a session, or None."""
    adapter = ADAPTERS[agent]
    if not adapter.RESUME_TEMPLATE:
        return None
    ref = path if adapter.RESUME_REF == "path" else session_id
    if ref is None:
        return None
    command: str = adapter.RESUME_TEMPLATE.format(ref=ref)
    return command
