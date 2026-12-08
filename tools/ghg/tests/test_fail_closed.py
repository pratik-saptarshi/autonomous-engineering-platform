"""Task 5 tests: fail closed for mutating calls on a broken gate.

Design (d) of docs/plans/2026-12-08-ghg-reserve-lock-hardening-plan.html:
when the gate is broken (ledger open failure or GateBroken from the
reserve path), read-only calls keep the existing fail-open behaviour,
while mutating calls are refused — not executed — with exit code 70
(GATE_BROKEN_EXIT), a labelled stderr line, and a REFUSED line in
fallback.log. The classification is the separate `mutating_call`
predicate; `classify()` charging must not move.

Stdlib `unittest` only; the stub-`gh` seams are reused from
test_run (RunTestCase / STUB_GH via GHG_REAL_GH).
"""

import contextlib
import io
import os
import unittest

from test_run import RunTestCase, ghg


READ_ONLY_ARGV = [
    ["gh", "pr", "view", "1"],
    ["pr", "view", "1"],
    ["pr", "list"],
    ["pr", "checks", "42"],
    ["pr", "status"],
    ["pr", "diff", "1"],
    ["issue", "view", "1"],
    ["issue", "list"],
    ["issue", "status"],
    ["run", "view", "123"],
    ["run", "list"],
    ["workflow", "list"],
    ["workflow", "view", "ci.yml"],
    ["repo", "view"],
    ["repo", "list"],
    ["search", "repos", "q"],
    ["api", "repos/o/r"],
    ["api", "graphql"],
    ["release", "download", "v1"],
    ["release", "view", "v1"],
    ["release", "list"],
    ["gist", "view", "abc"],
    ["gist", "list"],
    ["project", "list"],
    ["project", "view", "6"],
    ["project", "item-list", "6"],
    ["project", "item-view", "6", "1"],
    ["project", "field-list", "6"],
    ["pr", "checkout", "1"],
    ["auth", "status"],
    ["extension", "list"],
    ["api", "--cache", "1h", "repos/o/r"],
]

MUTATING_ARGV = [
    # Existing charging signal (_is_mutating).
    ["gh", "pr", "create"],
    ["gh", "project", "item-create", "6"],
    ["pr", "create", "--title", "x"],
    ["pr", "merge", "1"],
    ["issue", "comment", "1", "--body", "x"],
    ["release", "upload", "v1", "asset.tar.gz"],
    ["workflow", "run", "ci.yml"],
    ["api", "-X", "POST", "repos/o/r/issues"],
    ["api", "-XPOST", "repos/o/r/issues"],
    ["api", "repos/o/r/issues", "-f", "title=x"],
    ["api", "--method=DELETE", "repos/o/r/issues/1"],
    ["api", "--method=PATCH", "repos/o/r"],
    ["api", "repos/o/r", "--input", "payload.json"],
    ["gist", "delete", "abc"],
    # Extended exact set (_GATE_MUTATING_SUBCOMMANDS).
    ["secret", "set", "FOO"],
    ["variable", "set", "FOO", "bar"],
    ["pr", "ready", "1"],
    ["issue", "pin", "1"],
    ["issue", "transfer", "1", "o/r"],
    ["run", "cancel", "123"],
    ["run", "rerun", "123"],
    ["workflow", "disable", "ci.yml"],
    ["repo", "fork"],
    ["repo", "archive"],
    ["pr", "lock", "1"],
    # Extended suffix rule (_GATE_MUTATING_SUFFIXES): compound
    # subcommands, incl. the 2026-12-08 observed project item-create.
    ["project", "item-create", "6", "--owner", "o", "--title", "x"],
    ["project", "item-add", "6", "--url", "https://example.invalid/x"],
    ["project", "field-create", "6", "--name", "x"],
    ["project", "item-edit", "6", "1"],
    ["project", "item-archive", "6", "1"],
    ["project", "item-delete", "6", "1"],
    ["project", "field-delete", "6", "1"],
]

