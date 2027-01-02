"""Deterministic API interleavings against the temporary on-disk index."""
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from pr_review_loop.canonical import population_digest, scope_digest
from pr_review_loop.census import prune_state_index_to_scope, run_fleet_pr_census
from pr_review_loop.stage1 import run_validate_job
from pr_review_loop.storage import (
    JobLockBusyError, Ledger, PRLock, PRLockBusyError, StateIndex, StateValidationError,
    StaleFencingTokenError, default_pr_record, reap_expired_lease,
)


class MergeTests(unittest.TestCase):
    repo = "example/review"
    key = "example/review#1"
    pin = dict(head_sha="abc", patch_id="patch", base_tree_sha="base")
    hour = "2026-12-10T06Z"
    stamp = "2026-12-10T06"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.index = StateIndex(self.root)
        self.lock = PRLock(self.root, self.repo, 1)
        self.ledger = Ledger(self.root)
        self.ledger.init_genesis("init")
        self.record = default_pr_record(repo=self.repo, pr_number=1, head_sha="abc")
        self.record.update(self.pin, tripwire_flagged=True, tripwire_reason="previous")
        self.index.upsert_pr(self.key, self.record)
        data = self.index.load()
        data.update(census_generation="g1", generation_id="g1")
        self.index.path.write_text(json.dumps(data))
        self.trip = self.root / "tripwire_state.json"
        self.trip.write_text(json.dumps({"prs": {self.key: {"active_flag": True}}}))
        self.receipt = self.root / "census_receipt.json"
        binding = dict(
            schema_version=2, release_id="v2.3-m2", generation_id="g1",
            census_generation="g1", hour_slot=self.hour, hour_slot_utc=self.hour,
            hour_slot_chicago="2026-12-10T00", scope_sha256=scope_digest([self.repo]),
            population_sha256=population_digest([[self.repo, 1, "abc"]]),
            completed_at=self.stamp + ":00:00Z",
        )
        self.receipt.write_text(json.dumps(dict(binding, status="COMPLETE",
                                                slot_id="original", open_pr_count=1)))
        # The v2 manifest must describe the single open PR seeded above; without it
        # validate bars at missing_census_manifest and the merge tests pass vacuously.
        manifest = dict(binding, status="COMPLETE", scope=[self.repo],
                        open_prs=[[self.repo, 1, "abc"]],
                        per_repo_counts={self.repo: 1})
        (self.root / "manifests").mkdir(exist_ok=True)
        (self.root / "manifests" / "g1.json").write_text(json.dumps(manifest))
        (self.root / "census_manifest.json").write_text(json.dumps(manifest))

    def grant(self):
        return self.index.grant_lease(self.key, pin=self.pin, expected_fencing_token=0,
                                      lease_holder="worker", now_utc=self.stamp + ":00:00Z")

    def census(self, race=lambda: None, head="abc", base="main", complete=True, cache=None,
               numbers=(1,)):
        def fetch(*args, **kwargs):
            race()
            return SimpleNamespace(items=[dict(number=n, head={"sha": head},
                                              base={"ref": base}, title="new")
                                          for n in numbers],
                                   complete=complete, error=None, budget_denied=False,
                                   pages_verified=1, cache_hits_304=0, cache_misses_200=1)

        return run_fleet_pr_census(
            SimpleNamespace(rest_paginated_etag=fetch), state_dir=self.root,
            repos=[dict(full_name=self.repo, coverage_status="deep_loop")],
            slot_id="census", hour_slot=self.hour, ledger=self.ledger, etag_cache=cache)["receipt"]

    def reject_validation(self, race):
        before = self.trip.read_bytes()

        def graphql(query):
            race()
            node = dict(headRefOid="abc", autoMergeRequest=None, mergeable="MERGEABLE",
                        mergeStateStatus="CLEAN", commits={"nodes": [{"commit": {
                            "statusCheckRollup": {"state": "SUCCESS"}}}]},
                        reviewThreads=dict(totalCount=0, nodes=[], pageInfo=dict(
                            hasNextPage=False, endCursor=None)))
            return {"data": {"p0": {"pullRequest": node}}}

        result = run_validate_job(SimpleNamespace(graphql=graphql), self.root, hour_slot=self.hour)
        self.assertNotEqual(result["status"], "COMPLETE")
        # The rejection must come from the race, not from a fixture lacking evidence.
        self.assertEqual(result.get("unknown_evidence", {}), {})
        self.assertIn("state_conflict", result["reason"])
        self.assertEqual(self.trip.read_bytes(), before)
        self.assertTrue(self.index.get_pr(self.key)["tripwire_flagged"])
        self.assertNotIn("TRIPWIRE_CLEARED", [e["event_type"] for e in self.ledger.read_all()])
        self.assertNotIn("COMPLETE", (self.root / "validate_history.jsonl").read_text())

    def test_validation_rejects_renewal(self):
        lease = self.grant()
        self.reject_validation(lambda: self.index.heartbeat_lease(
            self.key, lease, now_utc=self.stamp + ":05:00Z"))
        self.assertEqual(self.index.get_pr(self.key)["lease_expires_at"], self.stamp + ":35:00Z")

    def test_validation_rejects_same_head_new_generation(self):
        self.census()
        self.reject_validation(self.census)

    def test_validation_rejects_receipt_replacement(self):
        self.reject_validation(lambda: self.receipt.write_text("{}"))

    def test_validation_rejects_head_change(self):
        self.reject_validation(lambda: self.index.update_pr(self.key, {"head_sha": "other"}))
        self.assertEqual(self.index.get_pr(self.key)["head_sha"], "other")

    def test_busy_pr_prevents_validation(self):
        with self.lock.hold(non_blocking=True):
            self.reject_validation(lambda: None)

    def test_census_merges_concurrent_verdict_and_owner_hold(self):
        def judge():
            self.index.update_pr(self.key, dict(verdict="DO NOT MERGE", loop_state="AWAITING_OWNER"))
        self.assertEqual(self.census(judge)["status"], "COMPLETE")
        row = self.index.get_pr(self.key)
        self.assertEqual((row["title"], row.get("verdict"), row["loop_state"]),
                         ("new", "DO NOT MERGE", "AWAITING_OWNER"))

    def test_census_preserves_distinct_pr_and_insertion(self):
        other = "example/other#2"
        self.index.upsert_pr(other, dict(self.record, repo="example/other", pr_number=2))

        def change():
            self.index.update_pr(other, {"case_watch": True})
            self.index.upsert_pr("example/other#3", dict(self.record, repo="example/other", pr_number=3))
        self.census(change)
        self.assertTrue(self.index.get_pr(other)["case_watch"])
        self.assertIsNone(self.index.get_pr(other)["vanished_at"])
        self.assertIsNotNone(self.index.get_pr("example/other#3"))

    def test_census_rejects_newer_head_without_vanishing_absent_pr(self):
        other = "example/review#2"
        self.index.upsert_pr(other, dict(self.record, pr_number=2))
        result = self.census(lambda: self.index.update_pr(self.key, {"head_sha": "later"}))
        self.assertEqual(result["status"], "PARTIAL")
        self.assertEqual(self.index.get_pr(self.key)["head_sha"], "later")
        self.assertIsNone(self.index.get_pr(other)["vanished_at"])

    def test_census_invalidates_verdict_on_head_change(self):
        self.index.update_pr(self.key, dict(verdict="MERGE-READY", last_judged_pin=self.pin, clean_rounds=2))
        self.census(head="new")
        row = self.index.get_pr(self.key)
        self.assertEqual((row["loop_state"], row["clean_rounds"], row.get("verdict")), ("STALE", 0, None))

    def test_census_retarget_invalidates_pin_and_judgment(self):
        self.index.update_pr(self.key, dict(verdict="MERGE-READY", last_judged_pin=self.pin,
                                            clean_rounds=2))
        self.census(base="develop")
        row = self.index.get_pr(self.key)
        self.assertEqual(row["base_ref"], "develop")
        self.assertEqual((row["patch_id"], row["base_tree_sha"]), (None, None))
        self.assertEqual((row["loop_state"], row["clean_rounds"], row.get("verdict")),
                         ("STALE", 0, None))

    def test_census_retarget_supersedes_lease_bound_to_old_diff(self):
        self.index.update_pr(self.key, dict(verdict="MERGE-READY", last_judged_pin=self.pin,
                                            clean_rounds=2))
        lease = self.grant()
        self.census(base="develop")
        row = self.index.get_pr(self.key)
        self.assertEqual(row["worker_lease"], lease)
        self.assertEqual((row["patch_id"], row["base_tree_sha"]), (None, None))
        self.assertNotEqual(lease["pin"], {k: row[k] for k in ("head_sha", "patch_id", "base_tree_sha")})
        self.assertEqual((row["clean_rounds"], row.get("verdict")), (0, None))

        reaped = reap_expired_lease(self.index, self.ledger, self.repo, 1,
                                    slot_id="rec", now_utc="2026-12-10T07:00:00Z")
        self.assertTrue(reaped["reaped"])
        self.assertIsNone(reaped["pr"]["worker_lease"])
        self.assertEqual(reaped["pr"]["attempt_count"], 0)
        self.assertEqual(reaped["pr"]["loop_state"], "QUEUED")
        expired = [e for e in self.ledger.read_all() if e["event_type"] == "LEASE_EXPIRED"]
        self.assertEqual(expired[-1]["payload"]["reason"], "superseded")

    def test_census_same_base_keeps_pin_and_judgment(self):
        self.index.update_pr(self.key, dict(verdict="MERGE-READY", last_judged_pin=self.pin,
                                            clean_rounds=2))
        self.census(base="main")
        row = self.index.get_pr(self.key)
        self.assertEqual((row["patch_id"], row["base_tree_sha"]), ("patch", "base"))
        self.assertEqual((row["loop_state"], row["clean_rounds"], row.get("verdict")),
                         ("QUEUED", 2, "MERGE-READY"))

    def test_census_first_base_ref_record_does_not_invalidate(self):
        self.index.update_pr(self.key, dict(base_ref=None, verdict="MERGE-READY",
                                            last_judged_pin=self.pin, clean_rounds=2))
        self.census(base="main")
        row = self.index.get_pr(self.key)
        self.assertEqual(row["base_ref"], "main")
        self.assertEqual((row["patch_id"], row["base_tree_sha"]), ("patch", "base"))
        self.assertEqual((row["clean_rounds"], row.get("verdict")), (2, "MERGE-READY"))

    def test_busy_census_protects_legacy_evidence(self):
        self.lock.meta_path.write_bytes(b"legacy")
        with self.lock.hold(non_blocking=True):
            self.assertEqual(self.census()["status"], "PARTIAL")
        self.assertEqual(self.census(complete=False)["status"], "PARTIAL")
        self.assertIsNone(self.index.get_pr(self.key)["vanished_at"])
        self.assertEqual(self.lock.meta_path.read_bytes(), b"legacy")

    def test_prune_cannot_remove_granted_pr(self):
        lease = self.grant()
        self.assertEqual(prune_state_index_to_scope(self.root, set()), [])
        self.assertEqual(self.index.get_pr(self.key)["worker_lease"], lease)

    def test_generic_writes_respect_pr_exclusion(self):
        with self.lock.hold(non_blocking=True), self.assertRaises(PRLockBusyError):
            self.index.update_pr(self.key, {"title": "change"})

    def test_stale_upsert_rejected_after_owner_change(self):
        old = self.index.get_pr(self.key)
        self.index.update_pr(self.key, {"loop_state": "AWAITING_OWNER"})
        with self.assertRaises(StateValidationError):
            self.index.upsert_pr(self.key, old)

    def _make_legacy(self, **changes):
        """Model a row written by the old release: no revision field."""
        data = self.index.load()
        row = dict(data["prs"][self.key], **changes)
        row.pop("revision", None)
        data["prs"][self.key] = row
        self.index.path.write_text(json.dumps(data))
        return row

    def test_legacy_row_without_revision_is_replaceable_once(self):
        legacy = self._make_legacy(title="legacy")
        self.assertNotIn("revision", self.index.get_pr(self.key))
        updated = self.index.upsert_pr(self.key, dict(legacy, title="replaced"))
        self.assertEqual(updated["title"], "replaced")
        self.assertTrue(updated.get("revision"))
        # The pre-write snapshot is now stale; it must not overwrite the new row.
        with self.assertRaises(StateValidationError):
            self.index.upsert_pr(self.key, legacy)

    def test_legacy_grant_without_revision_stays_protected(self):
        lease = self.grant()
        legacy = self._make_legacy()
        self.assertEqual(legacy["worker_lease"], lease)
        raw = self.index.path.read_bytes()
        for data in (dict(legacy, worker_lease=None),
                     dict(legacy, fencing_token=0),
                     dict(legacy, loop_state="QUEUED"),
                     dict(legacy, lease_holder="other")):
            self.index.path.write_bytes(raw)
            with self.subTest(data=data):
                with self.assertRaises((StateValidationError, StaleFencingTokenError)):
                    self.index.upsert_pr(self.key, data)
        self.assertEqual(self.index.path.read_bytes(), raw)

    def test_generic_writes_cannot_change_grant_or_rollback_token(self):
        stale = self.index.get_pr(self.key)
        lease = self.grant()
        granted = self.index.path.read_bytes()
        for expectation in (None, 1):
            for action, data in [(self.index.upsert_pr, stale),
                                 (self.index.update_pr, {"worker_lease": None}),
                                 (self.index.update_pr, {"lease_holder": "other"}),
                                 (self.index.update_pr, {"fencing_token": 0}),
                                 (self.index.update_pr, {"fencing_token": True}),
                                 (self.index.update_pr, {"head_sha": "other"})]:
                self.index.path.write_bytes(granted)
                with self.subTest(data=data, expected=expectation):
                    with self.assertRaises((StateValidationError, StaleFencingTokenError)):
                        action(self.key, data, expected_fencing_token=expectation)
        self.assertEqual(self.index.get_pr(self.key).get("worker_lease"), lease)

    def test_released_fence_cannot_be_rolled_back(self):
        self.index.release_lease(self.key, self.grant(), now_utc=self.stamp + ":01:00Z")
        with self.assertRaises((StateValidationError, StaleFencingTokenError)):
            self.index.update_pr(self.key, {"fencing_token": 1}, expected_fencing_token=2)

    def test_census_updates_leased_head_and_keeps_grant(self):
        lease = self.grant()
        leased = self.index.get_pr(self.key)
        self.assertEqual(self.census(head="new")["status"], "COMPLETE")
        row = self.index.get_pr(self.key)
        self.assertEqual(row["head_sha"], "new")
        for field in ("worker_lease", "lease_holder", "lease_holder_pid", "lease_expires_at",
                      "fencing_token", "attempt_count", "attempt_pin", "loop_state"):
            self.assertEqual(row.get(field), leased.get(field), field)
        self.assertIsNone(row["vanished_at"])

        # Validation proceeds past the census barrier for the leased row.
        def graphql(query):
            node = dict(headRefOid="new", autoMergeRequest=None, mergeable="MERGEABLE",
                        mergeStateStatus="CLEAN", commits={"nodes": [{"commit": {
                            "statusCheckRollup": {"state": "SUCCESS"}}}]},
                        reviewThreads=dict(totalCount=0, nodes=[], pageInfo=dict(
                            hasNextPage=False, endCursor=None)))
            return {"data": {"p0": {"pullRequest": node}}}

        result = run_validate_job(SimpleNamespace(graphql=graphql), self.root, hour_slot=self.hour)
        self.assertNotEqual(result["status"], "WAITING_ON_CENSUS")

        # The obsolete worker's late writes against the old head/lease are still rejected.
        with self.assertRaises(StateValidationError):
            self.index.heartbeat_lease(self.key, lease, now_utc=self.stamp + ":05:00Z")
        with self.assertRaises(StateValidationError):
            self.index.release_lease(self.key, lease, now_utc=self.stamp + ":06:00Z")
        with self.assertRaises(StateValidationError):
            self.index.update_pr(self.key, {"head_sha": "abc"})

    def test_census_does_not_vanish_leased_row(self):
        lease = self.grant()
        self.assertEqual(self.census(numbers=())["status"], "COMPLETE")
        row = self.index.get_pr(self.key)
        self.assertEqual(row["state"], "open")
        self.assertIsNone(row["vanished_at"])
        self.assertEqual(row["worker_lease"], lease)

    def test_census_rejects_unseen_open_insertion_in_scope(self):
        other = "example/review#2"
        result = self.census(lambda: self.index.upsert_pr(other, dict(self.record, pr_number=2)))
        self.assertEqual(result["status"], "PARTIAL")
        self.assertIsNone(self.index.get_pr(other)["vanished_at"])

    def test_prune_preserves_owner_hold_and_released_fence(self):
        self.index.release_lease(self.key, self.grant(), now_utc=self.stamp + ":01:00Z")
        self.index.upsert_pr("example/review#2", dict(self.record, pr_number=2,
                                                       loop_state="AWAITING_OWNER"))
        self.assertEqual(prune_state_index_to_scope(self.root, set()), [])
        self.assertEqual(self.index.get_pr(self.key)["fencing_token"], 2)

    def test_substantive_change_clears_verdict_but_repin_keeps_it(self):
        self.index.update_pr(self.key, dict(verdict="MERGE-READY", last_judged_pin=self.pin))
        same = self.index.apply_head_change(self.key, new_head_sha="same", new_patch_id="patch",
                                            new_base_tree_sha="base")
        self.assertEqual(same["verdict"], "MERGE-READY")
        self.index.apply_head_change(self.key, new_head_sha="new", new_patch_id="new-patch",
                                     new_base_tree_sha="base")
        self.assertEqual(self.census(head="new")["status"], "COMPLETE")
        self.assertIsNone(self.index.get_pr(self.key)["verdict"])

    def test_head_change_keeps_quarantine(self):
        self.index.update_pr(self.key, {"loop_state": "QUARANTINED"})
        changed = self.index.apply_head_change(self.key, new_head_sha="new", new_patch_id="new",
                                               new_base_tree_sha="base")
        self.assertEqual(changed["loop_state"], "QUARANTINED")
        self.assertFalse(self.index.is_admissible(changed))

    def test_second_lease_attempts_survive_case_watch_and_generic_updates(self):
        def reap():
            return reap_expired_lease(self.index, self.ledger, self.repo, 1,
                                      slot_id="rec", now_utc=self.stamp + ":31:00Z")["pr"]

        self.grant()
        self.assertEqual(reap()["attempt_count"], 1)
        self.index.grant_lease(self.key, pin=self.pin, expected_fencing_token=2,
                               lease_holder="next", now_utc=self.stamp + ":00:00Z")
        for fields in ({"attempt_count": 0}, {"attempt_pin": None}):
            with self.subTest(fields=fields), self.assertRaises(StateValidationError):
                self.index.update_pr(self.key, fields, expected_fencing_token=3)
        with self.subTest(action="case_watch"), self.assertRaises(StateValidationError):
            self.index.promote_case_watch(self.key, self.ledger, slot_id="watch")
        parked = reap()
        self.assertEqual((parked["attempt_count"], parked["loop_state"]), (2, "AWAITING_OWNER"))

    def test_direct_census_excludes_writers_through_receipt_publication(self):
        def before_receipt():
            with self.assertRaises(JobLockBusyError):
                self.census(complete=False)

        receipt = self.census(cache=SimpleNamespace(save=before_receipt))
        self.assertEqual(json.loads(self.receipt.read_text()), receipt)
        self.assertEqual(self.index.load()["census_generation"], receipt["census_generation"])
        self.assertEqual(len((self.root / "census_history.jsonl").read_text().splitlines()), 1)

    def test_waiting_validation_preserves_warning_count(self):
        self.census(complete=False)
        result = run_validate_job(None, self.root, hour_slot=self.hour)
        self.assertEqual(result["status"], "WAITING_ON_CENSUS")
        self.assertEqual(result["tripwire_flagged_count"], 1)
        self.assertEqual(json.loads((self.root / "validate_history.jsonl").read_text())
                         ["tripwire_flagged_count"], 1)


