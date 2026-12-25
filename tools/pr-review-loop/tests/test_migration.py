"""MS-3.3 / F-08: tracker-only park migration tests.

The planner is pure: rows + frozen publication evidence + an injected clock in, an
immutable plan out. The executor only mutates through injected per-PR lock, row-save
and ledger-append callables, so every case here runs on in-memory fixtures alone.
"""

from __future__ import annotations

import ast
import builtins
import copy
import os
import pathlib
import socket
import subprocess
import sys
import time
import unittest
from contextlib import ExitStack, contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pr_review_loop import storage
from pr_review_loop.park_migration import (
    ALREADY_MIGRATED,
    AMBIGUOUS_PROVENANCE,
    CONFIRMED_UNPUBLISHED,
    EVENT_APPEND_FAILED,
    LOCK_UNAVAILABLE,
    MOVE_TO_REVALIDATION,
    NO_ACTION,
    OWNER_HOLD,
    OWNER_REVIEW,
    POSTED_PARK,
    PRESERVE,
    QUARANTINED,
    ROW_CHANGED,
    SAVE_FAILED,
    LockUnavailable,
    apply_migration,
    plan_migration,
    reconcile_missing_events,
    repark_allowed,
)

NOW = "2026-12-12T18:00:00Z"
MIG = "mig-ms33-2026-12-12-park-batch"
_MISSING = object()


def _head(n: int) -> str:
    return f"{n:040x}"


def _pin(n: int, *, base: str | None = None) -> dict:
    return {
        "head_sha": _head(n),
        "patch_id": f"patch{n:04d}",
        "base_tree_sha": base or f"{0xB000 + n:040x}",
    }


def _row(
    n: int,
    *,
    repo: str = "org/repo",
    pr: int | None = None,
    state: str = "AWAITING_AUTHOR",
    head: object = _MISSING,
    judged: object = _MISSING,
    verdict: str | None = "DO NOT MERGE",
    **over: object,
) -> dict:
    head_pin = _pin(n) if head is _MISSING else head
    judged_pin = _pin(n) if judged is _MISSING else judged
    row = {
        "repo": repo,
        "pr_number": n if pr is None else pr,
        "loop_state": state,
        "head_sha": head_pin["head_sha"],
        "patch_id": head_pin["patch_id"],
        "base_tree_sha": head_pin["base_tree_sha"],
        "last_judged_pin": dict(judged_pin) if judged_pin is not None else None,
        "verdict": verdict,
        "open_finding_ids": ["F-08-1"],
        "parked_since": "2026-12-10T12:00:00Z",
        "awaiting_owner_reason": "POISON_ATTEMPT_CAP" if state == "AWAITING_OWNER" else None,
        "attempt_count": 2,
        "fencing_token": 3,
        "disputed_flag": False,
        "case_watch": False,
    }
    row.update(over)
    return row


def _evidence(
    n: int,
    record_type: str = "confirm",
    *,
    repo: str = "org/repo",
    pr: int | None = None,
    pin: object = _MISSING,
    **over: object,
) -> dict:
    record = {
        "repo": repo,
        "pr": n if pr is None else pr,
        "record_type": record_type,
        "finding_id": "F-08-1",
    }
    if pin is _MISSING:
        record.update(_pin(n))
    elif pin is not None:
        record.update(pin)
    record.update(over)
    return record


class _Store:
    """In-memory StateIndex stand-in: rows by (repo, PR), patches applied like update_pr."""

    def __init__(self, rows: list[dict]):
        self.rows = {(row["repo"], row["pr_number"]): copy.deepcopy(row) for row in rows}

    def snapshot(self) -> dict:
        return copy.deepcopy(self.rows)


class _Run:
    def __init__(self, result, saved, events, locks, expected_rows):
        self.result = result
        self.saved = saved
        self.events = events
        self.locks = locks
        self.expected_rows = expected_rows


