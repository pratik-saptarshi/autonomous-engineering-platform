from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gh_activity.cli import build_parser  # noqa: E402


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = build_parser()

    def test_account_accepts_privacy_hostname_and_theme(self):
        args = self.parser.parse_args(
            [
                "account",
                "--hostname",
                "ghe.example.com",
                "--exclude-private",
                "--anonymize",
                "--theme",
                "embed",
            ]
        )
        self.assertEqual(args.hostname, "ghe.example.com")
        self.assertTrue(args.exclude_private)
        self.assertTrue(args.anonymize)
        self.assertEqual(args.theme, "embed")

    def test_repo_accepts_anonymize_and_legacy_theme_alias(self):
        args = self.parser.parse_args(
            ["repo", "octo/widget", "--anonymize", "--theme", "t3"]
        )
        self.assertTrue(args.anonymize)
        self.assertEqual(args.theme, "t3")
        self.assertFalse(hasattr(args, "exclude_private"))

    def test_report_accepts_embed_and_legacy_alias(self):
        args = self.parser.parse_args(
            ["report", "--also-embed", "--also-t3", "--exclude-private"]
        )
        self.assertTrue(args.also_embed)
        self.assertTrue(args.also_t3)
        self.assertTrue(args.exclude_private)

    def test_render_accepts_anonymize(self):
        args = self.parser.parse_args(["render", "a.json", "--anonymize"])
        self.assertTrue(args.anonymize)


if __name__ == "__main__":
    unittest.main()
