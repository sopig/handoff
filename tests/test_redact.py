import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from handoff.redact import redact  # noqa: E402


class RedactionTest(unittest.TestCase):
    def test_known_credential_shapes(self):
        cases = [
            ("export KEY=sk-proj-abcdefghijklmnopqrstuvwxyz123456", "sk-proj"),
            ("token = ghp_abcdefghijklmnopqrstuvwxyz0123456789", "ghp_"),
            ("AKIAIOSFODNN7EXAMPLE", "AKIA"),
            ("password: hunter2hunter2hunter2", "hunter2"),
            ("Authorization: Bearer abcdefghijklmnopqrstuvwxyz", "abcdefghijklmnopqrstuvwxyz"),
            (
                "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFU",
                "eyJhbGci",
            ),
        ]
        for raw, secret in cases:
            stats = {"hits": 0}
            out = redact(raw, stats)
            self.assertNotIn(secret, out, f"{secret} survived redaction")
            self.assertGreaterEqual(stats["hits"], 1)

    def test_clean_text_is_untouched(self):
        stats = {"hits": 0}
        self.assertEqual(redact("cargo test --lib", stats), "cargo test --lib")
        self.assertEqual(stats["hits"], 0)

    def test_hits_accumulate(self):
        stats = {"hits": 0}
        redact("sk-proj-abcdefghijklmnopqrstuvwxyz123456", stats)
        redact("ghp_abcdefghijklmnopqrstuvwxyz0123456789", stats)
        self.assertEqual(stats["hits"], 2)


if __name__ == "__main__":
    unittest.main()