def _run(
    plan,
    store: _Store,
    *,
    unavailable=(),
    busy=(),
    save_fail=(),
    event_fail=(),
    observed=(),
) -> _Run:
    saved: list[dict] = []
    events: list[dict] = []
    locks: list[tuple[str, int]] = []
    expected_rows: list[object] = []
    busy_set = set(unavailable) | set(busy)
    save_fail_set = set(save_fail)
    event_fail_set = set(event_fail)
    observed_overrides = dict(observed)

    @contextmanager
    def lock_acquire(repo: str, pr: int):
        locks.append((repo, pr))
        if (repo, pr) in busy_set:
            # The real PRLock raises this on a non-blocking flock collision.
            raise storage.PRLockBusyError(f"pr_lock busy for {repo}#{pr}")
        if (repo, pr) in observed_overrides:
            yield copy.deepcopy(observed_overrides[(repo, pr)])
            return
        yield copy.deepcopy(store.rows.get((repo, pr)))

    def save_row(repo: str, pr: int, patch: dict, *, expected_row=None) -> None:
        expected_rows.append(copy.deepcopy(expected_row))
        if (repo, pr) in save_fail_set:
            raise OSError("state index write failed")
        saved.append({"repo": repo, "pr": pr, "patch": copy.deepcopy(dict(patch))})
        row = dict(store.rows[(repo, pr)])
        row.update(patch)
        store.rows[(repo, pr)] = row

    def append_event(event: dict) -> None:
        if (event.get("repo"), event.get("pr")) in event_fail_set:
            raise OSError("ledger append failed")
        events.append(copy.deepcopy(dict(event)))

    result = apply_migration(
        plan, lock_acquire=lock_acquire, save_row=save_row, append_event=append_event
    )
    return _Run(result, saved, events, locks, expected_rows)


def _plan(rows, evidence=(), *, migration_id: str = MIG, now: str = NOW):
    return plan_migration(
        rows, posted_evidence=list(evidence), migration_id=migration_id, now=now
    )


