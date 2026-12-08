import contextlib
import io
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff import cli, search  # noqa: E402

ROWS = [
    {"agent": "claude", "id": "a1", "ref": "/x/a1", "cwd": "/p1", "title": "alpha", "updated": 300},
    {"agent": "codex", "id": "b2", "ref": "/x/b2", "cwd": "/p2", "title": "beta", "updated": 200},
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


def rows(*_args, **_kwargs):
    return ROWS


def no_rows(*_args, **_kwargs):
    return []


def data(*_args, **_kwargs):
    return DATA


def run(argv, discover=None, load=None):
    out = io.StringIO()
    patches = [mock.patch.object(sys, "argv", ["handoff", *argv])]
    if discover is not None:
        patches.append(mock.patch.object(cli, "discover", discover))
    if load is not None:
        patches.append(mock.patch.object(cli, "load", load))
    with contextlib.ExitStack() as stack:
        for patch in patches:
            stack.enter_context(patch)
        stack.enter_context(contextlib.redirect_stdout(out))
        code = cli.main()
    return code, out.getvalue()


class CliTest(unittest.TestCase):
    def test_help_exits_zero(self):
        with self.assertRaises(SystemExit) as caught:
            run(["--help"])
        self.assertEqual(caught.exception.code, 0)

    def test_unknown_verb_is_a_usage_error(self):
        with self.assertRaises(SystemExit) as caught:
            run(["frobnicate"])
        self.assertEqual(caught.exception.code, 2)

    def test_list_prints_a_table(self):
        code, out = run(["list"], discover=rows)
        self.assertEqual(code, None)
        self.assertIn("claude", out)
        self.assertIn("alpha", out)

    def test_list_with_no_rows_explains_the_flag(self):
        _, out = run(["list"], discover=no_rows)
        self.assertIn("--all", out)

    def test_list_json(self):
        _, out = run(["list", "--json"], discover=rows)
        self.assertIn('"agent": "claude"', out)

    def test_list_query_filters_titles(self):
        _, out = run(["list", "-q", "beta"], discover=rows)
        self.assertIn("beta", out)
        self.assertNotIn("alpha", out)

    def test_stats_prints_a_total(self):
        with mock.patch.object(search, "discover", rows):
            _, out = run(["stats"])
        self.assertIn("total", out)

    def test_show_renders_markdown(self):
        _, out = run(["show", "claude:a1"], load=data)
        self.assertIn("# Handoff from claude", out)
        self.assertIn("hello", out)

    def test_show_json(self):
        _, out = run(["show", "claude:a1", "--json"], load=data)
        self.assertIn('"agent": "claude"', out)
        self.assertIn('"text": "hello"', out)

    def test_rm_without_force_exits(self):
        with self.assertRaises(SystemExit):
            run(["rm", "claude:a1"], load=data)

    def test_transfer_requires_a_target(self):
        with self.assertRaises(SystemExit) as caught:
            run(["transfer", "claude:a1"], load=data)
        self.assertEqual(caught.exception.code, 2)


class DispatchTest(unittest.TestCase):
    """Every verb reaches its command function."""

    def setUp(self):
        self.calls = []

    def recorder(self, name):
        def record(*_args, **_kwargs):
            self.calls.append(name)

        return record

    def run_with(self, argv, verb, **extra):
        patches = [mock.patch.object(sys, "argv", ["handoff", *argv])]
        patches.append(mock.patch.object(cli, verb, self.recorder(verb)))
        for name, value in extra.items():
            patches.append(mock.patch.object(cli, name, value))
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            cli.main()
        return self.calls

    def test_search_verb(self):
        self.assertEqual(self.run_with(["search", "cargo"], "cmd_search"), ["cmd_search"])

    def test_stats_verb(self):
        self.assertEqual(self.run_with(["stats"], "cmd_stats"), ["cmd_stats"])

    def test_tui_verb(self):
        self.assertEqual(self.run_with(["tui"], "tui_main"), ["tui_main"])

    def test_export_verb(self):
        calls = self.run_with(["export", "claude:a1"], "cmd_export", load=data)
        self.assertEqual(calls, ["cmd_export"])

    def test_archive_verb(self):
        calls = self.run_with(["archive", "claude:a1"], "cmd_archive", load=data)
        self.assertEqual(calls, ["cmd_archive"])

    def test_rm_verb(self):
        calls = self.run_with(["rm", "claude:a1", "--force"], "cmd_rm", load=data)
        self.assertEqual(calls, ["cmd_rm"])

    def test_resume_verb(self):
        calls = self.run_with(["resume", "claude:a1"], "cmd_resume", load=data)
        self.assertEqual(calls, ["cmd_resume"])

    def test_transfer_verb(self):
        calls = self.run_with(["transfer", "claude:a1", "--to", "opencode"], "transfer", load=data)
        self.assertEqual(calls, ["transfer"])


if __name__ == "__main__":
    unittest.main()
