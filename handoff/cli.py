"""handoff — move conversation context between coding agents.

  handoff list   [--cwd DIR] [--all] [--agent NAME] [-q WORDS] [-n N] [--json]
  handoff show   <agent[:ref]> [--cwd DIR] [--json] [--max-chars N]
                 [--since-compact] [--with-reasoning] [--no-tool-results]
  handoff transfer <agent[:ref]> --to <agent> [--cwd DIR] [--out FILE]
                 [--import] [--max-messages N] [--max-chars N]
                 [--since-compact] [--with-reasoning] [--with-tool-results]
  handoff search <words>... [--agent NAME] [-n N] [--per N] [--json]
  handoff stats [--json]
  handoff export <agent[:ref]> [--format md|jsonl|raw] [-o PATH] [--lean]
  handoff archive <agent[:ref]>      # full copy under ~/.handoff/archive
  handoff rm <agent[:ref]> --force   # archives first unless --no-archive
  handoff resume <agent[:ref]>       # exec the agent's own resume command
  handoff tui                        # interactive panel over every session

<ref> is a native session id, an id prefix, a transcript path, or "latest"
(newest session for --cwd, the default).

Three transfer tiers, matching what each target actually supports:

  native transcript   claude   claude --resume <file.jsonl>
                      opencode opencode import <file.json>
                      codex    rollout jsonl + threads row; codex resume <uuid>
  Markdown handoff    gemini, magent  (no importer exists upstream)
  native resume only  same agent, when nothing has to cross

A codex write touches ~/.codex/sessions/ and one row in the codex state
database. Undo it with `codex delete <uuid> --force`.

Transcripts are inert data. Tool results are dropped from transfers unless
asked for, reasoning is optional, and secrets are redacted before anything is
written. The receiving agent is told to verify the workspace instead of
trusting the copy.
"""

import argparse
import json
import os
import sys
import time

from .artifacts import cmd_archive, cmd_export, cmd_resume, cmd_rm, transfer
from .model import trim
from .readers import AGENTS
from .search import cmd_search, cmd_stats
from .stores import discover, load
from .tui import tui_main
from .writers.markdown import to_markdown


