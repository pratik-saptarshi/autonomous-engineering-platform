"""Frontmatter contract for legacy skills.

Red-first eval for docs/superpowers/plans/2026-12-12-skills-frontmatter.md.

The legacy skills were authored without YAML frontmatter, so frontmatter-based
harnesses cannot discover them. This test pins the contract:

  - every legacy SKILL.md has frontmatter
  - name equals the directory name
  - description is non-empty and single-line
  - skill.yaml name and include_in_prompt agree with the frontmatter
  - only the two paperthin directories lack SKILL.md
"""

import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "skills"

LEGACY_SKILLS = {
    "agent_operations",
    "ci_gate_polling",
    "code_explorer",
    "delegate_code_review",
    "direct_drive_execution",
    "merge_integration_verification",
    "neurogenesis",
    "neurogenesis_teams",
    "neurostrata_memory",
    "plan_review_integrator",
    "product-refinement-loop",
    "ralph_loop",
    "receiving-review",
    "recurring-workflows",
    "requesting-review",
    "reverse_engineering",
    "roundtable_review",
    "self_test_gym",
    "shape_assumption_audit",
    "skill_ingestion_gate",
    "teach",
    "to-questionnaire",
    "writing-articles",
}

PAPERTHIN_DIRS = {"paperthin", "paperthin-attribution"}


def parse_frontmatter(text):
    match = re.match(r"\A---\r?\n(.*?)\r?\n---\r?\n", text, re.S)
    if not match:
        return None
    return match.group(1)


def field(frontmatter, name):
    match = re.search(r"^" + re.escape(name) + r":\s*(.*)$", frontmatter, re.M)
    if not match:
        return None
    value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    return value


def parse_skill_yaml(path):
    if not path.is_file():
        return None
    text = path.read_text(encoding="utf-8", errors="replace")
    name = re.search(r"^name:\s*\"?([^\"\n]+)\"?\s*$", text, re.M)
    include = re.search(r"^include_in_prompt:\s*(\S+)\s*$", text, re.M)
    return {
        "name": name.group(1).strip() if name else None,
        "include_in_prompt": include.group(1).strip() if include else None,
    }


def skill_md(name):
    return SKILLS_DIR / name / "SKILL.md"


class LegacySkillFrontmatterTest(unittest.TestCase):
    def test_every_legacy_skill_has_frontmatter(self):
        for name in sorted(LEGACY_SKILLS):
            with self.subTest(skill=name):
                text = skill_md(name).read_text(encoding="utf-8")
                self.assertIsNotNone(
                    parse_frontmatter(text), f"{name}: SKILL.md has no frontmatter"
                )

    def test_legacy_name_matches_directory(self):
        for name in sorted(LEGACY_SKILLS):
            with self.subTest(skill=name):
                frontmatter = parse_frontmatter(skill_md(name).read_text(encoding="utf-8"))
                self.assertIsNotNone(frontmatter, f"{name}: no frontmatter")
                self.assertEqual(field(frontmatter, "name"), name)

    def test_legacy_description_is_single_line(self):
        for name in sorted(LEGACY_SKILLS):
            with self.subTest(skill=name):
                frontmatter = parse_frontmatter(skill_md(name).read_text(encoding="utf-8"))
                self.assertIsNotNone(frontmatter, f"{name}: no frontmatter")
                description = field(frontmatter, "description")
                self.assertTrue(description, f"{name}: empty description")
                self.assertNotIn(
                    description[0] if description else "",
                    "|>",
                    f"{name}: folded/block description is not a single line",
                )

    def test_legacy_skill_yaml_aligns(self):
        for name in sorted(LEGACY_SKILLS):
            metadata = parse_skill_yaml(SKILLS_DIR / name / "skill.yaml")
            if metadata is None:
                continue
            with self.subTest(skill=name):
                frontmatter = parse_frontmatter(skill_md(name).read_text(encoding="utf-8"))
                self.assertIsNotNone(frontmatter, f"{name}: no frontmatter")
                self.assertEqual(metadata["name"], name)
                self.assertEqual(field(frontmatter, "name"), metadata["name"])
                explicit = re.search(
                    r"^disable-model-invocation:\s*true\s*$", frontmatter, re.M
                )
                if metadata["include_in_prompt"] == "false":
                    self.assertIsNotNone(
                        explicit,
                        f"{name}: include_in_prompt=false requires "
                        "disable-model-invocation: true",
                    )
                else:
                    self.assertIsNone(
                        explicit,
                        f"{name}: include_in_prompt=true must not set "
                        "disable-model-invocation",
                    )

    def test_legacy_skills_without_yaml_are_explicit_only(self):
        for name in ("direct_drive_execution", "neurogenesis"):
            with self.subTest(skill=name):
                frontmatter = parse_frontmatter(skill_md(name).read_text(encoding="utf-8"))
                self.assertIsNotNone(frontmatter, f"{name}: no frontmatter")
                self.assertRegex(frontmatter, r"(?m)^disable-model-invocation:\s*true\s*$")

    def test_only_paperthin_dirs_lack_skill_md(self):
        missing = {
            path.name
            for path in SKILLS_DIR.iterdir()
            if path.is_dir() and not (path / "SKILL.md").is_file()
        }
        self.assertEqual(missing, PAPERTHIN_DIRS)


if __name__ == "__main__":
    unittest.main()
