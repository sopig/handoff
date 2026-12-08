import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff.writers import markdown  # noqa: E402
from handoff.writers.claude import to_claude_jsonl  # noqa: E402
from handoff.writers.codex import build_codex_rollout  # noqa: E402
from handoff.writers.markdown import to_markdown  # noqa: E402
from handoff.writers.opencode import to_opencode  # noqa: E402


def session_data(messages):
    return {
        "source": {
            "agent": "claude",
            "id": "abc",
            "path": "/tmp/x.jsonl",
            "cwd": "/tmp/app",
            "title": "demo",
            "model": "m",
            "created": 1,
            "updated": 2,
            "compacted_at": None,
            "failures": [{"name": "Bash", "error": "boom"}],
            "warnings": [],
        },
        "messages": messages,
    }


MESSAGES = [
    {"role": "user", "text": "one", "reasoning": "", "tools": [], "ts": 1000},
    {
        "role": "assistant",
        "text": "two",
        "reasoning": "think",
        "tools": [{"name": "Read", "input": "{}", "output": "file body", "error": ""}],
        "ts": 2000,
    },
    {"role": "user", "text": "three", "reasoning": "", "tools": [], "ts": 3000},
]


class MarkdownTest(unittest.TestCase):
    def setUp(self):
        self.data = session_data(MESSAGES)

    def test_zero_budget_means_unlimited(self):
        md = to_markdown(self.data, self.data["messages"], 0, "")
        for text in ("one", "two", "three"):
            self.assertIn(text, md)
        self.assertNotIn("omitted for size", md)

    def test_budget_drops_the_oldest(self):
        md = to_markdown(self.data, self.data["messages"], 10, "")
        self.assertIn("omitted for size", md)
        self.assertIn("three", md)
        self.assertNotIn("one", md)

    def test_failures_and_tool_output_are_rendered(self):
        md = to_markdown(self.data, self.data["messages"], 0, "", with_results=True)
        self.assertIn("Steps that failed", md)
        self.assertIn("file body", md)

    def test_lean_mode_hides_tool_output(self):
        md = to_markdown(self.data, self.data["messages"], 0, "")
        self.assertNotIn("file body", md)

    def test_empty_messages_do_not_get_a_heading(self):
        messages = [
            dict(MESSAGES[0]),
            {"role": "assistant", "text": "", "reasoning": "", "tools": [], "ts": 2000},
        ]
        md = to_markdown(session_data(messages), messages, 0, "")
        self.assertEqual(md.count("### Assistant"), 0)

    def test_summary_block_is_present(self):
        md = to_markdown(session_data(MESSAGES), MESSAGES, 0, "")
        self.assertIn("## At a glance", md)
        self.assertIn("Tool calls: 1", md)

    def test_tool_output_is_clipped_for_bounded_budgets(self):
        long_output = "x" * 10000
        messages = [
            dict(MESSAGES[0]),
            tool_message("Read", {"file_path": "/a.swift"}, output=long_output),
        ]
        bounded = to_markdown(session_data(messages), messages, 120000, "", with_results=True)
        unlimited = to_markdown(session_data(messages), messages, 0, "", with_results=True)
        self.assertLess(bounded.count("x"), long_output.count("x"))
        self.assertIn(long_output, unlimited)

    def test_header_states_the_source(self):
        md = to_markdown(self.data, self.data["messages"], 0, "")
        self.assertIn("`/tmp/app`", md)
        self.assertIn("inert history", md)


def tool_message(name, payload, output=""):
    return {
        "role": "assistant",
        "text": "",
        "reasoning": "",
        "tools": [{"name": name, "input": json.dumps(payload), "output": output, "error": ""}],
        "ts": 2000,
    }


