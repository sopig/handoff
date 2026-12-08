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


def transfer_args(**overrides):
    base = {
        "model": None,
        "import_now": False,
        "max_messages": 0,
        "max_chars": 120000,
        "with_tool_results": None,
        "with_reasoning": False,
        "compacted_at": None,
        "no_redact": True,
        "out": None,
    }
    base.update(overrides)
    return argparse.Namespace(**base)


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
        for redirect in (contextlib.redirect_stdout, contextlib.redirect_stderr):
            quiet = redirect(io.StringIO())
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


class TransferTest(ArtifactsTest):
    def test_to_opencode_writes_import_json(self):
        payload = {"info": {"id": "ses_1"}, "messages": [{}, {}]}
        with mock.patch.object(artifacts, "to_opencode", lambda *_args, **_kwargs: payload):
            path = artifacts.transfer(self.data, "opencode", transfer_args())
        self.assertTrue(path.endswith(".json"))
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["messages"], [{}, {}])

    def test_to_claude_writes_a_native_transcript(self):
        path = artifacts.transfer(self.data, "claude", transfer_args())
        self.assertTrue(path.endswith(".jsonl"))
        with open(path, encoding="utf-8") as fh:
            first = json.loads(fh.readline())
        self.assertEqual(first["type"], "user")

    def test_to_codex_reports_the_resume_command(self):
        out = io.StringIO()
        with (
            mock.patch.object(
                artifacts,
                "to_codex",
                lambda *_args, **_kwargs: ("sid-1", "/tmp/r.jsonl", "/tmp/db"),
            ),
            contextlib.redirect_stdout(out),
        ):
            path = artifacts.transfer(self.data, "codex", transfer_args())
        self.assertEqual(path, "/tmp/r.jsonl")
        self.assertIn("codex resume sid-1", out.getvalue())

    def test_to_markdown_target_writes_a_handoff(self):
        path = artifacts.transfer(self.data, "magent", transfer_args())
        self.assertTrue(path.endswith(".md"))
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        self.assertIn("# Handoff from claude", body)
        self.assertIn("## At a glance", body)
        # A Markdown handoff carries tool output by default: it is the substance.
        self.assertIn("body", body)

    def test_native_targets_stay_lean_by_default(self):
        path = artifacts.transfer(self.data, "claude", transfer_args())
        with open(path, encoding="utf-8") as fh:
            self.assertNotIn("body", fh.read())

    def test_native_targets_accept_tool_output_on_request(self):
        path = artifacts.transfer(self.data, "claude", transfer_args(with_tool_results=True))
        with open(path, encoding="utf-8") as fh:
            self.assertIn("body", fh.read())

    def test_secrets_are_redacted_by_default(self):
        self.data["messages"][0]["text"] = "key sk-proj-abcdefghijklmnopqrstuvwxyz123456"
        path = artifacts.transfer(self.data, "magent", transfer_args(no_redact=False))
        with open(path, encoding="utf-8") as fh:
            body = fh.read()
        self.assertNotIn("sk-proj", body)
        self.assertIn("[redacted:", body)


if __name__ == "__main__":
    unittest.main()
