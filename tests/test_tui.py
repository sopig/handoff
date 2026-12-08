import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff.tui import Tui  # noqa: E402


ROWS = [
    {"agent": "claude", "id": "a1", "ref": "/x/a1", "cwd": "/p1", "title": "alpha",
     "updated": 300},
    {"agent": "codex", "id": "b2", "ref": "/x/b2", "cwd": "/p2", "title": "beta",
     "updated": 200},
    {"agent": "magent", "id": "c3", "ref": "/x/c3", "cwd": "/p1", "title": "gamma",
     "updated": 100},
]


class TuiSelectionTest(unittest.TestCase):
    def setUp(self):
        self.tui = Tui(None, ROWS)

    def test_projects_are_grouped_and_ranked_by_recency(self):
        labels = [group[1] for group in self.tui.groups]
        self.assertEqual(labels[0], "All sessions")
        self.assertEqual(labels[1:], ["p1", "p2"])

    def test_title_filter_is_case_insensitive(self):
        self.tui.filter = "BETA"
        self.assertEqual([r["id"] for r in self.tui.sessions()], ["b2"])

    def test_filter_requires_every_word(self):
        self.tui.filter = "beta alpha"
        self.assertEqual(self.tui.sessions(), [])

    def test_hits_filter_and_ranking(self):
        self.tui.hits = {("claude", "a1"): {"count": 1, "lines": []},
                         ("magent", "c3"): {"count": 5, "lines": []}}
        self.assertEqual([r["id"] for r in self.tui.sessions()], ["c3", "a1"])

    def test_current_clamps_the_selection(self):
        self.tui.si = 99
        self.assertEqual(self.tui.current()["id"], "c3")


if __name__ == "__main__":
    unittest.main()
