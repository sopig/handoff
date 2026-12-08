import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import handoff  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    return os.path.join(FIXTURES, name)


class RedactionTest(unittest.TestCase):
    def test_known_credential_shapes(self):
        cases = [
            ("export KEY=sk-proj-abcdefghijklmnopqrstuvwxyz123456", "sk-proj"),
            ("token = ghp_abcdefghijklmnopqrstuvwxyz0123456789", "ghp_"),
            ("AKIAIOSFODNN7EXAMPLE", "AKIA"),
            ("password: hunter2hunter2hunter2", "hunter2"),
        ]
        for raw, secret in cases:
            stats = {"hits": 0}
            out = handoff.redact(raw, stats)
            self.assertNotIn(secret, out, f"{secret} survived redaction")
            self.assertGreaterEqual(stats["hits"], 1)

    def test_clean_text_is_untouched(self):
        stats = {"hits": 0}
        self.assertEqual(handoff.redact("cargo test --lib", stats), "cargo test --lib")
        self.assertEqual(stats["hits"], 0)


class SnippetTest(unittest.TestCase):
    def test_conversation_record(self):
        line = json.dumps({"type": "user",
                           "message": {"role": "user", "content": [{"type": "text", "text": "hello there"}]}})
        self.assertEqual(handoff.snippet_of(line), "hello there")

    def test_bookkeeping_record_is_skipped(self):
        line = json.dumps({"type": "attachment", "attachment": {"type": "skill_listing", "content": "x"}})
        self.assertIsNone(handoff.snippet_of(line))

    def test_injected_rules_are_skipped(self):
        line = json.dumps({"type": "user",
                           "content": [{"type": "text", "text": "<user_info>rules…</user_info>"}]})
        self.assertIsNone(handoff.snippet_of(line))

    def test_codex_payload_is_unwrapped(self):
        line = json.dumps({"type": "response_item",
                           "payload": {"type": "message", "role": "user",
                                       "content": [{"type": "input_text", "text": "run the tests"}]}})
        self.assertEqual(handoff.snippet_of(line), "run the tests")

    def test_tool_input_is_found(self):
        line = json.dumps({"type": "assistant",
                           "message": {"role": "assistant", "content": [
                               {"type": "tool_use", "name": "Bash", "input": {"command": "cargo test"}}]}})
        self.assertIn("cargo test", handoff.snippet_of(line))


class IdTest(unittest.TestCase):
    def test_claude(self):
        agent, sid = handoff.path_session(
            "/Users/me/.claude/projects/-Users-me-dev-app/464371a0-fe6f-40ae-84ed-d8a345c0a5d1.jsonl")
        self.assertEqual((agent, sid), ("claude", "464371a0-fe6f-40ae-84ed-d8a345c0a5d1"))

    def test_codex_uuid_extraction(self):
        path = ("/Users/me/.codex/sessions/2026/12/08/"
                "rollout-2026-12-08T18-51-42-f28acb89-9aec-43b6-8dab-44ba80fd7c1a.jsonl")
        self.assertEqual(handoff.codex_id(path), "f28acb89-9aec-43b6-8dab-44ba80fd7c1a")
        self.assertEqual(handoff.path_session(path), ("codex", "f28acb89-9aec-43b6-8dab-44ba80fd7c1a"))

    def test_magent_directory_name_is_the_id(self):
        self.assertEqual(
            handoff.path_session(
                "/Users/me/.magent/sessions/%2FUsers%2Fme/01a25500-7c2b-7902-931f-3f881e8cd528/chat_history.jsonl"),
            ("magent", "01a25500-7c2b-7902-931f-3f881e8cd528"))


class ClaudeReaderTest(unittest.TestCase):
    def setUp(self):
        self.data = handoff.read_claude(fixture("claude_session.jsonl"))

    def test_failure_is_captured(self):
        self.assertEqual(len(self.data["source"]["failures"]), 1)
        self.assertEqual(self.data["source"]["failures"][0]["name"], "Bash")

    def test_compaction_boundary_is_recorded(self):
        self.assertIsNotNone(self.data["source"]["compacted_at"])

    def test_sidechain_and_meta_are_skipped(self):
        texts = [m["text"] for m in self.data["messages"] if m["text"]]
        self.assertFalse(any("sidechain only" in t for t in texts))
        self.assertFalse(any("meta only" in t for t in texts))

    def test_tool_call_is_attached_to_the_assistant_turn(self):
        with_tools = [m for m in self.data["messages"] if m["tools"]]
        self.assertEqual(len(with_tools), 1)
        self.assertEqual(with_tools[0]["tools"][0]["name"], "Bash")
        self.assertEqual(with_tools[0]["tools"][0]["error"], "boom")


class CodexReaderTest(unittest.TestCase):
    def test_messages_and_tool_output(self):
        data = handoff.read_codex(fixture("codex_rollout.jsonl"))
        self.assertEqual(data["source"]["cwd"], "/Users/me/dev/app")
        self.assertEqual(data["messages"][0]["text"], "run the tests")
        tool = data["messages"][-1]["tools"][0]
        self.assertEqual(tool["name"], "shell")
        self.assertIn("all tests passed", tool["output"])


