"""Unit tests for the reserve-path hardening (plan Tasks 2+3).

Covers the GHG_RESERVE_PATIENCE_S knob parsing, the `<db>.lock`
flock file lifecycle (created beside a file DB, skipped for
:memory:), a reserve that out-waits a ~3 s exclusive lock under the
default patience, and sequential reserves from two Ledgers in one
process (no self-deadlock from the flock).

Stdlib `unittest` only.
"""

import contextlib
import importlib.util
import io
import json
import os
import sqlite3
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    import fcntl
except ImportError:  # platform without flock: the reserve lock is a no-op
    fcntl = None

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from _stub_helper import TempDir, write_stub  # noqa: E402

GHG_DIR = Path(__file__).resolve().parents[1]
GHG_PY = GHG_DIR / "ghg.py"


def load_ghg_module():
    spec = importlib.util.spec_from_file_location("ghg", GHG_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ghg = load_ghg_module()


class ReserveHardeningTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = TempDir(prefix="ghg-hardening-")
        self.root = Path(self.tmp.name)
        self.db_file = self.root / "ghg.db"
        self._saved_env = dict(os.environ)
        os.environ.pop("GHG_RESERVE_PATIENCE_S", None)
        os.environ.pop("GHG_LIMITS_JSON", None)

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._saved_env)
        self.doCleanups()
        self.tmp.cleanup()


class TestReservePatienceParsing(ReserveHardeningTestCase):
    def test_unset_defaults_to_twelve(self):
        os.environ.pop("GHG_RESERVE_PATIENCE_S", None)
        self.assertEqual(ghg.reserve_patience_s(), 12.0)

    def test_valid_value_honoured(self):
        os.environ["GHG_RESERVE_PATIENCE_S"] = "5.5"
        self.assertEqual(ghg.reserve_patience_s(), 5.5)
        os.environ["GHG_RESERVE_PATIENCE_S"] = "120"
        self.assertEqual(ghg.reserve_patience_s(), 120.0)

    def test_invalid_value_falls_back_to_default(self):
        for raw in ("abc", "", "1.5.2", "nan"):
            os.environ["GHG_RESERVE_PATIENCE_S"] = raw
            self.assertEqual(ghg.reserve_patience_s(), 12.0, raw)

    def test_out_of_range_falls_back_to_default(self):
        for raw in ("0", "-1", "120.5", "121", "inf"):
            os.environ["GHG_RESERVE_PATIENCE_S"] = raw
            self.assertEqual(ghg.reserve_patience_s(), 12.0, raw)

    def test_empty_string_warns_and_falls_back_unset_is_silent(self):
        # Rider: unset is the only silent path — a present-but-empty
        # value takes the same warned fallback as other invalid ones.
        os.environ["GHG_RESERVE_PATIENCE_S"] = ""
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(ghg.reserve_patience_s(), 12.0)
        self.assertIn("WARNING", stderr.getvalue())
        self.assertIn("GHG_RESERVE_PATIENCE_S", stderr.getvalue())
        os.environ.pop("GHG_RESERVE_PATIENCE_S", None)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(ghg.reserve_patience_s(), 12.0)
        self.assertEqual(stderr.getvalue(), "")


class TestReserveLockFile(ReserveHardeningTestCase):
    @unittest.skipIf(fcntl is None, "flock is POSIX-only")
    def test_reserve_creates_lock_file_beside_file_db(self):
        ledger = ghg.Ledger(self.db_file)
        try:
            ids = ledger.reserve_all([("core", 1)], "tester",
                                     "pr view 1")
            self.assertIsNotNone(ids)
        finally:
            ledger.close()
        self.assertTrue(
            Path(str(self.db_file) + ".lock").exists(),
            "reserve on a file DB must create <db>.lock beside it")

    def test_memory_ledger_creates_no_lock_file(self):
        ledger = ghg.Ledger(":memory:")
        try:
            ids = ledger.reserve_all([("core", 1)], "tester",
                                     "pr view 1")
            self.assertIsNotNone(ids)
        finally:
            ledger.close()
        self.assertFalse(Path(":memory:.lock").exists())
        self.assertEqual(list(self.root.glob("*.lock")), [])


