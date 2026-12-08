import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff import stores  # noqa: E402


def fake_adapter(root, name="claude", cwd="/tmp/project"):
    class Adapter:
        NAME = name
        GLOB = os.path.join(root, "*.jsonl")
        PATH_MARKER = root

        @staticmethod
        def session_id(path):
            return os.path.basename(path)[:-6]

        @staticmethod
        def peek(path):
            return cwd, f"title of {os.path.basename(path)}"

        @staticmethod
        def read(ref):
            return {"source": {"agent": name, "id": ref}, "messages": [{"text": "x"}]}

        @staticmethod
        def list_rows():
            return []

    return Adapter


class DiscoverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        for name in ("a1.jsonl", "b2.jsonl", "aa1.jsonl", "aa2.jsonl"):
            with open(os.path.join(self.root, name), "w", encoding="utf-8") as fh:
                fh.write("{}\n")
        self.adapter = fake_adapter(self.root)
        self.patches = [
            mock.patch.dict(stores.ADAPTERS, {"claude": self.adapter}),
            mock.patch.object(stores, "AGENTS", ("claude",)),
            mock.patch.object(stores, "FILE_ADAPTERS", ("claude",)),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in self.patches:
            patch.stop()
        self.tmp.cleanup()

    def test_discovers_files_with_ids_cwd_and_title(self):
        rows = stores.discover("claude", None, everything=True)
        self.assertEqual(sorted(r["id"] for r in rows), ["a1", "aa1", "aa2", "b2"])
        self.assertEqual(rows[0]["cwd"], "/tmp/project")
        self.assertTrue(rows[0]["title"].startswith("title of"))

    def test_cwd_filter_applies_only_when_requested(self):
        self.assertEqual(len(stores.discover("claude", "/tmp/project", everything=False)), 4)
        self.assertEqual(stores.discover("claude", "/elsewhere", everything=False), [])
        self.assertEqual(len(stores.discover("claude", "/elsewhere", everything=True)), 4)

    def test_store_files_lists_transcripts(self):
        self.assertEqual(len(stores.store_files("claude")), 4)
        self.assertEqual(stores.store_files("codex"), [])

    def test_load_resolves_an_id_prefix(self):
        data = stores.load("claude:a1", "/tmp/project")
        self.assertEqual(data["messages"][0]["text"], "x")

    def test_load_rejects_unknown_agents(self):
        with self.assertRaises(SystemExit):
            stores.load("nope:1", "/tmp/project")

    def test_load_rejects_ambiguous_prefixes(self):
        with self.assertRaises(SystemExit):
            stores.load("claude:aa", "/tmp/project")

    def test_load_reports_a_missing_session(self):
        with self.assertRaises(SystemExit):
            stores.load("claude:zzz", "/tmp/project")

    def test_load_accepts_an_explicit_path(self):
        path = os.path.join(self.root, "a1.jsonl")
        data = stores.load(f"claude:{path}", "/tmp/project")
        self.assertEqual(data["source"]["agent"], "claude")


if __name__ == "__main__":
    unittest.main()
