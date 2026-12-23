"""Eval for the Unavailable-Model Diagnostic in opencode-bridge-routing.

PR #311 finding: the section made ``<bridge-kit>/harness_check.py`` mandatory
and claimed bridge dispatches run it automatically, but the repo kit
``tools/openchamber-bridge/`` ships no ``harness_check.py``. When the repo kit
lacks the script, the section must say so, give the manual fallback, and not
claim an unqualified automatic run.
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_ROOT = REPO_ROOT / "skills"
SKILL = SKILLS_ROOT / "opencode-bridge-routing" / "SKILL.md"
REPO_HARNESS_CHECK = REPO_ROOT / "tools" / "openchamber-bridge" / "harness_check.py"

# The qualification: the script (and its automatic trigger) belong to an
# external bridge-kit version, and the repo kit provides neither.
QUALIFICATION = re.compile(
    r"(external bridge[- ]kit|bridge kit).{0,300}?"
    r"(repo copy|repo kit|tools/openchamber-bridge).{0,200}?"
    r"(provides neither|does not provide|doesn't provide|lacks|no harness_check)",
    re.IGNORECASE | re.DOTALL,
)


def harness_mentioning_skills():
    """Every skills/**/SKILL.md that mentions harness_check or the diagnostic."""
    found = []
    for path in sorted(SKILLS_ROOT.rglob("SKILL.md")):
        text = path.read_text(encoding="utf-8")
        if "harness_check" in text or "harness diagnostic" in text.lower():
            found.append((path, text))
    return found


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


class HarnessDiagnosticQualificationTest(unittest.TestCase):
    """Every mention of the diagnostic carries the repo-kit qualification."""

    def test_every_mention_is_qualified_when_repo_kit_lacks_the_script(self):
        if REPO_HARNESS_CHECK.is_file():
            self.skipTest("repo bridge kit provides harness_check.py")
        mentions = harness_mentioning_skills()
        self.assertTrue(
            mentions, "expected at least one skill to mention the harness diagnostic"
        )
        for path, text in mentions:
            rel = path.relative_to(REPO_ROOT).as_posix()
            with self.subTest(skill=rel):
                self.assertRegex(
                    text,
                    QUALIFICATION,
                    f"{rel} mentions harness_check.py without stating that the "
                    "script belongs to an external bridge kit and that the repo "
                    "copy in tools/openchamber-bridge/ does not provide it",
                )
                if path != SKILL:
                    self.assertIn(
                        "opencode-bridge-routing",
                        text,
                        f"{rel} must point to the opencode-bridge-routing "
                        "skill's fallback rather than leave the requirement "
                        "unqualified",
                    )


if __name__ == "__main__":
    unittest.main()