class TrackerOnlyMigrationTests(unittest.TestCase):
    def test_unpublished_tracker_park_migrates_once_and_replay_is_inert(self) -> None:
        row = _row(1)
        # An aborted posting attempt is not posting evidence: the park still migrates.
        plan = _plan([row], [_evidence(1, "aborted")])
        self.assertEqual([action.action for action in plan.actions], [MOVE_TO_REVALIDATION])
        action = plan.actions[0]
        self.assertEqual(action.classification, CONFIRMED_UNPUBLISHED)
        self.assertFalse(action.stale_pin)
        self.assertFalse(action.requires_revalidation_at_current_head)

        store = _Store([row])
        run = _run(plan, store)
        self.assertEqual(len(run.saved), 1)
        self.assertEqual(len(run.events), 1)
        self.assertEqual(run.locks, [("org/repo", 1)])

        migrated = store.rows[("org/repo", 1)]
        self.assertEqual(migrated["loop_state"], "QUEUED")
        self.assertIsNone(migrated["parked_since"])
        self.assertEqual(migrated["attempt_count"], 0)
        for field in (
            "verdict",
            "open_finding_ids",
            "last_judged_pin",
            "head_sha",
            "patch_id",
            "base_tree_sha",
        ):
            self.assertEqual(migrated[field], row[field], field)
        history = migrated["park_migrations"]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["migration_id"], MIG)
        self.assertEqual(dict(history[0]["pin"]), _pin(1))
        self.assertEqual(run.events[0]["event_type"], "PARK_MIGRATED")
        self.assertEqual(run.events[0]["migration_id"], MIG)

        # Replay from the migrated row: nothing parked, nothing to do.
        self.assertEqual(migrated["loop_state"], "QUEUED")
        replan = _plan([migrated], [_evidence(1, "aborted")])
        self.assertEqual(replan.moves, ())
        rerun = _run(replan, store)
        self.assertEqual((rerun.saved, rerun.events, rerun.locks), ([], [], []))

        # Restart with the row re-parked at the same pin: the marker makes it inert.
        reparked = dict(migrated, loop_state="AWAITING_AUTHOR", parked_since="2026-12-12T12:00:00Z")
        replan2 = _plan([reparked], [])
        self.assertEqual(replan2.actions[0].action, NO_ACTION)
        self.assertEqual(replan2.actions[0].classification, ALREADY_MIGRATED)
        rerun2 = _run(replan2, store)
        self.assertEqual((rerun2.saved, rerun2.events), ([], []))

    def test_posted_park_is_preserved_byte_identical(self) -> None:
        row = _row(2, open_finding_ids=["F-08-1", "F-08-2"])
        # Posting intents identify a posted review by head SHA; intent then confirm.
        evidence = [
            _evidence(2, "intent", pin={"head_sha": _head(2)}),
            _evidence(2, "confirm", pin={"head_sha": _head(2)}),
        ]
        plan = _plan([row], evidence)
        self.assertEqual(len(plan.actions), 1)
        action = plan.actions[0]
        self.assertEqual(action.classification, POSTED_PARK)
        self.assertEqual(action.action, PRESERVE)
        self.assertIsNone(action.patch)

        store = _Store([row])
        before = store.snapshot()
        run = _run(plan, store)
        self.assertEqual((run.saved, run.events, run.locks), ([], [], []))
        self.assertEqual(store.rows, before)

    def test_owner_hold_and_quarantine_preserved_even_if_unpublished_looking(self) -> None:
        owner = _row(3, state="AWAITING_OWNER", pr=3)
        quarantined = _row(4, state="QUARANTINED", pr=4)
        queued = _row(5, state="QUEUED", pr=5)
        plan = _plan([owner, quarantined, queued], [])
        by_pr = {action.pr: action for action in plan.actions}
        self.assertEqual(sorted(by_pr), [3, 4, 5])
        self.assertEqual(by_pr[3].classification, OWNER_HOLD)
        self.assertEqual(by_pr[3].action, PRESERVE)
        self.assertEqual(by_pr[4].classification, QUARANTINED)
        self.assertEqual(by_pr[4].action, PRESERVE)
        # A non-park row is outside the inventory: nothing decided, nothing moved.
        self.assertEqual(by_pr[5].action, NO_ACTION)

        store = _Store([owner, quarantined, queued])
        before = store.snapshot()
        run = _run(plan, store)
        self.assertEqual((run.saved, run.events, run.locks), ([], [], []))
        self.assertEqual(store.rows, before)

    def test_ambiguous_provenance_goes_to_owner_review_without_mutation(self) -> None:
        cases = {
            "unknown evidence record": (
                _row(10),
                [_evidence(10, "mystery-record")],
            ),
            "posted then withdrawn": (
                _row(11),
                [_evidence(11, "confirm"), _evidence(11, "aborted")],
            ),
            "missing judged pin": (
                _row(12, last_judged_pin=None),
                [],
            ),
            "posted provenance without posting": (
                _row(13, park_provenance="posted_review"),
                [],
            ),
            "tracker provenance but posted": (
                _row(14, park_provenance="tracker_judged"),
                [_evidence(14, "confirm")],
            ),
            "unresolved posting intent": (
                _row(15),
                [_evidence(15, "intent")],
            ),
            "retracted posting": (
                _row(16),
                [_evidence(16, "confirm", retracted=True)],
            ),
        }
        for label, (row, evidence) in cases.items():
            with self.subTest(label):
                plan = _plan([row], evidence)
                self.assertEqual(len(plan.actions), 1, label)
                action = plan.actions[0]
                self.assertEqual(action.classification, AMBIGUOUS_PROVENANCE, label)
                self.assertEqual(action.action, OWNER_REVIEW, label)
                self.assertIsNone(action.patch, label)
                self.assertTrue(action.reasons, label)

                store = _Store([row])
                before = store.snapshot()
                run = _run(plan, store)
                self.assertEqual((run.saved, run.events, run.locks), ([], [], []), label)
                self.assertEqual(store.rows, before, label)

    def test_stale_pin_migrates_with_revalidation_flag_and_is_not_reparked(self) -> None:
        judged = _pin(20)
        current = _pin(21)
        row = _row(20, head=current, judged=judged)
        plan = _plan([row], [])
        action = plan.actions[0]
        self.assertEqual(action.action, MOVE_TO_REVALIDATION)
        self.assertTrue(action.stale_pin)
        self.assertTrue(action.requires_revalidation_at_current_head)
        self.assertEqual(dict(action.pin), judged)
        self.assertEqual(action.patch["loop_state"], "QUEUED")
        self.assertNotEqual(action.patch["loop_state"], "AWAITING_AUTHOR")

        store = _Store([row])
        _run(plan, store)
        migrated = store.rows[("org/repo", 20)]
        self.assertEqual(migrated["loop_state"], "QUEUED")
        marker = migrated["park_migrations"][-1]
        self.assertTrue(marker["stale_pin"])
        self.assertTrue(marker["requires_revalidation_at_current_head"])
        self.assertEqual(dict(marker["pin"]), judged)
        self.assertEqual(marker["current_head_sha"], current["head_sha"])
        # A tracker verdict at the stale pin is never posting evidence.
        self.assertFalse(repark_allowed(_evidence(20, "tracker_verdict"), pin=judged))

    def test_duplicate_intent_concurrent_plans_move_once(self) -> None:
        row = _row(30)
        plan_a = _plan([row], [])
        plan_b = _plan([row], [])
        self.assertEqual(plan_a, plan_b)

        store = _Store([row])
        first = _run(plan_a, store)
        second = _run(plan_b, store)
        self.assertEqual(len(first.saved), 1)
        self.assertEqual((second.saved, second.events), ([], []))
        self.assertEqual(second.result.skipped[0]["reason"], ALREADY_MIGRATED)
        self.assertEqual(len(store.rows[("org/repo", 30)]["park_migrations"]), 1)
        self.assertEqual(len(store.rows[("org/repo", 30)]["park_migrations"]), 1)


