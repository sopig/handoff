import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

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


if __name__ == "__main__":
    unittest.main()
