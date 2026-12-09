import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
from god_governance import dispatch_policy as D  # noqa: E402
from god_governance.config import PIN_NAMES, HostConfig  # noqa: E402

HOME = Path("/Users/test")
CFG = HostConfig.for_home(HOME, dict.fromkeys(PIN_NAMES, "a" * 64))


class Arguments(unittest.TestCase):
    def rejects(self, args, pattern):
        with self.assertRaisesRegex(D.PolicyRejected, pattern):
            D.validate_arguments(args)

    def test_clean_commands_pass(self):
        for args in (["build"], ["check", "--locked", "--offline"], ["test", "-p", "x", "--", "--nocapture"],
                     ["build", "--jobs", "4"], ["build", "--jobs=2"], ["build", "-j3"], ["check", "-j", "1"]):
            D.validate_arguments(args)

    def test_routing_flags_are_rejected_in_both_spellings(self):
        for flag in sorted(D.ROUTING_FLAGS):
            self.rejects(["build", flag, "x"], "Unsupported routing override")
            self.rejects(["build", flag + "=x"], "Unsupported routing override")

    def test_explicit_target_is_rejected(self):
        self.rejects(["build", "--target", "x86_64-unknown-linux-gnu"], "Unsupported routing override")
        self.rejects(["build", "--target=x"], "Unsupported routing override")

    def test_toolchain_selector_and_unstable_flags(self):
        self.rejects(["+nightly", "build"], "Alternate toolchain selector")
        self.rejects(["build", "-Zbuild-std"], "Unstable Cargo option")

    def test_combined_short_options_only_allow_jN(self):
        self.rejects(["build", "-vv"], "Unsupported combined short option")
        self.rejects(["build", "-jx"], "Unsupported combined short option")
        self.rejects(["build", "-qj4"], "Unsupported combined short option")

    def test_job_count_range_and_uniqueness(self):
        for bad in ("0", "5", "8", "-1", "x", "4.5", ""):
            self.rejects(["build", "--jobs", bad], "Compiler jobs must be 1–4")
        self.rejects(["build", "-j2", "--jobs", "3"], "Multiple job-count arguments")
        self.rejects(["build", "--jobs"], "Missing job count")

    def test_separator_only_for_test(self):
        self.rejects(["build", "--", "x"], "Argument separator unsupported")
        D.validate_arguments(["test", "--", "--jobs", "99", "-Zfoo"])  # after `--` it is test-binary input


class Routing(unittest.TestCase):
    def kind(self, args, env=None):
        return D.decide(args, env or {}).kind

    def test_inspection_commands_pass_through(self):
        for args in ([], ["--version"], ["-V"], ["--list"], ["--help"], ["-h"], ["help"], ["help", "build"]):
            self.assertEqual(self.kind(args), "passthrough", args)

    def test_help_for_an_unmanaged_command_is_not_a_passthrough(self):
        with self.assertRaisesRegex(D.PolicyRejected, "Unsupported managed command: help"):
            D.decide(["help", "clippy"], {})

    def test_dispatcher_version(self):
        self.assertEqual(self.kind(["--dispatcher-version"]), "version")

    def test_locate_project_options_are_restricted(self):
        self.assertEqual(self.kind(["locate-project", "--workspace", "--message-format", "plain"]), "passthrough")
        with self.assertRaisesRegex(D.PolicyRejected, "Unsupported locate-project argument"):
            D.decide(["locate-project", "--manifest-path", "x"], {})

    def test_policy_inspect_maps_to_the_supervisors_inspect(self):
        d = D.decide(["--policy-inspect"], {})
        self.assertEqual((d.kind, d.args), ("inspect", ("--inspect",)))

    def test_aliases_expand(self):
        self.assertEqual(D.decide(["b", "--locked"], {}).args, ("build", "--locked"))
        self.assertEqual(D.decide(["c"], {}).args, ("check",))
        self.assertEqual(D.decide(["t"], {}).args, ("test",))

    def test_only_managed_commands_run(self):
        for ok in sorted(D.MANAGED):
            self.assertEqual(self.kind([ok]), "managed")
        for bad in ("clippy", "fmt", "clean", "install", "run", "doc", "bench", "publish", "update"):
            with self.assertRaisesRegex(D.PolicyRejected, "Unsupported managed command: " + bad):
                D.decide([bad], {})

    def test_nested_invocation_is_rejected(self):
        for marker in (D.MARKER, D.SUPERVISOR_MARKER):
            with self.assertRaisesRegex(D.PolicyRejected, "Nested managed Cargo invocation"):
                D.decide(["build"], {marker: "1"})

    def test_nested_check_applies_to_inspection_too_but_not_to_passthrough(self):
        with self.assertRaises(D.PolicyRejected):
            D.decide(["--policy-inspect"], {D.MARKER: "1"})
        self.assertEqual(self.kind(["--version"], {D.MARKER: "1"}), "passthrough")


