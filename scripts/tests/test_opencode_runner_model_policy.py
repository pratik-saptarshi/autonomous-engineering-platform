"""Model-policy text contract for skills/opencode-runner.

Pins the owner ruling of 2026-12-07: ``console-mistral`` and
``console-openrouter`` are allowlisted Console providers, so the Safety
rules may not keep an unqualified "banned or metered model" prohibition.
The family ban, the named ban, the Zen-metered denylist and every other
metered provider still stop-and-report.

unittest.TestCase style only: CI runs
``python3 -m unittest discover -s scripts/tests``.
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_DIR = REPO_ROOT / "skills" / "opencode-runner"
SKILL_MD = SKILL_DIR / "SKILL.md"
SKILL_YAML = SKILL_DIR / "skill.yaml"


def safety_section(text):
    match = re.search(r"^## Safety rules\s*$(.*?)(?=^## |\Z)", text, re.M | re.S)
    if match is None:
        raise AssertionError("SKILL.md has no '## Safety rules' section")
    return match.group(1)


def model_policy_bullet(section):
    match = re.search(
        r"^- Respect the model policy.*?(?=^- |\Z)", section, re.M | re.S
    )
    if match is None:
        raise AssertionError("Safety rules have no 'Respect the model policy' bullet")
    return match.group(0)


class OpenCodeRunnerModelPolicyTests(unittest.TestCase):
    def setUp(self):
        self.text = SKILL_MD.read_text()
        self.bullet = model_policy_bullet(safety_section(self.text))
        self.flat = " ".join(self.bullet.split())

    def test_safety_bullet_carries_the_console_allowlist_exception(self):
        # The exception is the one already allowlisted, cited to its ruling.
        self.assertIn("console-mistral", self.flat)
        self.assertIn("console-openrouter", self.flat)
        self.assertIn("2026-12-07", self.flat)
        self.assertRegex(self.flat, r"(?i)supersed")
        # ... and the remaining bans are named as still stopping work.
        self.assertRegex(self.flat, r"(?i)family ban")
        self.assertRegex(self.flat, r"(?i)named ban")
        self.assertRegex(self.flat, r"(?i)zen-metered denylist")
        self.assertRegex(self.flat, r"(?i)every other metered provider")
        self.assertIn("stop-and-report", self.flat)

    def test_bans_remain_stop_and_report(self):
        # Guard against over-widening: the ban sections survive and the
        # safety bullet still treats an off-allowlist request as a stop.
        self.assertIn("stop-and-report", self.bullet)
        for heading in (
            r"\*\*Family ban",
            r"\*\*Named ban",
            r"\*\*Zen-metered denylist",
        ):
            self.assertRegex(self.text, heading)

    def test_skill_yaml_description_records_the_console_exception(self):
        text = SKILL_YAML.read_text()
        # The unqualified "Go + free only" wording is the contradiction.
        self.assertNotIn("using only OpenCode Go-plan and free models", text)
        self.assertNotIn("(Go + free only,", text)
        self.assertIn("console-mistral", text)
        self.assertIn("console-openrouter", text)
        self.assertIn("2026-12-07", text)


if __name__ == "__main__":
    unittest.main()
