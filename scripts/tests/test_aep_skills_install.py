"""Tests for scripts/aep-skills-install.py (fixture git repo; no host paths touched)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "aep-skills-install.py"
GIT = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]


def skill(name, desc="Use when testing", dmi=False, body="body\n"):
    fm = f"---\nname: {name}\ndescription: {desc}\n" + ("disable-model-invocation: true\n" if dmi else "") + "---\n\n"
    return fm + body


class InstallerCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.t = Path(self._tmp.name).resolve()
        self.repo = self.t / "repo"
        s = self.repo / "skills"
        for n, txt in {
            "alpha": skill("alpha", body="see ../beta/shared.txt\n"),
            "beta": skill("beta"),
            "epsilon": skill("epsilon", dmi=True),
            "delta": skill("delta"),
            "gamma": "# no frontmatter\n",
        }.items():
            (s / n).mkdir(parents=True)
            (s / n / "SKILL.md").write_text(txt)
        (s / "beta" / "shared.txt").write_text("shared\n")
        (s / "alpha" / "run.sh").write_text("#!/bin/sh\n")
        os.chmod(s / "alpha" / "run.sh", 0o755)
        (s / "README.md").write_text("not a skill\n")
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(GIT + ["-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(GIT + ["-C", str(self.repo), "commit", "-qm", "fixture"], check=True)
        self.sha = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True,
                                  text=True, check=True).stdout.strip()
        self.tiers = self.t / "tiers.json"
        self.tiers.write_text(json.dumps({"schema": 1, "skills": {
            "alpha": {"tier": "A"}, "beta": {"tier": "A"}, "epsilon": {"tier": "A"},
            "gamma": {"tier": "A"}, "delta": {"tier": "B"}}}))
        self.home = self.t / "home"
        self.root = self.home / ".agents" / "aep"
        self.claude = self.home / ".claude" / "skills"
        self.codex = self.home / ".agents" / "skills"

    def tearDown(self):
        self._tmp.cleanup()

    def run_cli(self, cmd, *extra, env=None, targets=True):
        args = [sys.executable, "-B", str(SCRIPT), cmd, "--repo", str(self.repo), "--tiers", str(self.tiers),
                "--root", str(self.root)]
        if targets:
            args += ["--target", f"claude={self.claude}", "--target", f"codex={self.codex}"]
        # HOME is pinned to the fixture home: the real ~/.config/aep/skills-protected.txt is never read.
        e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HOME=str(self.home), **(env or {}))
        return subprocess.run(args + list(extra), capture_output=True, text=True, env=e)

    def test_a_snapshot_equals_git_archive(self):
        self.assertEqual(self.run_cli("apply").returncode, 0)
        out = self.t / "ref"
        out.mkdir()
        p = subprocess.Popen(["git", "-C", str(self.repo), "archive", self.sha, "skills"], stdout=subprocess.PIPE)
        subprocess.run(["tar", "-x", "-C", str(out)], stdin=p.stdout, check=True)
        p.stdout.close()
        p.wait()
        sys.path.insert(0, str(SCRIPT.parent))
        import importlib.util
        spec = importlib.util.spec_from_file_location("inst", SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        self.assertEqual(mod.tree_hash(out / "skills"), mod.tree_hash(self.root / self.sha / "skills"))
        self.assertTrue(os.access(self.root / self.sha / "skills" / "alpha" / "run.sh", os.X_OK))

    def test_b_tier_file_selects_exactly_A(self):
        r = self.run_cli("plan")
        self.assertIn("SELECTED 3", r.stdout)  # alpha, beta, epsilon
        self.assertIn("EXCLUDED delta tier-B", r.stdout)
        self.run_cli("apply")
        self.assertEqual(sorted(os.listdir(self.claude)), ["alpha", "beta", "epsilon"])
        self.assertEqual(sorted(os.listdir(self.codex)), ["alpha", "beta", "epsilon"])

    def test_c_no_frontmatter_excluded_not_copied(self):
        r = self.run_cli("plan")
        self.assertIn("EXCLUDED gamma no-frontmatter", r.stdout)
        self.run_cli("apply")
        self.assertFalse(os.path.lexists(self.claude / "gamma"))
        self.assertEqual((self.root / self.sha / "skills" / "gamma" / "SKILL.md").read_text(), "# no frontmatter\n")

    def test_d_existing_path_is_collision_untouched(self):
        (self.claude / "alpha").mkdir(parents=True)
        (self.claude / "alpha" / "mine.txt").write_text("keep\n")
        r = self.run_cli("apply")
        self.assertEqual(r.returncode, 4)
        self.assertIn("COLLISION", r.stdout)
        self.assertEqual((self.claude / "alpha" / "mine.txt").read_text(), "keep\n")
        self.assertFalse(os.path.islink(self.claude / "alpha"))
        self.assertTrue(os.path.islink(self.claude / "beta"))

    def test_e_apply_twice_is_noop(self):
        self.assertEqual(self.run_cli("apply").returncode, 0)
        m1 = (self.root / "manifest.json").read_text()
        self.assertEqual(self.run_cli("apply").returncode, 0)
        self.assertEqual(m1, (self.root / "manifest.json").read_text())

    def test_f_kill_after_manifest_then_apply_converges(self):
        r = self.run_cli("apply", env={"AEP_SKILLS_TEST_EXIT_AFTER_MANIFEST": "1"})
        self.assertEqual(r.returncode, 137)
        self.assertTrue((self.root / "manifest.json").exists())
        self.assertFalse(os.path.lexists(self.claude / "alpha"))
        self.assertEqual(self.run_cli("apply").returncode, 0)
        self.assertEqual(self.run_cli("verify").returncode, 0)

    def test_g_uninstall_removes_only_own_links(self):
        self.claude.mkdir(parents=True)
        (self.claude / "foreign").mkdir()
        os.symlink("/nonexistent", self.claude / "foreign-link")
        self.assertEqual(self.run_cli("apply").returncode, 0)
        self.assertEqual(self.run_cli("uninstall").returncode, 0)
        self.assertEqual(sorted(os.listdir(self.claude)), ["foreign", "foreign-link"])
        self.assertFalse(self.root.exists())
        self.assertFalse(self.codex.exists())  # dirs it created are removed

    def test_h_dotdot_sibling_resolves_through_link(self):
        self.run_cli("apply")
        self.assertEqual(Path(f"{self.claude}/alpha/../beta/shared.txt").read_text(), "shared\n")

    def test_i_plan_exits_2_over_budget(self):
        r = self.run_cli("plan", "--window", "1000", "--budget-fraction", "0.01")
        self.assertEqual(r.returncode, 2)
        self.assertIn("OVER", r.stdout)
        r = self.run_cli("apply", "--window", "1000", "--budget-fraction", "0.01")
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.root.exists())
        r = self.run_cli("apply", "--window", "1000", "--budget-fraction", "0.01", "--accept-budget")
        self.assertEqual(r.returncode, 0)

    def test_j_staging_outside_targets_and_cleaned(self):
        self.run_cli("apply")
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".staging")], [])
        for target in (self.claude, self.codex):
            self.assertNotIn(self.root, target.parents)

    def test_k_refuses_protected_targets(self):
        bad = self.home / ".claude" / "skills" / "synced"
        r = subprocess.run([sys.executable, "-B", str(SCRIPT), "apply", "--repo", str(self.repo),
                            "--tiers", str(self.tiers), "--root", str(self.root), "--target", f"claude={bad}"],
                           capture_output=True, text=True,
                           env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HOME=str(self.home)))
        self.assertEqual(r.returncode, 1)
        self.assertIn("protected", r.stderr)
        self.assertFalse(self.root.exists())

    def test_l_untiered_new_skill_is_not_exposed(self):
        (self.repo / "skills" / "zeta").mkdir()
        (self.repo / "skills" / "zeta" / "SKILL.md").write_text(skill("zeta"))
        subprocess.run(GIT + ["-C", str(self.repo), "add", "-A"], check=True)
        subprocess.run(GIT + ["-C", str(self.repo), "commit", "-qm", "zeta"], check=True)
        r = self.run_cli("plan")
        self.assertIn("EXCLUDED zeta untiered", r.stdout)

    def test_m_update_swaps_current_and_drops_stale(self):
        self.run_cli("apply")
        (self.repo / "skills" / "beta" / "SKILL.md").write_text(skill("beta", desc="changed"))
        subprocess.run(GIT + ["-C", str(self.repo), "commit", "-qam", "beta"], check=True)
        self.assertEqual(self.run_cli("apply").returncode, 3)  # needs update
        self.tiers.write_text(json.dumps({"schema": 1, "skills": {
            "alpha": {"tier": "A"}, "epsilon": {"tier": "A"}, "beta": {"tier": "A", "include": False,
                                                                        "note": "held"}}}))
        self.assertEqual(self.run_cli("update").returncode, 0)
        self.assertFalse(os.path.lexists(self.claude / "beta"))
        self.assertEqual(self.run_cli("verify").returncode, 0)
        new = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True,
                             text=True).stdout.strip()
        self.assertEqual(os.readlink(self.root / "current"), new)
        self.assertEqual(self.run_cli("uninstall", "--old-sha", self.sha).returncode, 0)
        self.assertFalse((self.root / self.sha).exists())

    def test_n_canary_install_and_remove_restores_baseline(self):
        self.codex.mkdir(parents=True)
        (self.codex / "keep").mkdir()
        args = [sys.executable, "-B", str(SCRIPT), "canary", "--root", str(self.root), "--target",
                f"codex={self.codex}"]
        self.assertEqual(subprocess.run(args, capture_output=True, text=True).returncode, 0)
        self.assertEqual(sorted(os.listdir(self.codex)), ["aep-canary", "aep-canary-explicit", "keep"])
        self.assertIn("CANARY-7F3A", (self.codex / "aep-canary" / "SKILL.md").read_text())
        self.assertEqual(subprocess.run(args + ["--remove"], capture_output=True, text=True).returncode, 0)
        self.assertEqual(os.listdir(self.codex), ["keep"])
        self.assertFalse(self.root.exists())

    # ---- regression tests for independent-review findings ----
    def test_r1_old_sha_is_confined_to_store(self):
        self.run_cli("apply")
        victim = self.t / "victim"
        victim.mkdir()
        (victim / "skills").mkdir()
        for bad in ("/" + str(victim).lstrip("/"), "..", ".", "../../victim"):
            r = self.run_cli("uninstall", "--old-sha", bad)
            self.assertEqual(r.returncode, 1, bad)
        self.assertTrue(victim.exists() and self.root.exists())
        self.assertEqual(self.run_cli("verify").returncode, 0)

    def test_r2_interrupted_update_still_cleans_dropped_target(self):
        self.run_cli("apply")
        args = [sys.executable, "-B", str(SCRIPT), "update", "--repo", str(self.repo), "--tiers", str(self.tiers),
                "--root", str(self.root), "--target", f"claude={self.claude}"]
        e = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", AEP_SKILLS_TEST_EXIT_AFTER_MANIFEST="1")
        self.assertEqual(subprocess.run(args, capture_output=True, text=True, env=e).returncode, 137)
        e.pop("AEP_SKILLS_TEST_EXIT_AFTER_MANIFEST")
        self.assertEqual(subprocess.run(args, capture_output=True, text=True, env=e).returncode, 0)
        self.assertEqual(os.listdir(self.codex), [])  # dropped target cleaned up

    def test_r3_canary_manifest_merges(self):
        base = [sys.executable, "-B", str(SCRIPT), "canary", "--root", str(self.root)]
        subprocess.run(base + ["--target", f"codex={self.codex}"], check=True, capture_output=True)
        subprocess.run(base + ["--target", f"claude={self.claude}"], check=True, capture_output=True)
        subprocess.run(base + ["--remove"], check=True, capture_output=True)
        self.assertFalse(self.codex.exists() or self.claude.exists() or self.root.exists())

    def test_r4_uninstall_through_other_root_spelling(self):
        real = self.t / "real"
        real.mkdir()
        os.symlink(real, self.t / "lnk")
        self.root = self.t / "lnk" / "aep"
        self.assertEqual(self.run_cli("apply").returncode, 0)
        self.root = real / "aep"
        self.assertEqual(self.run_cli("uninstall").returncode, 0)
        self.assertEqual(os.listdir(self.claude) if self.claude.exists() else [], [])

    def test_r5_protected_via_symlink_case_and_root(self):
        home = self.t / "fakehome"
        synced = home / ".claude" / "skills" / "synced"
        synced.mkdir(parents=True)
        os.symlink(synced, self.t / "alias")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", HOME=str(home))
        base = [sys.executable, "-B", str(SCRIPT), "apply", "--repo", str(self.repo), "--tiers", str(self.tiers)]
        for extra in (["--root", str(self.root), "--target", f"x={self.t / 'alias'}"],
                      ["--root", str(synced / "aep"), "--target", f"x={self.t / 'ok'}"]):
            r = subprocess.run(base + extra, capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 1, extra)
            self.assertIn("protected", r.stderr)
        self.assertEqual(os.listdir(synced), [])

    def test_r6_modified_snapshot_is_quarantined(self):
        self.run_cli("apply")
        (self.root / self.sha / "skills" / "beta" / "shared.txt").write_text("tampered\n")
        r = self.run_cli("uninstall")
        self.assertEqual(r.returncode, 0)
        self.assertIn("QUARANTINED", r.stdout)
        self.assertEqual(self.run_cli("apply").returncode, 0)  # not blocked by the leftover

    def test_r7_canary_remove_after_main_uninstall_leaves_nothing(self):
        self.run_cli("apply")
        canary = [sys.executable, "-B", str(SCRIPT), "canary", "--root", str(self.root), "--target",
                  f"codex={self.codex}"]
        subprocess.run(canary, check=True, capture_output=True)
        self.assertEqual(self.run_cli("uninstall").returncode, 0)
        subprocess.run(canary + ["--remove"], check=True, capture_output=True)
        self.assertFalse(self.root.exists() or self.codex.exists() or self.claude.exists())

    def test_r8_verify_catches_current_repoint_and_collision(self):
        self.run_cli("apply")
        os.unlink(self.root / "current")
        os.symlink("elsewhere", self.root / "current")
        self.assertEqual(self.run_cli("verify").returncode, 1)
        os.unlink(self.root / "current")
        os.symlink(self.sha, self.root / "current")
        self.assertEqual(self.run_cli("verify").returncode, 0)
        os.unlink(self.claude / "alpha")
        (self.claude / "alpha").mkdir()
        self.assertEqual(self.run_cli("verify").returncode, 1)

    def test_r9_missing_skills_dir_is_clean_error(self):
        subprocess.run(["git", "-C", str(self.repo), "rm", "-rq", "skills"], check=True)
        subprocess.run(GIT + ["-C", str(self.repo), "commit", "-qm", "rm"], check=True)
        r = self.run_cli("plan")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)

    def test_s1_plain_uninstall_refuses_with_other_snapshots(self):
        self.run_cli("apply")
        (self.repo / "skills" / "beta" / "SKILL.md").write_text(skill("beta", desc="v2"))
        subprocess.run(GIT + ["-C", str(self.repo), "commit", "-qam", "v2"], check=True)
        self.assertEqual(self.run_cli("update").returncode, 0)
        r = self.run_cli("uninstall")
        self.assertEqual(r.returncode, 1)
        self.assertTrue((self.root / "manifest.json").exists())
        self.assertEqual(self.run_cli("uninstall", "--old-sha", self.sha).returncode, 0)
        self.assertEqual(self.run_cli("uninstall").returncode, 0)
        self.assertFalse(self.root.exists())

    def test_s2_canary_remove_keeps_live_empty_install(self):
        self.tiers.write_text(json.dumps({"schema": 1, "skills": {}}))
        self.assertEqual(self.run_cli("apply").returncode, 0)
        canary = [sys.executable, "-B", str(SCRIPT), "canary", "--root", str(self.root), "--target",
                  f"codex={self.codex}"]
        subprocess.run(canary, check=True, capture_output=True)
        subprocess.run(canary + ["--remove"], check=True, capture_output=True)
        self.assertTrue((self.root / "manifest.json").exists())
        self.assertEqual(self.run_cli("uninstall").returncode, 0)

    def snapshot_home(self):
        """Every path under the fake home, with link targets and file contents."""
        out = {}
        for base, dirs, files in os.walk(self.t / "home"):
            for n in dirs + files:
                p = os.path.join(base, n)
                if os.path.islink(p):
                    out[p] = "->" + os.readlink(p)
                else:
                    out[p] = Path(p).read_bytes() if os.path.isfile(p) else "dir"
        return out

    def test_s3_dry_run_never_mutates(self):
        self.assertEqual(self.run_cli("apply").returncode, 0)
        (self.repo / "skills" / "beta" / "SKILL.md").write_text(skill("beta", desc="v2"))
        subprocess.run(GIT + ["-C", str(self.repo), "commit", "-qam", "v2"], check=True)
        before = self.snapshot_home()
        self.assertEqual(self.run_cli("update", "--dry-run").returncode, 0)
        self.assertEqual(self.snapshot_home(), before, "update")
        self.assertEqual(self.run_cli("uninstall", "--dry-run").returncode, 0)
        self.assertEqual(self.snapshot_home(), before, "uninstall")
        self.assertEqual(self.run_cli("update").returncode, 0)
        canary = [sys.executable, "-B", str(SCRIPT), "canary", "--root", str(self.root), "--target",
                  f"codex={self.codex}"]
        subprocess.run(canary, check=True, capture_output=True)
        before = self.snapshot_home()
        self.assertEqual(self.run_cli("uninstall", "--old-sha", self.sha, "--dry-run").returncode, 0)
        self.assertEqual(self.snapshot_home(), before, "uninstall --old-sha")
        subprocess.run(canary + ["--remove", "--dry-run"], check=True, capture_output=True)
        self.assertEqual(self.snapshot_home(), before, "canary --remove")


    # ---- host-local protected list: no private host names live in committed code ----
    def protected_file(self, *lines):
        p = self.t / "protected.txt"
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p

    def test_t1_env_protected_file_covers_targets_and_root(self):
        lst = self.protected_file("# local host paths, never committed", "", "~/locked")
        env = {"AEP_SKILLS_PROTECTED_FILE": str(lst)}
        locked = self.home / "locked"
        r = self.run_cli("apply", "--target", f"claude={locked / 'skills'}", env=env)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("protected", r.stderr)
        r = self.run_cli("apply", "--root", str(locked / "aep"), env=env)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("protected", r.stderr)
        self.assertFalse(self.root.exists())
        self.assertFalse(locked.exists())

    def test_t2_missing_env_protected_file_fails_closed(self):
        r = self.run_cli("apply", env={"AEP_SKILLS_PROTECTED_FILE": str(self.t / "absent.txt")})
        self.assertEqual(r.returncode, 1)
        self.assertIn("absent.txt", r.stderr)
        self.assertFalse(self.root.exists())

    def test_t3_default_protected_file_is_optional(self):
        self.assertEqual(self.run_cli("apply").returncode, 0)
        self.assertFalse((self.home / ".config").exists())  # read-only: never created
        self.assertEqual(self.run_cli("uninstall").returncode, 0)

    def test_t4_default_protected_file_is_read_when_present(self):
        cfg = self.home / ".config" / "aep"
        cfg.mkdir(parents=True)
        (cfg / "skills-protected.txt").write_text("~/guarded\n", encoding="utf-8")
        r = self.run_cli("apply", "--target", f"claude={self.home / 'guarded' / 'skills'}")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertIn("protected", r.stderr)
        self.assertFalse(self.root.exists())

    def test_t5_protected_entry_matches_case_and_symlink(self):
        lst = self.protected_file("~/Guarded")
        env = {"AEP_SKILLS_PROTECTED_FILE": str(lst)}
        real = self.home / "guarded"
        real.mkdir(parents=True)
        os.symlink(real, self.t / "alias-guarded")
        for p in (self.home / "Guarded" / "skills", self.t / "alias-guarded" / "skills"):
            r = self.run_cli("apply", "--target", f"claude={p}", env=env)
            self.assertEqual(r.returncode, 1, (p, r.stderr))
            self.assertIn("protected", r.stderr)
        self.assertFalse(self.root.exists())

    def test_t6_unreadable_env_protected_file_fails_closed(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores file permissions")
        lst = self.protected_file("~/locked")
        os.chmod(lst, 0o000)
        try:
            r = self.run_cli("apply", env={"AEP_SKILLS_PROTECTED_FILE": str(lst)})
        finally:
            os.chmod(lst, 0o644)
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(self.root.exists())

    def test_t7_empty_env_var_uses_the_default_path(self):
        self.assertEqual(self.run_cli("apply", env={"AEP_SKILLS_PROTECTED_FILE": ""}).returncode, 0)

    # ---- snapshot carries every skill, so an unselected skill stays resolvable ----
    def test_t8_snapshot_carries_unselected_skills(self):
        self.assertEqual(self.run_cli("apply").returncode, 0)
        self.assertTrue((self.root / "current" / "skills" / "delta" / "SKILL.md").is_file())
        self.assertFalse(os.path.lexists(self.claude / "delta"))

    def test_u1_refuses_current_paths_it_did_not_create(self):
        for name, make in (
            ("current", lambda p: p.write_text("mine\n")),
            ("current", lambda p: os.symlink(self.t / "elsewhere", p)),
            ("current", lambda p: p.mkdir()),
            (".current-new", lambda p: p.write_text("mine\n")),
        ):
            with self.subTest(name=name):
                shutil.rmtree(self.root, ignore_errors=True)
                self.root.mkdir(parents=True)
                path = self.root / name
                make(path)
                before = os.lstat(path)
                r = self.run_cli("apply")
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("not created by this installer", r.stderr)
                self.assertEqual(os.lstat(path).st_ino, before.st_ino)
                self.assertEqual([p.name for p in self.root.iterdir()], [name])
                self.assertFalse(self.claude.exists())

    def test_u2_canary_refuses_an_existing_payload(self):
        payload = self.root / "canary" / "aep-canary" / "SKILL.md"
        payload.parent.mkdir(parents=True)
        payload.write_text("mine\n")
        r = self.run_cli("canary")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not created by this installer", r.stderr)
        self.assertEqual(payload.read_text(), "mine\n")
        self.assertEqual([p.name for p in self.root.iterdir()], ["canary"])

    def test_u3_canary_remove_keeps_files_it_did_not_create(self):
        self.assertEqual(self.run_cli("canary").returncode, 0)
        extra = self.root / "canary" / "notes.txt"
        extra.write_text("mine\n")
        r = self.run_cli("canary", "--remove")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(extra.read_text(), "mine\n")
        self.assertFalse((self.root / "canary" / "aep-canary").exists())

    def test_u4_refuses_nested_targets_before_any_change(self):
        outer = self.t / "home" / "outer"
        for cmd in ("apply", "canary"):
            with self.subTest(cmd=cmd):
                r = self.run_cli(cmd, "--target", f"a={outer}", "--target", f"b={outer / 'alpha'}",
                                 targets=False)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn("nested", r.stderr)
                self.assertFalse(outer.exists())
                self.assertFalse(self.root.exists())

    def test_u5_refuses_a_staging_dir_without_a_manifest(self):
        keep = self.root / f".staging-{self.sha}" / "keep.txt"
        keep.parent.mkdir(parents=True)
        keep.write_text("mine\n")
        r = self.run_cli("apply")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("not created by this installer", r.stderr)
        self.assertEqual(keep.read_text(), "mine\n")
        self.assertFalse(self.claude.exists())

    def test_u6_manifest_temp_file_never_follows_an_existing_path(self):
        victim = self.t / "victim.txt"
        for cmd, name in (("apply", "manifest.json"), ("canary", "canary-manifest.json")):
            with self.subTest(cmd=cmd):
                shutil.rmtree(self.root, ignore_errors=True)
                self.root.mkdir(parents=True)
                victim.write_text("mine\n")
                tmp = self.root / (name + ".tmp")
                os.symlink(victim, tmp)
                r = self.run_cli(cmd)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(victim.read_text(), "mine\n")
                self.assertTrue(tmp.is_symlink())
                m = self.root / name
                self.assertFalse(m.is_symlink())
                self.assertEqual(m.stat().st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