# Hardcoded expected classify() output for a fixed corpus, captured
# from the pre-Task-5 tree: charging must be byte-identical after
# the fail-closed predicate lands. Note in particular the extended
# fail-closed shapes (project item-create, secret set, pr ready)
# draw NO content charge — mutating_call never feeds classify().
CLASSIFY_CORPUS = [
    (["pr", "view", "1"], [("graphql", 2)]),
    (["pr", "list"], [("graphql", 2)]),
    (["pr", "create", "--title", "x"], [("core", 1), ("content", 1)]),
    (["issue", "view", "3"], [("graphql", 2)]),
    (["search", "repos", "q"], [("search", 1)]),
    (["search", "code", "q"], [("code_search", 1)]),
    (["api", "graphql", "-f", "q=x"], [("graphql", 2), ("content", 1)]),
    (["api", "repos/o/r"], [("core", 1)]),
    (["api", "-X", "POST", "repos/o/r/issues"],
     [("core", 1), ("content", 1)]),
    (["api", "--method=DELETE", "repos/o/r"],
     [("core", 1), ("content", 1)]),
    (["workflow", "run", "ci"], [("core", 1), ("content", 1)]),
    (["repo", "view"], [("core", 1)]),
    (["pr", "list", "--paginate"], [("graphql", 10)]),
    (["release", "download"], [("core", 1)]),
    (["project", "item-create", "6"], [("core", 1)]),
    (["project", "item-list", "6"], [("core", 1)]),
    (["secret", "set", "FOO"], [("core", 1)]),
    (["pr", "ready", "1"], [("core", 1)]),
    (["pr", "checkout", "1"], [("core", 1)]),
    (["gh", "pr", "view", "1"], [("graphql", 2)]),
    ([], []),
]


class TestMutatingCallTable(unittest.TestCase):
    def test_read_only_rows_are_not_mutating(self):
        for argv in READ_ONLY_ARGV:
            with self.subTest(argv=argv):
                self.assertFalse(ghg.mutating_call(argv))

    def test_mutating_rows_are_mutating(self):
        for argv in MUTATING_ARGV:
            with self.subTest(argv=argv):
                self.assertTrue(ghg.mutating_call(argv))


class TestClassifyStability(unittest.TestCase):
    def test_classify_corpus_unchanged(self):
        for argv, expected in CLASSIFY_CORPUS:
            with self.subTest(argv=argv):
                self.assertEqual(ghg.classify(argv), expected)


class TestFailClosedInProcess(RunTestCase):
    """TestSettleFailure's in-process pattern: force GateBroken from
    Ledger.reserve_all and call gated_gh against the stub gh."""

    def _run_with_broken_reserve(self, argv):
        env = self.base_env()
        saved = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        original = ghg.Ledger.reserve_all

        def boom(self_ledger, *args, **kwargs):
            raise ghg.GateBroken("simulated gate broken")

        ghg.Ledger.reserve_all = boom
        try:
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code, out = ghg.gated_gh(argv, "tester")
        finally:
            ghg.Ledger.reserve_all = original
            os.environ.clear()
            os.environ.update(saved)
        return code, out, err.getvalue()

    def test_mutating_call_refused_and_stub_never_invoked(self):
        code, out, err = self._run_with_broken_reserve(
            ["pr", "create", "--title", "x"])
        self.assertEqual(code, 70)
        self.assertEqual(code, ghg.GATE_BROKEN_EXIT)
        self.assertEqual(self.stub_calls(), 0)
        self.assertIn("GATE BROKEN", err)
        self.assertIn("refusing to execute a mutating call ungated", err)
        self.assertIn("GATE BROKEN", out)
        log = self.state_dir / "fallback.log"
        self.assertTrue(log.exists())
        self.assertIn("REFUSED mutating call (not executed)",
                      log.read_text())

    def test_read_only_call_still_fails_open(self):
        code, _out, err = self._run_with_broken_reserve(
            ["pr", "view", "1"])
        self.assertEqual(code, 0)
        self.assertEqual(self.stub_calls(), 1)
        self.assertIn("executing ungated", err)


class TestFailClosedCli(RunTestCase):
    """RunTestCase CLI pattern with a broken DB (the DB path is a
    directory, as in test_broken_db_fails_open_with_fallback_log)."""

    def test_broken_db_refuses_pr_create(self):
        self.db_file.mkdir()
        proc = self.run_cli(["run", "--", "pr", "create",
                             "--title", "x"])
        self.assertEqual(proc.returncode, 70)
        self.assertEqual(self.stub_calls(), 0)
        self.assertIn("GATE BROKEN", proc.stderr)
        log = self.state_dir / "fallback.log"
        self.assertTrue(log.exists())
        self.assertIn("REFUSED", log.read_text())

    def test_broken_db_refuses_project_item_create(self):
        # The shape observed passing ungated on 2026-12-08.
        self.db_file.mkdir()
        proc = self.run_cli(["run", "--", "project", "item-create",
                             "6", "--owner", "o", "--title", "x"])
        self.assertEqual(proc.returncode, 70)
        self.assertEqual(self.stub_calls(), 0)
        log = self.state_dir / "fallback.log"
        self.assertTrue(log.exists())
        self.assertIn("REFUSED", log.read_text())


if __name__ == "__main__":
    unittest.main()