class TestReserveLockExpiry(ReserveHardeningTestCase):
    @unittest.skipIf(fcntl is None, "flock is POSIX-only")
    def test_reserve_raises_gate_broken_when_lock_held_past_patience(self):
        lock_path = Path(str(self.db_file) + ".lock")
        fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            # A separate open file description conflicts with the
            # reserve path's flock even within this one process.
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.environ["GHG_RESERVE_PATIENCE_S"] = "0.3"
            ledger = ghg.Ledger(self.db_file)
            try:
                started = time.monotonic()
                with self.assertRaises(ghg.GateBroken):
                    ledger.reserve_all([("core", 1)], "tester",
                                       "pr view 1")
                elapsed = time.monotonic() - started
            finally:
                ledger.close()
            # The patience deadline, not an unbounded wait, governed.
            self.assertLess(elapsed, 5)
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)


class TestReserveWaitsOutExclusiveLock(ReserveHardeningTestCase):
    def test_reserve_succeeds_after_three_second_exclusive_hold(self):
        ledger = ghg.Ledger(self.db_file)
        ledger.close()
        acquired = threading.Event()

        def hold():
            # Created inside the thread: sqlite3 connections are
            # bound to their creating thread by default.
            blocker = sqlite3.connect(str(self.db_file),
                                      isolation_level=None, timeout=5)
            blocker.execute("BEGIN EXCLUSIVE")
            acquired.set()
            time.sleep(3)
            blocker.execute("ROLLBACK")
            blocker.close()

        holder = threading.Thread(target=hold)
        holder.start()
        try:
            self.assertTrue(acquired.wait(timeout=10))
            started = time.monotonic()
            ledger = ghg.Ledger(self.db_file)
            try:
                ids = ledger.reserve_all([("core", 1)], "tester",
                                         "pr view 1")
            finally:
                ledger.close()
            elapsed = time.monotonic() - started
            self.assertIsNotNone(ids)
            # The reserve really waited for the ~3 s hold to end.
            self.assertGreaterEqual(elapsed, 2.5)
            self.assertLess(elapsed, 6)
        finally:
            holder.join(timeout=15)


class TestTwoLedgersOneProcess(ReserveHardeningTestCase):
    def test_sequential_reserves_from_two_ledgers_both_succeed(self):
        first = ghg.Ledger(self.db_file)
        second = ghg.Ledger(self.db_file)
        try:
            ids_first = first.reserve_all([("core", 1)], "tester",
                                          "pr view 1")
            self.assertIsNotNone(ids_first)
            first.finalize(ids_first, "ok")
            ids_second = second.reserve_all([("core", 1)], "tester",
                                            "pr view 2")
            self.assertIsNotNone(ids_second)
            second.finalize(ids_second, "ok")
        finally:
            first.close()
            second.close()


