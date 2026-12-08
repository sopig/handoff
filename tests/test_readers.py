import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff.readers import resume_command  # noqa: E402
from handoff.readers.claude import peek as claude_peek  # noqa: E402
from handoff.readers.claude import read_claude  # noqa: E402
from handoff.readers.codex import codex_id, read_codex  # noqa: E402
from handoff.stores import path_session  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")


def fixture(name):
    return os.path.join(FIXTURES, name)


class IdTest(unittest.TestCase):
    def test_claude_transcript_name_is_the_id(self):
        self.assertEqual(
            path_session(
                "/Users/me/.claude/projects/-Users-me-dev-app/"
                "464371a0-fe6f-40ae-84ed-d8a345c0a5d1.jsonl"
            ),
            ("claude", "464371a0-fe6f-40ae-84ed-d8a345c0a5d1"),
        )

    def test_codex_uses_the_uuid_inside_the_rollout_name(self):
        path = (
            "/Users/me/.codex/sessions/2026/12/08/"
            "rollout-2026-12-08T18-51-42-f28acb89-9aec-43b6-8dab-44ba80fd7c1a.jsonl"
        )
        self.assertEqual(codex_id(path), "f28acb89-9aec-43b6-8dab-44ba80fd7c1a")
        self.assertEqual(path_session(path), ("codex", "f28acb89-9aec-43b6-8dab-44ba80fd7c1a"))

    def test_magent_uses_the_session_directory(self):
        self.assertEqual(
            path_session(
                "/Users/me/.magent/sessions/%2FUsers%2Fme/"
                "01a25500-7c2b-7902-931f-3f881e8cd528/chat_history.jsonl"
            ),
            ("magent", "01a25500-7c2b-7902-931f-3f881e8cd528"),
        )

    def test_unknown_path_is_rejected(self):
        with self.assertRaises(ValueError):
            path_session("/tmp/not-a-session.jsonl")


class ResumeCommandTest(unittest.TestCase):
    def test_claude_resumes_by_path_and_forks(self):
        self.assertEqual(
            resume_command("claude", "abc", "/tmp/x.jsonl"),
            "claude --resume /tmp/x.jsonl --fork-session",
        )

    def test_codex_and_magent_resume_by_id(self):
        self.assertEqual(resume_command("codex", "uuid-1", "/ignored"), "codex resume uuid-1")
        self.assertEqual(resume_command("magent", "uuid-2", "/ignored"), "magent --resume uuid-2")

    def test_gemini_has_no_resume(self):
        self.assertIsNone(resume_command("gemini", "chat-1", "/tmp/chat.json"))


class ClaudeReaderTest(unittest.TestCase):
    def setUp(self):
        self.data = read_claude(fixture("claude_session.jsonl"))

    def test_failure_is_captured_with_the_tool_name(self):
        self.assertEqual(len(self.data["source"]["failures"]), 1)
        self.assertEqual(self.data["source"]["failures"][0]["name"], "Bash")

    def test_compaction_boundary_is_recorded(self):
        self.assertIsNotNone(self.data["source"]["compacted_at"])
        self.assertIn("compacted at", self.data["source"]["warnings"][0])

    def test_sidechain_and_meta_records_are_skipped(self):
        texts = [m["text"] for m in self.data["messages"]]
        self.assertFalse(any("sidechain only" in t for t in texts))
        self.assertFalse(any("meta only" in t for t in texts))

    def test_tool_call_is_attached_to_its_turn(self):
        with_tools = [m for m in self.data["messages"] if m["tools"]]
        self.assertEqual(len(with_tools), 1)
        self.assertEqual(with_tools[0]["tools"][0]["name"], "Bash")
        self.assertEqual(with_tools[0]["tools"][0]["error"], "boom")

    def test_peek_returns_cwd_and_title(self):
        self.assertEqual(
            claude_peek(fixture("claude_session.jsonl")),
            ("/Users/me/dev/app", "please list the files"),
        )


class CodexReaderTest(unittest.TestCase):
    def setUp(self):
        self.data = read_codex(fixture("codex_rollout.jsonl"))

    def test_cwd_comes_from_session_meta(self):
        self.assertEqual(self.data["source"]["cwd"], "/Users/me/dev/app")

    def test_tool_output_is_attached(self):
        tool = self.data["messages"][-1]["tools"][0]
        self.assertEqual(tool["name"], "shell")
        self.assertIn("all tests passed", tool["output"])


if __name__ == "__main__":
    unittest.main()
