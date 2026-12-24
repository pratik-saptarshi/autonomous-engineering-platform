"""Tests for the skills tier registry and the skills README table.

unittest.TestCase style only: CI runs
``python3 -m unittest discover -s scripts/tests``.

Bounded claim: these tests prove the registry and the README agree with the
skill tree -- one entry per ``skills/<name>/SKILL.md``, no entry without one,
every tier a legal value, every on-request entry carrying a concrete reason,
the core tier pinned to a reviewed list, and every README row stating the
tier the registry assigns. They do not judge whether a classification is
right; review judges that.
"""

import json
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS = REPO_ROOT / "skills"
TIERS = REPO_ROOT / "scripts" / "aep-skills-tiers.json"
README = SKILLS / "README.md"

ALLOWED_TIERS = {"A", "B", "C", "R"}
ON_REQUEST_TIERS = {"B", "C", "R"}

# The core set is a reviewed decision, not a derived property: exactly the 47
# released skills plus the generated catalog. Nothing may be promoted or
# demoted into or out of A without editing this list in the same commit.
CORE_TIERS = {
    "aep-catalog",
    "aim",
    "archify",
    "autobahn",
    "brainstorming",
    "catchup",
    "craft-anything-protocol",
    "debloat",
    "dedash",
    "detool",
    "diagnosing-superpowers",
    "domain-modeling",
    "excalibur-quest",
    "factchk",
    "feynman",
    "filing-upstream-prs",
    "filing-validated-issues",
    "grill-me",
    "grill-with-docs",
    "grilling",
    "handoff",
    "hate",
    "humanizer",
    "macrothink",
    "mandela",
    "merging-gated-prs",
    "modelchk",
    "nba",
    "prism",
    "prototype",
    "re0",
    "re0-loop",
    "re0-memo",
    "re0-plan",
    "re0-work",
    "readchk",
    "receiving-code-review",
    "reorder",
    "research",
    "retro",
    "shower",
    "sip",
    "ssotize",
    "systematic-debugging",
    "verification-before-completion",
    "wizard",
    "writing-for-agents",
    "writing-skills",
}


def skill_dirs():
    """Directory names under skills/ that hold a SKILL.md."""
    return sorted(p.name for p in SKILLS.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())


def all_dirs():
    """Every directory name under skills/, SKILL.md or not."""
    return sorted(p.name for p in SKILLS.iterdir() if p.is_dir())


def load_tiers():
    return json.loads(TIERS.read_text(encoding="utf-8"))["skills"]


def readme_rows():
    """README table rows as cell lists, header and separator excluded."""
    rows = []
    for line in README.read_text(encoding="utf-8").splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if cells[0] in ("Skill", "") or set(cells[0]) <= {"-", ":"}:
            continue
        rows.append(cells)
    return rows


class TierRegistryTests(unittest.TestCase):
    def test_registry_covers_every_skill_and_nothing_else(self):
        tiers = load_tiers()
        self.assertEqual(sorted(tiers), skill_dirs())

    def test_every_tier_value_is_allowed(self):
        bad = {n: v.get("tier") for n, v in load_tiers().items() if v.get("tier") not in ALLOWED_TIERS}
        self.assertEqual(bad, {}, "tier must be one of A/B/C/R")

    def test_no_skill_is_left_in_the_missing_frontmatter_tier(self):
        # D meant "no frontmatter"; the tree has none left, so nothing may claim it.
        stuck = [n for n, v in load_tiers().items() if v.get("tier") == "D"]
        self.assertEqual(stuck, [])

    def test_core_tier_equals_the_pinned_list(self):
        core = {n for n, v in load_tiers().items() if v.get("tier") == "A"}
        self.assertEqual(core, CORE_TIERS)
        self.assertEqual(len(CORE_TIERS), 48)

    def test_every_on_request_entry_carries_a_reason(self):
        missing = [n for n, v in load_tiers().items()
                   if v.get("tier") in ON_REQUEST_TIERS and len(str(v.get("note", "")).strip()) < 20]
        self.assertEqual(missing, [])

    def test_registry_documents_the_tier_meanings(self):
        note = json.loads(TIERS.read_text(encoding="utf-8")).get("note", "")
        for token in ("A = core", "R = on request", "B = on request", "C = on request"):
            self.assertIn(token, note)


class ReadmeTableTests(unittest.TestCase):
    def test_readme_has_a_tier_column(self):
        header = [line for line in README.read_text(encoding="utf-8").splitlines() if line.startswith("| Skill")]
        self.assertTrue(header, "no Skills table header row")
        self.assertIn("Tier", [c.strip() for c in header[0].strip().strip("|").split("|")])

    def test_readme_rows_are_alphabetical_and_unique(self):
        names = [r[0] for r in readme_rows()]
        self.assertEqual(names, sorted(names))
        self.assertEqual(len(names), len(set(names)))

    def test_every_skill_has_a_row_and_every_row_is_a_skill_or_license_bundle(self):
        rows = {r[0] for r in readme_rows()}
        license_bundles = {d for d in all_dirs() if not (SKILLS / d / "SKILL.md").is_file()}
        self.assertEqual(rows - license_bundles, set(skill_dirs()))
        self.assertLessEqual(license_bundles, rows)

    def test_readme_tier_column_agrees_with_the_registry(self):
        tiers = load_tiers()
        mismatched = []
        for cells in readme_rows():
            name, tier = cells[0], cells[3]
            if name in tiers:
                if tier != tiers[name]["tier"]:
                    mismatched.append(f"{name}: README {tier} != registry {tiers[name]['tier']}")
            elif tier != "\u2014":
                mismatched.append(f"{name}: non-skill row must be marked \u2014, got {tier}")
        self.assertEqual(mismatched, [])

    def test_readme_explains_the_tiers(self):
        text = README.read_text(encoding="utf-8")
        for phrase in ("core", "on request", "conflict", "host- or repo-dependent"):
            self.assertIn(phrase, text)

    def test_readme_source_and_license_cells_are_never_empty(self):
        empty = [r[0] for r in readme_rows() if not r[1] or not r[2]]
        self.assertEqual(empty, [])

    def test_readme_cites_no_machine_paths(self):
        hits = [r[0] for r in readme_rows()
                if re.search(r"/Users/|/Volumes/|~/workspace", "|".join(r))]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
