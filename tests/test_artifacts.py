import argparse
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff import artifacts  # noqa: E402


def session_data(path):
    return {
        "source": {
            "agent": "claude",
            "id": "abc123",
            "path": path,
            "cwd": "/tmp/app",
            "title": "demo",
            "model": "m",
            "created": 1000,
            "updated": 2000,
            "compacted_at": None,
            "failures": [],
            "warnings": [],
        },
        "messages": [
            {"role": "user", "text": "hello", "reasoning": "", "tools": [], "ts": 1000},
            {
                "role": "assistant",
                "text": "hi",
                "reasoning": "",
                "tools": [{"name": "Read", "input": "{}", "output": "body", "error": ""}],
                "ts": 2000,
            },
        ],
    }


def args(**overrides):
    base = {
        "out": None,
        "format": "md",
        "redact": False,
        "with_tool_results": True,
        "force": True,
        "no_archive": False,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


class ArtifactsTest(unittest.TestCase):
    def setUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.source = os.path.join(self.tmp.name, "abc123.jsonl")
        with open(self.source, "w", encoding="utf-8") as fh:
            fh.write('{"raw": true}\n')
        self.data = session_data(self.source)
        patcher = mock.patch.object(artifacts, "out_dir", lambda: self.tmp.name)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_export_markdown_is_complete(self):
        path = artifacts.cmd_export(self.data, args(out=os.path.join(self.tmp.name, "x.md")))
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn("hello", body)
        self.assertIn("body", body)  # tool output survives a full export

    def test_export_jsonl_writes_one_record_per_message(self):
        path = artifacts.cmd_export(
            self.data, args(out=os.path.join(self.tmp.name, "x.jsonl"), format="jsonl")
        )
        with open(path, encoding="utf-8") as fh:
            records = [json.loads(line) for line in fh if line.strip()]
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["agent"], "claude")

    def test_export_raw_copies_the_source(self):
        path = artifacts.cmd_export(
            self.data, args(out=os.path.join(self.tmp.name, "x.raw"), format="raw")
        )
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), '{"raw": true}\n')

    def test_archive_writes_transcript_raw_and_manifest(self):
        dest = artifacts.cmd_archive(self.data, None)
        self.assertTrue(os.path.exists(os.path.join(dest, "transcript.md")))
        raw = os.path.join(dest, "raw.jsonl")
        self.assertTrue(os.path.exists(raw))
        with open(os.path.join(dest, "manifest.json"), encoding="utf-8") as fh:
            manifest = json.load(fh)
        with open(raw, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        self.assertEqual(manifest["raw_sha256"], digest)
        self.assertEqual(manifest["session"], "abc123")
        self.assertEqual(oct(os.stat(raw).st_mode & 0o777), "0o600")

    def test_rm_refuses_without_force(self):
        with self.assertRaises(SystemExit):
            artifacts.cmd_rm(self.data, args(force=False))
        self.assertTrue(os.path.exists(self.source))

    def test_rm_archives_first_then_deletes(self):
        artifacts.cmd_rm(self.data, args())
        self.assertFalse(os.path.exists(self.source))
        self.assertTrue(
            os.path.exists(
                os.path.join(self.tmp.name, "archive", "claude", "abc123", "manifest.json")
            )
        )

    def test_rm_can_skip_the_archive(self):
        artifacts.cmd_rm(self.data, args(no_archive=True))
        self.assertFalse(os.path.exists(self.source))
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "archive")))

    def test_resume_runs_the_adapter_command(self):
        with mock.patch.object(artifacts.os, "execvp") as execvp:
            artifacts.cmd_resume(self.data)
        argv = execvp.call_args[0]
        self.assertEqual(argv[0], "claude")
        self.assertIn(self.source, argv[1])


if __name__ == "__main__":
    unittest.main()
