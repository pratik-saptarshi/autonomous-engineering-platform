"""Unit tests for the reserve-path hardening (plan Tasks 2+3).

Covers the GHG_RESERVE_PATIENCE_S knob parsing, the `<db>.lock`
flock file lifecycle (created beside a file DB, skipped for
:memory:), a reserve that out-waits a ~3 s exclusive lock under the
default patience, and sequential reserves from two Ledgers in one
process (no self-deadlock from the flock).

Stdlib `unittest` only.
"""

import importlib.util
import os
import sqlite3
import sys
import threading
import time
import unittest
from pathlib import Path

_TESTS_DIR = Path(__file__).resolve().parent
if str(_TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(_TESTS_DIR))

from _stub_helper import TempDir  # noqa: E402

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


class TestReserveLockFile(ReserveHardeningTestCase):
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


if __name__ == "__main__":
    unittest.main()