class TestBusyTimeoutClamp(ReserveHardeningTestCase):
    def test_patience_bounds_blocking_sqlite_wait(self):
        ledger = ghg.Ledger(self.db_file)
        ledger.close()
        acquired = threading.Event()
        release = threading.Event()

        def hold():
            blocker = sqlite3.connect(str(self.db_file),
                                      isolation_level=None, timeout=5)
            blocker.execute("BEGIN EXCLUSIVE")
            acquired.set()
            release.wait(timeout=10)
            try:
                blocker.execute("ROLLBACK")
            except sqlite3.Error:
                pass
            blocker.close()

        holder = threading.Thread(target=hold, daemon=True)
        holder.start()
        try:
            self.assertTrue(acquired.wait(timeout=10))
            os.environ["GHG_RESERVE_PATIENCE_S"] = "0.5"
            ledger = ghg.Ledger(self.db_file)
            try:
                started = time.monotonic()
                with self.assertRaises(ghg.GateBroken):
                    ledger.reserve_all([("core", 1)], "tester",
                                       "pr view 1")
                elapsed = time.monotonic() - started
            finally:
                ledger.close()
            self.assertLess(elapsed, 2.5)
        finally:
            release.set()
            holder.join(timeout=15)

    def test_busy_timeout_restored_after_success_and_gate_broken(self):
        # After a successful reserve, the clamp is restored.
        ledger = ghg.Ledger(self.db_file)
        try:
            ids = ledger.reserve_all([("core", 1)], "tester",
                                     "pr view 1")
            self.assertIsNotNone(ids)
            row = ledger.conn.execute("PRAGMA busy_timeout").fetchone()
            self.assertEqual(row[0], 5000)
        finally:
            ledger.close()
        # After a GateBroken reserve, the clamp is also restored.
        ledger = ghg.Ledger(self.db_file)
        ledger.close()
        blocker = sqlite3.connect(str(self.db_file),
                                  isolation_level=None, timeout=5)
        blocker.execute("BEGIN EXCLUSIVE")
        try:
            os.environ["GHG_RESERVE_PATIENCE_S"] = "0.5"
            ledger = ghg.Ledger(self.db_file)
            try:
                with self.assertRaises(ghg.GateBroken):
                    ledger.reserve_all([("core", 1)], "tester",
                                       "pr view 1")
                row = ledger.conn.execute(
                    "PRAGMA busy_timeout").fetchone()
                self.assertEqual(row[0], 5000)
            finally:
                ledger.close()
        finally:
            blocker.execute("ROLLBACK")
            blocker.close()


STUB_GH = r"""#!/usr/bin/env python3
import sys

print("{}")
sys.exit(0)
"""


def _snapshot_payload(core_used=0):
    reset = int(time.time()) + 3600
    core = {"limit": 5000, "used": core_used,
            "remaining": 5000 - core_used, "reset": reset}
    return {"resources": {"core": core}, "rate": dict(core)}


