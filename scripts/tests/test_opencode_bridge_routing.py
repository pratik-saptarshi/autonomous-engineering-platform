"""Eval for the Unavailable-Model Diagnostic in opencode-bridge-routing.

PR #311 finding: the section made ``<bridge-kit>/harness_check.py`` mandatory
and claimed bridge dispatches run it automatically, but the repo kit
``tools/openchamber-bridge/`` ships no ``harness_check.py``. When the repo kit
lacks the script, the section must say so, give the manual fallback, and not
claim an unqualified automatic run.
"""

import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL = REPO_ROOT / "skills" / "opencode-bridge-routing" / "SKILL.md"
REPO_HARNESS_CHECK = REPO_ROOT / "tools" / "openchamber-bridge" / "harness_check.py"


def diagnostic_section():
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    start = next(
        i
        for i, line in enumerate(lines)
        if line.startswith("## Unavailable-Model Diagnostic")
    )
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return "\n".join(lines[start:end])


class BridgeDiagnosticFallbackTest(unittest.TestCase):
    def test_repo_kit_absence_is_stated_with_manual_fallback(self):
        if REPO_HARNESS_CHECK.is_file():
            self.skipTest("repo bridge kit provides harness_check.py")
        section = diagnostic_section()
        lower = section.lower()
        self.assertIn("harness_check.py", section)
        self.assertIn("tools/openchamber-bridge", section)
        self.assertRegex(lower, r"does not provide|provides neither")
        self.assertRegex(lower, r"check harness health manually")
        self.assertRegex(lower, r"service (is )?answering")
        self.assertIn("catalog", lower)
        self.assertIn("/health", lower)
        self.assertRegex(
            lower,
            r"do not record a model as unavailable unless|"
            r"never record a model as unavailable unless",
        )
        self.assertNotRegex(
            lower, r"dispatches run (step 1|the diagnostic|it) automatically"
        )

    def test_triggers_and_classification_are_kept(self):
        section = diagnostic_section()
        for marker in (
            "provider.no-route",
            "prompt failure",
            "no assistant text",
            "harness_unhealthy",
            "provider_side_likely",
            "catalog_missing",
            "NO-SHOW",
        ):
            with self.subTest(marker=marker):
                self.assertIn(marker, section)
        self.assertRegex(
            section,
            r"(?i)never record a model as unavailable on evidence gathered "
            r"while the harness was unhealthy",
        )


if __name__ == "__main__":
    unittest.main()
