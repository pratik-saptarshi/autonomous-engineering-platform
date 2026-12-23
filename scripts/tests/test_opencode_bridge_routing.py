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


ABANDONMENT_HEADING = "## Fail-Fast Route Abandonment"


def abandonment_section():
    lines = SKILL.read_text(encoding="utf-8").splitlines()
    start = next(
        i for i, line in enumerate(lines) if line.startswith(ABANDONMENT_HEADING)
    )
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return "\n".join(lines[start:end])


def normalized(text):
    return re.sub(r"\s+", " ", text).strip().lower()


class AbandonmentPrecedenceTest(unittest.TestCase):
    """R1-R6: the harness diagnostic precedes abandonment (owner decision 2026-12-23).

    The 2026-12-20 Unavailable-Model Diagnostic rule wins over the older
    fail-fast abandonment rule for harness failures: diagnose and repair the
    harness, re-run the failed seat once, and abandon only on a healthy
    harness. Quota/billing gates and the no-polling rule are unchanged.
    """

    def setUp(self):
        self.section = abandonment_section()
        self.text = normalized(self.section)

    def assertSectionRegex(self, pattern):
        self.assertRegex(
            self.text, pattern, f"abandonment section does not match {pattern!r}"
        )

    def test_r1_harness_diagnostic_runs_first(self):
        # R1: a down service/route or a silent/failed seat gets the harness
        # diagnostic FIRST.
        self.assertSectionRegex(r"harness diagnostic.{0,160}first")
        self.assertIn("down service", self.text)
        self.assertIn("silent", self.text)
        self.assertIn("failed seat", self.text)

    def test_r2_unhealthy_harness_is_repaired_then_one_rerun(self):
        # R2: harness_unhealthy -> repair via the Bring-Up Ladder, re-run that
        # seat exactly once, record both attempts.
        self.assertIn("harness_unhealthy", self.text)
        self.assertIn("bring-up ladder", self.text)
        self.assertSectionRegex(r"re-?run.{0,80}exactly once")
        self.assertIn("both attempts", self.text)

    def test_r3_abandon_on_healthy_harness(self):
        # R3: abandon (main agent fills the seat, NO-SHOW recorded) when the
        # failure occurs on a healthy harness, including a failed re-run.
        self.assertSectionRegex(
            r"healthy harness.{0,240}(abandon|fill)|(abandon|fill).{0,240}healthy harness"
        )
        self.assertIn("main agent fills the seat", self.text)
        self.assertIn("no-show", self.text)
        self.assertSectionRegex(r"(including a failed re-?run|re-?run.{0,80}fails)")

    def test_r4_unrestorable_harness_is_a_harness_noshow(self):
        # R4: ladder cannot restore -> no further attempts or polling, seat
        # filled locally, harness NO-SHOW recorded, never a model verdict.
        self.assertSectionRegex(r"(cannot|can't|could not) restore")
        self.assertSectionRegex(r"no (further|more) attempts")
        self.assertSectionRegex(r"seat locally")
        self.assertSectionRegex(r"harness no-show")
        self.assertSectionRegex(r"never.{0,80}model verdict")

    def test_r5_unchanged_guards_survive(self):
        # R5: quota/billing gates are never retried around; no polling or
        # scheduled re-checks; resumption needs a fresh explicit instruction.
        self.assertSectionRegex(r"(quota|billing)")
        self.assertSectionRegex(r"never retried around")
        self.assertSectionRegex(r"(do not poll|no polling)")
        self.assertSectionRegex(r"schedule (future )?(re-?checks|retries)")
        self.assertSectionRegex(r"fresh explicit instruction naming it")

    def test_r6_supersession_is_named_and_origin_kept(self):
        # R6: name what is superseded (the 2026-12-12 lane rule) for harness
        # failures only, and keep the 2026-12-12 origin note.
        self.assertIn("supersedes", self.text)
        self.assertSectionRegex(r"supersedes.{0,160}2026-12-12")
        self.assertSectionRegex(r"harness failures only")
        self.assertIn("hackerrank orchestrate lane", self.text)
        self.assertIn("origin:", self.text)


class AbandonBulletRegressionTest(unittest.TestCase):
    """R7: a single failure is not enough to abandon a seat route.

    Regression (PR #311 follow-up): the 2026-12-23 rewrite dropped
    "repeatedly", so one gate failure on a healthy harness abandoned the
    route. Abandonment keeps the repeated-failure threshold (activation
    failures, silent completions with no assistant text) and still covers
    the one failed re-run after a harness repair.
    """

    def setUp(self):
        self.text = normalized(abandonment_section())

    def test_abandon_bullet_keeps_repeatedly_and_covers_failed_rerun(self):
        self.assertRegex(
            self.text,
            r"\*\*abandon\*\*.{0,400}repeatedly fails its gate",
            "the Abandon bullet must require a repeated gate failure",
        )
        self.assertRegex(
            self.text,
            r"repeatedly fails its gate.{0,160}activation failures.{0,160}"
            r"silent completions with no assistant text",
        )
        self.assertRegex(
            self.text,
            r"(including a failed re-?run|re-?run.{0,100}fails)",
            "the Abandon bullet must still cover the failed re-run",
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
