import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from typing import Optional

from .model import Session, iso, trim
from .paths import out_dir, write_private
from .readers import resume_command
from .redact import redact
from .writers.claude import to_claude_jsonl
from .writers.codex import to_codex
from .writers.markdown import to_markdown
from .writers.opencode import to_opencode


def transfer(data: Session, target: str, args: argparse.Namespace) -> str:
    src = data["source"]
    stats = {"hits": 0}
    messages = trim(data["messages"], args.compacted_at, args.max_messages, args.with_reasoning)
    if not args.no_redact:
        for m in messages:
            m["text"] = redact(m["text"], stats)
            m["reasoning"] = redact(m["reasoning"], stats)
            for t in m["tools"]:
                t["input"] = redact(t["input"], stats)
    note = f"{stats['hits']} secret-like value(s) redacted" if stats["hits"] else ""
    stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{src['agent']}"
    with_results = args.with_tool_results
    if with_results is None:
        # A Markdown handoff is a reading document; tool output is most of its substance.
        with_results = target not in ("claude", "codex", "opencode")

    if target == "opencode":
        payload = to_opencode(data, args.model, messages, with_results)
        path = args.out or os.path.join(out_dir(), f"{stamp}-to-opencode.json")
        write_private(path, json.dumps(payload, ensure_ascii=False))
        print(f"wrote {path} ({len(payload['messages'])} messages)")
        if note:
            print(f"     {note}")
        if args.import_now:
            r = subprocess.run(["opencode", "import", path], capture_output=True, text=True)
            out = (r.stdout + r.stderr).strip()
            print(out)
            imported = re.search(r"Imported session: (\S+)", out)
            if r.returncode != 0 or not imported:
                sys.exit("import failed")
            print(f"\nnext:  opencode -s {imported.group(1)}")
        else:
            print(f"\nnext:  opencode import {path}")
        return path

    if target == "claude":
        sid, body = to_claude_jsonl(data, messages, with_results)
        path = args.out or os.path.join(out_dir(), f"{stamp}-to-claude.jsonl")
        write_private(path, body)
        print(f"wrote {path} (native transcript, {body.count(chr(10))} records)")
        if note:
            print(f"     {note}")
        print(f"\nnext:  claude --resume {path} --fork-session")
        print(f"       # session id {sid}; --fork-session keeps the import immutable")
        return path

    if target == "codex":
        sid, path, db = to_codex(data, messages, with_results)
        print(f"wrote {path}")
        print(f"      + threads row in {db}")
        if note:
            print(f"      {note}")
        print(f"\nnext:  codex resume {sid}")
        print(f"       # undo: codex delete {sid} --force")
        return path

    md = to_markdown(data, messages, args.max_chars, note, with_results)
    path = args.out or os.path.join(out_dir(), f"{stamp}-to-{target}.md")
    write_private(path, md)
    print(f"wrote {path} ({len(md)} chars)")
    print(
        f'\nnext:  {target} "Read {path}. It is a handoff from a {src["agent"]} session. '
        'Verify repo state, then continue the work."'
    )
    return path


def cmd_export(data: Session, a: argparse.Namespace) -> str:
    src = data["source"]
    msgs = data["messages"]
    if a.redact:
        stats = {"hits": 0}
        for m in msgs:
            m["text"] = redact(m["text"], stats)
            m["reasoning"] = redact(m["reasoning"], stats)
            for t in m["tools"]:
                t["input"] = redact(t["input"], stats)
                t["output"] = redact(t["output"], stats)
        if stats["hits"]:
            print(f"redacted {stats['hits']} secret-like value(s)", file=sys.stderr)
    if a.format == "jsonl":
        body = (
            "\n".join(
                json.dumps({"agent": src["agent"], "session": src["id"], **m}, ensure_ascii=False)
                for m in msgs
            )
            + "\n"
        )
        ext = "jsonl"
    elif a.format == "raw":
        if src["agent"] == "opencode":
            body = subprocess.run(
                ["opencode", "export", src["id"]], capture_output=True, text=True
            ).stdout
        else:
            with open(src["path"], encoding="utf-8", errors="replace") as fh:
                body = fh.read()
        ext = "raw"
    else:
        body = to_markdown(data, msgs, 0, "", with_results=a.with_tool_results)
        ext = "md"
    path = a.out or os.path.join(out_dir(), "export", f"{src['agent']}-{src['id']}.{ext}")
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    write_private(path, body)
    print(f"wrote {path} ({len(body)} chars, {len(msgs)} messages, format {ext})")
    return path


def cmd_archive(data: Session, _args: Optional[argparse.Namespace] = None) -> str:
    src = data["source"]
    dest = os.path.join(out_dir(), "archive", src["agent"], src["id"])
    os.makedirs(dest, exist_ok=True)
    md = to_markdown(data, data["messages"], 0, "", with_results=True)
    write_private(os.path.join(dest, "transcript.md"), md)
    if src["agent"] == "opencode":
        raw = subprocess.run(
            ["opencode", "export", src["id"]], capture_output=True, text=True
        ).stdout
        raw_path = os.path.join(dest, "raw.json")
        write_private(raw_path, raw)
    else:
        ext = os.path.splitext(src["path"])[1] or ".jsonl"
        raw_path = os.path.join(dest, "raw" + ext)
        shutil.copyfile(src["path"], raw_path)
        os.chmod(raw_path, 0o600)
    with open(raw_path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    manifest = {
        "agent": src["agent"],
        "session": src["id"],
        "cwd": src["cwd"],
        "title": src["title"],
        "model": src["model"],
        "created": src["created"],
        "updated": src["updated"],
        "compacted_at": src["compacted_at"],
        "messages": len(data["messages"]),
        "failures": src["failures"],
        "source_path": src["path"],
        "raw_sha256": digest,
        "archived_at": iso(int(time.time() * 1000)),
    }
    write_private(
        os.path.join(dest, "manifest.json"), json.dumps(manifest, ensure_ascii=False, indent=2)
    )
    print(f"archived {src['agent']}:{src['id']} -> {dest} (sha256 {digest[:12]})")
    return dest


def cmd_rm(data: Session, a: argparse.Namespace) -> None:
    src = data["source"]
    where = (
        os.path.dirname(src["path"])
        if src["agent"] == "magent"
        else src["path"]
        if src["agent"] in ("claude", "gemini")
        else "native store"
    )
    print(f"target {src['agent']}:{src['id']}  {where}")
    if not a.force:
        print("refusing without --force")
        raise SystemExit(1)
    if not a.no_archive:
        cmd_archive(data, a)
    if src["agent"] in ("claude", "gemini"):
        os.remove(src["path"])
    elif src["agent"] == "codex":
        subprocess.run(["codex", "delete", src["id"], "--force"], check=False)
    elif src["agent"] == "opencode":
        subprocess.run(["opencode", "session", "delete", src["id"]], check=False)
    else:
        shutil.rmtree(os.path.dirname(src["path"]))
    print("deleted")


def cmd_resume(data: Session) -> None:
    src = data["source"]
    cmd = resume_command(src["agent"], src["id"], src["path"])
    if not cmd:
        sys.exit(f"{src['agent']} has no native resume command here")
    print(cmd, file=sys.stderr)
    argv = shlex.split(cmd)
    os.execvp(argv[0], argv)
