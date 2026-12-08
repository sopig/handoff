import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff.model import clean, clip, text_of, trim  # noqa: E402


def message(text, ts=1000, reasoning="", tools=None):
    return {"role": "user", "text": text, "reasoning": reasoning, "tools": tools or [], "ts": ts}


class TrimTest(unittest.TestCase):
    def setUp(self):
        self.messages = [message("one", 1000), message("two", 2000), message("three", 3000)]

    def test_no_window_keeps_everything(self):
        self.assertEqual([m["text"] for m in trim(self.messages)], ["one", "two", "three"])

    def test_compaction_boundary_filters_by_timestamp(self):
        kept = trim(self.messages, compacted_at=1500)
        self.assertEqual([m["text"] for m in kept], ["two", "three"])

    def test_message_cap_keeps_the_newest(self):
        kept = trim(self.messages, max_messages=2)
        self.assertEqual([m["text"] for m in kept], ["two", "three"])

    def test_reasoning_is_stripped_unless_requested(self):
        messages = [message("x", 1, reasoning="why")]
        self.assertEqual(trim(messages)[0]["reasoning"], "")
        self.assertEqual(trim(messages, with_reasoning=True)[0]["reasoning"], "why")

    def test_reasoning_only_messages_are_dropped_with_the_trace(self):
        messages = [message("keep", 1), message("", 2, reasoning="thinking only")]
        self.assertEqual([m["text"] for m in trim(messages)], ["keep"])
        self.assertEqual(len(trim(messages, with_reasoning=True)), 2)


class TextTest(unittest.TestCase):
    def test_clip(self):
        self.assertEqual(clip("abcdef", 4), "abcd…")
        self.assertEqual(clip("abc", 0), "abc")

    def test_clean_removes_system_reminders(self):
        self.assertEqual(clean("<system-reminder>x</system-reminder>hello"), "hello")

    def test_clean_drops_injected_rule_blocks(self):
        self.assertEqual(clean("<user_info>rules</user_info>"), "")
        self.assertEqual(clean("<rules>rules</rules>"), "")

    def test_text_of_handles_blocks(self):
        blocks = [
            {"type": "text", "text": "a"},
            {"type": "thinking", "thinking": "b"},
            {"type": "input_text", "text": "c"},
        ]
        self.assertEqual(text_of(blocks), "a\nc")
        self.assertEqual(text_of("plain"), "plain")


if __name__ == "__main__":
    unittest.main()
