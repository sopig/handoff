import curses
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff import tui  # noqa: E402
from handoff.tui import Tui  # noqa: E402

ROWS = [
    {"agent": "claude", "id": "a1", "ref": "/x/a1", "cwd": "/p1", "title": "alpha", "updated": 300},
    {"agent": "codex", "id": "b2", "ref": "/x/b2", "cwd": "/p2", "title": "beta", "updated": 200},
    {"agent": "magent", "id": "c3", "ref": "/x/c3", "cwd": "/p1", "title": "gamma", "updated": 100},
]

DATA = {
    "source": {
        "agent": "claude",
        "id": "a1",
        "path": "/x/a1",
        "cwd": "/p1",
        "title": "alpha",
        "model": "m",
        "created": 1,
        "updated": 2,
        "compacted_at": None,
        "failures": [],
        "warnings": [],
    },
    "messages": [{"role": "user", "text": "hello", "reasoning": "", "tools": [], "ts": 1}],
}


class FakeScreen:
    def __init__(self, height=24, width=100, keys=()):
        self.height = height
        self.width = width
        self.keys = list(keys)
        self.writes = []

    def erase(self):
        self.writes.clear()

    def getmaxyx(self):
        return self.height, self.width

    def addstr(self, y, x, text, _attr=0):
        self.writes.append((y, x, text))

    def refresh(self):
        pass

    def keypad(self, flag):
        pass

    def getch(self):
        if self.keys:
            return self.keys.pop(0) if isinstance(self.keys[0], int) else ord(self.keys.pop(0))
        return ord("q")

    def text(self):
        return "\n".join(w[2] for w in self.writes)


class HelperTest(unittest.TestCase):
    def test_follow_keeps_the_index_visible(self):
        self.assertEqual(tui.follow(0, 5, 10), 0)
        self.assertEqual(tui.follow(0, 10, 10), 1)
        self.assertEqual(tui.follow(4, 2, 10), 2)
        self.assertEqual(tui.follow(0, 3, 0), 0)

    def test_wrap_lines_preserves_blank_lines(self):
        self.assertEqual(tui.wrap_lines("a\n\nb", 100), ["a", "", "b"])

    def test_wrap_lines_splits_long_lines(self):
        wrapped = tui.wrap_lines("x" * 50, 22)
        self.assertEqual([len(line) for line in wrapped], [20, 20, 10])

    def test_wrap_lines_respects_a_minimum_width(self):
        self.assertEqual(tui.wrap_lines("y" * 25, 4), ["y" * 20, "y" * 5])

    def test_group_rows_puts_all_sessions_first(self):
        labels = [group[1] for group in tui.group_rows(ROWS)]
        self.assertEqual(labels, ["All sessions", "p1", "p2"])

    def test_group_rows_names_projects_by_basename(self):
        rows = [dict(ROWS[0], cwd="/Users/me/dev/app")]
        self.assertEqual(tui.group_rows(rows)[1][1], "app")

    def test_group_rows_buckets_unknown_directories(self):
        rows = [dict(ROWS[0], cwd=None)]
        self.assertEqual(tui.group_rows(rows)[1][0], "(unknown project)")

    def test_filter_rows_is_case_insensitive(self):
        self.assertEqual([r["id"] for r in tui.filter_rows(ROWS, "BETA")], ["b2"])

    def test_filter_rows_requires_every_word(self):
        self.assertEqual(tui.filter_rows(ROWS, "beta alpha"), [])

    def test_filter_rows_passes_through_an_empty_query(self):
        self.assertEqual(tui.filter_rows(ROWS, ""), ROWS)

    def test_rank_by_hits_orders_by_count(self):
        hits = {
            ("claude", "a1"): {"count": 1, "lines": []},
            ("magent", "c3"): {"count": 5, "lines": []},
        }
        self.assertEqual([r["id"] for r in tui.rank_by_hits(ROWS, hits)], ["c3", "a1"])