class TestSnapshotRefreshReorder(ReserveHardeningTestCase):
    """Plan Task 4 (Design (c)): cache-present -> reserve before the
    opportunistic refresh, denied calls never refresh; no cache ->
    the refresh (first-use seed) still precedes the reserve."""

    def setUp(self):
        super().setUp()
        os.environ["GHG_STATE_DIR"] = str(self.root)
        os.environ.pop("GHG_BYPASS", None)
        self.stub = write_stub(self.root, STUB_GH)
        os.environ["GHG_REAL_GH"] = str(self.stub)

    @contextlib.contextmanager
    def _order_recorder(self, payload):
        """Record (reserve_all, _fetch_rate_limit) invocation order."""
        order = []
        orig_reserve = ghg.Ledger.reserve_all

        def reserve_spy(ledger, *args, **kwargs):
            order.append("reserve")
            return orig_reserve(ledger, *args, **kwargs)

        def fetch_spy(ledger, timeout=15):
            order.append("fetch")
            return payload

        with mock.patch.object(ghg.Ledger, "reserve_all", reserve_spy), \
                mock.patch.object(ghg.Ledger, "_fetch_rate_limit",
                                  fetch_spy):
            yield order

    def _seed_warm_cache(self):
        ledger = ghg.Ledger(self.db_file)
        try:
            ledger.meta_set("rate_limit",
                            json.dumps(_snapshot_payload()))
            # Stale: an opportunistic refresh, if it ran, would fetch.
            ledger.meta_set("rate_limit_fetched_at",
                            int(time.time()) - 3600)
            # A live seed anchors the reserve decision, so this
            # fixture stays on the reserve-first path; the
            # stale-cache/no-live-seed case refreshes first (see
            # the seed-renewal tests below, which overwrite this
            # seed with an expired one).
            now = int(time.time())
            ledger.meta_set("seed_core", 0)
            ledger.meta_set("seeded_at", now - 60)
            ledger.meta_set("seed_reset", now + 3600)
        finally:
            ledger.close()

    def _call_outcomes(self):
        conn = sqlite3.connect(str(self.db_file))
        try:
            return [row[0] for row in conn.execute(
                "SELECT outcome FROM calls ORDER BY id")]
        finally:
            conn.close()

    def test_warm_cache_reserve_precedes_refresh(self):
        self._seed_warm_cache()
        with self._order_recorder(_snapshot_payload()) as order:
            code, _out = ghg.gated_gh(["pr", "view", "7"], "tester")
        self.assertEqual(code, 0)
        self.assertEqual(order, ["reserve", "fetch"])
        self.assertEqual(self._call_outcomes(), ["ok"])

    def test_warm_cache_denial_never_fetches(self):
        self._seed_warm_cache()
        ledger = ghg.Ledger(self.db_file)
        try:
            ledger.conn.execute(
                "INSERT INTO calls (ts, actor, bucket, cost, argv,"
                " outcome) VALUES (?, 'tester', 'search', 1,"
                " 'search issues x', 'ok')", (int(time.time()),))
        finally:
            ledger.close()
        os.environ["GHG_LIMITS_JSON"] = json.dumps(
            {"search": [[60, 1]]})
        with self._order_recorder(_snapshot_payload()) as order:
            code, _out = ghg.gated_gh(["search", "issues", "x"],
                                      "tester")
        self.assertEqual(code, 75)
        self.assertEqual(order, ["reserve"])

    def _seed_core_seed(self, live):
        now = int(time.time())
        ledger = ghg.Ledger(self.db_file)
        try:
            ledger.meta_set("seed_core", 100)
            if live:
                ledger.meta_set("seeded_at", now - 1800)
                ledger.meta_set("seed_reset", now + 1800)
            else:
                ledger.meta_set("seeded_at", now - 7200)
                ledger.meta_set("seed_reset", now - 3600)
        finally:
            ledger.close()

    def test_stale_cache_expired_seed_refresh_precedes_reserve(self):
        # Codex P2 reproduction: with a stale cache and an expired
        # seed, reserving first spends with no active seed — the
        # ledger-only sum misses out-of-band GitHub usage — so the
        # refresh (which installs the renewed seed) must run before
        # the reserve, restoring pre-change seeding semantics.
        self._seed_warm_cache()
        self._seed_core_seed(live=False)
        with self._order_recorder(_snapshot_payload(4000)) as order:
            code, _out = ghg.gated_gh(["repo", "view"], "tester")
        self.assertEqual(code, 75)
        self.assertEqual(order, ["fetch", "reserve"])
        # Denied before exec: no `ok` row from the real-gh stub.
        self.assertEqual(self._call_outcomes(), ["denied"])

    def test_stale_cache_live_seed_reserve_precedes_refresh(self):
        # A live seed anchors the reserve decision, so the reorder
        # is preserved where it is safe.
        self._seed_warm_cache()
        self._seed_core_seed(live=True)
        with self._order_recorder(_snapshot_payload()) as order:
            code, _out = ghg.gated_gh(["pr", "view", "7"], "tester")
        self.assertEqual(code, 0)
        self.assertEqual(order, ["reserve", "fetch"])
        self.assertEqual(self._call_outcomes(), ["ok"])

    def test_cold_cache_seed_precedes_reserve(self):
        ledger = ghg.Ledger(self.db_file)
        try:
            self.assertFalse(ledger.has_cached_snapshot())
        finally:
            ledger.close()
        # The stubbed seed payload's core `used` exceeds the core
        # cap, so the first gated call can only be denied if the
        # seed landed before the reserve decision.
        with self._order_recorder(_snapshot_payload(4000)) as order:
            code, _out = ghg.gated_gh(["repo", "view"], "tester")
        self.assertEqual(code, 75)
        self.assertEqual(order, ["fetch", "reserve"])


if __name__ == "__main__":
    unittest.main()