class SummaryTest(unittest.TestCase):
    def test_files_touched_reads_paths_and_dedupes(self):
        messages = [
            tool_message("Read", {"file_path": "/a.swift"}),
            tool_message("Edit", {"file_path": "/a.swift", "old_string": "x"}),
            tool_message("Write", {"path": "/b.swift"}),
        ]
        self.assertEqual(markdown.files_touched(messages), ["/a.swift", "/b.swift"])

    def test_files_touched_falls_back_to_regex(self):
        broken = {
            "role": "assistant",
            "text": "",
            "reasoning": "",
            "ts": 1,
            "tools": [
                {"name": "Read", "input": '{"file_path": "/c.swift"', "output": "", "error": ""}
            ],
        }
        self.assertEqual(markdown.files_touched([broken]), ["/c.swift"])

    def test_files_touched_is_capped(self):
        messages = [tool_message("Read", {"file_path": f"/f{i}.swift"}) for i in range(20)]
        self.assertEqual(len(markdown.files_touched(messages)), 15)

    def test_recent_commands_only_counts_shell_tools(self):
        messages = [
            tool_message("Bash", {"command": "cargo test"}),
            tool_message("Read", {"file_path": "/a.swift"}),
            tool_message("run_terminal_command", {"command": "pytest   -q"}),
        ]
        self.assertEqual(markdown.recent_commands(messages), ["cargo test", "pytest -q"])

    def test_recent_commands_keeps_the_last_five(self):
        messages = [tool_message("Bash", {"command": f"cmd{i}"}) for i in range(8)]
        self.assertEqual(
            markdown.recent_commands(messages), ["cmd3", "cmd4", "cmd5", "cmd6", "cmd7"]
        )

    def test_summary_reports_counts_request_files_and_commands(self):
        messages = [
            {"role": "user", "text": "fix the reorder bug", "reasoning": "", "tools": [], "ts": 1},
            tool_message("Bash", {"command": "swift build"}, output="ok"),
        ]
        lines = markdown.summary_lines(session_data(messages), messages)
        body = "\n".join(lines)
        self.assertIn("Messages: 2 (1 user, 1 assistant)", body)
        self.assertIn("Tool calls: 1", body)
        self.assertIn("Last request: fix the reorder bug", body)
        self.assertIn("`swift build`", body)


class ClaudeWriterTest(unittest.TestCase):
    def test_records_chain_and_carry_a_new_session_id(self):
        sid, body = to_claude_jsonl(session_data(MESSAGES), MESSAGES)
        records = [json.loads(line) for line in body.splitlines()]
        self.assertTrue(all(r["sessionId"] == sid for r in records))
        for previous, current in zip(records, records[1:]):
            self.assertEqual(current["parentUuid"], previous["uuid"])
        self.assertEqual(records[0]["type"], "user")

    def test_tool_calls_become_text_so_no_turn_ends_unanswered(self):
        _, body = to_claude_jsonl(session_data(MESSAGES), MESSAGES)
        blocks = [b for line in body.splitlines() for b in json.loads(line)["message"]["content"]]
        self.assertFalse(any(b["type"] == "tool_use" for b in blocks))


class OpenCodeWriterTest(unittest.TestCase):
    def setUp(self):
        self.payload = to_opencode(session_data(MESSAGES), None, MESSAGES)

    def test_every_part_carries_time(self):
        for message in self.payload["messages"]:
            for part in message["parts"]:
                self.assertIn("time", part)
                self.assertIn("start", part["time"])
                self.assertIn("end", part["time"])

    def test_assistant_messages_carry_parent_ids(self):
        for message in self.payload["messages"]:
            if message["info"]["role"] == "assistant":
                self.assertIn("parentID", message["info"])

    def test_title_comes_from_the_source(self):
        self.assertEqual(self.payload["info"]["title"], "demo")


class CodexWriterTest(unittest.TestCase):
    def setUp(self):
        self.data = session_data(MESSAGES)

    def test_record_order_and_projection_events(self):
        lines = build_codex_rollout(self.data, MESSAGES, "sid-1", 1796700000)
        kinds = [(line["type"], (line["payload"] or {}).get("type")) for line in lines]
        self.assertEqual(kinds[0], ("session_meta", None))
        self.assertEqual(kinds[1], ("event_msg", "task_started"))
        self.assertEqual(kinds[-1], ("event_msg", "task_complete"))
        completed = [
            line for line in lines if (line["payload"] or {}).get("type") == "item_completed"
        ]
        self.assertEqual(
            [c["payload"]["item"]["type"] for c in completed],
            ["UserMessage", "AgentMessage", "UserMessage"],
        )

    def test_leading_assistant_gets_a_synthetic_user_turn(self):
        messages = [
            {
                "role": "assistant",
                "text": "already working",
                "reasoning": "",
                "tools": [],
                "ts": 1000,
            }
        ]
        lines = build_codex_rollout(self.data, messages, "sid-2", 1796700000)
        items = [
            line["payload"]["item"]["type"]
            for line in lines
            if (line["payload"] or {}).get("type") == "item_completed"
        ]
        self.assertEqual(items[0], "UserMessage")

    def test_tool_output_is_optional(self):
        messages = [
            {
                "role": "user",
                "text": "go",
                "reasoning": "",
                "tools": [{"name": "Bash", "input": "ls", "output": "file.txt", "error": ""}],
                "ts": 1000,
            }
        ]
        lean = build_codex_rollout(self.data, messages, "sid-3", 1796700000)
        rich = build_codex_rollout(self.data, messages, "sid-4", 1796700000, with_results=True)
        self.assertNotIn("file.txt", json.dumps(lean))
        self.assertIn("file.txt", json.dumps(rich))


if __name__ == "__main__":
    unittest.main()
