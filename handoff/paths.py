import glob
import os
import re
import sqlite3
import sys


def out_dir() -> str:
    d = os.path.expanduser("~/.handoff")
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def write_private(path: str, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def opencode_db() -> str:
    return os.path.expanduser("~/.local/share/opencode/opencode.db")


def codex_home() -> str:
    return os.path.expanduser("~/.codex")


def codex_state_db() -> str:
    """Highest-numbered state_N.sqlite that carries a threads table."""
    best = None
    for p in glob.glob(os.path.join(codex_home(), "state_*.sqlite")):
        m = re.search(r"state_(\d+)\.sqlite$", p)
        if not m:
            continue
        try:
            con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            has = con.execute(
                "select count(*) from sqlite_master where type='table' and name='threads'"
            ).fetchone()[0]
            con.close()
        except sqlite3.Error:
            continue
        if has and (best is None or int(m.group(1)) > best[0]):
            best = (int(m.group(1)), p)
    if not best:
        sys.exit("no codex state database with a threads table; is codex installed?")
    return best[1]


def codex_provider() -> str:
    cfg = os.path.join(codex_home(), "config.toml")
    if os.path.exists(cfg):
        with open(cfg, encoding="utf-8", errors="replace") as fh:
            m = re.search(r'^\s*model_provider\s*=\s*"([^"]+)"', fh.read(), re.M)
        if m:
            return m.group(1)
    return "openai"
