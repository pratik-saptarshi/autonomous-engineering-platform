"""Task 2 tests: the slim ledger and budget core.

Stdlib `unittest` only. `snapshot()` fetches are intercepted by a stub
`gh` through the GHG_REAL_GH seam; the stub serves a fixture
`rate_limit` payload from a file and counts its own invocations.
Caps are forced small through the GHG_LIMITS_JSON seam; time is
injected explicitly (`now=`) wherever a window boundary is the point.
"""

import importlib.util
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from _stub_helper import IS_WINDOWS, shim_command, write_stub, TempDir

GHG_DIR = Path(__file__).resolve().parents[1]
GHG_PY = GHG_DIR / "ghg.py"

STUB_GH = r"""#!/usr/bin/env python3
import os
import sys

count_path = os.environ.get("GHG_STUB_COUNT")
if count_path:
    try:
        with open(count_path) as f:
            n = int(f.read().strip() or "0")
    except (OSError, ValueError):
        n = 0
    with open(count_path, "w") as f:
        f.write(str(n + 1))

if os.environ.get("GHG_STUB_FAIL"):
    print("stub gh: simulated failure", file=sys.stderr)
    sys.exit(1)

if sys.argv[1:3] == ["api", "rate_limit"]:
    with open(os.environ["GHG_STUB_RATE_LIMIT"]) as f:
        sys.stdout.write(f.read())
    sys.exit(0)

print("stub gh: unexpected argv %r" % (sys.argv,), file=sys.stderr)
sys.exit(9)
"""