class MarkdownTest(unittest.TestCase):
    def setUp(self):
        self.data = {
            "source": {"agent": "claude", "id": "abc", "path": "/tmp/x.jsonl", "cwd": "/tmp",
                       "title": "demo", "model": "m", "created": 1, "updated": 2,
                       "compacted_at": None, "failures": [{"name": "Bash", "error": "boom"}],
                       "warnings": []},
            "messages": [
                {"role": "user", "text": "one", "reasoning": "", "tools": [], "ts": 1000},
                {"role": "assistant", "text": "two", "reasoning": "think", "tools": [
                    {"name": "Read", "input": "{}", "output": "file body", "error": ""}], "ts": 2000},
                {"role": "user", "text": "three", "reasoning": "", "tools": [], "ts": 3000},
            ],
        }

    def test_zero_budget_means_unlimited(self):
        md = handoff.to_markdown(self.data, self.data["messages"], 0, "")
        for text in ("one", "two", "three"):
            self.assertIn(text, md)
        self.assertNotIn("omitted for size", md)

    def test_budget_drops_the_oldest(self):
        md = handoff.to_markdown(self.data, self.data["messages"], 10, "")
        self.assertIn("omitted for size", md)
        self.assertIn("three", md)
        self.assertNotIn("one", md)

    def test_failures_and_tool_output_are_rendered(self):
        md = handoff.to_markdown(self.data, self.data["messages"], 0, "", with_results=True)
        self.assertIn("Steps that failed", md)
        self.assertIn("file body", md)

    def test_reasoning_is_optional(self):
        md = handoff.to_markdown(self.data, self.data["messages"], 0, "")
        self.assertIn("think", md)  # reasoning is carried when present
        lean = [dict(m, reasoning="") for m in self.data["messages"]]
        self.assertNotIn("<details><summary>reasoning", handoff.to_markdown(self.data, lean, 0, ""))


class CodexWriterTest(unittest.TestCase):
    def setUp(self):
        self.data = {
            "source": {"agent": "claude", "id": "abc", "cwd": "/tmp/app", "title": "demo",
                       "model": "", "created": 1, "updated": 2, "compacted_at": None,
                       "failures": [], "warnings": []},
            "messages": [
                {"role": "user", "text": "step one", "reasoning": "", "tools": [], "ts": 1000},
                {"role": "assistant", "text": "done one", "reasoning": "", "tools": [], "ts": 2000},
            ],
        }

    def test_record_order_and_projection_events(self):
        lines = handoff.build_codex_rollout(self.data, self.data["messages"], "sid-1", 1796700000)
        kinds = [(l["type"], (l["payload"] or {}).get("type")) for l in lines]
        self.assertEqual(kinds[0], ("session_meta", None))
        self.assertEqual(kinds[1], ("event_msg", "task_started"))
        self.assertIn(("event_msg", "item_completed"), kinds)
        self.assertEqual(kinds[-1], ("event_msg", "task_complete"))
        completed = [l for l in lines if (l["payload"] or {}).get("type") == "item_completed"]
        self.assertEqual([c["payload"]["item"]["type"] for c in completed],
                         ["UserMessage", "AgentMessage"])

    def test_leading_assistant_gets_an_anchor(self):
        messages = [{"role": "assistant", "text": "already working", "reasoning": "",
                     "tools": [], "ts": 1000}]
        lines = handoff.build_codex_rollout(self.data, messages, "sid-2", 1796700000)
        items = [l["payload"]["item"]["type"] for l in lines
                 if (l["payload"] or {}).get("type") == "item_completed"]
        self.assertEqual(items[0], "UserMessage")

    def test_tool_output_is_optional(self):
        messages = [{"role": "user", "text": "go", "reasoning": "",
                     "tools": [{"name": "Bash", "input": "ls", "output": "file.txt", "error": ""}],
                     "ts": 1000}]
        lean = handoff.build_codex_rollout(self.data, messages, "sid-3", 1796700000)
        rich = handoff.build_codex_rollout(self.data, messages, "sid-4", 1796700000, with_results=True)
        self.assertNotIn("file.txt", json.dumps(lean))
        self.assertIn("file.txt", json.dumps(rich))


class TuiSelectionTest(unittest.TestCase):
    def setUp(self):
        rows = [
            {"agent": "claude", "id": "a1", "ref": "/x/a1", "cwd": "/p1", "title": "alpha",
             "updated": 300},
            {"agent": "codex", "id": "b2", "ref": "/x/b2", "cwd": "/p2", "title": "beta",
             "updated": 200},
            {"agent": "magent", "id": "c3", "ref": "/x/c3", "cwd": "/p1", "title": "gamma",
             "updated": 100},
        ]
        self.tui = handoff.Tui(None, rows)

    def test_projects_are_grouped_and_ranked(self):
        labels = [g[1] for g in self.tui.groups]
        self.assertEqual(labels[0], "All sessions")
        self.assertEqual(labels[1:], ["p1", "p2"])

    def test_title_filter(self):
        self.tui.filter = "beta"
        self.assertEqual([r["id"] for r in self.tui.sessions()], ["b2"])

    def test_hits_filter_and_ranking(self):
        self.tui.hits = {("claude", "a1"): {"count": 1, "lines": []},
                         ("magent", "c3"): {"count": 5, "lines": []}}
        self.assertEqual([r["id"] for r in self.tui.sessions()], ["c3", "a1"])


if __name__ == "__main__":
    unittest.main()
