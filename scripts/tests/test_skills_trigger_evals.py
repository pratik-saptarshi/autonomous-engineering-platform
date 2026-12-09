"""Tests for scripts/check_skills_trigger_evals.py.

unittest.TestCase style only: CI runs
``python3 -m unittest discover -s scripts/tests``.

Each test builds a temp skills tree (README attribution rows plus
SKILL.md frontmatter) and a temp fixtures directory, then drives the
checker CLI via subprocess, exactly as the CI job (skills-routing-check)
exercises it.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_SCRIPT = REPO_ROOT / "scripts" / "check_skills_trigger_evals.py"

README = """\
| Skill | Source | License | Notes |
| --- | --- | --- | --- |
| alpha | pratik-saptarshi/paperthin | MIT | Vendored verbatim (7d5dc62) |
| beta | pratik-saptarshi/paperthin | MIT | Vendored verbatim (7d5dc62) |
| gamma | Authored locally | MIT | |
"""

MODEL_SKILL = """\
---
name: {name}
description: "A model-invoked test skill."
---

# {name}
"""

USER_SKILL = """\
---
name: {name}
description: "A user-invoked test skill."
disable-model-invocation: true
---

# {name}
"""


def fixture(skill, invocation, positives, negatives):
    return {
        "skill": skill,
        "invocation": invocation,
        "should_trigger": [
            {"request": r, "reason": "fits the description"} for r in positives
        ],
        "should_not_trigger": [
            {"request": r, "better_fit": bf, "reason": "belongs elsewhere"}
            for r, bf in negatives
        ],
    }


class TriggerEvalTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = Path(self._tmp.name)
        self.root = base / "skills"
        self.fixtures = base / "fixtures"
        self.root.mkdir()
        self.fixtures.mkdir()
        (self.root / "README.md").write_text(README)
        for name, body in (("alpha", MODEL_SKILL), ("beta", USER_SKILL),
                           ("gamma", MODEL_SKILL)):
            skill_dir = self.root / name
            skill_dir.mkdir()
            (skill_dir / "SKILL.md").write_text(body.format(name=name))
        self.write_fixture("alpha", fixture(
            "alpha", "model",
            ["Do the alpha thing now.", "Alpha, please."],
            [("Do the beta thing now.",
              "out of scope: user-invoked only; beta must be named")]))
        self.write_fixture("beta", fixture(
            "beta", "user",
            ["Run beta on this.", "/beta this."],
            [("Do the beta thing now.", "out of scope: user-invoked only")]))

    def write_fixture(self, name, data):
        (self.fixtures / f"{name}.json").write_text(json.dumps(data, indent=2))

    def run_checker(self):
        return subprocess.run(
            [sys.executable, str(REAL_SCRIPT), "--root", str(self.root),
             "--fixtures", str(self.fixtures)],
            capture_output=True, text=True)

    def test_valid_set_passes(self):
        result = self.run_checker()
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertIn("2 paperthin trigger-eval fixtures valid", result.stdout)

    def test_missing_fixture_fails(self):
        (self.fixtures / "beta.json").unlink()
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("beta: paperthin skill has no trigger-eval fixture",
                      result.stdout)

    def test_extra_fixture_fails(self):
        self.write_fixture("gamma", fixture(
            "gamma", "model", ["Gamma one.", "Gamma two."],
            [("Nope.", "alpha")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("outside the paperthin set", result.stdout)

    def test_invocation_mismatch_fails(self):
        self.write_fixture("beta", fixture(
            "beta", "model",
            ["Run beta on this.", "/beta this."],
            [("Do the beta thing now.", "out of scope: user-invoked only")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not match SKILL.md frontmatter class 'user'",
                      result.stdout)

    def test_skill_field_must_match_filename(self):
        data = fixture("alpha", "model", ["One.", "Two."], [("No.", "beta")])
        data["skill"] = "beta"
        self.write_fixture("alpha", data)
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("must match the fixture filename", result.stdout)

    def test_unknown_better_fit_fails(self):
        self.write_fixture("alpha", fixture(
            "alpha", "model",
            ["Do the alpha thing now.", "Alpha, please."],
            [("Something else.", "no-such-skill")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("names no skill in the tree", result.stdout)

    def test_ambiguous_positive_fails(self):
        self.write_fixture("beta", fixture(
            "beta", "user",
            ["Do the alpha thing now.", "/beta this."],
            [("Other.", "alpha")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("ambiguous positive", result.stdout)

    def test_cross_skill_collision_without_handoff_fails(self):
        # alpha says "Do the beta thing now." should not trigger alpha and
        # names beta -- a deliberate handoff, valid. Flip better_fit away
        # from beta while beta claims the request as a positive: collision.
        self.write_fixture("beta", fixture(
            "beta", "user",
            ["Do the beta thing now.", "/beta this."],
            [("Other.", "alpha")]))
        self.write_fixture("alpha", fixture(
            "alpha", "model",
            ["Do the alpha thing now.", "Alpha, please."],
            [("Do the beta thing now.", "out of scope: not alpha")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("cross-skill collision", result.stdout)

    def test_duplicate_request_within_fixture_fails(self):
        self.write_fixture("alpha", fixture(
            "alpha", "model",
            ["Same request.", "same request."],
            [("No.", "out of scope: user-invoked only")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("duplicate should_trigger request", result.stdout)

    def test_same_skill_contradictory_labels_fails(self):
        # The same request cannot be both this skill's positive and its
        # negative. Naming the owning skill in better_fit must not launder
        # the contradiction into a "handoff" to itself.
        self.write_fixture("alpha", fixture(
            "alpha", "model",
            ["Same request.", "Alpha, please."],
            [("Same request.", "alpha")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("contradictory labels", result.stdout)

    def test_handoff_to_user_invoked_skill_requires_named_request(self):
        # An unnamed request that belongs to a user-invoked skill must be
        # marked out of scope: the skill must never self-fire, so claiming
        # it "should fire instead" is a contradiction with its SKILL.md.
        self.write_fixture("alpha", fixture(
            "alpha", "model",
            ["Do the alpha thing now.", "Alpha, please."],
            [("Do the sibling thing now.", "beta")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("must not self-fire", result.stdout)

    def test_named_handoff_to_user_invoked_skill_passes(self):
        # Named by the human, the handoff is legitimate: beta is the better
        # fit and the request satisfies its invocation class.
        self.write_fixture("alpha", fixture(
            "alpha", "model",
            ["Do the alpha thing now.", "Alpha, please."],
            [("Beta: do the beta thing now.", "beta")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 0, result.stdout)

    def test_user_invoked_positive_must_name_skill(self):
        # The model/user split has to hold in the request text, not only in
        # the invocation field: a positive for a user-invoked skill the
        # human never names would teach the model to self-fire it.
        self.write_fixture("beta", fixture(
            "beta", "user",
            ["Do the job now.", "/beta this."],
            [("Something unrelated entirely.",
              "out of scope: user-invoked only")]))
        result = self.run_checker()
        self.assertEqual(result.returncode, 1)
        self.assertIn("does not name it", result.stdout)


if __name__ == "__main__":
    unittest.main()