def main() -> None:
    ap = argparse.ArgumentParser(
        prog="handoff", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--cwd", default=os.getcwd())
        p.add_argument(
            "--since-compact", action="store_true", help="start after the last compaction boundary"
        )
        p.add_argument(
            "--with-reasoning",
            action="store_true",
            help="keep thinking traces (dropped by default)",
        )
        p.add_argument(
            "--with-tool-results",
            dest="with_tool_results",
            action="store_true",
            default=None,
            help="carry tool output/error text",
        )
        p.add_argument(
            "--no-tool-results",
            dest="with_tool_results",
            action="store_false",
            help="drop tool output/error text",
        )
        p.add_argument("--no-redact", action="store_true", help="keep credentials as-is")

    lp = sub.add_parser("list")
    lp.add_argument("--cwd", default=os.getcwd())
    lp.add_argument("--all", action="store_true")
    lp.add_argument("--agent", choices=AGENTS)
    lp.add_argument("-q", "--query", help="match words in title or id")
    lp.add_argument("-n", type=int, default=20)
    lp.add_argument("--json", action="store_true")

    sp = sub.add_parser("show")
    sp.add_argument("session")
    common(sp)
    sp.set_defaults(with_tool_results=True)
    sp.add_argument("--json", action="store_true")
    sp.add_argument("--max-chars", type=int, default=0)
    sp.add_argument("--max-messages", type=int, default=0)

    tp = sub.add_parser("transfer")
    tp.add_argument("session")
    common(tp)
    tp.add_argument("--to", required=True, choices=AGENTS)
    tp.add_argument("--out")
    tp.add_argument("--model", help="provider/model tag for the opencode or claude artifact")
    tp.add_argument("--import", dest="import_now", action="store_true")
    tp.add_argument("--max-messages", type=int, default=0)
    tp.add_argument("--max-chars", type=int, default=120000)

    sg = sub.add_parser("search", help="full-text search across every agent's transcripts")
    sg.add_argument("words", nargs="+")
    sg.add_argument("--agent", choices=AGENTS)
    sg.add_argument("-n", type=int, default=20)
    sg.add_argument("--per", type=int, default=2, help="snippets per session")
    sg.add_argument("--json", action="store_true")

    stg = sub.add_parser("stats", help="sessions, disk use and date range per agent")
    stg.add_argument("--json", action="store_true")

    eg = sub.add_parser("export", help="write a complete, untruncated transcript")
    eg.add_argument("session")
    eg.add_argument("--cwd", default=os.getcwd())
    eg.add_argument("-o", "--out")
    eg.add_argument("--format", choices=("md", "jsonl", "raw"), default="md")
    eg.add_argument(
        "--lean",
        dest="with_tool_results",
        action="store_false",
        help="drop tool outputs from the Markdown form",
    )
    eg.add_argument("--redact", action="store_true")
    eg.set_defaults(with_tool_results=True)

    ag = sub.add_parser("archive", help="keep a full copy under ~/.handoff/archive")
    ag.add_argument("session")
    ag.add_argument("--cwd", default=os.getcwd())

    rg = sub.add_parser("rm", help="delete a session (archives first unless --no-archive)")
    rg.add_argument("session")
    rg.add_argument("--cwd", default=os.getcwd())
    rg.add_argument("--force", action="store_true")
    rg.add_argument("--no-archive", action="store_true")

    sub.add_parser("tui", help="interactive panel: projects, sessions, transcript viewer")

    rsg = sub.add_parser("resume", help="launch the agent's own resume command")
    rsg.add_argument("session")
    rsg.add_argument("--cwd", default=os.getcwd())

    a = ap.parse_args()
    if a.cmd == "tui":
        tui_main()
        return
    if a.cmd == "search":
        cmd_search(a)
        return
    if a.cmd == "stats":
        cmd_stats(a)
        return
    if a.cmd == "list":
        rows = discover(a.agent, a.cwd, a.all)
        if a.query:
            words = [w.lower() for w in a.query.split()]
            rows = [
                r for r in rows if all(w in (r["title"] + " " + r["id"]).lower() for w in words)
            ]
        rows = rows[: a.n]
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return
        if not rows:
            print("no sessions matched" + ("" if a.all else "; --all searches every project"))
            return
        print(f"{'AGENT':9} {'ID':34} {'UPDATED':16} TITLE")
        for r in rows:
            when = (
                time.strftime("%m-%d %H:%M", time.localtime(r["updated"] / 1000))
                if r["updated"]
                else "?"
            )
            print(f"{r['agent']:9} {r['id'][:34]:34} {when:16} {r['title'][:50]}")
        return

    data = load(a.session, a.cwd)
    if a.cmd == "export":
        cmd_export(data, a)
        return
    if a.cmd == "archive":
        cmd_archive(data, a)
        return
    if a.cmd == "rm":
        cmd_rm(data, a)
        return
    if a.cmd == "resume":
        cmd_resume(data)
        return

    if a.since_compact:
        a.compacted_at = data["source"].get("compacted_at") or 0
        if not a.compacted_at:
            print(
                "note: no compaction marker in this session; keeping full history", file=sys.stderr
            )
    else:
        a.compacted_at = None
    if a.cmd == "show":
        if a.json:
            print(
                json.dumps(
                    dict(
                        data,
                        messages=trim(
                            data["messages"], a.compacted_at, a.max_messages, a.with_reasoning
                        ),
                    ),
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            print(
                to_markdown(
                    data,
                    trim(data["messages"], a.compacted_at, a.max_messages, a.with_reasoning),
                    a.max_chars or 10**9,
                    "",
                    a.with_tool_results,
                ),
                end="",
            )
        return
    transfer(data, a.to, a)