class ReparkPredicateTests(unittest.TestCase):
    def test_repark_predicate_requires_confirmed_posting(self) -> None:
        pin = _pin(40)
        self.assertFalse(repark_allowed(None, pin=pin))
        self.assertFalse(repark_allowed(False, pin=pin))
        self.assertFalse(repark_allowed("MERGE-READY", pin=pin))
        self.assertFalse(
            repark_allowed({"record_type": "tracker_verdict", **_pin(40)}, pin=pin)
        )
        self.assertFalse(repark_allowed({"record_type": "intent", **_pin(40)}, pin=pin))
        self.assertFalse(repark_allowed({"record_type": "aborted", **_pin(40)}, pin=pin))
        self.assertFalse(
            repark_allowed({"record_type": "confirm", "head_sha": _head(40)}, pin=pin)
        )
        self.assertFalse(
            repark_allowed(
                {"record_type": "confirm", **_pin(40), "retracted": True}, pin=pin
            )
        )
        self.assertTrue(repark_allowed({"record_type": "confirm", **_pin(40)}, pin=pin))
        self.assertTrue(
            repark_allowed({"record_type": "posted_review", **_pin(40)}, pin=pin)
        )

    def test_repark_predicate_binds_confirmation_to_the_requested_pin(self) -> None:
        confirmation = {"record_type": "confirm", **_pin(40)}
        self.assertFalse(repark_allowed(confirmation, pin=_pin(41)))
        self.assertFalse(
            repark_allowed({"record_type": "confirm", **_pin(40)}, pin=_pin(40), retracted=True)
        )
        self.assertTrue(
            repark_allowed({"record_type": "confirm", **_pin(40)}, pin=_pin(40))
        )
        # An incomplete requested pin can never be matched.
        self.assertFalse(
            repark_allowed(confirmation, pin={"head_sha": _head(40)})
        )


