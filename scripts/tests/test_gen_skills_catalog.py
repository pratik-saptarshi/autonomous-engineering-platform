"""Tests for scripts/gen_skills_catalog.py and the generated aep-catalog skill.

unittest.TestCase style only: CI runs
``python3 -m unittest discover -s scripts/tests``.

Bounded claim: these tests prove the catalog is a pure function of the tier
registry and the skill frontmatter -- every on-request skill appears once with
its tier and the first sentence of its description, no core skill leaks into
the listing, the file is under the harness size limit, and ``--check`` fails
exactly when the committed file drifts from what the tree would generate.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "gen_skills_catalog.py"
SKILLS = REPO_ROOT / "skills"
TIERS = REPO_ROOT / "scripts" / "aep-skills-tiers.json"
CATALOG = SKILLS / "aep-catalog" / "SKILL.md"
OVERSIZE = 24 * 1024


def skill(name, desc="Use when testing the catalog.", body="body\n"):
    return f"---\nname: {name}\ndescription: {desc}\n---\n\n{body}"


class GeneratorCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.t = Path(self._tmp.name).resolve()
        self.root = self.t / "skills"
        for name, desc, tier in (
            ("core-one", "Use when the core path runs.", "A"),
            ("req-one", "Use when one on-request path runs. More detail follows here.", "R"),
            ("conflicty", "Use when a conflicting path runs.", "B"),
            ("hosty", "Use when a host-dependent path runs.", "C"),
        ):
            (self.root / name).mkdir(parents=True)
            (self.root / name / "SKILL.md").write_text(skill(name, desc), encoding="utf-8")
        self.tiers = self.t / "tiers.json"
        entries = {
            "core-one": {"tier": "A"},
            "req-one": {"tier": "R", "note": "portable method, nothing outward facing"},
            "conflicty": {"tier": "B", "note": "pushes branches by design"},
            "hosty": {"tier": "C", "note": "needs the local store service"},
        }
        self.tiers.write_text(json.dumps({"schema": 1, "note": "A = core", "skills": entries}),
                              encoding="utf-8")
        self.out = self.root / "aep-catalog" / "SKILL.md"

    def tearDown(self):
        self._tmp.cleanup()

    def run_gen(self, *extra):
        args = [sys.executable, "-B", str(SCRIPT), "--root", str(self.root), "--tiers", str(self.tiers),
                "--out", str(self.out)] + list(extra)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run(args, capture_output=True, text=True, env=env)

    def test_writes_a_skill_whose_frontmatter_names_it(self):
        r = self.run_gen()
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.out.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"))
        front = text.split("---", 2)[1]
        self.assertIn("name: aep-catalog", front)
        desc = re.search(r"^description:[ \t]*(.+)$", front, re.M)
        self.assertIsNotNone(desc)
        self.assertLess(len(desc.group(1).strip().strip('"')), 200)
        self.assertIn("no installed skill fits", desc.group(1))

    def test_lists_every_on_request_skill_once_grouped_by_tier(self):
        self.assertEqual(self.run_gen().returncode, 0)
        text = self.out.read_text(encoding="utf-8")
        for name, tier in (("req-one", "R"), ("conflicty", "B"), ("hosty", "C")):
            hits = re.findall(rf"^\|\s*{re.escape(name)}\s*\|\s*{tier}\s*\|", text, re.M)
            self.assertEqual(len(hits), 1, f"{name} listed {len(hits)} times")
        self.assertNotIn("core-one", text.replace("core skills", ""))
        for heading in ("## R", "## B", "## C"):
            self.assertIn(heading, text)

    def test_truncates_the_description_to_its_first_sentence(self):
        self.assertEqual(self.run_gen().returncode, 0)
        text = self.out.read_text(encoding="utf-8")
        self.assertIn("Use when one on-request path runs.", text)
        self.assertNotIn("More detail follows here.", text)

    def test_says_how_to_load_a_skill_and_that_B_needs_approval(self):
        self.assertEqual(self.run_gen().returncode, 0)
        text = self.out.read_text(encoding="utf-8")
        self.assertIn("~/.agents/aep/current/skills/<name>/SKILL.md", text)
        self.assertIn("approval", text)
        self.assertIn("playbook", text)

    def test_check_passes_when_clean_and_fails_on_drift(self):
        self.assertEqual(self.run_gen().returncode, 0)
        self.assertEqual(self.run_gen("--check").returncode, 0)
        self.out.write_text(self.out.read_text(encoding="utf-8").replace("req-one", "req-oneX"),
                            encoding="utf-8")
        r = self.run_gen("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("drift", r.stdout.lower() + r.stderr.lower())

    def test_check_fails_when_the_file_is_missing(self):
        r = self.run_gen("--check")
        self.assertEqual(r.returncode, 1)
        self.assertFalse(self.out.exists())

    def test_untiered_skills_are_not_listed_and_do_not_crash(self):
        (self.root / "stray").mkdir()
        (self.root / "stray" / "SKILL.md").write_text(skill("stray"), encoding="utf-8")
        r = self.run_gen()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("stray", self.out.read_text(encoding="utf-8"))


class CommittedCatalogTests(unittest.TestCase):
    """The catalog in the tree is the generator's own output, today."""

    def test_generator_exists_and_the_repo_is_clean_under_check(self):
        self.assertTrue(SCRIPT.is_file(), "scripts/gen_skills_catalog.py is missing")
        r = subprocess.run([sys.executable, "-B", str(SCRIPT), "--check"],
                           capture_output=True, text=True,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_committed_catalog_is_under_the_size_limit(self):
        self.assertTrue(CATALOG.is_file(), "skills/aep-catalog/SKILL.md is missing")
        self.assertLess(CATALOG.stat().st_size, OVERSIZE)

    def test_committed_catalog_lists_every_on_request_skill(self):
        text = CATALOG.read_text(encoding="utf-8")
        tiers = json.loads(TIERS.read_text(encoding="utf-8"))["skills"]
        listed = dict(re.findall(r"^\|\s*(\S+)\s*\|\s*([ABCR])\s*\|", text, re.M))
        expected = {n: v["tier"] for n, v in tiers.items() if v["tier"] != "A"}
        self.assertEqual(listed, expected)

    def test_committed_catalog_description_is_short(self):
        text = CATALOG.read_text(encoding="utf-8")
        desc = re.search(r"^description:[ \t]*(.+)$", text.split("---", 2)[1], re.M)
        self.assertIsNotNone(desc)
        self.assertLess(len(desc.group(1).strip().strip('"')), 200)

    def test_description_is_a_quoted_yaml_scalar(self):
        text = (REPO_ROOT / "skills" / "aep-catalog" / "SKILL.md").read_text(encoding="utf-8")
        value = re.search(r"^description: (.*)$", text, re.M).group(1)
        self.assertTrue(value.startswith('"'), value)
        self.assertIn("task: find", json.loads(value))


if __name__ == "__main__":
    unittest.main()
