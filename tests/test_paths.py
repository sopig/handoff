import os
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff import paths  # noqa: E402


class TempHomeTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.TemporaryDirectory()
        self.addCleanup(self.home.cleanup)
        env = mock.patch.dict(os.environ, {"HOME": self.home.name})
        env.start()
        self.addCleanup(env.stop)

    def test_out_dir_is_private(self):
        created = paths.out_dir()
        self.assertEqual(created, os.path.join(self.home.name, ".handoff"))
        self.assertEqual(oct(os.stat(created).st_mode & 0o777), "0o700")

    def test_write_private_sets_0600(self):
        target = os.path.join(self.home.name, "file.txt")
        paths.write_private(target, "secret")
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "secret")
        self.assertEqual(oct(os.stat(target).st_mode & 0o777), "0o600")

    def test_codex_home_follows_the_home_directory(self):
        self.assertEqual(paths.codex_home(), os.path.join(self.home.name, ".codex"))

    def test_codex_state_db_picks_the_highest_version_with_threads(self):
        codex = os.path.join(self.home.name, ".codex")
        os.makedirs(codex)
        for version in (4, 5, 9):
            con = sqlite3.connect(os.path.join(codex, f"state_{version}.sqlite"))
            if version != 9:  # 9 exists but has no threads table
                con.execute("create table threads (id text primary key)")
            con.commit()
            con.close()
        self.assertEqual(paths.codex_state_db(), os.path.join(codex, "state_5.sqlite"))

    def test_codex_state_db_reports_a_missing_install(self):
        with self.assertRaises(SystemExit):
            paths.codex_state_db()

    def test_codex_provider_reads_config(self):
        codex = os.path.join(self.home.name, ".codex")
        os.makedirs(codex)
        with open(os.path.join(codex, "config.toml"), "w", encoding="utf-8") as fh:
            fh.write('model = "x"\nmodel_provider = "internal"\n')
        self.assertEqual(paths.codex_provider(), "internal")

    def test_codex_provider_defaults_to_openai(self):
        self.assertEqual(paths.codex_provider(), "openai")

    def test_opencode_db_path(self):
        self.assertEqual(
            paths.opencode_db(), os.path.join(self.home.name, ".local/share/opencode/opencode.db")
        )


if __name__ == "__main__":
    unittest.main()