class PostedStateOrderingTests(unittest.TestCase):
    def test_aborted_with_same_head_intent_is_ambiguous(self) -> None:
        # [aborted, intent] at the same head: the unresolved intent dominates the
        # aborted outcome, so publication state is unknown, never "unposted".
        row = _row(70)
        evidence = [
            _evidence(70, "aborted", pin={"head_sha": _head(70)}),
            _evidence(70, "intent", pin={"head_sha": _head(70)}),
        ]
        plan = _plan([row], evidence)
        action = plan.actions[0]
        self.assertEqual(action.classification, AMBIGUOUS_PROVENANCE)
        self.assertEqual(action.action, OWNER_REVIEW)

    def test_aborted_only_is_still_unposted_and_migrates(self) -> None:
        row = _row(71)
        plan = _plan([row], [_evidence(71, "aborted")])
        self.assertEqual(plan.actions[0].action, MOVE_TO_REVALIDATION)

    def test_duplicate_pending_intents_are_ambiguous(self) -> None:
        row = _row(72)
        evidence = [_evidence(72, "intent"), _evidence(72, "intent")]
        plan = _plan([row], evidence)
        self.assertEqual(plan.actions[0].classification, AMBIGUOUS_PROVENANCE)
        self.assertEqual(plan.actions[0].action, OWNER_REVIEW)

    def test_evidence_at_another_head_is_ambiguous(self) -> None:
        # Evidence is matched by head_sha only: a confirm at a different head is
        # neither proof of posting nor of non-posting at the judged pin.
        row = _row(73)
        plan = _plan([row], [_evidence(73, "confirm", pin={"head_sha": _head(73)})])
        self.assertEqual(plan.actions[0].classification, POSTED_PARK)
        other = _row(74)
        plan2 = _plan([other], [_evidence(74, "confirm", pin={"head_sha": _head(99)})])
        self.assertEqual(plan2.actions[0].classification, AMBIGUOUS_PROVENANCE)


class RowIdentityTests(unittest.TestCase):
    def test_missing_repo_or_pr_is_ambiguous_never_moves(self) -> None:
        cases = {
            "missing repo": _row(80, repo=None),
            "missing pr": _row(81, pr=0),
        }
        for label, row in cases.items():
            with self.subTest(label):
                plan = _plan([row], [])
                self.assertEqual(len(plan.actions), 1)
                action = plan.actions[0]
                self.assertEqual(action.classification, AMBIGUOUS_PROVENANCE)
                self.assertEqual(action.action, OWNER_REVIEW)
                self.assertIsNone(action.patch)
                self.assertNotEqual(action.key, (None, None))

    def test_rows_with_unorderable_identities_do_not_raise(self) -> None:
        rows = [_row(82, repo=None), _row(83)]
        plan = _plan(rows, [])
        self.assertEqual(len(plan.actions), 2)

    def test_non_list_park_migrations_is_ambiguous(self) -> None:
        row = _row(84, park_migrations={"not": "a list"})
        plan = _plan([row], [])
        self.assertEqual(plan.actions[0].classification, AMBIGUOUS_PROVENANCE)
        self.assertEqual(plan.actions[0].action, OWNER_REVIEW)

    def test_marker_records_previous_attempt_count(self) -> None:
        row = _row(85)
        plan = _plan([row], [])
        marker = plan.actions[0].patch["park_migrations"][-1]
        self.assertEqual(marker["previous_attempt_count"], 2)


class ClockValidationTests(unittest.TestCase):
    def test_naive_timestamp_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            _plan([_row(90)], [], now="2026-12-12T18:00:00")

    def test_malformed_timestamp_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            _plan([_row(90)], [], now="not-a-timestamp")

    def test_offset_timestamp_is_accepted_and_normalized(self) -> None:
        plan = _plan([_row(90)], [], now="2026-12-12T13:00:00-05:00")
        self.assertEqual(plan.actions[0].patch["park_migrations"][-1]["migrated_at"],
                         "2026-12-12T13:00:00-05:00")


