"""Consumers of a reconcile receipt's ``ok`` must not treat deferred work as a pass."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any

from pr_review_loop.tracker import generate_tracker_artifacts, read_xlsx_sheets


class TrackerReconcileStatusTests(unittest.TestCase):
    def _status(self, reconcile_receipt: dict[str, Any] | None) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            generate_tracker_artifacts(
                state_dir=state_dir,
                repos=[],
                prs_map={},
                gate_inventory={"repos": {}},
                census_receipt={},
                reconciliation={},
                witness={"seq": 0, "entry_hash": "a" * 64, "ts_utc": ""},
                reconcile_receipt=reconcile_receipt,
            )
            sheets = read_xlsx_sheets(state_dir / "standing-pr-review-tracker.xlsx")
        meta = dict(row[:2] for row in sheets["Ledger & Coverage"] if len(row) >= 2)
        return meta["Reconcile Status"]

    def test_deferred_reconcile_is_not_reported_as_pass(self) -> None:
        status = self._status(
            {"ok": True, "deferred": [{"reason": "comment_read_incomplete"}]}
        )
        self.assertEqual(status, "INCOMPLETE")

    def test_unknown_deferred_reconcile_is_not_reported_as_pass(self) -> None:
        status = self._status({"ok": True, "deferred": [{"reason": "unknown"}]})
        self.assertEqual(status, "INCOMPLETE")

    def test_clean_reconcile_is_reported_as_pass(self) -> None:
        self.assertEqual(self._status({"ok": True, "deferred": []}), "PASS")

    def test_failed_reconcile_is_reported_as_fail(self) -> None:
        self.assertEqual(self._status({"ok": False}), "FAIL")

    def test_missing_reconcile_is_reported_as_not_run(self) -> None:
        self.assertEqual(self._status(None), "not_run")


if __name__ == "__main__":
    unittest.main()
