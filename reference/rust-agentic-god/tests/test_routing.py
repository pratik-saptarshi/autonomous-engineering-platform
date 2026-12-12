import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
from god_governance import routing as R  # noqa: E402

HOME = "/Users/neo"
BUILD = "/Volumes/Build/rust"

# The router's own two expressions, run verbatim by bash. No Cargo, no router, no side effects.
SHELL_KEY = r'''
WORKSPACE="$1"
NAME=$( basename "$WORKSPACE" | tr -c '[:alnum:]_.-' '_' )
HASH=$( printf '%s' "$WORKSPACE" | shasum -a 256 | cut -c1-16 )
printf '%s-%s' "$NAME" "$HASH"
'''


def shell_key(workspace, **env):
    full = dict(os.environ)
    full.update(env)
    out = subprocess.run(["/bin/bash", "-c", SHELL_KEY, "bash", workspace], capture_output=True,
                         env=full, check=True, timeout=20)
    return out.stdout.decode("utf-8", "surrogateescape")


class RealReceipt(unittest.TestCase):
    def test_vector_from_a_recorded_execution(self):
        # Terminal receipt 9a50743e…: workspace ns-wt/merge-pr-455 ran against this exact target.
        ws = HOME + "/Git-SCM/ns-wt/merge-pr-455"
        self.assertEqual(R.target_path(BUILD, ws, HOME, "agents"),
                         "/Volumes/Build/rust/targets/agents/merge-pr-455_-24880ea22ee28c1e")

    def test_trailing_underscore_quirk_is_present(self):
        self.assertTrue(R.safe_name("/a/b").endswith("_"))
        self.assertEqual(R.safe_name("/a/b"), "b_")


class AgainstTheShell(unittest.TestCase):
    ASCII = ["/Users/neo/Git-SCM/NeuroStrata", "/Users/neo/Git-SCM/rust-agentic-GOD",
             "/Users/neo/Git-SCM/ns-wt/merge-pr-455", "/tmp/a b", "/tmp/a  b", "/tmp/x.y-z_w",
             "/tmp/-lead", "/tmp/tab\there", "/tmp/semi;colon", "/tmp/quote'q", "/tmp/dollar$x",
             "/tmp/a", "/tmp/UPPER", "/tmp/12345", "/", "/tmp/trailing/"]
    NON_ASCII = ["/tmp/café", "/tmp/проект", "/tmp/日本語", "/tmp/emoji-😀", "/tmp/ß", "/tmp/٣", "/tmp/１２",
                 "/tmp/é", "/tmp/a b", "/tmp/αβγ", "/tmp/한글", "/tmp/ไทย", "/tmp/a‍b",
                 "/tmp/²", "/tmp/Ⅻ", "/tmp/①"]

    def test_ascii_names_match_the_shell_in_both_locales(self):
        for ws in self.ASCII:
            for utf8, loc in ((True, "en_US.UTF-8"), (False, "C")):
                self.assertEqual(R.target_key(ws, utf8), shell_key(ws, LC_ALL=loc), (ws, loc))

    def test_non_ascii_names_match_the_shell_in_the_c_locale(self):
        for ws in self.NON_ASCII:
            self.assertEqual(R.target_key(ws, utf8=False), shell_key(ws, LC_ALL="C"), ws)

    @unittest.skipUnless(sys.platform == "darwin",
                         "macOS (BSD) tr is multibyte-aware in UTF-8 locales; GNU tr is byte-oriented, so "
                         "Linux CI cannot reproduce the host router's UTF-8 behaviour")
    def test_non_ascii_names_match_the_shell_in_a_utf8_locale(self):
        for ws in self.NON_ASCII:
            self.assertEqual(R.target_key(ws, utf8=True), shell_key(ws, LC_ALL="en_US.UTF-8"), ws)

    def test_the_two_locales_disagree_for_non_ascii_letters(self):
        # Finding: the router's output depends on the calling shell's locale.
        for ws in ("/tmp/café", "/tmp/проект", "/tmp/日本語"):
            self.assertNotEqual(R.target_key(ws, utf8=True), R.target_key(ws, utf8=False), ws)
        self.assertEqual(R.target_key("/tmp/plain", True), R.target_key("/tmp/plain", False))


class Category(unittest.TestCase):
    def test_fallback_matches_the_router_case_statement(self):
        cases = {
            HOME + "/Git-SCM/ns-wt/verify-x": "verification",
            HOME + "/Git-SCM/ns-wt/kani-1/crate": "verification",
            HOME + "/Git-SCM/ns-wt/merge-pr-455": "agents",
            HOME + "/Git-SCM/.remediation/a": "agents",
            HOME + "/Git-SCM/NeuroStrata": "main",
            HOME + "/Build/scratch": "main",  # the router alone does not treat Build/* as agents
        }
        for ws, want in cases.items():
            self.assertEqual(R.default_category(ws, HOME), want, ws)

    def test_override_wins_and_is_validated(self):
        self.assertEqual(R.category(HOME + "/Git-SCM/x", HOME, "agents"), "agents")
        self.assertEqual(R.category(HOME + "/Git-SCM/x", HOME, ""), "main")
        with self.assertRaisesRegex(R.RoutingError, "Invalid workload category"):
            R.category(HOME + "/Git-SCM/x", HOME, "bogus")

    def test_dispatcher_and_router_disagree_for_build_workspaces(self):
        # Dispatcher: ~/Build/* is 'agents'. Router fallback: 'main'. The dispatcher always sets the
        # category, so the router fallback never decides it on the governed path.
        self.assertEqual(R.default_category(HOME + "/Build/scratch", HOME), "main")


class Modes(unittest.TestCase):
    def test_standard_without_cache_exports_nothing(self):
        self.assertEqual(R.mode_env("standard", "0"), {})

    def test_optimized_disables_incremental_and_trims_debug_info(self):
        self.assertEqual(R.mode_env("optimized", "0"), {
            "CARGO_PROFILE_DEV_DEBUG": "line-tables-only", "CARGO_PROFILE_TEST_DEBUG": "line-tables-only",
            "CARGO_INCREMENTAL": "0"})

    def test_cache_sets_wrapper_dir_size_and_disables_incremental(self):
        env = R.mode_env("standard", "1")
        self.assertEqual((env["RUSTC_WRAPPER"], env["SCCACHE_CACHE_SIZE"], env["CARGO_INCREMENTAL"]),
                         ("/opt/homebrew/bin/sccache", "10G", "0"))

    def test_invalid_mode(self):
        with self.assertRaisesRegex(R.RoutingError, "Invalid CARGO_SAFE_MODE: fast"):
            R.mode_env("fast", "0")


class Isolation(unittest.TestCase):
    def test_same_basename_different_parents_get_different_targets(self):
        self.assertNotEqual(R.target_key("/a/app"), R.target_key("/b/app"))

    def test_key_is_stable(self):
        self.assertEqual(R.target_key("/a/app"), R.target_key("/a/app"))

    def test_target_is_always_under_the_managed_root(self):
        for ws in ("/a/app", "/a/../b", "/a/b c", "/"):
            self.assertTrue(R.target_path(BUILD, ws, HOME, "main").startswith(BUILD + "/targets/main/"))


if __name__ == "__main__":
    unittest.main()