class ExecutorDisciplineTests(unittest.TestCase):
    def test_busy_lock_skips_without_mutation_and_batch_continues(self) -> None:
        rows = [_row(100, pr=100), _row(101, pr=101)]
        plan = _plan(rows, [])
        store = _Store(rows)
        before = store.snapshot()
        run = _run(plan, store, busy={("org/repo", 100)})
        self.assertEqual(run.locks, [("org/repo", 100), ("org/repo", 101)])
        self.assertEqual([entry["pr"] for entry in run.saved], [101])
        self.assertEqual(run.result.skipped[0]["pr"], 100)
        self.assertEqual(run.result.skipped[0]["reason"], LOCK_UNAVAILABLE)
        self.assertEqual(store.rows[("org/repo", 100)], before[("org/repo", 100)])
        self.assertEqual(store.rows[("org/repo", 101)]["loop_state"], "QUEUED")

    def test_row_changed_when_observed_row_no_longer_matches_the_plan(self) -> None:
        row = _row(110)
        plan = _plan([row], [])
        store = _Store([row])
        before = store.snapshot()
        # The row moved to another state between planning and locking.
        changed = dict(row, loop_state="QUEUED")
        run = _run(plan, store, observed={("org/repo", 110): changed})
        self.assertEqual((run.saved, run.events), ([], []))
        self.assertEqual(run.result.skipped[0]["reason"], ROW_CHANGED)
        self.assertEqual(store.rows, before)

    def test_row_changed_when_judged_pin_moved_under_the_lock(self) -> None:
        row = _row(111)
        plan = _plan([row], [])
        store = _Store([row])
        changed = dict(row, last_judged_pin=_pin(112))
        run = _run(plan, store, observed={("org/repo", 111): changed})
        self.assertEqual(run.result.skipped[0]["reason"], ROW_CHANGED)
        self.assertEqual(run.saved, [])

    def test_row_changed_when_marker_appeared_under_the_lock(self) -> None:
        row = _row(113)
        plan = _plan([row], [])
        store = _Store([row])
        changed = dict(
            row, park_migrations=[{"migration_id": MIG, "pin": _pin(113)}]
        )
        run = _run(plan, store, observed={("org/repo", 113): changed})
        self.assertEqual(run.result.skipped[0]["reason"], ALREADY_MIGRATED)
        self.assertEqual(run.saved, [])

    def test_row_changed_when_stale_flag_recomputes_differently(self) -> None:
        # Planned as stale (head ahead of judged pin), but under the lock the head
        # is back at the judged pin: fail closed instead of writing a stale marker.
        judged = _pin(114)
        row = _row(114, head=_pin(115), judged=judged)
        plan = _plan([row], [])
        self.assertTrue(plan.actions[0].stale_pin)
        store = _Store([row])
        observed_row = dict(row, **_pin(114))
        run = _run(plan, store, observed={("org/repo", 114): observed_row})
        self.assertEqual(run.result.skipped[0]["reason"], ROW_CHANGED)
        self.assertEqual(run.saved, [])

    def test_non_mapping_lock_payload_is_skipped_not_fabricated(self) -> None:
        row = _row(116)
        plan = _plan([row], [])
        store = _Store([row])
        run = _run(plan, store, observed={("org/repo", 116): None})
        self.assertEqual(run.result.skipped[0]["reason"], ROW_CHANGED)
        self.assertEqual((run.saved, run.events), ([], []))

    def test_save_failure_is_scoped_to_save_and_reported_as_save_failed(self) -> None:
        rows = [_row(120, pr=120), _row(121, pr=121)]
        plan = _plan(rows, [])
        store = _Store(rows)
        before = store.snapshot()
        run = _run(plan, store, save_fail={("org/repo", 120)})
        self.assertEqual(run.result.skipped[0]["pr"], 120)
        self.assertEqual(run.result.skipped[0]["reason"], SAVE_FAILED)
        self.assertEqual(store.rows[("org/repo", 120)], before[("org/repo", 120)])
        # The batch continues, and the second row migrates.
        self.assertEqual([entry["pr"] for entry in run.saved], [121])
        self.assertEqual(len(run.events), 1)

    def test_save_row_receives_the_observed_row_as_expected_row(self) -> None:
        row = _row(125)
        plan = _plan([row], [])
        store = _Store([row])
        run = _run(plan, store)
        self.assertEqual(dict(run.expected_rows[0]), row)

    def test_event_append_failure_keeps_move_and_is_reconciled_once(self) -> None:
        row = _row(130)
        plan = _plan([row], [])
        store = _Store([row])
        run = _run(plan, store, event_fail={("org/repo", 130)})
        # The row move is committed and reported as applied even though the event
        # append failed; the failure is reported distinctly.
        self.assertEqual(run.result.applied, (("org/repo", 130),))
        self.assertEqual(run.result.events_appended, 0)
        self.assertEqual(run.result.event_failed[0]["pr"], 130)
        self.assertEqual(run.result.event_failed[0]["reason"], EVENT_APPEND_FAILED)
        self.assertEqual(store.rows[("org/repo", 130)]["loop_state"], "QUEUED")

        events: list[dict] = []

        def append_event(event: dict) -> None:
            events.append(event)

        rows = [store.rows[("org/repo", 130)]]
        reconciled = reconcile_missing_events(plan, rows, append_event)
        self.assertEqual(reconciled, 1)
        self.assertEqual([event["event_type"] for event in events], ["PARK_MIGRATED"])
        self.assertEqual(events[0]["pr"], 130)
        # Second reconcile reads the ledger and is a no-op: the event exists once.
        again = reconcile_missing_events(
            plan, rows, append_event, existing_events=list(events)
        )
        self.assertEqual(again, 0)
        self.assertEqual(len(events), 1)


