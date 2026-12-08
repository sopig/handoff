import argparse
import contextlib
import io
import json
import os
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff import search  # noqa: E402
from handoff.search import collect_text, snippet_of  # noqa: E402


class SnippetTest(unittest.TestCase):
    def test_conversation_record(self):
        line = json.dumps(
            {
                "type": "user",
                "message": {"role": "user", "content": [{"type": "text", "text": "hello there"}]},
            }
        )
        self.assertEqual(snippet_of(line), "hello there")

    def test_bookkeeping_record_is_skipped(self):
        line = json.dumps(
            {"type": "attachment", "attachment": {"type": "skill_listing", "content": "x"}}
        )
        self.assertIsNone(snippet_of(line))

    def test_injected_rules_are_skipped(self):
        line = json.dumps(
            {"type": "user", "content": [{"type": "text", "text": "<user_info>rules…</user_info>"}]}
        )
        self.assertIsNone(snippet_of(line))

    def test_codex_payload_is_unwrapped(self):
        line = json.dumps(
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "run the tests"}],
                },
            }
        )
        self.assertEqual(snippet_of(line), "run the tests")

    def test_tool_input_is_found(self):
        line = json.dumps(
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "tool_use", "name": "Bash", "input": {"command": "cargo test"}}
                    ],
                },
            }
        )
        self.assertIn("cargo test", snippet_of(line))

    def test_newlines_are_flattened(self):
        line = json.dumps(
            {
                "type": "user",
                "message": {"role": "user", "content": [{"type": "text", "text": "a\n\nb"}]},
            }
        )
        self.assertEqual(snippet_of(line), "a b")

    def test_non_json_line_falls_back_to_raw_text(self):
        self.assertEqual(snippet_of("plain grep hit"), "plain grep hit")


class CollectTextTest(unittest.TestCase):
    def test_prefers_text_then_arguments(self):
        self.assertEqual(collect_text({"text": "t", "input": {"a": 1}}), "t")
        self.assertEqual(collect_text({"input": {"command": "ls"}}), '{"command": "ls"}')

    def test_ignores_empty_values(self):
        self.assertEqual(collect_text({"text": "", "output": "o"}), "o")
        self.assertEqual(collect_text(None), "")


class FindHitsTest(unittest.TestCase):
    def setUp(self):
        self.path = "/Users/me/.claude/projects/-Users-me-dev/a1.jsonl"
        events = [
            {
                "type": "match",
                "data": {
                    "path": {"text": self.path},
                    "line_number": 3,
                    "lines": {
                        "text": json.dumps(
                            {
                                "type": "user",
                                "message": {
                                    "role": "user",
                                    "content": [
                                        {"type": "text", "text": "where is the cargo test"}
                                    ],
                                },
                            }
                        )
                    },
                },
            },
            {
                "type": "match",
                "data": {
                    "path": {"text": self.path},
                    "line_number": 9,
                    "lines": {"text": json.dumps({"type": "attachment"})},
                },
            },
        ]
        self.run_result = mock.Mock(stdout="\n".join(json.dumps(e) for e in events))
        self.patches = [
            mock.patch.object(search, "store_files", lambda _agent=None: [self.path]),
            mock.patch.object(search.subprocess, "run", lambda *_a, **_k: self.run_result),
            mock.patch.object(search, "opencode_db", lambda: "/nonexistent.db"),
        ]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def test_hits_are_grouped_by_transcript(self):
        hits = search.find_hits(["cargo"])
        key = ("claude", "a1")
        self.assertEqual(hits[key]["count"], 1)  # the attachment match is dropped
        self.assertIn("cargo test", hits[key]["lines"][0])

    def test_no_hits_returns_an_empty_mapping(self):
        self.run_result.stdout = ""
        self.assertEqual(search.find_hits(["zzz"]), {})

    def test_cmd_search_json_output(self):
        out = io.StringIO()
        args = argparse.Namespace(words=["cargo"], agent=None, n=5, per=2, json=True)
        with contextlib.redirect_stdout(out):
            search.cmd_search(args)
        payload = json.loads(out.getvalue())
        self.assertEqual(payload[0]["id"], "a1")

    def test_cmd_search_reports_an_empty_result(self):
        self.run_result.stdout = ""
        out = io.StringIO()
        args = argparse.Namespace(words=["cargo"], agent=None, n=5, per=2, json=False)
        with contextlib.redirect_stdout(out):
            search.cmd_search(args)
        self.assertIn("no matches", out.getvalue())


class StatsTest(unittest.TestCase):
    def test_stats_groups_by_agent(self):
        rows = [
            {
                "agent": "claude",
                "id": "a",
                "ref": __file__,
                "updated": 2000,
                "title": "",
                "cwd": "/p",
            },
            {
                "agent": "magent",
                "id": "b",
                "ref": __file__,
                "updated": 1000,
                "title": "",
                "cwd": "/p",
            },
        ]
        out = io.StringIO()
        args = argparse.Namespace(json=False)
        with (
            mock.patch.object(search, "discover", lambda *_a, **_k: rows),
            mock.patch.object(search.os.path, "exists", lambda _p: False),
            contextlib.redirect_stdout(out),
        ):
            search.cmd_stats(args)
        text = out.getvalue()
        self.assertIn("claude", text)
        self.assertIn("total", text)

    def test_stats_json(self):
        out = io.StringIO()
        args = argparse.Namespace(json=True)
        with (
            mock.patch.object(search, "discover", lambda *_a, **_k: []),
            mock.patch.object(search.os.path, "exists", lambda _p: False),
            contextlib.redirect_stdout(out),
        ):
            search.cmd_stats(args)
        self.assertIn('"sessions": 0', out.getvalue())


if __name__ == "__main__":
    unittest.main()
