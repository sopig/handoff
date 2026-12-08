import json
import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff.readers import (  # noqa: E402
    gemini,
    magent,
    opencode,
    resume_command,
)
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


def build_opencode_db(path):
    con = sqlite3.connect(path)
    con.executescript(
        """
        create table session (id text primary key, directory text, title text, model text,
                              time_updated integer, time_compacting integer, time_archived integer);
        create table message (id text primary key, session_id text, time_created integer, data text);
        create table part (id text primary key, message_id text, session_id text,
                           time_created integer, data text);
        """
    )
    con.execute(
        "insert into session values (?,?,?,?,?,?,?)",
        ("ses_1", "/tmp/app", "demo", '{"id": "m1"}', 500, None, None),
    )
    con.execute(
        "insert into message values (?,?,?,?)",
        ("msg_1", "ses_1", 1, json.dumps({"role": "user", "time": {"created": 1}})),
    )
    con.execute(
        "insert into part values (?,?,?,?,?)",
        ("prt_1", "msg_1", "ses_1", 1, json.dumps({"type": "text", "text": "hello"})),
    )
    con.execute(
        "insert into message values (?,?,?,?)",
        ("msg_2", "ses_1", 2, json.dumps({"role": "assistant", "time": {"created": 2}})),
    )
    con.execute(
        "insert into part values (?,?,?,?,?)",
        (
            "prt_2",
            "msg_2",
            "ses_1",
            2,
            json.dumps(
                {
                    "type": "tool",
                    "tool": "bash",
                    "state": {"input": {"command": "ls"}, "status": "error", "error": "boom"},
                }
            ),
        ),
    )
    con.commit()
    con.close()


class OpenCodeReaderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "opencode.db")
        build_opencode_db(self.db)
        patcher = mock.patch.object(opencode, "opencode_db", lambda: self.db)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_reads_messages_parts_and_failures(self):
        data = opencode.read("ses_1")
        self.assertEqual(data["source"]["cwd"], "/tmp/app")
        self.assertEqual(data["source"]["title"], "demo")
        self.assertEqual([m["text"] for m in data["messages"]], ["hello", ""])
        tool = data["messages"][1]["tools"][0]
        self.assertEqual(tool["error"], "boom")
        self.assertEqual(len(data["source"]["failures"]), 1)

    def test_unknown_session_returns_none(self):
        self.assertIsNone(opencode.read("ses_missing"))

    def test_list_rows_returns_the_newest_sessions(self):
        rows = opencode.list_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], "ses_1")
        self.assertEqual(rows[0]["updated"], 500)

    def test_list_rows_without_a_database(self):
        patcher = mock.patch.object(
            opencode, "opencode_db", lambda: os.path.join(self.tmp.name, "nope.db")
        )
        with patcher:
            self.assertEqual(opencode.list_rows(), [])