class SelectionTest(unittest.TestCase):
    def setUp(self):
        self.tui = Tui(None, ROWS)

    def test_projects_are_grouped_and_ranked_by_recency(self):
        labels = [group[1] for group in self.tui.groups]
        self.assertEqual(labels[0], "All sessions")
        self.assertEqual(labels[1:], ["p1", "p2"])

    def test_title_filter(self):
        self.tui.filter = "BETA"
        self.assertEqual([r["id"] for r in self.tui.sessions()], ["b2"])

    def test_hits_filter_and_ranking(self):
        self.tui.hits = {
            ("claude", "a1"): {"count": 1, "lines": []},
            ("magent", "c3"): {"count": 5, "lines": []},
        }
        self.assertEqual([r["id"] for r in self.tui.sessions()], ["c3", "a1"])

    def test_current_clamps_the_selection(self):
        self.tui.si = 99
        self.assertEqual(self.tui.current()["id"], "c3")

    def test_current_returns_none_without_rows(self):
        self.assertEqual(Tui(None, []).current(), None)

    def test_reload_rebuilds_the_index(self):
        with mock.patch.object(tui, "discover", lambda *_a, **_k: ROWS[:1]):
            self.tui.reload()
        self.assertEqual(len(self.tui.rows), 1)
        self.assertEqual(self.tui.si, 0)


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.screen = FakeScreen()
        self.tui = Tui(self.screen, ROWS)

    def test_browse_view_writes_header_projects_and_rows(self):
        self.tui.draw()
        text = self.screen.text()
        self.assertIn("handoff  3 sessions", text)
        self.assertIn("All sessions", text)
        self.assertIn("alpha", text)
        self.assertIn("j/k move", text)

    def test_header_shows_filter_and_search_state(self):
        self.tui.filter = "alpha"
        self.tui.search_words = "cargo"
        self.tui.hits = {("claude", "a1"): {"count": 3, "lines": ["snippet here"]}}
        self.tui.draw()
        text = self.screen.text()
        self.assertIn("filter: alpha", text)
        self.assertIn("search: cargo", text)
        self.assertIn("3h", text)
        self.assertIn("snippet here", text)

    def test_view_mode_renders_the_transcript_footer(self):
        self.tui.mode = "view"
        self.tui.lines = ["line one", "line two"]
        self.tui.view_name = "claude:a1  alpha"
        self.tui.draw()
        text = self.screen.text()
        self.assertIn("j/k scroll", text)
        self.assertIn("line one", text)

    def test_draw_view_clamps_scroll_offset(self):
        self.tui.mode = "view"
        self.tui.lines = ["x"] * 5
        self.tui.view_name = "claude:a1"
        self.tui.loff = 999
        self.tui.draw()
        self.assertLessEqual(self.tui.loff, 3)

    def test_footer_reports_the_last_message(self):
        self.tui.msg = "archived"
        self.assertEqual(self.tui.footer(), " archived")

    def test_put_ignores_screen_errors(self):
        screen = mock.Mock()
        screen.addstr.side_effect = curses.error
        Tui(screen, ROWS).put(0, 0, "text")


class InputTest(unittest.TestCase):
    def test_prompt_returns_typed_text(self):
        screen = FakeScreen(keys=["a", "b", 10])
        self.assertEqual(Tui(screen, ROWS).prompt("filter"), "ab")

    def test_prompt_returns_none_on_escape(self):
        screen = FakeScreen(keys=[27])
        self.assertIsNone(Tui(screen, ROWS).prompt("filter"))

    def test_prompt_handles_backspace(self):
        screen = FakeScreen(keys=["a", "b", 127, 10])
        self.assertEqual(Tui(screen, ROWS).prompt("filter"), "a")

    def test_open_view_loads_and_wraps(self):
        screen = FakeScreen()
        ui = Tui(screen, ROWS)
        with mock.patch.object(tui, "load", lambda *_a, **_k: DATA):
            ui.open_view()
        self.assertEqual(ui.mode, "view")
        self.assertIn("hello", "\n".join(ui.lines))
        self.assertTrue(ui.view_name.startswith("claude:a1"))

    def test_open_view_reports_a_failed_load(self):
        screen = FakeScreen()
        ui = Tui(screen, ROWS)

        def explode(*_args, **_kwargs):
            raise SystemExit("no such session")

        with mock.patch.object(tui, "load", explode):
            ui.open_view()
        self.assertEqual(ui.mode, "browse")
        self.assertIn("no such session", ui.msg)

    def test_run_quits_on_q(self):
        screen = FakeScreen(keys=[ord("q")])
        with mock.patch.object(tui.curses, "curs_set"):
            Tui(screen, ROWS).run()

    def test_run_moves_the_selection_and_switches_project(self):
        screen = FakeScreen(keys=[ord("j"), ord("l"), ord("q")])
        ui = Tui(screen, ROWS)
        with mock.patch.object(tui.curses, "curs_set"):
            ui.run()
        self.assertEqual(ui.pi, 1)
        self.assertEqual(ui.si, 0)

    def test_delete_requires_confirmation(self):
        screen = FakeScreen(keys=["n", 10])
        ui = Tui(screen, ROWS)
        with mock.patch.object(tui, "cmd_rm") as cmd_rm:
            ui.delete_current()
        cmd_rm.assert_not_called()
        self.assertEqual(ui.msg, "cancelled")


if __name__ == "__main__":
    unittest.main()
