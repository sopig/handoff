import argparse
import contextlib
import curses
import os
import shlex
import sys
from typing import Any, Callable, Optional

from .artifacts import cmd_archive, cmd_export, cmd_rm
from .model import Row, Session, clip, fmt_when
from .readers import resume_command
from .search import find_hits
from .stores import discover, load
from .writers.markdown import to_markdown


class Tui:
    def __init__(self, scr: Any, rows: list[Row]) -> None:
        self.scr = scr
        self.rows = rows
        self.by_key: dict[tuple[str, str], Row] = {(r["agent"], r["id"]): r for r in rows}
        self.groups: list[tuple[str, str, list[Row]]] = [("<all>", "All sessions", rows)]
        buckets: dict[str, list[Row]] = {}
        for r in rows:
            buckets.setdefault(r["cwd"] or "(unknown project)", []).append(r)
        for key, items in sorted(buckets.items(), key=lambda kv: -(kv[1][0]["updated"] or 0)):
            self.groups.append((key, os.path.basename(key.rstrip("/")) or key, items))
        self.pi = self.si = self.poff = self.soff = 0
        self.msg = ""
        self.filter = ""
        self.mode = "browse"
        self.hits: Optional[dict[tuple[str, str], dict[str, Any]]] = None
        self.lines: list[str] = []
        self.view_name = ""
        self.loff = 0

    def reload(self) -> None:
        """Rebuild the index after a session was removed or added."""
        self.rows = discover(None, None, True)
        self.by_key = {(r["agent"], r["id"]): r for r in self.rows}
        self.groups = [("<all>", "All sessions", self.rows)]
        buckets: dict[str, list[Row]] = {}
        for row in self.rows:
            buckets.setdefault(row["cwd"] or "(unknown project)", []).append(row)
        for key, items in sorted(buckets.items(), key=lambda kv: -(kv[1][0]["updated"] or 0)):
            self.groups.append((key, os.path.basename(key.rstrip("/")) or key, items))
        self.pi = self.si = self.poff = self.soff = 0

    # -- data
    def sessions(self) -> list[Row]:
        items = self.groups[self.pi][2]
        if self.filter:
            words = [w.lower() for w in self.filter.split()]
            items = [
                r for r in items if all(w in (r["title"] + " " + r["id"]).lower() for w in words)
            ]
        hits = self.hits
        if hits is not None:
            items = [r for r in items if (r["agent"], r["id"]) in hits]
            items.sort(key=lambda r: -hits[(r["agent"], r["id"])]["count"])
        return items

    def current(self) -> Optional[Row]:
        items = self.sessions()
        if not items:
            return None
        self.si = max(0, min(self.si, len(items) - 1))
        return items[self.si]

    # -- drawing
    def draw(self) -> None:
        scr = self.scr
        scr.erase()
        h, w = scr.getmaxyx()
        left = min(max(24, w // 3), 48)
        header = f" handoff  {len(self.rows)} sessions  {len(self.groups) - 1} projects"
        if self.filter:
            header += f"  filter: {self.filter}"
        if self.hits is not None:
            header += f"  search: {self.search_words} ({len(self.hits)} sessions)"
        self.put(0, 0, header.ljust(w - 1), curses.A_REVERSE)

        if self.mode == "view":
            self.draw_view(h, w)
            return

        groups = self.groups
        gh = h - 2
        if self.pi < self.poff:
            self.poff = self.pi
        if self.pi >= self.poff + gh:
            self.poff = self.pi - gh + 1
        for row, idx in enumerate(range(self.poff, min(len(groups), self.poff + gh))):
            _key, label, items = groups[idx]
            marker = "* " if idx == self.pi else "  "
            self.put(
                1 + row,
                0,
                marker + clip(f"{label}", left - 6).ljust(left - 6) + f" {len(items):<3}",
                curses.A_REVERSE if idx == self.pi else 0,
            )

        items = self.sessions()
        self.current()
        rh = h - 2
        if self.si < self.soff:
            self.soff = self.si
        if self.si >= self.soff + rh:
            self.soff = self.si - rh + 1
        for row, idx in enumerate(range(self.soff, min(len(items), self.soff + rh))):
            r = items[idx]
            title = r["title"] or "(untitled)"
            hits = ""
            if self.hits is not None:
                hits = f"{self.hits[(r['agent'], r['id'])]['count']:>4}h "
            line = f"{hits}{fmt_when(r['updated'])}  {r['agent']:<8} {title}"
            self.put(1 + row, left, " " * (w - left - 1))
            self.put(
                1 + row, left, clip(line, w - left - 1), curses.A_REVERSE if idx == self.si else 0
            )

        cur = items[self.si] if items else None
        if self.hits is not None and cur is not None:
            snippets = self.hits[(cur["agent"], cur["id"])]["lines"]
            if snippets:
                self.put(h - 2, 0, " " * (w - 1))
                self.put(h - 2, 0, clip("  " + snippets[0], w - 1), curses.A_DIM)
        self.put(h - 1, 0, self.footer().ljust(w - 1), curses.A_REVERSE)
        scr.refresh()

    def draw_view(self, h: int, w: int) -> None:
        body = self.lines
        if self.loff < 0:
            self.loff = 0
        if self.loff > max(0, len(body) - (h - 2)):
            self.loff = max(0, len(body) - (h - 2))
        for row in range(1, h - 1):
            idx = self.loff + row - 1
            if idx < len(body):
                self.put(row, 0, clip(body[idx], w - 1))
        name = self.view_name
        info = f" {name}  {len(body)} lines  line {self.loff + 1}"
        self.put(0, 0, info.ljust(w - 1), curses.A_REVERSE)
        self.put(
            h - 1,
            0,
            " j/k scroll  g/G top/bottom  r resume  a archive  e export  q back".ljust(w - 1),
            curses.A_REVERSE,
        )
        self.scr.refresh()

    def footer(self) -> str:
        if self.msg:
            return f" {self.msg}"
        return " j/k move  h/l pane  enter open  / filter  S search  r resume  a archive  e export  d delete  q quit"

    def put(self, y: int, x: int, text: str, attr: int = 0) -> None:
        with contextlib.suppress(curses.error):
            self.scr.addstr(y, x, text, attr)

    # -- input
    def prompt(self, label: str) -> Optional[str]:
        h, w = self.scr.getmaxyx()
        buf = ""
        while True:
            self.put(h - 1, 0, f" {label}: {buf}".ljust(w - 1), curses.A_REVERSE)
            self.scr.refresh()
            ch = self.scr.getch()
            if ch in (10, 13):
                return buf
            if ch == 27:
                return None
            if ch in (8, 127, curses.KEY_BACKSPACE):
                buf = buf[:-1]
            elif 32 <= ch < 127:
                buf += chr(ch)

    def run(self) -> None:
        curses.curs_set(0)
        self.scr.keypad(True)
        while True:
            self.draw()
            ch = self.scr.getch()
            self.msg = ""
            if self.mode == "view":
                if self.handle_view(ch):
                    return
                continue
            if ch in (ord("q"), 27):
                return
            if ch in (ord("j"), curses.KEY_DOWN):
                self.si += 1
            elif ch in (ord("k"), curses.KEY_UP):
                self.si -= 1
            elif ch in (ord("h"), curses.KEY_LEFT):
                self.pi = max(0, self.pi - 1)
                self.si = self.soff = 0
                self.hits = None
            elif ch in (ord("l"), curses.KEY_RIGHT):
                self.pi = min(len(self.groups) - 1, self.pi + 1)
                self.si = self.soff = 0
            elif ch in (10, 13, curses.KEY_ENTER):
                self.open_view()
            elif ch == ord("/"):
                got = self.prompt("filter")
                if got is not None:
                    self.filter = got
                    self.si = 0
            elif ch == ord("S"):
                got = self.prompt("search")
                if got:
                    self.search_words = got
                    self.hits = find_hits(got.split())
                    self.pi, self.si, self.soff = 0, 0, 0
                    self.msg = "" if self.hits else "no matches"
            elif ch == ord("r"):
                self.resume_current()
            elif ch == ord("a"):
                self.archive_current()
            elif ch == ord("e"):
                self.export_current()
            elif ch == ord("d"):
                self.delete_current()

    def handle_view(self, ch: int) -> bool:
        if ch in (ord("q"), 27):
            self.mode = "browse"
            return False
        if ch in (ord("j"), curses.KEY_DOWN):
            self.loff += 1
        elif ch in (ord("k"), curses.KEY_UP):
            self.loff -= 1
        elif ch == curses.KEY_NPAGE:
            self.loff += 20
        elif ch == curses.KEY_PPAGE:
            self.loff -= 20
        elif ch == ord("g"):
            self.loff = 0
        elif ch == ord("G"):
            self.loff = 10**9
        elif ch == ord("r"):
            self.exit_to("resume")
            return True
        elif ch == ord("a"):
            self.archive_current()
        elif ch == ord("e"):
            self.export_current()
        return False

    def open_view(self) -> None:
        r = self.current()
        if not r:
            return
        self.msg = "loading…"
        self.draw()
        try:
            data = load(f"{r['agent']}:{r['id']}", r["cwd"] or os.getcwd())
        except SystemExit as exc:
            self.msg = str(exc)
            return
        text = to_markdown(data, data["messages"], 0, "", with_results=True)
        _, width = self.scr.getmaxyx()
        self.lines = []
        for line in text.splitlines():
            if not line:
                self.lines.append("")
            elif len(line) <= width - 2:
                self.lines.append(line)
            else:
                for i in range(0, len(line), max(20, width - 2)):
                    self.lines.append(line[i : i + width - 2])
        self.loff = 0
        self.view_name = f"{r['agent']}:{r['id'][:12]}  {clip(r['title'], 40)}"
        self.mode = "view"

    def resume_current(self) -> None:
        r = self.current()
        if r:
            self.exit_to("resume")

    def exit_to(self, action: str) -> None:
        r = self.current()
        if not r:
            return
        curses.endwin()
        if action == "resume":
            cmd = resume_command(r["agent"], r["id"], r["ref"])
            if not cmd:
                sys.exit(f"{r['agent']} has no native resume command here")
            print(cmd, file=sys.stderr)
            argv = shlex.split(cmd)
            os.execvp(argv[0], argv)

    def _with_session(self, fn: Callable[[Session, argparse.Namespace], Any]) -> None:
        r = self.current()
        if not r:
            return
        self.msg = "working…"
        self.draw()
        try:
            data = load(f"{r['agent']}:{r['id']}", r["cwd"] or os.getcwd())
        except SystemExit as exc:
            self.msg = str(exc)
            return
        args = argparse.Namespace(
            force=True,
            no_archive=False,
            with_tool_results=True,
            out=None,
            format="md",
            redact=False,
        )
        try:
            fn(data, args)
            self.msg = "done"
        except SystemExit as exc:
            self.msg = str(exc)

    def archive_current(self) -> None:
        self._with_session(cmd_archive)

    def export_current(self) -> None:
        self._with_session(cmd_export)

    def delete_current(self) -> None:
        r = self.current()
        if not r:
            return
        if self.prompt(f"delete {r['agent']}:{r['id'][:12]}? type y") != "y":
            self.msg = "cancelled"
            return
        self._with_session(cmd_rm)
        self.reload()


def tui_main() -> None:
    rows = discover(None, None, True)
    if not rows:
        sys.exit("no sessions found")
    with contextlib.suppress(KeyboardInterrupt):
        curses.wrapper(lambda scr: Tui(scr, rows).run())