class GeminiReaderTest(unittest.TestCase):
    def test_reads_turns_and_skips_info_records(self):
        data = gemini.read(fixture("gemini_chat.json"))
        self.assertEqual([m["role"] for m in data["messages"]], ["user", "assistant"])
        self.assertEqual(data["messages"][0]["text"], "explain the build")
        self.assertTrue(data["source"]["warnings"])

    def test_peek_returns_the_first_user_line(self):
        self.assertEqual(gemini.peek(fixture("gemini_chat.json")), ("", "explain the build"))

    def test_reader_returns_none_without_turns(self):
        path = os.path.join(self.tmp_dir(), "empty.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"sessionId": "x", "messages": [{"type": "info", "content": "hi"}]}, fh)
        self.assertIsNone(gemini.read(path))

    def tmp_dir(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        return self.tmp.name


MAGENT_ROOT = os.path.join(FIXTURES, "magent", "-Users-me-dev-app")
MAGENT_HISTORY = os.path.join(
    MAGENT_ROOT, "01a25500-7c2b-7902-931f-3f881e8cd528", "chat_history.jsonl"
)


class MagentReaderTest(unittest.TestCase):
    def setUp(self):
        self.data = magent.read(MAGENT_HISTORY)

    def test_skips_system_synthetic_and_reasoning_records(self):
        texts = [m["text"] for m in self.data["messages"]]
        self.assertNotIn("<user_info>", " ".join(texts))
        self.assertNotIn("You are an AI coding agent", " ".join(texts))
        self.assertNotIn("thinking", " ".join(texts))

    def test_keeps_user_and_assistant_turns_in_order(self):
        self.assertEqual(
            [m["role"] for m in self.data["messages"]],
            ["user", "assistant", "assistant", "assistant", "user"],
        )
        self.assertEqual(self.data["messages"][0]["text"], "fix the flaky test")
        self.assertEqual(self.data["messages"][3]["text"], "The failure is in the timeout test.")
        self.assertEqual(self.data["messages"][4]["text"], "follow-up without blocks")

    def test_tool_calls_carry_name_and_arguments(self):
        tool = self.data["messages"][1]["tools"][0]
        self.assertEqual(tool["name"], "run_terminal_command")
        self.assertIn("pytest -q", tool["input"])

    def test_failed_tool_result_is_captured(self):
        self.assertEqual(len(self.data["source"]["failures"]), 1)
        failure = self.data["source"]["failures"][0]
        self.assertEqual(failure["name"], "run_terminal_command")
        self.assertEqual(failure["error"], "1 failed, 4 passed")
        self.assertEqual(self.data["messages"][1]["tools"][0]["error"], "1 failed, 4 passed")

    def test_successful_tool_result_is_attached_as_output(self):
        tool = self.data["messages"][2]["tools"][0]
        self.assertEqual(tool["output"], "3 passed")
        self.assertEqual(tool["error"], "")

    def test_malformed_lines_are_skipped(self):
        self.assertEqual(len(self.data["messages"]), 5)

    def test_session_id_is_the_directory_name(self):
        self.assertEqual(magent.session_id(MAGENT_HISTORY), "01a25500-7c2b-7902-931f-3f881e8cd528")

    def test_peek_prefers_the_clean_prompt_over_the_summary(self):
        self.assertEqual(magent.peek(MAGENT_HISTORY), ("/Users/me/dev/app", "fix the flaky test"))

    def test_peek_falls_back_to_the_summary_title(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "abc")
            os.makedirs(folder)
            with open(os.path.join(folder, "summary.json"), "w", encoding="utf-8") as fh:
                json.dump({"info": {"cwd": "/tmp/x"}, "session_summary": "from summary"}, fh)
            history = os.path.join(folder, "chat_history.jsonl")
            open(history, "w", encoding="utf-8").close()
            self.assertEqual(magent.peek(history), ("/tmp/x", "from summary"))

    def test_unreadable_summary_is_tolerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(tmp, "abc")
            os.makedirs(folder)
            with open(os.path.join(folder, "summary.json"), "w", encoding="utf-8") as fh:
                fh.write("{not json")
            history = os.path.join(folder, "chat_history.jsonl")
            with open(history, "w", encoding="utf-8") as fh:
                fh.write('{"type": "user", "prompt_index": 0, "content": "hi"}\n')
            data = magent.read(history)
            self.assertEqual(data["source"]["cwd"], ".")
            self.assertEqual(data["messages"][0]["text"], "hi")

    def test_peek_without_summary_or_prompt_history(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = os.path.join(tmp, "chat_history.jsonl")
            open(history, "w", encoding="utf-8").close()
            self.assertEqual(magent.peek(history), ("", ""))

    def test_reader_returns_none_without_user_or_assistant_turns(self):
        with tempfile.TemporaryDirectory() as tmp:
            history = os.path.join(tmp, "chat_history.jsonl")
            with open(history, "w", encoding="utf-8") as fh:
                fh.write('{"type": "system", "content": "only a prompt"}\n')
            self.assertIsNone(magent.read(history))


if __name__ == "__main__":
    unittest.main()