class Environment(unittest.TestCase):
    def rejects(self, env, pattern):
        with self.assertRaisesRegex(D.PolicyRejected, pattern):
            D.check_environment(env)

    def test_clean_environment_passes(self):
        D.check_environment({"PATH": "/usr/bin", "CARGO_BUILD_JOBS": "4", "HOME": "/x"})

    def test_every_blocked_name_is_rejected_when_set(self):
        for name in sorted(D.BLOCKED_ENV):
            self.rejects({name: "x"}, "(Conflicting environment override|Alternate home override)")

    def test_prefix_rules(self):
        self.rejects({"CARGO_ALIAS_B": "build"}, "CARGO_ALIAS_B")
        self.rejects({"CARGO_TARGET_X86_64_LINKER": "x"}, "CARGO_TARGET_X86_64_LINKER")
        self.rejects({"CARGO_BUILD_TARGET": "x"}, "CARGO_BUILD_TARGET")

    def test_empty_values_are_tolerated_except_for_the_home_variables(self):
        # Matches the installed dispatcher: it checks non-empty values only (playbook section 5.2 notes this).
        D.check_environment({"RUSTFLAGS": "", "CARGO_ALIAS_B": "", "CARGO_BUILD_TARGET": ""})
        self.rejects({"CARGO_HOME": ""}, "Alternate home override: CARGO_HOME")
        self.rejects({"RUSTUP_HOME": ""}, "Alternate home override: RUSTUP_HOME")

    def test_managed_settings_defaults_and_limits(self):
        s = D.managed_settings({}, "main")
        self.assertEqual((s["CARGO_BUILD_JOBS"], s["CARGO_SAFE_MODE"], s["CARGO_SAFE_CACHE"],
                          s["CARGO_SAFE_CATEGORY"], s[D.MARKER]), ("4", "standard", "0", "main", "1"))
        for bad in ({"CARGO_BUILD_JOBS": "5"}, {"CARGO_BUILD_JOBS": "0"}, {"CARGO_BUILD_JOBS": "x"}):
            with self.assertRaisesRegex(D.PolicyRejected, "Environment compiler job limit exceeded"):
                D.managed_settings(bad, "main")
        with self.assertRaisesRegex(D.PolicyRejected, "Invalid managed build mode"):
            D.managed_settings({"CARGO_SAFE_MODE": "fast"}, "main")
        with self.assertRaisesRegex(D.PolicyRejected, "Invalid cache setting"):
            D.managed_settings({"CARGO_SAFE_CACHE": "yes"}, "main")
        self.assertEqual(D.managed_settings({"CARGO_SAFE_MODE": "optimized", "CARGO_SAFE_CACHE": "1"}, "agents")
                         ["CARGO_SAFE_MODE"], "optimized")


class Classification(unittest.TestCase):
    def cat(self, rel):
        return D.classify(HOME / rel, CFG)

    def test_ordinary_workspaces_are_main(self):
        for rel in ("Git-SCM/NeuroStrata", "Git-SCM/rust-agentic-GOD", "Git-SCM/ns", "Documents/x"):
            self.assertEqual(self.cat(rel), "main", rel)

    def test_agent_worktrees_are_agents(self):
        for rel in ("Git-SCM/ns-wt", "Git-SCM/ns-wt/merge-pr-455", "Git-SCM/ns-wt/x/y",
                    "Git-SCM/.remediation/a", "Build/scratch", "Build/v341-cargo-integration-x/lane-a"):
            self.assertEqual(self.cat(rel), "agents", rel)

    def test_verification_worktrees_need_another_workflow(self):
        for rel in ("Git-SCM/ns-wt/kani-1", "Git-SCM/ns-wt/verify-x/crate"):
            with self.assertRaisesRegex(D.PolicyRejected, "Dedicated verification workflow required"):
                self.cat(rel)

    def test_prefix_lookalikes_are_not_verification(self):
        self.assertEqual(self.cat("Git-SCM/ns-wt/kanix"), "agents")  # only the exact prefixes kani-/verify-
        self.assertEqual(self.cat("Git-SCM/ns-wt/my-verify-1"), "agents")

    def test_protected_roots_and_descendants_are_refused(self):
        for rel in ("Git-SCM/ladybug-rust-pr47", "Git-SCM/ladybug-rust-pr47/crates/x", "Build/kani-rerun",
                    "Build/ns-panel/sub", ".cargo", ".cargo/registry", ".rustup", ".kani/x"):
            with self.assertRaisesRegex(D.PolicyRejected, "Protected workspace requires separate workflow"):
                self.cat(rel)

    def test_the_verification_workspace_branch_is_unreachable(self):
        # Both roots are protected, so the earlier check always wins. Recorded as a finding, not changed.
        for rel in ("Build/kani-rerun", "Build/ns-panel/x"):
            with self.assertRaisesRegex(D.PolicyRejected, "Protected workspace requires separate workflow"):
                self.cat(rel)


if __name__ == "__main__":
    unittest.main()