class LockDisciplineTests(unittest.TestCase):
    def test_lock_discipline_acquires_every_mutation_and_skips_unavailable(self) -> None:
        rows = [_row(50, pr=50), _row(51, pr=51)]
        plan = _plan(rows, [])
        self.assertEqual(len(plan.moves), 2)

        store = _Store(rows)
        before = store.snapshot()
        run = _run(plan, store, unavailable={("org/repo", 51)})
        self.assertEqual(run.locks, [("org/repo", 50), ("org/repo", 51)])
        self.assertEqual(len(run.saved), 1)
        self.assertEqual(run.saved[0]["pr"], 50)
        self.assertEqual(len(run.events), 1)
        self.assertEqual(run.result.skipped[0]["pr"], 51)
        self.assertEqual(run.result.skipped[0]["reason"], LOCK_UNAVAILABLE)
        self.assertEqual(store.rows[("org/repo", 51)], before[("org/repo", 51)])
        self.assertEqual(store.rows[("org/repo", 50)]["loop_state"], "QUEUED")


class PlannerPurityTests(unittest.TestCase):
    FORBIDDEN = {
        "os", "pathlib", "socket", "subprocess", "urllib", "http",
        "io", "shutil", "tempfile", "fcntl", "builtins",
    }
    FORBIDDEN_CALLS = {"open", "__import__", "eval", "exec"}
    FORBIDDEN_ATTRIBUTE_CALLS = {
        "open", "popen", "system", "read_text", "write_text", "create_connection",
    }

    def test_planner_is_pure_deterministic_and_sorted(self) -> None:
        source = (ROOT / "pr_review_loop" / "park_migration.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertEqual(imported & self.FORBIDDEN, set())
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name):
                self.assertNotIn(func.id, self.FORBIDDEN_CALLS)
            elif isinstance(func, ast.Attribute):
                self.assertNotIn(func.attr, self.FORBIDDEN_ATTRIBUTE_CALLS)

        rows = [
            _row(61, repo="zeta/repo", pr=61),
            _row(60, repo="alpha/repo", pr=60),
        ]
        with _no_external_access():
            forward = _plan(rows, [])
            backward = _plan(list(reversed(rows)), [])
        self.assertEqual(forward, backward)
        self.assertEqual([action.key for action in forward.actions], [("alpha/repo", 60), ("zeta/repo", 61)])


def _no_external_access() -> "ExitStack":
    boom = AssertionError("pure planner attempted external access")
    stack = ExitStack()
    for target, name in (
        (builtins, "open"),
        (os, "open"),
        (os, "system"),
        (os, "popen"),
        (pathlib.Path, "open"),
        (pathlib.Path, "read_text"),
        (pathlib.Path, "write_text"),
        (socket, "socket"),
        (socket, "create_connection"),
        (subprocess, "run"),
        (subprocess, "Popen"),
        (time, "sleep"),
    ):
        stack.enter_context(mock.patch.object(target, name, side_effect=boom))
    return stack


if __name__ == "__main__":
    unittest.main()
