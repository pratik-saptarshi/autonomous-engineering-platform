"""Cutover compatibility: a legacy state directory through census, validate and reconcile."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pr_review_loop.stage1 as stage1
from pr_review_loop.census import run_fleet_pr_census
from pr_review_loop.stage1 import run_reconcile_job, run_validate_job
from pr_review_loop.storage import Ledger, StateIndex, default_pr_record

REPO = "example/review"
# The old release wrote a Chicago wall-hour with no Z and no census_generation.
HOUR = "2026-12-10T02"
# 02:00 America/Chicago (CST) is 08:00Z; the cutover validate runs in that UTC hour.
CUTOVER_HOUR = "2026-12-10T08Z"
CUTOVER_NOW = "2026-12-10T08:12:00Z"
HEAD = "abc123"
CREATED = "2026-12-01T00:00:00Z"
UPDATED = "2026-12-10T00:00:00Z"


def legacy_row(number, *, flagged=False, reason=None):
    """A row as the old release wrote it: no revision or worker-lease fields."""
    row = default_pr_record(repo=REPO, pr_number=number, head_sha=HEAD,
                            title="old title", created_at=CREATED, updated_at=UPDATED)
    row.update(patch_id="patch", base_tree_sha="base", auto_merge_armed=flagged,
               tripwire_flagged=flagged, tripwire_reason=reason,
               tripwire_arming_count=1 if flagged else 0)
    for field in ("revision", "worker_lease", "attempt_pin", "evidence_unknown"):
        row.pop(field, None)
    return row


class LegacyClient:
    """Faked API boundaries: REST census pages and the GraphQL validation batch."""

    def __init__(self):
        self.rest_reads = []

    def rest_paginated_etag(self, cache, *, cache_scope, endpoint_base, per_page):
        assert endpoint_base.startswith(f"repos/{REPO}/pulls")
        items = []
        for number in (1, 2):
            items.append(dict(
                number=number, head={"sha": HEAD}, base={"ref": "main"},
                title=f"fresh title {number}", user={"login": "author"},
                html_url=f"https://example/{number}", draft=False,
                created_at=CREATED, updated_at=UPDATED,
                # row 1 keeps its armed auto-merge, so its alarm stays provable
                auto_merge={"merge_method": "squash"} if number == 1 else None,
            ))
        return SimpleNamespace(items=items, complete=True, error=None, budget_denied=False,
                               pages_verified=1, cache_hits_304=0, cache_misses_200=1)

    def graphql(self, query):
        nodes = []
        for number in (1, 2):
            flagged = number == 1
            nodes.append({
                "headRefOid": HEAD,
                "mergeable": "MERGEABLE",
                "mergeStateStatus": "CLEAN",
                "isDraft": False,
                "createdAt": CREATED,
                "updatedAt": UPDATED,
                "autoMergeRequest": (dict(mergeMethod="SQUASH", enabledAt=UPDATED,
                                          enabledBy={"login": "owner"}) if flagged else None),
                "reviewThreads": dict(
                    totalCount=1 if flagged else 0,
                    nodes=[dict(id="T1", isResolved=False)] if flagged else [],
                    pageInfo=dict(hasNextPage=False, endCursor=None)),
                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
            })
        return {"data": {f"p{i}": {"pullRequest": node} for i, node in enumerate(nodes)}}

    def rest_get_optional_json(self, path):
        self.rest_reads.append(path)
        return {"auto_merge": dict(merge_method="squash", enabled_at=UPDATED,
                                   enabled_by={"login": "owner"})}


class LegacyCutoverTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.index = StateIndex(self.root)
        self.key = f"{REPO}#1"
        self.index.path.write_text(json.dumps({
            "version": 1, "updated_at": None,
            "prs": {
                self.key: legacy_row(1, flagged=True, reason="unresolved_threads:1"),
                f"{REPO}#2": legacy_row(2),
            },
        }))
        (self.root / "pr_lock").mkdir(exist_ok=True)
        (self.root / "tripwire_state.json").write_text(json.dumps({
            "version": 1, "updated_at": UPDATED,
            "prs": {self.key: {
                "was_armed": True, "arming_count": 1, "active_flag": True,
                "active_signature": {"armed": True, "enabled_at": UPDATED,
                                     "reasons": ["unresolved_threads:1"]},
            }},
        }))
        # First-hour receipt from the old writer: it has no census_generation.
        (self.root / "census_receipt.json").write_text(json.dumps({
            "status": "COMPLETE", "hour_slot": HOUR, "slot_id": "old", "open_pr_count": 2,
        }))
        self.ledger = Ledger(self.root)
        self.ledger.init_genesis("legacy")
        self.client = LegacyClient()

    def test_cutover_legacy_receipt_is_accepted_in_its_hour(self):
        """D-01: the old release's generation-less receipt is accepted once, at cutover."""
        result = run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertEqual(result["status"], "COMPLETE")
        self.assertIsNone(result["census_generation"])
        self.assertFalse(result["evidence_eligible"])
        self.assertEqual(result["hour_slot"], CUTOVER_HOUR)
        self.assertEqual(result["hour_slot_utc"], CUTOVER_HOUR)
        self.assertEqual(result["hour_slot_chicago"], HOUR)

    def test_generationless_receipt_is_not_accepted_in_a_later_hour(self):
        # The cutover receipt is bound to its hour even with --allow-stale-hour.
        result = run_validate_job(self.client, self.root, hour_slot="2026-12-10T09Z",
                                  now_utc=CUTOVER_NOW, require_current_hour=False)
        self.assertEqual(result["status"], "WAITING_ON_CENSUS")

    def test_generationless_receipt_is_accepted_only_once(self):
        first = run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertEqual(first["status"], "COMPLETE")
        second = run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertEqual(second["status"], "WAITING_ON_CENSUS")

    def test_marker_is_written_only_after_the_validation_receipt_is_durable(self):
        """P3-c: a failed validate_receipt write must not consume the D-01 grace."""
        real_write = stage1.atomic_write_json

        def fail_receipt_write(path, obj, **kwargs):
            if Path(path).name == "validate_receipt.json":
                raise OSError("forced validate_receipt write failure")
            return real_write(path, obj, **kwargs)

        with mock.patch.object(stage1, "atomic_write_json", side_effect=fail_receipt_write):
            with self.assertRaises(OSError):
                run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)

        marker = self.root / "legacy_census_receipt_consumed.json"
        self.assertFalse(marker.exists())
        self.assertFalse((self.root / "validate_receipt.json").exists())

        # Same hour retry still owns the grace, and a success consumes it exactly once.
        retry = run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertEqual(retry["status"], "COMPLETE")
        self.assertTrue(marker.exists())
        again = run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertEqual(again["status"], "WAITING_ON_CENSUS")
        self.assertEqual(again["reason"], "legacy_receipt_already_consumed")

    def test_legacy_directory_survives_census_validate_reconcile(self):
        # First hour: validate accepts the generation-less receipt.
        first = run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertEqual(first["status"], "COMPLETE")
        self.assertIsNone(first["census_generation"])
        self.assertFalse(first["evidence_eligible"])
        row = self.index.get_pr(self.key)
        self.assertTrue(row["tripwire_flagged"])
        self.assertEqual(row["unresolved_threads"], 1)
        self.assertTrue(row.get("revision"))

        # Census binds a generation and updates legacy rows in place.
        census = run_fleet_pr_census(
            self.client, repos=[dict(full_name=REPO, coverage_status="deep_loop")],
            state_dir=self.root, slot_id="census", hour_slot=CUTOVER_HOUR, ledger=self.ledger,
            now_utc=CUTOVER_NOW,
        )["receipt"]
        self.assertEqual(census["status"], "COMPLETE")
        self.assertEqual(self.index.load()["census_generation"], census["census_generation"])
        row = self.index.get_pr(self.key)
        self.assertEqual(row["title"], "fresh title 1")
        self.assertTrue(row["tripwire_flagged"])
        self.assertEqual(row["tripwire_reason"], "unresolved_threads:1")

        # Validate again against the bound generation; the alarm survives.
        second = run_validate_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertEqual(second["status"], "COMPLETE")
        self.assertEqual(second["census_generation"], census["census_generation"])
        self.assertTrue(self.index.get_pr(self.key)["tripwire_flagged"])

        # Reconcile needs no recovery and leaves the alarm in place.
        reconcile = run_reconcile_job(self.client, self.root, hour_slot=CUTOVER_HOUR, now_utc=CUTOVER_NOW)
        self.assertTrue(reconcile["ok"])
        self.assertEqual(reconcile["deferred"], [])
        self.assertEqual(reconcile["reaped_leases"], [])
        self.assertTrue(self.index.get_pr(self.key)["tripwire_flagged"])
        self.assertEqual(list((self.root / "pr_lock").glob("*.meta.json")), [])


if __name__ == "__main__":
    unittest.main()