class HeadlessCensusTests(unittest.TestCase):
    """P3-b: a REST item without head.sha is incomplete enumeration, never a row value."""

    repo = "example/review"
    key = "example/review#1"
    absent = "example/review#2"
    hour = "2026-12-10T06Z"
    stamp = "2026-12-10T06"
    pin = dict(head_sha="abc", patch_id="patch", base_tree_sha="base")
    variants = (("missing", {}), ("null", {"sha": None}), ("empty", {"sha": ""}))

    def _root(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        index = StateIndex(root)
        row = default_pr_record(repo=self.repo, pr_number=1, head_sha="abc")
        row.update(self.pin)
        index.upsert_pr(self.key, row)
        index.upsert_pr(self.absent, dict(row, pr_number=2))
        ledger = Ledger(root)
        ledger.init_genesis("init")
        return root, index, ledger

    def _census(self, root, ledger, head_obj):
        def fetch(*args, **kwargs):
            return SimpleNamespace(
                items=[dict(number=1, head=head_obj, title="census", base={"ref": "main"},
                            user={"login": "u"}, html_url="https://example/1", draft=False,
                            created_at="2026-12-10T00:00:00Z",
                            updated_at="2026-12-10T00:00:00Z", auto_merge=None)],
                complete=True, error=None, budget_denied=False,
                pages_verified=1, cache_hits_304=0, cache_misses_200=1,
            )

        return run_fleet_pr_census(
            SimpleNamespace(rest_paginated_etag=fetch),
            repos=[dict(full_name=self.repo, coverage_status="deep_loop")],
            state_dir=root, slot_id="census", hour_slot=self.hour, ledger=ledger,
        )["receipt"]

    def test_headless_item_leaves_unleased_row_and_head_unchanged(self):
        for label, head_obj in self.variants:
            with self.subTest(head=label):
                root, index, ledger = self._root()
                before = index.get_pr(self.key)
                receipt = self._census(root, ledger, head_obj)
                self.assertEqual(receipt["status"], "PARTIAL")
                self.assertEqual(index.get_pr(self.key), before)
                # No vanish marking for the repo whose enumeration is incomplete.
                self.assertIsNone(index.get_pr(self.absent)["vanished_at"])

    def test_headless_item_leaves_leased_row_and_lease_unchanged(self):
        for label, head_obj in self.variants:
            with self.subTest(head=label):
                root, index, ledger = self._root()
                lease = index.grant_lease(self.key, pin=self.pin, expected_fencing_token=0,
                                          lease_holder="worker", now_utc=self.stamp + ":00:00Z")
                before = index.get_pr(self.key)
                receipt = self._census(root, ledger, head_obj)
                self.assertEqual(receipt["status"], "PARTIAL")
                after = index.get_pr(self.key)
                self.assertEqual(after["head_sha"], "abc")
                self.assertEqual(after["worker_lease"], lease)
                for field in ("worker_lease", "lease_holder", "lease_holder_pid",
                              "lease_expires_at", "fencing_token", "attempt_count",
                              "attempt_pin", "loop_state"):
                    self.assertEqual(after.get(field), before.get(field), field)

    def test_valid_head_census_stays_complete(self):
        root, index, ledger = self._root()
        receipt = self._census(root, ledger, {"sha": "def"})
        self.assertEqual(receipt["status"], "COMPLETE")
        self.assertEqual(index.get_pr(self.key)["head_sha"], "def")