def load_ghg_module():
    spec = importlib.util.spec_from_file_location("ghg", GHG_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ghg = load_ghg_module()


def rate_limit_payload(core_used, core_reset, graphql_used=0):
    return {
        "resources": {
            "core": {"limit": 5000, "used": core_used,
                     "remaining": 5000 - core_used, "reset": core_reset},
            "graphql": {"limit": 5000, "used": graphql_used,
                        "remaining": 5000 - graphql_used,
                        "reset": core_reset},
            "search": {"limit": 30, "used": 0, "remaining": 30,
                       "reset": core_reset},
            "code_search": {"limit": 10, "used": 0, "remaining": 10,
                            "reset": core_reset},
        },
        "rate": {"limit": 5000, "used": core_used,
                 "remaining": 5000 - core_used, "reset": core_reset},
    }


class CoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir(prefix="ghg-core-")
        self.root = Path(self.tmp.name)
        self.state_dir = self.root / "state"
        self.state_dir.mkdir()
        self.db_file = self.state_dir / "ghg.db"
        self.count_file = self.root / "stub-count"
        self.rate_file = self.root / "rate-limit.json"
        self.stub = write_stub(self.root, STUB_GH)
        self._saved_env = dict(os.environ)
        os.environ["GHG_STATE_DIR"] = str(self.state_dir)
        os.environ["GHG_REAL_GH"] = str(self.stub)
        os.environ["GHG_STUB_COUNT"] = str(self.count_file)
        os.environ["GHG_STUB_RATE_LIMIT"] = str(self.rate_file)
        os.environ.pop("GHG_STUB_FAIL", None)
        os.environ.pop("GHG_LIMITS_JSON", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved_env)
        # unittest runs addCleanup() after tearDown; close DB
        # handles first or Windows refuses to unlink the file.
        self.doCleanups()
        self.tmp.cleanup()

    # -- helpers ---------------------------------------------------------

    def make_ledger(self, limits=None):
        if limits is None:
            os.environ.pop("GHG_LIMITS_JSON", None)
        else:
            os.environ["GHG_LIMITS_JSON"] = json.dumps(limits)
        return ghg.Ledger(self.db_file)

    def set_rate_limit(self, payload):
        self.rate_file.write_text(json.dumps(payload))

    def stub_calls(self):
        try:
            return int(self.count_file.read_text().strip() or "0")
        except (OSError, ValueError):
            return 0

    def insert_call(self, bucket, cost, outcome, ts, actor="tester"):
        conn = sqlite3.connect(str(self.db_file))
        try:
            conn.execute(
                "INSERT INTO calls (ts, actor, bucket, cost, argv,"
                " outcome) VALUES (?, ?, ?, ?, 'x', ?)",
                (ts, actor, bucket, cost, outcome))
            conn.commit()
        finally:
            conn.close()

    def call_rows(self, outcome=None):
        conn = sqlite3.connect(str(self.db_file))
        try:
            if outcome is None:
                return conn.execute(
                    "SELECT bucket, cost, argv, outcome FROM calls"
                    " ORDER BY id").fetchall()
            return conn.execute(
                "SELECT bucket, cost, argv, outcome FROM calls"
                " WHERE outcome = ? ORDER BY id", (outcome,)).fetchall()
        finally:
            conn.close()


class TestReserveAndDeny(CoreTestCase):
    def test_reserve_then_deny_at_cap(self):
        ledger = self.make_ledger({"search": [[60, 3]]})
        for _ in range(3):
            ids = ledger.reserve_all([("search", 1)], "tester",
                                     "search repos q")
            self.assertIsNotNone(ids)
            ledger.finalize(ids, "ok")
        self.assertIsNone(
            ledger.reserve_all([("search", 1)], "tester", "search x"))
        denied = self.call_rows("denied")
        self.assertEqual(len(denied), 1)
        self.assertEqual(denied[0][0], "search")
        self.assertEqual(denied[0][1], 0)  # denied rows cost nothing

    def test_multi_bucket_denial_reserves_nothing(self):
        ledger = self.make_ledger(
            {"graphql": [[3600, 100]], "content": [[60, 1], [3600, 300]]})
        ids = ledger.reserve_all([("content", 1)], "tester", "pr create")
        ledger.finalize(ids, "ok")  # content minute cap now exhausted
        result = ledger.reserve_all(
            [("graphql", 2), ("content", 1)], "tester", "pr comment")
        self.assertIsNone(result)
        self.assertEqual(self.call_rows("reserved"), [])
        self.assertEqual(
            [r for r in self.call_rows("denied") if r[0] == "content"],
            [("content", 0, "pr comment", "denied")])

    def test_race_twenty_threads_cap_five(self):
        self.make_ledger({"search": [[60, 5]]}).close()
        results = []
        errors = []

        def worker():
            try:
                ledger = ghg.Ledger(self.db_file)
                try:
                    results.append(
                        ledger.reserve_all([("search", 1)], "racer",
                                           "search repos q"))
                finally:
                    ledger.close()
            except Exception as exc:  # noqa: BLE001 - recorded, asserted
                errors.append(exc)

        os.environ["GHG_LIMITS_JSON"] = json.dumps({"search": [[60, 5]]})
        threads = [threading.Thread(target=worker) for _ in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        successes = [r for r in results if r is not None]
        self.assertEqual(len(results), 20)
        self.assertEqual(len(successes), 5)
        self.assertEqual(len(self.call_rows("reserved")), 5)

    def test_rolling_window_boundary(self):
        # Fixed-window counting would reset at the minute boundary;
        # the rolling sum must not. Rows sit 1s before a boundary,
        # the reservation attempt 1s after it, both inside 60s.
        now = int(time.time())
        boundary = now - (now % 60) + 60  # next fixed-minute boundary
        t_before = boundary - 1
        t_after = boundary + 1
        ledger = self.make_ledger({"search": [[60, 20]]})
        for _ in range(20):
            self.insert_call("search", 1, "ok", t_before)
        self.assertEqual(ledger.spend("search", 60, now=t_after), 20)
        self.assertIsNone(ledger.reserve_all(
            [("search", 1)], "tester", "search x", now=t_after))


class TestFinalizeAndReaper(CoreTestCase):
    def test_finalize_transitions_reserved_to_ok(self):
        ledger = self.make_ledger()
        ids = ledger.reserve_all([("core", 2)], "tester", "pr view 1")
        self.assertEqual(ledger.spend("core", 3600), 0)
        self.assertEqual(ledger.in_flight("core", 3600), 2)
        ledger.finalize(ids, "ok")
        rows = self.call_rows()
        self.assertEqual([(r[0], r[1], r[3]) for r in rows],
                         [("core", 2, "ok")])
        self.assertEqual(ledger.spend("core", 3600), 2)
        self.assertEqual(ledger.in_flight("core", 3600), 0)

    def test_reaper_abandons_old_reservations_and_frees_cost(self):
        ledger = self.make_ledger({"search": [[60, 5]]})
        now = int(time.time())
        self.insert_call("search", 5, "reserved", now - 15 * 60)
        reaped = ledger.reap_abandoned(now=now)
        self.assertEqual(reaped, 1)
        rows = self.call_rows()
        self.assertEqual(rows[0][3], "abandoned")
        self.assertEqual(ledger.in_flight("search", 3600, now=now), 0)
        # The freed budget is reservable again.
        self.assertIsNotNone(ledger.reserve_all(
            [("search", 5)], "tester", "search q", now=now))

    def test_reaper_path_under_lock_raises_gatebroken(self):
        # Review probe (Task 2 fix round 1): with the DB exclusively
        # locked and busy_timeout shortened, the reaper path at the
        # head of reserve_all must surface GateBroken — the sole
        # DB/lock failure signal — never a raw sqlite3 error, and it
        # must not produce a `denied` row.
        ledger = self.make_ledger({"search": [[60, 5]]})
        ledger.conn.execute("PRAGMA busy_timeout=50")
        blocker = sqlite3.connect(str(self.db_file),
                                  isolation_level=None, timeout=5)
        blocker.execute("BEGIN EXCLUSIVE")
        # Pin a short reserve patience so the reserve_all leg stays
        # fast; the production default (12 s) would otherwise be paid
        # on every suite run. Assertions below are unchanged.
        saved_patience = os.environ.get("GHG_RESERVE_PATIENCE_S")
        os.environ["GHG_RESERVE_PATIENCE_S"] = "0.3"
        try:
            with self.assertRaises(ghg.GateBroken):
                ledger.reap_abandoned(now=int(time.time()))
            with self.assertRaises(ghg.GateBroken):
                ledger.reserve_all([("search", 1)], "tester",
                                   "search q")
        finally:
            if saved_patience is None:
                os.environ.pop("GHG_RESERVE_PATIENCE_S", None)
            else:
                os.environ["GHG_RESERVE_PATIENCE_S"] = saved_patience
            blocker.execute("ROLLBACK")
            blocker.close()
        self.assertEqual(self.call_rows("denied"), [])

    def test_reserve_all_reaps_before_checking(self):
        ledger = self.make_ledger({"search": [[3600, 5]]})
        now = int(time.time())
        self.insert_call("search", 5, "reserved", now - 15 * 60)
        ids = ledger.reserve_all([("search", 5)], "tester", "search q",
                                 now=now)
        self.assertIsNotNone(ids)


class TestSeeding(CoreTestCase):
    def test_fresh_db_seeds_core_spend_from_snapshot(self):
        reset = int(time.time()) + 3600
        self.set_rate_limit(rate_limit_payload(4900, reset))
        ledger = self.make_ledger()
        snap = ledger.snapshot()
        self.assertIsNotNone(snap)
        self.assertGreaterEqual(ledger.spend("core", 3600), 4900)
        # 4900 seeded against a 3500 cap: immediate denial.
        self.assertIsNone(
            ledger.reserve_all([("core", 1)], "tester", "api user"))

    def test_seed_discrimination_seed_plus_post_seed_spend(self):
        reset = int(time.time()) + 3600
        self.set_rate_limit(rate_limit_payload(3000, reset))
        ledger = self.make_ledger()
        ledger.snapshot()
        seeded_at = int(ledger.meta_get("seeded_at"))
        for _ in range(6):
            self.insert_call("core", 100, "ok", seeded_at + 1)
        # Exactly seed (3000) + post-seed ledger spend (600), not
        # max(seed, ledger) and not seed + all ledger spend.
        self.assertEqual(ledger.spend("core", 3600), 3600)
        self.assertIsNone(
            ledger.reserve_all([("core", 1)], "tester", "api user"))

    def test_seed_stops_applying_after_reset(self):
        reset = int(time.time()) + 3600
        self.set_rate_limit(rate_limit_payload(3000, reset))
        ledger = self.make_ledger()
        ledger.snapshot()
        after = reset + 10
        self.assertEqual(ledger.spend("core", 3600, now=after), 0)

    def test_seed_refresh_keeps_rolling_window_spend(self):
        reset = int(time.time()) + 120
        self.set_rate_limit(rate_limit_payload(3000, reset))
        ledger = self.make_ledger()
        ledger.snapshot()
        seeded_at = int(ledger.meta_get("seeded_at"))
        for _ in range(6):
            self.insert_call("core", 100, "ok", seeded_at + 1)
        # The first seed's reset passes and a fresh snapshot
        # re-seeds from GitHub's new `used` (10). _maybe_seed is
        # called directly because snapshot() cannot be driven at a
        # synthetic now (it uses wall-clock + a TTL cache).
        t2 = reset + 10
        self.assertLess(t2 - (seeded_at + 1), 3600)
        ledger._maybe_seed(rate_limit_payload(10, t2 + 3600), t2)
        self.assertEqual(int(ledger.meta_get("seed_core")), 10)
        # Rolling semantics: the 600 of pre-reset ledger spend is
        # still inside the 3600s window at t2, so it stays in the
        # cap — spend is max(seed-anchored 10, rolling 600), not
        # the new seed-anchored figure alone.
        self.assertEqual(ledger.spend("core", 3600, now=t2), 600)

    def test_snapshot_cached_within_ttl(self):
        reset = int(time.time()) + 3600
        self.set_rate_limit(rate_limit_payload(10, reset))
        ledger = self.make_ledger()
        ledger.snapshot()
        ledger.snapshot()
        self.assertEqual(self.stub_calls(), 1)

    def test_snapshot_failure_is_tolerated_and_unledgered(self):
        os.environ["GHG_STUB_FAIL"] = "1"
        ledger = self.make_ledger()
        self.assertIsNone(ledger.snapshot())
        self.assertEqual(self.call_rows(), [])


class TestClassify(CoreTestCase):
    def test_classify_table(self):
        cases = [
            (["search", "code", "foo"], [("code_search", 1)]),
            (["search", "repos", "foo"], [("search", 1)]),
            (["pr", "view", "12"], [("graphql", 2)]),
            (["issue", "list"], [("graphql", 2)]),
            (["api", "graphql"], [("graphql", 2)]),
            (["pr", "view", "--paginate"], [("graphql", 10)]),
            (["run", "view", "1", "--log"], [("core", 5)]),
            (["run", "view", "1", "--log-failed"], [("core", 5)]),
            (["api", "repos/x"], [("core", 1)]),
            (["api", "repos/x", "-f", "name=y"],
             [("core", 1), ("content", 1)]),
            (["api", "repos/x", "-X", "DELETE"],
             [("core", 1), ("content", 1)]),
            (["repo", "delete", "x"], [("core", 1), ("content", 1)]),
            (["pr", "create", "--title", "t"],
             [("core", 1), ("content", 1)]),
            (["workflow", "run", "ci.yml"],
             [("core", 1), ("content", 1)]),
            (["pr", "list"], [("graphql", 2)]),
            (["release", "view", "v1"], [("core", 1)]),
        ]
        for argv, expected in cases:
            with self.subTest(argv=argv):
                self.assertEqual(ghg.classify(argv), expected)

    def test_graphql_base_cost_is_two(self):
        charges = ghg.classify(["issue", "view", "3"])
        self.assertEqual(charges, [("graphql", 2)])

    def test_classify_with_inherited_flags(self):
        cases = [
            (["-R", "o/r", "pr", "create"],
             [("core", 1), ("content", 1)]),
            (["-R", "o/r", "pr", "list"], [("graphql", 2)]),
            (["--repo=o/r", "pr", "view", "1"], [("graphql", 2)]),
            (["pr", "--repo", "o/r", "list"], [("graphql", 2)]),
            (["-R", "o/r", "search", "code", "x"],
             [("code_search", 1)]),
            (["-R", "o/r", "api", "graphql", "-f", "query=..."],
             [("graphql", 2), ("content", 1)]),
        ]
        for argv, expected in cases:
            with self.subTest(argv=argv):
                self.assertEqual(ghg.classify(argv), expected)

    def test_classify_api_flags_before_endpoint(self):
        cases = [
            # Value-taking api flags before the endpoint: their
            # values are not the endpoint.
            (["api", "-X", "POST", "graphql", "-f", "query=..."],
             [("graphql", 2), ("content", 1)]),
            (["api", "--method", "POST", "graphql"],
             [("graphql", 2), ("content", 1)]),
            (["api", "-f", "q=1", "-H", "A: b", "graphql"],
             [("graphql", 2), ("content", 1)]),
            (["api", "-H", "A: b", "graphql"], [("graphql", 2)]),
            (["api", "--cache", "60", "graphql", "-f", "query=..."],
             [("graphql", 2), ("content", 1)]),
            (["api", "--hostname", "ghe.example.com", "graphql"],
             [("graphql", 2)]),
            (["api", "-p", "corsair", "graphql"], [("graphql", 2)]),
            (["api", "--preview", "corsair", "graphql"],
             [("graphql", 2)]),
            # Combined spelling: already skipped whole.
            (["api", "--method=POST", "graphql", "-f", "query=..."],
             [("graphql", 2), ("content", 1)]),
            # A REST endpoint behind the same flags stays core.
            (["api", "-X", "POST", "repos/o/r/issues"],
             [("core", 1), ("content", 1)]),
            (["api", "-q", ".x", "repos/o/r"], [("core", 1)]),
        ]
        for argv, expected in cases:
            with self.subTest(argv=argv):
                self.assertEqual(ghg.classify(argv), expected)


class TestIsMutating(CoreTestCase):
    def test_is_mutating_with_inherited_flags(self):
        self.assertTrue(ghg._is_mutating(["-R", "o/r", "pr", "merge"]))
        self.assertTrue(
            ghg._is_mutating(["-R", "o/r", "workflow", "run", "x"]))


class TestRedaction(CoreTestCase):
    def test_redact_both_spellings(self):
        out = ghg.redact_argv(
            ["pr", "create", "--body", "secret text",
             "--title=Hello World", "-m", "msg body"])
        self.assertNotIn("secret", out)
        self.assertNotIn("Hello World", out)
        self.assertNotIn("msg body", out)
        self.assertIn("<redacted len=11>", out)   # "secret text"
        self.assertIn("<redacted len=11>", out)   # "Hello World"
        self.assertIn("<redacted len=8>", out)    # "msg body"

    def test_redact_header_values(self):
        out = ghg.redact_argv(
            ["api", "x", "-H", "Authorization: Bearer SECRET"])
        self.assertNotIn("SECRET", out)
        self.assertIn("<redacted len=28>", out)  # "Authorization: Bearer SECRET"

        out = ghg.redact_argv(
            ["api", "x", "--header", "X-Trace: SECRET"])
        self.assertNotIn("SECRET", out)
        self.assertIn("<redacted len=15>", out)  # "X-Trace: SECRET"

        out = ghg.redact_argv(
            ["api", "x", "--header=Authorization: Bearer SECRET"])
        self.assertNotIn("SECRET", out)
        self.assertIn("--header=<redacted len=28>", out)

    # Issue #206: gh api payload flags carry request bodies/secrets.
    # (argv, expected redact_argv output) — the 12 adversarial vectors.
    API_FIELD_VECTORS = [
        (["api", "x", "-f", "key=SECRET"],
         "api x -f <redacted len=10>"),
        (["api", "x", "--field", "key=SECRET"],
         "api x --field <redacted len=10>"),
        (["api", "x", "--field=key=SECRET"],
         "api x --field=<redacted len=10>"),
        (["api", "x", "-fkey=SECRET"],
         "api x -f<redacted len=10>"),
        (["api", "x", "-F", "key=@secret.txt"],
         "api x -F <redacted len=15>"),
        (["api", "x", "-Fkey=SECRET"],
         "api x -F<redacted len=10>"),
        (["api", "x", "--raw-field", "key=SECRET"],
         "api x --raw-field <redacted len=10>"),
        (["api", "x", "--raw-field=key=SECRET"],
         "api x --raw-field=<redacted len=10>"),
        (["api", "x", "--input", "/tmp/SECRET.json"],
         "api x --input <redacted len=16>"),
        (["api", "x", "--input=/tmp/SECRET.json"],
         "api x --input=<redacted len=16>"),
        # trailing bare flag: no value to redact, must not crash
        (["api", "x", "-f"], "api x -f"),
        # non-secret flags and the endpoint survive untouched
        (["api", "-X", "POST", "--jq", ".id", "repos/o/r/issues"],
         "api -X POST --jq .id repos/o/r/issues"),
    ]

    def test_redact_api_field_and_input_flags(self):
        for argv, expected in self.API_FIELD_VECTORS:
            with self.subTest(argv=argv):
                out = ghg.redact_argv(argv)
                self.assertEqual(out, expected)
                self.assertNotIn("SECRET", out)

    def test_redact_attached_header_short_form(self):
        out = ghg.redact_argv(["api", "x", "-HAuthorization: Bearer SECRET"])
        self.assertNotIn("SECRET", out)
        self.assertEqual(out, "api x -H<redacted len=28>")

    def test_redact_mixed_flags_keep_non_secret_tokens(self):
        out = ghg.redact_argv(
            ["api", "-X", "POST", "-f", "a=SECRET", "--jq", ".id",
             "-F", "b=SECRET", "repos/o/r"])
        self.assertEqual(
            out, "api -X POST -f <redacted len=8> --jq .id"
                 " -F <redacted len=8> repos/o/r")

    def test_non_flag_equals_token_untouched(self):
        out = ghg.redact_argv(["api", "x", "foo=bar"])
        self.assertIn("foo=bar", out)

    def test_reserved_row_stores_redacted_argv(self):
        ledger = self.make_ledger()
        ledger.reserve_all(
            [("core", 1)], "tester",
            ["pr", "create", "--body", "top secret", "--body-file=/tmp/x"])
        rows = self.call_rows("reserved")
        self.assertEqual(len(rows), 1)
        self.assertNotIn("top secret", rows[0][2])
        self.assertNotIn("/tmp/x", rows[0][2])
        self.assertIn("<redacted len=10>", rows[0][2])


class TestDefaults(CoreTestCase):
    def test_production_limits(self):
        ledger = self.make_ledger()
        self.assertEqual(ledger.limits["core"], [(3600, 3500)])
        self.assertEqual(ledger.limits["graphql"], [(3600, 3500)])
        self.assertEqual(ledger.limits["search"], [(60, 20)])
        self.assertEqual(ledger.limits["code_search"], [(60, 9)])
        self.assertEqual(ledger.limits["content"],
                         [(60, 40), (3600, 300)])


class TestLoadLimits(CoreTestCase):
    """Issue #203: a bad GHG_LIMITS_JSON must fail closed, atomically."""

    def load(self, raw):
        os.environ["GHG_LIMITS_JSON"] = raw
        buf = io.StringIO()
        saved = sys.stderr
        sys.stderr = buf
        try:
            limits = ghg.load_limits()
        finally:
            sys.stderr = saved
        return limits, buf.getvalue()

    def assert_defaults(self, limits):
        self.assertEqual(limits, {b: list(p) for b, p
                                  in ghg.DEFAULT_LIMITS.items()})

    def test_empty_window_list_rejected_and_reserve_refused(self):
        limits, err = self.load(json.dumps({"core": []}))
        self.assert_defaults(limits)
        self.assertIn("GHG_LIMITS_JSON", err)
        ledger = self.make_ledger({"core": []})
        self.assertIsNone(
            ledger.reserve_all([("core", 10000)], "tester", "api x"))

    def test_zero_cap_rejected(self):
        limits, err = self.load(json.dumps({"core": [[3600, 0]]}))
        self.assert_defaults(limits)
        self.assertIn("GHG_LIMITS_JSON", err)

    def test_negative_window_rejected(self):
        limits, err = self.load(json.dumps({"core": [[-60, 5]]}))
        self.assert_defaults(limits)
        self.assertIn("GHG_LIMITS_JSON", err)

    def test_bool_values_rejected(self):
        for raw in ({"core": [[True, 5]]}, {"core": [[60, True]]}):
            limits, err = self.load(json.dumps(raw))
            self.assert_defaults(limits)
            self.assertIn("GHG_LIMITS_JSON", err)

    def test_malformed_item_shapes_rejected(self):
        for raw in ('{"core": [[60]]}', '{"core": [[60, 5, 1]]}',
                    '{"core": [60, 5]}', '{"core": 5}',
                    '{"core": [["a", 5]]}', '{"core": [[1.5, 5]]}',
                    '{not json'):
            limits, err = self.load(raw)
            self.assert_defaults(limits)
            self.assertIn("GHG_LIMITS_JSON", err, raw)

    def test_non_dict_root_rejected(self):
        for raw in ("[]", "5", '"x"', "null"):
            limits, err = self.load(raw)
            self.assert_defaults(limits)
            self.assertIn("GHG_LIMITS_JSON", err, raw)

    def test_tightening_override_is_accepted(self):
        limits, _ = self.load(json.dumps(
            {"search": [[60, 5]],
             "content": [[60, 1], [3600, 300]]}))
        self.assertEqual(limits["search"], [(60, 5)])
        self.assertEqual(limits["content"], [(60, 1), (3600, 300)])

    def test_widening_override_is_rejected(self):
        limits, err = self.load(json.dumps({"search": [[60, 21]]}))
        self.assert_defaults(limits)
        self.assertIn("widens", err)

    def test_new_window_is_rejected(self):
        limits, err = self.load(json.dumps({"core": [[60, 10]]}))
        self.assert_defaults(limits)
        self.assertIn("built-in window", err)

    def test_dropping_a_window_is_rejected(self):
        limits, err = self.load(json.dumps({"content": [[60, 1]]}))
        self.assert_defaults(limits)
        self.assertIn("drops", err)

    def test_duplicate_window_is_rejected(self):
        limits, err = self.load(json.dumps(
            {"content": [[60, 1], [60, 2], [3600, 300]]}))
        self.assert_defaults(limits)
        self.assertIn("duplicated", err)

    def test_one_bad_bucket_rejects_whole_override(self):
        limits, _ = self.load(json.dumps(
            {"search": [[60, 5]], "core": []}))
        self.assert_defaults(limits)  # atomic: search not applied either

    def test_partial_override_preserves_unmentioned_buckets(self):
        limits, err = self.load(json.dumps({"search": [[60, 5]]}))
        self.assertEqual(err, "")
        self.assertEqual(limits["search"], [(60, 5)])
        for bucket in ("core", "graphql", "mutations"):
            if bucket in ghg.DEFAULT_LIMITS:
                self.assertEqual(limits[bucket],
                                 ghg.DEFAULT_LIMITS[bucket])
        self.assertEqual(limits["core"], [(3600, 3500)])
        self.assertEqual(limits["graphql"], [(3600, 3500)])
        self.assertEqual(set(limits), set(ghg.DEFAULT_LIMITS))

    def test_valid_override_applied_and_defaults_not_mutated(self):
        before = {b: list(p) for b, p in ghg.DEFAULT_LIMITS.items()}
        limits, err = self.load(json.dumps(
            {"content": [[60, 2], [3600, 9]]}))
        self.assertEqual(err, "")
        self.assertEqual(limits["content"], [(60, 2), (3600, 9)])
        limits["content"].append((1, 1))
        self.assertEqual(ghg.DEFAULT_LIMITS, before)
        self.assertEqual(ghg.DEFAULT_LIMITS["content"],
                         [(60, 40), (3600, 300)])

    def test_deeply_nested_json_rejected_without_fail_open(self):
        # Windows caps a single environment variable at 32767
        # characters; 5000 still exceeds json's recursion limit.
        depth = 5000 if os.name == "nt" else 200000
        deep = "[" * depth + "]" * depth
        limits, err = self.load(deep)
        self.assert_defaults(limits)
        self.assertIn("GHG_LIMITS_JSON", err)
        # Ledger still opens and enforces caps (never fails open).
        ledger = ghg.Ledger(self.root / "ghg.db")
        try:
            self.assertIsNone(
                ledger.reserve_all([("core", 10000)], "tester", "api x"))
        finally:
            ledger.close()

    def test_huge_int_rejected_without_overflow(self):
        huge = 1 << 63
        for raw in ({"core": [[huge, 10]]}, {"core": [[60, huge]]}):
            limits, err = self.load(json.dumps(raw))
            self.assert_defaults(limits)
            self.assertIn("GHG_LIMITS_JSON", err)

    def test_unknown_bucket_rejected_atomically(self):
        limits, err = self.load(json.dumps(
            {"search": [[60, 5]], "cor": [[60, 1]]}))
        self.assert_defaults(limits)
        self.assertIn("unknown bucket", err)


@unittest.skipIf(IS_WINDOWS, "POSIX permission bits do not apply on Windows")
class TestStateDirMode(CoreTestCase):
    """Issue #207 D9b: the state dir (ledger, traces) is owner-only."""

    def setUp(self):
        super().setUp()
        self.fresh = self.root / "fresh" / "state"
        self._old_umask = os.umask(0o022)

    def tearDown(self):
        os.umask(self._old_umask)
        super().tearDown()

    def mode(self, path):
        return path.stat().st_mode & 0o777

    def test_open_db_creates_state_dir_0700_under_umask_022(self):
        conn = ghg.open_db(self.fresh / "ghg.db")
        conn.close()
        self.assertEqual(self.mode(self.fresh), 0o700)

    def test_fallback_log_creates_state_dir_0700_under_umask_022(self):
        os.environ["GHG_STATE_DIR"] = str(self.fresh)
        ghg._fallback_log("trace line")
        self.assertEqual(self.mode(self.fresh), 0o700)
        self.assertIn("trace line", (self.fresh / "fallback.log").read_text())

    def test_existing_shared_dir_is_not_chmodded(self):
        # A configured dir or DB parent may be shared; chmodding it
        # would break unrelated users. Files are 0600 instead.
        self.fresh.mkdir(parents=True)
        os.chmod(self.fresh, 0o755)
        ghg._ensure_state_dir(self.fresh)
        self.assertEqual(self.mode(self.fresh), 0o755)
        ghg.open_db(self.fresh / "ghg.db").close()
        self.assertEqual(self.mode(self.fresh), 0o755)
        self.assertEqual(self.mode(self.fresh / "ghg.db"), 0o600)

    def test_fallback_log_is_0600_in_shared_dir(self):
        self.fresh.mkdir(parents=True)
        os.chmod(self.fresh, 0o755)
        os.environ["GHG_STATE_DIR"] = str(self.fresh)
        ghg._fallback_log("trace line")
        self.assertEqual(self.mode(self.fresh), 0o755)
        self.assertEqual(self.mode(self.fresh / "fallback.log"), 0o600)
        self.assertIn("trace line",
                      (self.fresh / "fallback.log").read_text())

    def test_ensure_state_dir_is_idempotent(self):
        ghg._ensure_state_dir(self.fresh)
        (self.fresh / "keep").write_text("x")
        ghg._ensure_state_dir(self.fresh)
        self.assertEqual(self.mode(self.fresh), 0o700)
        self.assertTrue((self.fresh / "keep").exists())

    def test_open_db_does_not_chmod_cwd_for_memory_or_bare_relative(self):
        cwd_dir = self.root / "cwd_probe"
        cwd_dir.mkdir()
        os.chmod(cwd_dir, 0o755)
        old_cwd = os.getcwd()
        os.chdir(cwd_dir)
        try:
            ghg.open_db(":memory:").close()
            self.assertEqual(self.mode(cwd_dir), 0o755)
            ghg.open_db("rel.db").close()
            self.assertEqual(self.mode(cwd_dir), 0o755)
        finally:
            os.chdir(old_cwd)


class ShimStateDirTests(unittest.TestCase):
    """The shim must not chmod the working directory (issue #207 D9b)."""

    @unittest.skipIf(IS_WINDOWS, "POSIX permission bits do not apply on Windows")
    def test_dot_state_dir_leaves_cwd_mode_alone(self):
        with tempfile.TemporaryDirectory(prefix="ghg-shim-") as tmp:
            cwd = Path(tmp) / "project"
            cwd.mkdir()
            os.chmod(cwd, 0o755)
            env = dict(os.environ)
            env["GHG_STATE_DIR"] = "."
            # portable no-op binary: /bin/true is Linux-only
            env["GHG_REAL_GH"] = shutil.which("true") or sys.executable
            r = subprocess.run(
                [str(shim_command()), "--help"],
                cwd=cwd, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(cwd.stat().st_mode & 0o777, 0o755)


if __name__ == "__main__":
    unittest.main()
