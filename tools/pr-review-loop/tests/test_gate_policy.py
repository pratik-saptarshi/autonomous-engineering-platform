"""MS-2.4 / F-01: pure G-1 gate decision tests.

Every case drives ``pr_review_loop.gate_policy.check_g1`` with an immutable snapshot and
an injected UTC clock. Nothing here touches the filesystem, the network or a subprocess.
"""

from __future__ import annotations

import ast
import builtins
import dataclasses
import os
import pathlib
import socket
import subprocess
import sys
import time
import unittest
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import MappingProxyType
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pr_review_loop.canonical import EVIDENCE_SCHEMA_VERSION, utc_hour_slot
from pr_review_loop.gate_policy import (
    ADVERSE_VERDICTS,
    CONFIRMATION_INFRA_RETRY_LIMIT,
    G1_DEADLINE_MINUTE,
    G1_REQUIRED_HOURS,
    G2_MATURITY_HOURS,
    G2_MIN_WEEK_N,
    G2_P95_MAX_HOURS,
    G2_REQUIRED_SUCCESSIVE_WEEKS,
    PARKED_LOOP_STATES,
    G1EvidenceSnapshot,
    G2Cycle,
    G2Observation,
    G2Verdict,
    ReviewPass,
    check_g1,
    evaluate_confirmation,
    evaluate_g2,
    most_recent_due_utc_hour,
)
from pr_review_loop.pilot_policy import (
    G4_DISPUTED_MAX_SHARE,
    G4_DISPUTED_MIN_SAMPLE,
    G4_NO_RESPONSE_DAYS,
    G4_PILOT_CAP,
    G4_PRECISION_MIN,
    G4_PRECISION_SAMPLE,
    G4_PRECISION_SAMPLE_LIFTED,
    apply_reservation,
    decide_pilot,
    decide_reservation,
    evaluate_pilot_dispositions,
    evaluate_pilot_retractions,
)

NOW = "2026-12-10T18:35:00Z"  # >= :32 -> due hour 18Z, window 12Z..18Z
GEN = "g-window"
SCOPE = "a" * 64
POP = "b" * 64


def _dt(hour: str) -> datetime:
    return datetime.strptime(hour, "%Y-%m-%dT%HZ").replace(tzinfo=timezone.utc)


def _slots(now: str = NOW, count: int = G1_REQUIRED_HOURS) -> list[str]:
    due = most_recent_due_utc_hour(datetime.fromisoformat(now.replace("Z", "+00:00")))
    return [utc_hour_slot(due - timedelta(hours=offset)) for offset in range(count - 1, -1, -1)]


def _census(hour: str, **over) -> dict:
    row = {
        "slot_id": f"census-{hour}",
        "hour_slot": hour,
        "hour_slot_utc": hour,
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "status": "COMPLETE",
        "generation_id": GEN,
        "census_generation": GEN,
        "scope_sha256": SCOPE,
        "population_sha256": POP,
        "repos_total": 2,
        "repos_verified": 2,
        "completed_at": hour[:-1] + ":05:00Z",
        "vanished_count": 0,
        "vanished_keys": [],
    }
    row.update(over)
    return row


def _validate(hour: str, **over) -> dict:
    row = {
        "slot_id": f"validate-{hour}",
        "hour_slot": hour,
        "hour_slot_utc": hour,
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "status": "COMPLETE",
        "generation_id": GEN,
        "census_generation": GEN,
        "census_hour_slot_utc": hour,
        "scope_sha256": SCOPE,
        "population_sha256": POP,
        "checked_population_sha256": POP,
        "evidence_eligible": True,
        "unknown_evidence": {},
        "reason": None,
        "checked_at": hour[:-1] + ":12:00Z",
    }
    row.update(over)
    return row


def _reconcile(hour: str, **over) -> dict:
    row = {
        "slot_id": f"reconcile-{hour}",
        "hour_slot": hour,
        "hour_slot_utc": hour,
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "ok": True,
        "generation_id": GEN,
        "census_generation": GEN,
        "scope_sha256": SCOPE,
        "population_sha256": POP,
        "discrepancies": [],
        "discrepancies_count": 0,
        "checked_at": hour[:-1] + ":22:00Z",
    }
    row.update(over)
    return row


def _snapshot(hours: list[str] | None = None, **over) -> G1EvidenceSnapshot:
    hours = _slots() if hours is None else hours
    raw = {
        "census_history": [_census(h) for h in hours],
        "validate_history": [_validate(h) for h in hours],
        "reconcile_history": [_reconcile(h) for h in hours],
        "ledger_verified": True,
        "witness_matched": True,
        "population_verified": True,
        "tracker_commit_verified": True,
        "repo_identities_verified": True,
    }
    for short, full in (
        ("census", "census_history"),
        ("validate", "validate_history"),
        ("reconcile", "reconcile_history"),
    ):
        if short in over:
            raw[full] = over.pop(short)
    raw.update(over)
    return G1EvidenceSnapshot.from_raw(**raw)


def _report(snapshot: G1EvidenceSnapshot | None = None, now: str = NOW, **kwargs) -> dict:
    return check_g1(snapshot if snapshot is not None else _snapshot(), now, **kwargs)


class DueHourTests(unittest.TestCase):
    def test_most_recent_due_utc_hour_uses_deadline_minute(self) -> None:
        before = datetime(2026, 12, 10, 18, G1_DEADLINE_MINUTE - 1, 59, tzinfo=timezone.utc)
        at = datetime(2026, 12, 10, 18, G1_DEADLINE_MINUTE, 0, tzinfo=timezone.utc)
        self.assertEqual(
            most_recent_due_utc_hour(before), datetime(2026, 12, 10, 17, tzinfo=timezone.utc)
        )
        self.assertEqual(
            most_recent_due_utc_hour(at), datetime(2026, 12, 10, 18, tzinfo=timezone.utc)
        )

    def test_window_ends_at_due_hour(self) -> None:
        report = _report()
        self.assertEqual(report["most_recent_due_hour"], "2026-12-10T18Z")
        self.assertEqual(
            report["window_hours"],
            [f"2026-12-10T{h:02d}Z" for h in range(12, 19)],
        )

    def test_most_recent_due_utc_hour_rejects_invalid_deadline(self) -> None:
        now = datetime(2026, 12, 10, 18, 35, tzinfo=timezone.utc)
        for value in (-1, 60, True):
            with self.subTest(deadline_minute=value):
                with self.assertRaises(ValueError):
                    most_recent_due_utc_hour(now, deadline_minute=value)

    def test_invalid_deadline_minute_fails_closed(self) -> None:
        for value in (-1, 60, True):
            with self.subTest(deadline_minute=value):
                report = _report(deadline_minute=value)
                self.assertEqual(report["status"], "FAIL")
                self.assertTrue(
                    any(e.startswith("invalid_deadline_minute:") for e in report["errors"]),
                    report["errors"],
                )


class SnapshotImmutabilityTests(unittest.TestCase):
    def test_snapshot_is_frozen_and_deep_frozen(self) -> None:
        raw_census = [{"hour_slot": "2026-12-10T18Z", "nested": {"keys": [1, 2]}}]
        snap = _snapshot(census_history=raw_census)
        with self.assertRaises(dataclasses.FrozenInstanceError):
            snap.ledger_verified = False  # type: ignore[misc]
        with self.assertRaises(TypeError):
            snap.census_history[0]["hour_slot"] = "tampered"  # type: ignore[index]
        with self.assertRaises(AttributeError):
            snap.census_history[0]["nested"]["keys"].append(3)  # type: ignore[index]
        # Mutating the caller's containers cannot change the frozen snapshot.
        raw_census[0]["hour_slot"] = "mutated"
        raw_census[0]["nested"]["keys"].append(99)
        self.assertEqual(snap.census_history[0]["hour_slot"], "2026-12-10T18Z")
        self.assertEqual(snap.census_history[0]["nested"]["keys"], (1, 2))


def _no_external_access() -> "ExitStack":
    """Patch every external-access entry point to fail loudly; assert purity by running the function."""
    boom = AssertionError("pure decision attempted external access")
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


class PurityTests(unittest.TestCase):
    FORBIDDEN = {
        "os", "pathlib", "socket", "subprocess", "urllib", "http",
        "io", "shutil", "tempfile", "fcntl", "builtins",
    }
    FORBIDDEN_CALLS = {"open", "__import__", "eval", "exec"}
    FORBIDDEN_ATTRIBUTE_CALLS = {
        "open", "popen", "system", "read_text", "write_text", "create_connection",
    }

    def test_gate_policy_uses_no_filesystem_network_or_process_access(self) -> None:
        source = (ROOT / "pr_review_loop" / "gate_policy.py").read_text(encoding="utf-8")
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
                self.assertNotIn(
                    func.id, self.FORBIDDEN_CALLS, f"gate_policy.py must not call {func.id}()"
                )
            elif isinstance(func, ast.Attribute):
                self.assertNotIn(
                    func.attr,
                    self.FORBIDDEN_ATTRIBUTE_CALLS,
                    f"gate_policy.py must not call .{func.attr}()",
                )

        snapshot = _snapshot()
        with _no_external_access():
            report = check_g1(snapshot, NOW)
        self.assertEqual(report["status"], "PASS", report["errors"])


class PositiveWindowTests(unittest.TestCase):
    def test_positive_seven_slots_pass(self) -> None:
        report = _report()
        self.assertTrue(report["ok"])
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["invariants_ok"])
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["checks"]["consecutive_complete_hours"], 7)
        self.assertEqual(report["checks"]["required_hours"], G1_REQUIRED_HOURS)
        self.assertEqual(report["checks"]["trailing_complete_hours"], _slots())
        self.assertTrue(report["checks"]["due_slot_complete"])
        self.assertTrue(report["checks"]["zero_vanish_on_incomplete"])

    def test_dst_spring_forward_and_both_fall_back_hours_form_windows(self) -> None:
        # US DST 2026: spring forward 2026-03-08, fall back 2026-11-01. Both Chicago
        # 01:00 fall-back hours (06Z and 07Z) must coexist in one contiguous UTC window.
        for now in ("2026-03-08T09:35:00Z", "2026-11-01T08:35:00Z"):
            with self.subTest(now=now):
                slots = _slots(now=now)
                if now.startswith("2026-11-01"):
                    self.assertIn("2026-11-01T06Z", slots)
                    self.assertIn("2026-11-01T07Z", slots)
                report = _report(_snapshot(hours=slots), now=now)
                self.assertEqual(report["status"], "PASS", report["errors"])


class WindowTests(unittest.TestCase):
    def test_one_reconcile_for_seven_censuses_never_passes(self) -> None:
        hours = _slots()
        report = _report(_snapshot(reconcile=[_reconcile(hours[-1])]))
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "IN_PROGRESS")
        for hour in hours[:-1]:
            self.assertIn(f"slot_missing_reconcile:{hour}", report["window_reasons"])

    def test_missing_middle_breaks_streak_with_window_gap(self) -> None:
        hours = _slots()
        middle = hours[3]
        report = _report(_snapshot(census=[_census(h) for h in hours if h != middle]))
        self.assertEqual(report["status"], "IN_PROGRESS")
        self.assertIn(f"window_gap:{middle}", report["window_reasons"])
        self.assertEqual(report["checks"]["consecutive_complete_hours"], 3)

    def test_stale_tail_when_due_slot_missing(self) -> None:
        earlier = _slots(now="2026-12-10T17:35:00Z")  # valid 11Z..17Z, checked at 18:35
        report = _report(_snapshot(hours=earlier))
        self.assertEqual(report["status"], "IN_PROGRESS")
        self.assertIn("stale_tail:2026-12-10T18Z", report["window_reasons"])
        self.assertEqual(report["checks"]["consecutive_complete_hours"], 0)
        self.assertFalse(report["checks"]["due_slot_complete"])

    def test_duplicate_success_rows_fail(self) -> None:
        hours = _slots()
        target = hours[2]
        cases = (
            ("census", {"census": [_census(h) for h in hours] + [_census(target)]},
             f"duplicate_complete_census:{target}"),
            ("validate", {"validate": [_validate(h) for h in hours] + [_validate(target)]},
             f"duplicate_complete_validate:{target}"),
            ("reconcile", {"reconcile": [_reconcile(h) for h in hours] + [_reconcile(target)]},
             f"duplicate_complete_reconcile:{target}"),
        )
        for label, kwargs, error in cases:
            with self.subTest(kind=label):
                report = _report(_snapshot(**kwargs))
                self.assertEqual(report["status"], "FAIL")
                self.assertIn(error, report["errors"])


class ReconcileCompletenessTests(unittest.TestCase):
    """A reconcile receipt that deferred required work is not passing evidence."""

    def _reconcile_with(
        self, hours: list[str], target: str, deferred,
    ) -> list[dict]:
        return [
            _reconcile(h, deferred=deferred) if h == target else _reconcile(h)
            for h in hours
        ]

    def test_deferred_required_check_is_incomplete_not_passing(self) -> None:
        hours = _slots()
        target = hours[-1]
        report = _report(
            _snapshot(
                reconcile=self._reconcile_with(
                    hours, target, [{"reason": "comment_read_incomplete", "finding_id": "F-1"}]
                )
            )
        )
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "IN_PROGRESS")
        self.assertIn(f"reconcile_incomplete:{target}", report["window_reasons"])
        self.assertNotIn(f"slot_missing_reconcile:{target}", report["window_reasons"])
        # Deferral is not a discrepancy: no absence-based finding is invented.
        self.assertNotIn(f"reconcile_discrepancies:{target}", report["errors"])

    def test_every_hour_deferring_comment_read_never_passes(self) -> None:
        hours = _slots()
        reconcile = [
            _reconcile(h, deferred=[{"reason": "comment_read_incomplete"}]) for h in hours
        ]
        report = _report(_snapshot(reconcile=reconcile))
        self.assertFalse(report["ok"])
        self.assertNotEqual(report["status"], "PASS")

    def test_later_complete_reconcile_satisfies_the_same_slot(self) -> None:
        hours = _slots()
        target = hours[3]
        reconcile: list[dict] = []
        for h in hours:
            if h == target:
                reconcile.append(_reconcile(h, deferred=[{"reason": "intent_log_busy"}]))
            reconcile.append(_reconcile(h))
        report = _report(_snapshot(reconcile=reconcile))
        self.assertEqual(report["status"], "PASS", report["errors"])
        self.assertNotIn(f"duplicate_complete_reconcile:{target}", report["errors"])

    def test_every_known_deferred_reason_blocks_the_slot(self) -> None:
        # R2 decisions: every reason run_reconcile_job emits today leaves a
        # required check unfinished. Unknown reasons are covered separately.
        for reason in (
            "comment_read_incomplete",
            "intent_log_busy",
            "intent_busy",
            "missing_pr",
            "ambiguous",
            "lease_changed",
            "busy",
        ):
            with self.subTest(reason=reason):
                hours = _slots()
                target = hours[-1]
                report = _report(
                    _snapshot(reconcile=self._reconcile_with(hours, target, [{"reason": reason}]))
                )
                self.assertIn(f"reconcile_incomplete:{target}", report["window_reasons"])
                self.assertNotEqual(report["status"], "PASS")

    def test_unknown_deferred_reason_fails_closed(self) -> None:
        hours = _slots()
        target = hours[-1]
        report = _report(
            _snapshot(
                reconcile=self._reconcile_with(hours, target, [{"reason": "never_seen_before"}])
            )
        )
        self.assertIn(f"reconcile_incomplete:{target}", report["window_reasons"])
        self.assertNotEqual(report["status"], "PASS")

    def test_malformed_deferred_fails_closed(self) -> None:
        hours = _slots()
        target = hours[-1]
        for deferred in ("oops", {"reason": "intent_busy"}, [{}], [None], [{"reason": 7}]):
            with self.subTest(deferred=deferred):
                report = _report(
                    _snapshot(reconcile=self._reconcile_with(hours, target, deferred))
                )
                self.assertIn(f"reconcile_incomplete:{target}", report["window_reasons"])

    def test_empty_or_absent_deferred_stays_complete(self) -> None:
        hours = _slots()
        for deferred in ([], None):
            with self.subTest(deferred=deferred):
                reconcile = [_reconcile(h, deferred=deferred) for h in hours]
                report = _report(_snapshot(reconcile=reconcile))
                self.assertEqual(report["status"], "PASS", report["errors"])


class PendingCurrentHourTests(unittest.TestCase):
    def test_before_deadline_due_hour_is_previous(self) -> None:
        now = "2026-12-10T18:31:59Z"
        report = _report(_snapshot(hours=_slots(now=now)), now=now)
        self.assertEqual(report["status"], "PASS", report["errors"])
        self.assertEqual(report["most_recent_due_hour"], "2026-12-10T17Z")

    def test_before_deadline_six_due_slots_plus_pending_census_is_in_progress(self) -> None:
        now = "2026-12-10T18:31:59Z"
        six = _slots(now=now)[1:]  # 12Z..17Z
        snapshot = _snapshot(hours=six, census=[_census(h) for h in six] + [_census("2026-12-10T18Z")])
        report = _report(snapshot, now=now)
        self.assertEqual(report["status"], "IN_PROGRESS")
        self.assertEqual(report["checks"]["consecutive_complete_hours"], 6)

    def test_at_deadline_due_hour_advances_and_pending_tail_is_stale(self) -> None:
        now = "2026-12-10T18:32:00Z"
        previous = _slots(now="2026-12-10T18:31:59Z")  # 11Z..17Z
        snapshot = _snapshot(
            hours=previous, census=[_census(h) for h in previous] + [_census("2026-12-10T18Z")]
        )
        report = _report(snapshot, now=now)
        self.assertEqual(report["status"], "IN_PROGRESS")
        self.assertIn("stale_tail:2026-12-10T18Z", report["window_reasons"])

    def test_pending_current_hour_failed_reconcile_or_discrepancy_is_retained(self) -> None:
        now = "2026-12-10T18:15:00Z"  # due 17Z
        hours = _slots(now=now)
        cases = (
            ({"ok": False}, "failed_reconcile:2026-12-10T18Z"),
            ({"discrepancies_count": 1}, "reconcile_discrepancies:2026-12-10T18Z"),
            ({"discrepancies": [{"kind": "x"}]}, "reconcile_discrepancies:2026-12-10T18Z"),
        )
        for bad, error in cases:
            with self.subTest(error=error):
                pending = _reconcile("2026-12-10T18Z", checked_at="2026-12-10T18:10:00Z", **bad)
                report = _report(
                    _snapshot(
                        hours=hours,
                        reconcile=[_reconcile(h) for h in hours] + [pending],
                    ),
                    now=now,
                )
                self.assertEqual(report["status"], "FAIL")
                self.assertIn(error, report["errors"])


class SlotConsistencyTests(unittest.TestCase):
    def test_timestamp_ordering_violation_fails(self) -> None:
        hours = _slots()
        target = hours[4]
        validate = [_validate(h) for h in hours]
        validate[4] = _validate(target, checked_at=target[:-1] + ":01:00Z")  # before census
        report = _report(_snapshot(validate=validate))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(f"slot_order_violation:{target}", report["errors"])

        reconcile = [_reconcile(h) for h in hours]
        reconcile[4] = _reconcile(target, checked_at=target[:-1] + ":06:00Z")  # before validate
        report = _report(_snapshot(reconcile=reconcile))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(f"slot_order_violation:{target}", report["errors"])

    def test_generation_and_hash_mismatch_between_receipts_fails(self) -> None:
        hours = _slots()
        target = hours[1]
        validate = [_validate(h) for h in hours]
        validate[1] = _validate(target, generation_id="g-other", census_generation="g-other")
        report = _report(_snapshot(validate=validate))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(f"slot_generation_mismatch:validate:{target}", report["errors"])

        reconcile = [_reconcile(h) for h in hours]
        reconcile[1] = _reconcile(target, population_sha256="c" * 64)
        report = _report(_snapshot(reconcile=reconcile))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(f"slot_generation_mismatch:reconcile:{target}", report["errors"])

    def test_cross_hour_validation_rejected(self) -> None:
        hours = _slots()
        target = hours[3]
        validate = [_validate(h) for h in hours]
        validate[3] = _validate(target, census_hour_slot_utc=hours[2])
        report = _report(_snapshot(validate=validate))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(f"cross_hour_validation:{target}", report["errors"])

    def test_incomplete_census_coverage_fails(self) -> None:
        hours = _slots()
        target = hours[2]
        census = [_census(h) for h in hours]
        census[2] = _census(target, repos_verified=1)
        report = _report(_snapshot(census=census))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(f"incomplete_census_coverage:{target}", report["errors"])

    def test_incomplete_enumeration_vanish_fails(self) -> None:
        vanished = _census("2026-12-10T10Z", status="PARTIAL", vanished_count=2)
        report = _report(_snapshot(census=[_census(h) for h in _slots()] + [vanished]))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("non_complete_census_vanish:census-2026-12-10T10Z", report["errors"])


class RetainedInvariantTests(unittest.TestCase):
    def test_retained_invariant_failure_needs_explicit_resolution(self) -> None:
        hours = _slots()
        failed = _reconcile("2026-12-10T10Z", ok=False, checked_at="2026-12-10T10:22:00Z")
        reconcile = [_reconcile(h) for h in hours] + [failed]
        report = _report(_snapshot(reconcile=reconcile))
        self.assertEqual(report["status"], "FAIL")
        self.assertIn("failed_reconcile:2026-12-10T10Z", report["errors"])

        resolved = _snapshot(
            reconcile=reconcile,
            resolved_invariant_failures=frozenset({"failed_reconcile:2026-12-10T10Z"}),
        )
        report = _report(resolved)
        self.assertEqual(report["status"], "PASS", report["errors"])
        self.assertTrue(report["ok"])

    def test_shortened_production_window_rejected(self) -> None:
        for value in (3, 6, True):
            with self.subTest(required_hours=value):
                report = check_g1(_snapshot(), NOW, required_hours=value)
                self.assertEqual(report["status"], "FAIL")
                self.assertTrue(
                    any(e.startswith("shortened_window_rejected:") for e in report["errors"]),
                    report["errors"],
                )

    def test_stored_pass_alone_admits_nothing(self) -> None:
        snapshot = _snapshot(
            census=[],
            validate=[],
            reconcile=[],
            stored_gate_report={"ok": True, "status": "PASS"},
        )
        report = _report(snapshot)
        self.assertFalse(report["ok"])
        self.assertEqual(report["status"], "IN_PROGRESS")

    def test_snapshot_invariant_failures_fail_closed(self) -> None:
        cases = (
            ("ledger_verified", False, "ledger_verification_failed"),
            ("witness_matched", False, "witness_mismatch"),
            ("population_verified", False, "population_verification_failed"),
            ("tracker_commit_verified", False, "tracker_commit_unverified"),
        )
        for field, value, error in cases:
            with self.subTest(field=field):
                report = _report(_snapshot(**{field: value}))
                self.assertEqual(report["status"], "FAIL")
                self.assertIn(error, report["errors"])

        report = _report(_snapshot(ledger_errors=("ledger_bad",)))
        self.assertIn("ledger_bad", report["errors"])

    def test_legacy_entries_readable_but_never_satisfy_window(self) -> None:
        hours = _slots()
        target = hours[2]
        legacy = _census(
            target, schema_version=1, hour_slot="2026-12-10T09", hour_slot_utc="2026-12-10T09"
        )
        census = [_census(h) for h in hours if h != target] + [legacy]
        report = _report(_snapshot(census=census))
        self.assertGreaterEqual(report["checks"]["legacy_ineligible_entries"], 1)
        self.assertNotEqual(report["status"], "PASS")
        self.assertIn(f"slot_missing_census:{target}", report["window_reasons"])


class HistoryTimestampTests(unittest.TestCase):
    """P3-2: every history timestamp scan is proved in the pure module."""

    def test_history_future_and_malformed_timestamps_fail(self) -> None:
        hours = _slots()
        future_hour = "2026-12-10T19Z"  # current hour is 18Z at NOW
        builders = {"census": _census, "validate": _validate, "reconcile": _reconcile}
        cases = (
            ("census future hour_slot", "census", {"hour_slot": future_hour},
             f"future_timestamp:census_history.{future_hour}"),
            ("census future completed_at", "census", {"completed_at": "2026-12-10T19:00:00Z"},
             "future_timestamp:census_history.completed_at"),
            ("census malformed completed_at", "census", {"completed_at": "not-a-timestamp"},
             "invalid_timestamp:census_history.completed_at"),
            ("validate future hour_slot_utc", "validate", {"hour_slot_utc": future_hour},
             f"future_timestamp:validate_history.{future_hour}"),
            ("validate future checked_at", "validate", {"checked_at": "2026-12-10T19:00:00Z"},
             "future_timestamp:validate_history.checked_at"),
            ("validate malformed checked_at", "validate", {"checked_at": "not-a-timestamp"},
             "invalid_timestamp:validate_history.checked_at"),
            ("reconcile future hour_slot_utc", "reconcile", {"hour_slot_utc": future_hour},
             f"future_timestamp:reconcile_history.{future_hour}"),
            ("reconcile future checked_at", "reconcile", {"checked_at": "2026-12-10T19:00:00Z"},
             "future_timestamp:reconcile_history.checked_at"),
            ("reconcile malformed checked_at", "reconcile", {"checked_at": "not-a-timestamp"},
             "invalid_timestamp:reconcile_history.checked_at"),
        )
        for label, kind, override, error in cases:
            with self.subTest(label=label):
                rows = [builders[kind](hour) for hour in hours]
                rows[-1] = builders[kind](hours[-1], **override)
                report = _report(_snapshot(**{kind: rows}))
                self.assertEqual(report["status"], "FAIL")
                self.assertIn(error, report["errors"])


class ReconcileCountTests(unittest.TestCase):
    """P3-5: a boolean or non-integer ``discrepancies_count`` is never silence."""

    def test_boolean_or_non_integer_discrepancies_count_fails(self) -> None:
        hours = _slots()
        target = hours[-1]
        for value in (True, False, "1", 1.0):
            with self.subTest(value=value):
                reconcile = [_reconcile(h) for h in hours]
                reconcile[-1] = _reconcile(target, discrepancies_count=value)
                report = _report(_snapshot(reconcile=reconcile))
                self.assertEqual(report["status"], "FAIL")
                self.assertIn(f"reconcile_discrepancies:{target}", report["errors"])


class CommittedGenerationTests(unittest.TestCase):
    """P1-1: the tracker commit must belong to the due slot's generation."""

    NOW_19 = "2026-12-10T19:35:00Z"

    def test_committed_generation_from_previous_hour_fails(self) -> None:
        hours = _slots(now=self.NOW_19)
        report = _report(
            _snapshot(
                hours=hours,
                committed_generation={
                    "hour_slot_utc": "2026-12-10T18Z",
                    "generation_id": GEN,
                    "scope_sha256": SCOPE,
                    "population_sha256": POP,
                },
            ),
            now=self.NOW_19,
        )
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(
            "tracker_commit_mismatch: committed.hour_slot_utc "
            "('2026-12-10T18Z' != due:2026-12-10T19Z)",
            report["errors"],
        )
        self.assertFalse(report["checks"]["tracker_commit_verified"])

    def test_committed_generation_same_hour_wrong_generation_or_digest_fails(self) -> None:
        hours = _slots(now=self.NOW_19)
        report = _report(
            _snapshot(
                hours=hours,
                committed_generation={
                    "hour_slot_utc": hours[-1],
                    "generation_id": "g-other",
                    "scope_sha256": "c" * 64,
                    "population_sha256": "d" * 64,
                },
            ),
            now=self.NOW_19,
        )
        self.assertEqual(report["status"], "FAIL")
        for field in ("generation_id", "scope_sha256", "population_sha256"):
            with self.subTest(field=field):
                self.assertIn(
                    f"tracker_commit_mismatch: committed.{field} != due:{hours[-1]}",
                    report["errors"],
                )
        self.assertFalse(report["checks"]["tracker_commit_verified"])

    def test_committed_generation_matching_due_slot_passes(self) -> None:
        hours = _slots(now=self.NOW_19)
        report = _report(
            _snapshot(
                hours=hours,
                committed_generation={
                    "hour_slot_utc": hours[-1],
                    "generation_id": GEN,
                    "scope_sha256": SCOPE,
                    "population_sha256": POP,
                },
            ),
            now=self.NOW_19,
        )
        self.assertEqual(report["status"], "PASS", report["errors"])
        self.assertTrue(report["checks"]["tracker_commit_verified"])


HEAD_A = "1" * 40
HEAD_B = "2" * 40
PATCH_A = "3" * 40
PATCH_B = "4" * 40
BASE_A = "5" * 40
BASE_B = "6" * 40
SEAT_A = "subq/subq-savant-1.4"
SEAT_B = "other-family/model-x"
ORACLE = {
    "type": "reproducible_test",
    "verifier_id": "oracle-ci",
    "artifact_hash": "9" * 64,
    "verdict": "PASS",
}


def _pass(
    pass_id: str = "pass-1",
    *,
    seat: str = SEAT_A,
    head: str = HEAD_A,
    patch: str = PATCH_A,
    base: str = BASE_A,
    **over,
) -> ReviewPass:
    raw = {
        "pass_id": pass_id,
        "seat": seat,
        "model": seat,
        "head_sha": head,
        "patch_id": patch,
        "base_tree_sha": base,
        "status": "COMPLETE",
        "reviewer_complete": True,
        "verifier_complete": True,
        "findings": [],
        "external_oracle": dict(ORACLE),
        "panel_triggered": False,
        "panel_complete": False,
        "failure_kind": None,
    }
    raw.update(over)
    return ReviewPass.from_raw(**raw)


def _evaluate(first: ReviewPass | None = None, second: ReviewPass | None = None, **over):
    return evaluate_confirmation(
        first if first is not None else _pass(),
        second,
        parked=over.pop("parked", False),
        weekly_adverse_evidence=over.pop("weekly_adverse_evidence", ()),
        retracted=over.pop("retracted", False),
        confirmation_attempts=over.pop("confirmation_attempts", ()),
    )


class ConfirmationPolicyTests(unittest.TestCase):
    """MS-3.1 / F-04: one independent confirmation round at the identical pin."""

    def test_same_pin_two_distinct_passes_are_eligible(self) -> None:
        decision = _evaluate(second=_pass("pass-2", seat=SEAT_B))
        self.assertTrue(decision["ok"])
        self.assertEqual(decision["status"], "CONFIRMED")
        self.assertEqual(decision["reasons"], ())
        self.assertTrue(decision["confirmation_credit"])
        self.assertEqual(decision["clean_rounds"], 2)

    def test_incomplete_pin_on_both_passes_never_confirms(self) -> None:
        for label, fields in (
            ("all_missing", {"head": None, "patch": None, "base": None}),
            ("patch_blank", {"patch": ""}),
            ("base_whitespace", {"base": "   "}),
        ):
            with self.subTest(case=label):
                decision = _evaluate(
                    _pass(**fields), _pass("pass-2", seat=SEAT_B, **fields)
                )
                self.assertFalse(decision["ok"])
                self.assertNotEqual(decision["status"], "CONFIRMED")
                self.assertFalse(decision["confirmation_credit"])
                self.assertEqual(decision["clean_rounds"], 0)
                # A complete first pass still keeps its single round; the
                # incomplete confirmation only earns none.
                single = _evaluate(_pass(), _pass("pass-2", seat=SEAT_B, **fields))
                self.assertFalse(single["ok"])
                self.assertFalse(single["confirmation_credit"])
                self.assertEqual(single["clean_rounds"], 1)

    def test_complete_identical_pins_still_confirm(self) -> None:
        decision = _evaluate(_pass(), _pass("pass-2", seat=SEAT_B))
        self.assertTrue(decision["ok"])
        self.assertEqual(decision["status"], "CONFIRMED")
        self.assertEqual(decision["clean_rounds"], 2)

    def test_duplicate_completion_same_pass_id_is_not_two_rounds(self) -> None:
        decision = _evaluate(second=_pass("pass-1", seat=SEAT_B))
        self.assertFalse(decision["ok"])
        self.assertEqual(decision["status"], "CONFIRMATION_REJECTED")
        self.assertIn("confirmation_pass_duplicate:pass-1", decision["reasons"])
        self.assertEqual(decision["clean_rounds"], 1)
        self.assertFalse(decision["confirmation_credit"])
        # The same pass replayed twice with one seat also stays one round.
        replay = _evaluate(second=_pass("pass-1"))
        self.assertIn("confirmation_pass_duplicate:pass-1", replay["reasons"])
        self.assertEqual(replay["clean_rounds"], 1)

    def test_rebase_or_new_commit_between_rounds_resets_the_pair(self) -> None:
        for label, pin in (
            ("patch", {"patch": PATCH_B}),
            ("base", {"base": BASE_B}),
        ):
            with self.subTest(changed=label):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B, **pin))
                self.assertFalse(decision["ok"])
                self.assertEqual(decision["status"], "PIN_CHANGED")
                self.assertTrue(any(r.startswith("pin_changed:") for r in decision["reasons"]))
                self.assertEqual(decision["clean_rounds"], 0)
                self.assertEqual(decision["confirmation_retries_used"], 0)
                self.assertTrue(decision["fresh_first_round_required"])

        # A new head with identical patch and base is a re-pin, not a new pin.
        head_only = _evaluate(second=_pass("pass-2", seat=SEAT_B, head=HEAD_B))
        self.assertEqual(head_only["status"], "REPIN_HISTORY_ONLY")
        self.assertFalse(head_only["fresh_first_round_required"])

    def test_same_seat_second_pass_is_rejected(self) -> None:
        decision = _evaluate(second=_pass("pass-2", seat=SEAT_A))
        self.assertFalse(decision["ok"])
        self.assertIn("confirmation_seat_not_distinct", decision["reasons"])
        self.assertEqual(decision["clean_rounds"], 1)

    def test_oracle_failure_in_either_round_invalidates(self) -> None:
        failed = dict(ORACLE, verdict="FAIL")
        for label, first, second in (
            ("first", _pass(external_oracle=failed), _pass("pass-2", seat=SEAT_B)),
            ("second", _pass(), _pass("pass-2", seat=SEAT_B, external_oracle=failed)),
            ("missing", _pass(), _pass("pass-2", seat=SEAT_B, external_oracle=None)),
        ):
            with self.subTest(round=label):
                decision = _evaluate(first, second)
                self.assertFalse(decision["ok"])
                self.assertIn("oracle_not_passing", decision["reasons"])
                self.assertEqual(decision["clean_rounds"], 0)

    def test_panel_trigger_missing_in_confirmation_round_invalidates(self) -> None:
        first = _pass()
        # Second-pass consequential verdict triggers the panel; it must complete.
        triggered_incomplete = _pass(
            "pass-2", seat=SEAT_B, panel_triggered=True, panel_complete=False
        )
        decision = _evaluate(first, triggered_incomplete)
        self.assertFalse(decision["ok"])
        self.assertIn("panel_required_incomplete", decision["reasons"])
        self.assertEqual(decision["clean_rounds"], 1)

        completed = _pass("pass-2", seat=SEAT_B, panel_triggered=True, panel_complete=True)
        self.assertTrue(_evaluate(first, completed)["ok"])

        # Absent a trigger the panel is never required, even if not run.
        self.assertTrue(_evaluate(first, _pass("pass-2", seat=SEAT_B))["ok"])

        # A first-pass trigger without a completed panel never starts a pair.
        first_triggered = _pass(panel_triggered=True, panel_complete=False)
        no_pair = _evaluate(first_triggered)
        self.assertFalse(no_pair["ok"])
        self.assertFalse(no_pair["first_round_clean"])
        self.assertEqual(no_pair["clean_rounds"], 0)

    def test_infrastructure_retries_two_allowed_then_awaiting_owner(self) -> None:
        first = _pass()
        # Attempt 0 is the first try; retries 1 and 2 are allowed, a third is not.
        infra = [_pass(f"attempt-{n}", seat=SEAT_B, status="ERROR") for n in range(4)]

        one_retry = _evaluate(first, None, confirmation_attempts=tuple(infra[:2]))
        self.assertEqual(one_retry["confirmation_retries_used"], 1)
        self.assertEqual(one_retry["confirmation_retries_remaining"], 1)
        self.assertNotEqual(one_retry["status"], "AWAITING_OWNER")

        two_retries = _evaluate(first, None, confirmation_attempts=tuple(infra[:3]))
        self.assertEqual(two_retries["confirmation_retries_used"], 2)
        self.assertEqual(two_retries["confirmation_retries_remaining"], 0)
        self.assertEqual(two_retries["status"], "AWAITING_OWNER")
        self.assertEqual(two_retries["clean_rounds"], 1)

        # Dedupe: the same infra attempt identity replayed is not a second retry.
        replay = _evaluate(first, None, confirmation_attempts=(infra[0], infra[0]))
        self.assertEqual(replay["confirmation_retries_used"], 0)
        self.assertNotEqual(replay["status"], "AWAITING_OWNER")

        # A completed, substantively failed pass is not an infrastructure retry.
        failed = _pass("pass-2", seat=SEAT_B, findings=["F-1"])
        substantive = _evaluate(first, failed)
        self.assertEqual(substantive["confirmation_retries_used"], 0)
        self.assertFalse(substantive["ok"])
        self.assertEqual(substantive["clean_rounds"], 0)

    def test_weekly_adverse_evidence_invalidates_clean_pair(self) -> None:
        decision = _evaluate(
            second=_pass("pass-2", seat=SEAT_B), weekly_adverse_evidence=("W-2026-12-07",)
        )
        self.assertFalse(decision["ok"])
        self.assertIn("weekly_adverse_evidence:W-2026-12-07", decision["reasons"])
        self.assertEqual(decision["clean_rounds"], 0)

    def test_blank_identity_never_earns_confirmation_credit(self) -> None:
        # D-03: independence needs a pass ID and a seat/model on both passes.
        for field in ("pass_id", "seat", "model"):
            for blank in (None, "", "  "):
                if field == "model" and blank is None:
                    continue  # an absent model falls back to the seat
                with self.subTest(field=field, blank=blank, which="first"):
                    decision = _evaluate(
                        _pass(**{field: blank}) if field != "seat" else _pass(seat=blank, model=SEAT_A),
                        _pass("pass-2", seat=SEAT_B),
                    )
                    self.assertFalse(decision["ok"])
                    self.assertEqual(decision["clean_rounds"], 0)
                    self.assertIn("first_round_identity_incomplete", decision["reasons"])
                with self.subTest(field=field, blank=blank, which="second"):
                    second = {"pass_id": "pass-2", "seat": SEAT_B, "model": SEAT_B, field: blank}
                    decision = _evaluate(second=_pass(**second))
                    self.assertFalse(decision["ok"])
                    self.assertEqual(decision["clean_rounds"], 1)
                    self.assertIn("confirmation_identity_incomplete", decision["reasons"])

    def test_exhausted_retries_block_a_later_successful_pass(self) -> None:
        infra = [_pass(f"attempt-{n}", seat=SEAT_B, status="ERROR") for n in range(3)]
        second = _pass("pass-2", seat=SEAT_B)
        # Second (last allowed) retry succeeds.
        allowed = _evaluate(second=second, confirmation_attempts=tuple(infra[:2]))
        self.assertEqual(allowed["status"], "CONFIRMED")
        # A third retry is over budget, even when it succeeds.
        over = _evaluate(second=second, confirmation_attempts=tuple(infra))
        self.assertFalse(over["ok"])
        self.assertEqual(over["status"], "AWAITING_OWNER")
        self.assertFalse(over["confirmation_credit"])
        self.assertEqual(over["clean_rounds"], 1)

    def test_retraction_resets_both_credits(self) -> None:
        decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), retracted=True)
        self.assertFalse(decision["ok"])
        self.assertIn("retraction", decision["reasons"])
        self.assertEqual(decision["clean_rounds"], 0)
        self.assertFalse(decision["confirmation_credit"])
        self.assertFalse(decision["first_round_credit"])

    def test_parked_admission_blocked(self) -> None:
        for state in ("AWAITING_AUTHOR", "AWAITING_OWNER", "QUARANTINED"):
            with self.subTest(loop_state=state):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), parked=state)
                self.assertFalse(decision["ok"])
                self.assertEqual(decision["status"], "NON_ADMISSIBLE")
                self.assertIn(f"parked:{state}", decision["reasons"])
                self.assertEqual(decision["clean_rounds"], 0)

    def test_repin_is_history_only_without_increment(self) -> None:
        # Same patch + base, new head: a re-pin, not a fresh pin and not a round.
        decision = _evaluate(second=_pass("pass-2", seat=SEAT_B, head=HEAD_B))
        self.assertFalse(decision["ok"])
        self.assertEqual(decision["status"], "REPIN_HISTORY_ONLY")
        self.assertIn("repin_history_only", decision["reasons"])
        self.assertEqual(decision["clean_rounds"], 1)
        self.assertFalse(decision["confirmation_credit"])
        self.assertEqual(decision["confirmation_retries_used"], 0)

    def test_adverse_second_verdict_with_no_findings_resets_the_pair(self) -> None:
        # P1-1: a second-pass adverse verdict is never a clean confirmation, even
        # with an empty findings list and a passing oracle.
        for verdict in ("MERGE WITH FIXES", "DO NOT MERGE"):
            with self.subTest(verdict=verdict):
                decision = _evaluate(
                    second=_pass("pass-2", seat=SEAT_B, verdict=verdict)
                )
                self.assertFalse(decision["ok"])
                self.assertEqual(decision["status"], "FRESH_FIRST_ROUND_REQUIRED")
                self.assertEqual(decision["clean_rounds"], 0)
                self.assertFalse(decision["first_round_credit"])
                self.assertFalse(decision["confirmation_credit"])
                self.assertTrue(decision["fresh_first_round_required"])
                self.assertIn("confirmation_adverse_verdict:" + verdict, decision["reasons"])

        # A non-adverse verdict is not itself a reset trigger.
        neutral = _evaluate(second=_pass("pass-2", seat=SEAT_B, verdict="SUPERSEDED"))
        self.assertEqual(neutral["clean_rounds"], 2)

    def test_adverse_first_round_verdict_earns_no_credit(self) -> None:
        for verdict in ("MERGE WITH FIXES", "DO NOT MERGE"):
            with self.subTest(verdict=verdict):
                decision = _evaluate(
                    _pass(verdict=verdict), _pass("pass-2", seat=SEAT_B)
                )
                self.assertFalse(decision["ok"])
                self.assertFalse(decision["first_round_clean"])
                self.assertEqual(decision["clean_rounds"], 0)
                self.assertIn("first_round_adverse_verdict:" + verdict, decision["reasons"])

    def test_second_pass_merge_ready_requires_a_completed_panel(self) -> None:
        # P1-2: second-pass MERGE-READY / DO NOT MERGE trigger the panel even when
        # panel_triggered was not recorded; a triggered panel must complete.
        for verdict in ("MERGE-READY", "DO NOT MERGE"):
            with self.subTest(verdict=verdict):
                untriggered = _evaluate(
                    second=_pass("pass-2", seat=SEAT_B, verdict=verdict)
                )
                self.assertFalse(untriggered["ok"])
                self.assertNotEqual(untriggered["status"], "CONFIRMED")
                self.assertIn("panel_required_incomplete", untriggered["reasons"])

                completed = _evaluate(
                    second=_pass(
                        "pass-2",
                        seat=SEAT_B,
                        verdict=verdict,
                        panel_triggered=True,
                        panel_complete=True,
                    )
                )
                if verdict in ADVERSE_VERDICTS:
                    # A completed panel does not make an adverse verdict clean.
                    self.assertEqual(completed["status"], "FRESH_FIRST_ROUND_REQUIRED")
                    self.assertEqual(completed["clean_rounds"], 0)
                else:
                    self.assertTrue(completed["ok"])
                    self.assertEqual(completed["status"], "CONFIRMED")

    def test_first_pass_consequential_verdict_does_not_require_panel(self) -> None:
        # A first-pass consequential verdict goes to delta review, not a panel.
        for verdict in ("MERGE-READY", "DO NOT MERGE"):
            with self.subTest(verdict=verdict):
                first = _pass(verdict=verdict)
                expected_clean = verdict not in ADVERSE_VERDICTS
                self.assertEqual(_evaluate(first)["first_round_clean"], expected_clean)
                self.assertNotIn(
                    "panel_required_incomplete", _evaluate(first)["reasons"]
                )
        merge_ready = _pass(verdict="MERGE-READY")
        self.assertTrue(_evaluate(merge_ready, _pass("pass-2", seat=SEAT_B))["ok"])

    def test_failed_second_pass_with_findings_resets_regardless_of_status(self) -> None:
        # P2-1: findings or a failed oracle reset even when status != COMPLETE.
        for status in ("FAILED", "ERROR"):
            with self.subTest(status=status):
                decision = _evaluate(
                    second=_pass("pass-2", seat=SEAT_B, status=status, findings=["F-1"])
                )
                self.assertFalse(decision["ok"])
                self.assertEqual(decision["status"], "FRESH_FIRST_ROUND_REQUIRED")
                self.assertEqual(decision["clean_rounds"], 0)
                self.assertEqual(decision["confirmation_retries_used"], 0)
                self.assertIn(f"confirmation_incomplete:{status}", decision["reasons"])

    def test_infra_second_pass_with_verdict_is_substantive_not_a_retry(self) -> None:
        # P2-2: a verdict means the pass produced a judgement: no retry spend.
        decision = _evaluate(
            second=_pass("pass-2", seat=SEAT_B, status="ERROR", verdict="DO NOT MERGE")
        )
        self.assertEqual(decision["confirmation_retries_used"], 0)
        self.assertEqual(decision["confirmation_retries_remaining"], CONFIRMATION_INFRA_RETRY_LIMIT)
        self.assertEqual(decision["status"], "FRESH_FIRST_ROUND_REQUIRED")
        self.assertEqual(decision["clean_rounds"], 0)

        # One pure infra attempt precedes it: the verdict-bearing pass must not be
        # counted as a second distinct infra attempt (which would spend a retry).
        preceded = _evaluate(
            second=_pass("pass-3", seat=SEAT_B, status="ERROR", verdict="DO NOT MERGE"),
            confirmation_attempts=(_pass("pass-2", seat=SEAT_B, status="ERROR"),),
        )
        self.assertEqual(preceded["confirmation_retries_used"], 0)
        self.assertEqual(preceded["confirmation_retries_remaining"], CONFIRMATION_INFRA_RETRY_LIMIT)

    def test_infra_second_pass_status_symmetry(self) -> None:
        # P3: infra failures awaiting retries are AWAITING_CONFIRMATION, and
        # AWAITING_OWNER once exhausted -- never CONFIRMATION_REJECTED.
        awaiting = _evaluate(second=_pass("pass-2", seat=SEAT_B, status="ERROR"))
        self.assertEqual(awaiting["status"], "AWAITING_CONFIRMATION")
        self.assertEqual(awaiting["confirmation_retries_remaining"], CONFIRMATION_INFRA_RETRY_LIMIT)
        self.assertEqual(awaiting["clean_rounds"], 1)

        retried = _evaluate(
            second=_pass("pass-3", seat=SEAT_B, status="ERROR"),
            confirmation_attempts=(_pass("pass-2", seat=SEAT_B, status="ERROR"),),
        )
        self.assertEqual(retried["status"], "AWAITING_CONFIRMATION")
        self.assertEqual(retried["confirmation_retries_remaining"], CONFIRMATION_INFRA_RETRY_LIMIT - 1)

        exhausted = _evaluate(
            second=_pass("pass-4", seat=SEAT_B, status="ERROR"),
            confirmation_attempts=(
                _pass("pass-2", seat=SEAT_B, status="ERROR"),
                _pass("pass-3", seat=SEAT_B, status="ERROR"),
            ),
        )
        self.assertEqual(exhausted["status"], "AWAITING_OWNER")
        self.assertEqual(exhausted["confirmation_retries_remaining"], 0)

        # Substantive ineligibility keeps CONFIRMATION_REJECTED.
        rejected = _evaluate(second=_pass("pass-2", seat=SEAT_B, reviewer_complete=False))
        self.assertEqual(rejected["status"], "CONFIRMATION_REJECTED")

    def test_oracle_type_must_be_allowlisted_and_malformed_oracle_fails_closed(self) -> None:
        # P2-3: exact allowlist, Mapping-accepted oracle, never AttributeError.
        garbage = _evaluate(second=_pass("pass-2", seat=SEAT_B, external_oracle=dict(ORACLE, type="garbage")))
        self.assertFalse(garbage["ok"])
        self.assertIn("oracle_not_passing", garbage["reasons"])

        frozen = MappingProxyType(dict(ORACLE))
        self.assertTrue(_pass(external_oracle=frozen).oracle_passes())

        for bad in ("a string", ["list"], 42):
            with self.subTest(oracle=bad):
                self.assertFalse(_pass(external_oracle=bad).oracle_passes())
        for field_name, value in (
            ("verdict", ["PASS"]),
            ("type", 7),
            ("verifier_id", None),
            ("artifact_hash", {"h": 1}),
        ):
            with self.subTest(field=field_name):
                self.assertFalse(
                    _pass(external_oracle=dict(ORACLE, **{field_name: value})).oracle_passes()
                )

    def test_oracle_allowlist_matches_github_wrapper(self) -> None:
        from pr_review_loop import gate_policy, github_wrapper

        self.assertEqual(
            frozenset(gate_policy.ALLOWED_ORACLE_TYPES),
            frozenset(github_wrapper.ALLOWED_ORACLE_TYPES),
        )

    def test_parked_admission_only_blocks_parked_loop_states(self) -> None:
        # P2-4: QUEUED / IN REVIEW / STALE are admissible; parked states are not.
        for state in ("QUEUED", "IN REVIEW", "STALE", "in_review"):
            with self.subTest(loop_state=state):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), parked=state)
                self.assertEqual(decision["status"], "CONFIRMED")
        for state in PARKED_LOOP_STATES:
            with self.subTest(loop_state=state):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), parked=state)
                self.assertEqual(decision["status"], "NON_ADMISSIBLE")

    def test_parked_non_string_truthy_is_non_admissible(self) -> None:
        # C3: a truthy non-string park marker fails closed; string states unchanged.
        for value in (True, 1, ["AWAITING_AUTHOR"], {"state": "AWAITING_AUTHOR"}):
            with self.subTest(parked=value):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), parked=value)
                self.assertFalse(decision["ok"])
                self.assertEqual(decision["status"], "NON_ADMISSIBLE")
                self.assertEqual(decision["clean_rounds"], 0)
        for value in ("AWAITING_AUTHOR", "AWAITING_OWNER", "QUARANTINED"):
            with self.subTest(parked=value):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), parked=value)
                self.assertEqual(decision["status"], "NON_ADMISSIBLE")
        for value in ("QUEUED", "IN REVIEW", "STALE"):
            with self.subTest(parked=value):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), parked=value)
                self.assertEqual(decision["status"], "CONFIRMED")
        for value in (False, None, 0, ""):
            with self.subTest(parked=value):
                decision = _evaluate(second=_pass("pass-2", seat=SEAT_B), parked=value)
                self.assertEqual(decision["status"], "CONFIRMED")

    def test_cross_pin_second_does_not_charge_current_pin_retry_budget(self) -> None:
        # C4: the second pass at another pin never spends this pin's retry budget,
        # even when PIN_CHANGED masks the status.
        decision = _evaluate(
            second=_pass("pass-9", seat=SEAT_B, status="ERROR", patch=PATCH_B),
            confirmation_attempts=(_pass("attempt-1", seat=SEAT_B, status="ERROR"),),
        )
        self.assertEqual(decision["confirmation_retries_used"], 0)
        self.assertEqual(
            decision["confirmation_retries_remaining"], CONFIRMATION_INFRA_RETRY_LIMIT
        )
        self.assertEqual(decision["status"], "PIN_CHANGED")

        # The same-pin second pass still counts as the second distinct attempt.
        same_pin = _evaluate(
            second=_pass("pass-2", seat=SEAT_B, status="ERROR"),
            confirmation_attempts=(_pass("attempt-1", seat=SEAT_B, status="ERROR"),),
        )
        self.assertEqual(same_pin["confirmation_retries_used"], 1)

    def test_retry_scoping_is_per_pin(self) -> None:
        # P3: attempts at other pins never exhaust this pin's retries.
        other_pin = tuple(
            _pass(f"other-{n}", seat=SEAT_B, status="ERROR", patch=PATCH_B)
            for n in range(3)
        )
        decision = _evaluate(confirmation_attempts=other_pin)
        self.assertEqual(decision["confirmation_retries_used"], 0)
        self.assertEqual(decision["confirmation_retries_remaining"], CONFIRMATION_INFRA_RETRY_LIMIT)
        self.assertEqual(decision["status"], "AWAITING_CONFIRMATION")

    def test_retry_dedupe_uses_attempt_identity_not_replayed_status(self) -> None:
        # P3: the same pass_id at the same pin replayed with an altered status or
        # seat is one attempt, not two.
        base = _pass("attempt-1", seat=SEAT_B, status="ERROR")
        replayed = _pass("attempt-1", seat=SEAT_B, status="TIMEOUT")
        changed_seat = _pass("attempt-1", seat="third-family/model-y", status="ERROR")
        decision = _evaluate(confirmation_attempts=(base, replayed, changed_seat))
        self.assertEqual(decision["confirmation_retries_used"], 0)

    def test_status_is_required_and_empty_status_fails_closed(self) -> None:
        # P3: "" / missing status is malformed, never normalized to COMPLETE.
        for empty in ("", None):
            with self.subTest(status=empty):
                malformed = _pass(status=empty)
                self.assertNotEqual(malformed.status, "COMPLETE")
                self.assertTrue(malformed.status_is_malformed())
                decision = _evaluate(malformed, _pass("pass-2", seat=SEAT_B))
                self.assertFalse(decision["ok"])
                self.assertFalse(decision["first_round_clean"])
                self.assertEqual(decision["clean_rounds"], 0)
                self.assertIn("first_round_incomplete:UNSPECIFIED", decision["reasons"])
        # A malformed status on the confirmation pass fails closed too.
        second_malformed = _evaluate(second=_pass("pass-2", seat=SEAT_B, status=""))
        self.assertFalse(second_malformed["ok"])
        self.assertIn("confirmation_incomplete:UNSPECIFIED", second_malformed["reasons"])

    def test_fresh_first_round_flag_matches_status(self) -> None:
        # P3: the flag is exactly status == FRESH_FIRST_ROUND_REQUIRED, plus PIN_CHANGED.
        cases = (
            _evaluate(second=_pass("pass-2", seat=SEAT_B)),
            _evaluate(second=_pass("pass-2", seat=SEAT_A)),
            _evaluate(second=_pass("pass-2", seat=SEAT_B, head=HEAD_B)),
            _evaluate(second=_pass("pass-2", seat=SEAT_B, patch=PATCH_B)),
            _evaluate(_pass(findings=["F-1"])),
            _evaluate(second=_pass("pass-1", seat=SEAT_B)),
            _evaluate(second=_pass("pass-2", seat=SEAT_B, verdict="DO NOT MERGE")),
            _evaluate(second=_pass("pass-2", seat=SEAT_B, status="ERROR")),
            _evaluate(),
            _evaluate(second=_pass("pass-2", seat=SEAT_B), weekly_adverse_evidence=("W-1",)),
        )
        for decision in cases:
            expected = decision["status"] in ("FRESH_FIRST_ROUND_REQUIRED", "PIN_CHANGED")
            self.assertEqual(
                decision["fresh_first_round_required"], expected, decision["status"]
            )

    def test_confirmation_uses_no_filesystem_network_or_process_access(self) -> None:
        with _no_external_access():
            decision = _evaluate(second=_pass("pass-2", seat=SEAT_B))
        self.assertTrue(decision["ok"])


# MS-3.2 / F-10: G-2 cohort policy (D-04). Chicago Monday-Monday weeks; every
# timestamp below is UTC and the clock is always injected.


def _head(n: int) -> str:
    return f"{n:040x}"


def _shift(ts: str, hours: float) -> str:
    return (
        (datetime.fromisoformat(ts.replace("Z", "+00:00")) + timedelta(hours=hours))
        .astimezone(timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    )


def _g2_obs(
    head: str,
    *,
    pr: int = 1,
    repo: str = "org/repo",
    census: str | None = "2026-11-24T06:00:00Z",
    committer: str | None = "2026-11-24T05:00:00Z",
    parked: tuple[str, str] | None = None,
    superseded: bool = False,
    verdicts: list | None = None,
) -> dict:
    raw = {
        "repo": repo,
        "pr": pr,
        "head_sha": head,
        "first_census_observation_ts_utc": census,
        "head_commit_committer_ts_utc": committer,
        "superseded": superseded,
        "verdicts": list(verdicts or ()),
    }
    if parked is not None:
        raw["parked_from_utc"], raw["parked_to_utc"] = parked
    return raw


def _g2_verdict(
    head: str,
    judged_at: str,
    *,
    seat: str = SEAT_A,
    patch: str = PATCH_A,
    base: str = BASE_A,
    findings: list | None = None,
    no_findings: bool = True,
    verdict: str | None = None,
    oracle: dict | None = None,
) -> dict:
    raw = {
        "seat": seat,
        "head_sha": head,
        "patch_id": patch,
        "base_tree_sha": base,
        "judged_at": judged_at,
        "findings": [] if findings is None else findings,
    }
    if no_findings:
        raw["no_findings_decision"] = True
    if verdict is not None:
        raw["verdict"] = verdict
    if oracle is not None:
        raw["external_oracle"] = oracle
    return raw


def _g2_week(result: dict, week: str) -> dict:
    for entry in result["weeks"]:
        if entry["week"] == week:
            return entry
    raise AssertionError(
        f"week {week} missing from {[entry['week'] for entry in result['weeks']]}"
    )


def _judged_cohort(
    n: int,
    *,
    start: int = 10,
    committer: str = "2026-11-24T12:00:00Z",
) -> list[dict]:
    return [
        _g2_obs(
            _head(start + offset),
            pr=start + offset,
            committer=committer,
            census=committer,
            verdicts=[_g2_verdict(_head(start + offset), _shift(committer, 1))],
        )
        for offset in range(n)
    ]


WEEK_0 = "2026-11-23"  # Chicago Monday; 2026-11-23T06:00Z .. 2026-11-30T06:00Z
WEEK_1 = "2026-11-30"
WEEK_2 = "2026-12-07"


class G2CohortTests(unittest.TestCase):
    """D-04: clock start, week assignment, clamping."""

    def test_unresolved_sunday_arrival_evaluated_tuesday_counts_from_head_timestamp(
        self,
    ) -> None:
        # Head committed Sunday 2026-11-29T12:00Z; the first census saw it only on
        # Monday 2026-11-30T06:00Z, after the Chicago week closed. Evaluated Tuesday
        # it is still counted in the Sunday week, and its latency runs from the head
        # timestamp (32h), not from the census observation (14h).
        late_head = _head(700)
        late = _g2_obs(
            late_head,
            pr=700,
            committer="2026-11-29T12:00:00Z",
            census="2026-11-30T06:00:00Z",
            verdicts=[_g2_verdict(late_head, "2026-11-30T20:00:00Z")],
        )
        result = evaluate_g2(
            [late, *_judged_cohort(9, start=600)], "2026-12-01T20:00:00Z"
        )
        week = _g2_week(result, WEEK_0)
        self.assertEqual(week["n"], 10)
        entry = next(
            item for item in week["observations"] if item["key"].endswith(late_head)
        )
        self.assertEqual(entry["start_source"], "committer")
        self.assertEqual(entry["latency_seconds"], 32 * 3600)
        self.assertFalse(week["p95_within_threshold"])
        self.assertEqual(week["status"], "FAIL")

    def test_future_head_timestamp_is_clamped_to_now_and_not_yet_mature(self) -> None:
        head = _head(701)
        result = evaluate_g2(
            [
                _g2_obs(
                    head,
                    pr=701,
                    committer="2026-12-05T00:00:00Z",
                    census="2026-12-05T00:00:00Z",
                    verdicts=[_g2_verdict(head, "2026-12-01T00:00:00Z")],
                )
            ],
            "2026-12-01T00:00:00Z",
        )
        week = _g2_week(result, WEEK_1)  # clamped start = now -> week of 2026-12-01
        self.assertTrue(week["observations"][0]["clamped_to_now"])
        self.assertFalse(week["mature"])
        self.assertEqual(week["status"], "IMMATURE")
        self.assertNotEqual(result["status"], "PASS")

    def test_empty_week_never_passes(self) -> None:
        result = evaluate_g2(_judged_cohort(10), "2026-12-08T00:00:00Z")
        self.assertEqual(_g2_week(result, WEEK_1)["status"], "EMPTY")
        self.assertEqual(_g2_week(result, WEEK_1)["n"], 0)
        self.assertEqual(result["status"], "NOT_EVALUABLE")
        self.assertFalse(result["ok"])
        empty = evaluate_g2([], "2026-12-08T00:00:00Z")
        self.assertEqual(empty["status"], "NOT_EVALUABLE")
        self.assertFalse(empty["ok"])

    def test_chicago_week_boundary_is_local_midnight_not_utc_midnight(self) -> None:
        # P2-1: a Sunday 23:00 CST arrival (2026-11-30T05:00Z, a Monday in UTC)
        # belongs to WEEK_0; Monday 00:30 CST (2026-11-30T06:30Z) belongs to WEEK_1.
        # A UTC-Monday week mutant puts both in the same (UTC) week.
        sunday_head = _head(710)
        sunday = _g2_obs(
            sunday_head,
            pr=710,
            census="2026-11-30T05:00:00Z",
            committer="2026-11-30T05:00:00Z",
        )
        monday_head = _head(711)
        monday = _g2_obs(
            monday_head,
            pr=711,
            census="2026-11-30T06:30:00Z",
            committer="2026-11-30T06:30:00Z",
        )
        result = evaluate_g2([sunday, monday], "2026-12-08T00:00:00Z")
        week0 = _g2_week(result, WEEK_0)
        week1 = _g2_week(result, WEEK_1)
        new0 = tuple(
            row["key"] for row in week0["observations"] if not row["carried"]
        )
        new1 = tuple(
            row["key"] for row in week1["observations"] if not row["carried"]
        )
        self.assertEqual(new0, (f"org/repo#710@{sunday_head}",))
        self.assertEqual(new1, (f"org/repo#711@{monday_head}",))
        # 710 is unjudged, so it carries into WEEK_1 as the same pin, not a new one.
        self.assertEqual(
            tuple(row["key"] for row in week1["observations"] if row["carried"]),
            (f"org/repo#710@{sunday_head}",),
        )


class G2RankTests(unittest.TestCase):
    """D-04: ceil(0.95n) rank, min n, infinity for unfinished observations."""

    def test_nineteen_vs_twenty_observations_with_one_miss_at_rank_boundary(
        self,
    ) -> None:
        now = "2026-12-01T20:00:00Z"

        def cohort(n: int) -> list[dict]:
            entries = _judged_cohort(n - 1, start=400)
            entries.append(_g2_obs(_head(499), pr=499, verdicts=[]))
            return entries

        week19 = _g2_week(evaluate_g2(cohort(19), now), WEEK_0)
        self.assertEqual(week19["rank"], 19)
        self.assertTrue(week19["rank_is_max"])
        self.assertTrue(week19["p95_infinite"])
        self.assertEqual(week19["status"], "FAIL")

        week20 = _g2_week(evaluate_g2(cohort(20), now), WEEK_0)
        self.assertEqual(week20["rank"], 19)
        self.assertFalse(week20["rank_is_max"])
        self.assertTrue(week20["p95_within_threshold"])
        self.assertEqual(week20["status"], "QUALIFYING")

    def test_unfinished_observation_is_infinite_latency_and_fails(self) -> None:
        cohort = _judged_cohort(9, start=200)
        unfinished = _g2_obs(_head(300), pr=300, verdicts=[])
        week = _g2_week(
            evaluate_g2([*cohort, unfinished], "2026-12-01T20:00:00Z"), WEEK_0
        )
        self.assertEqual(week["n"], 10)
        self.assertEqual(week["misses"], 1)
        self.assertTrue(week["p95_infinite"])
        self.assertIsNone(week["p95_rank_seconds"])
        self.assertEqual(week["status"], "FAIL")

    def test_week_below_min_n_is_insufficient_not_qualifying(self) -> None:
        result = evaluate_g2(_judged_cohort(9), "2026-12-01T20:00:00Z")
        week = _g2_week(result, WEEK_0)
        self.assertEqual(week["n"], 9)
        self.assertEqual(week["rank"], 9)
        self.assertEqual(week["status"], "INSUFFICIENT")
        self.assertIn(f"insufficient_n:9<{G2_MIN_WEEK_N}", week["reasons"])
        self.assertEqual(result["status"], "NOT_EVALUABLE")


class G2CarryoverTests(unittest.TestCase):
    """D-04: carryover deduped by (repo, pr, head_sha), once per week."""

    def test_late_verdict_still_carries_into_the_week_it_was_open_in(self) -> None:
        # Sunday 17:00 Chicago arrival, judged 49h later on Tuesday of the next week.
        arrived = "2026-11-29T23:00:00Z"
        head = _head(801)
        observation = _g2_obs(
            head,
            pr=801,
            census=arrived,
            committer=arrived,
            verdicts=[_g2_verdict(head, _shift(arrived, 49))],
        )
        result = evaluate_g2([observation], "2026-12-15T12:00:00Z")
        key = f"org/repo#801@{head}"
        weeks = result["weeks"]
        self.assertEqual(weeks[0]["carryovers"], ())
        self.assertEqual(weeks[1]["carryovers"], (key,))
        # Judged in week 1, so it goes no further.
        self.assertEqual(weeks[2]["carryovers"], ())

    def test_on_time_verdict_across_the_week_boundary_does_not_carry(self) -> None:
        # Sunday 17:00 Chicago arrival, judged 20h later on Monday: resolved in time,
        # so it must not pad the next week's cohort.
        arrived = "2026-11-29T23:00:00Z"
        head = _head(802)
        observation = _g2_obs(
            head,
            pr=802,
            census=arrived,
            committer=arrived,
            verdicts=[_g2_verdict(head, _shift(arrived, 20))],
        )
        result = evaluate_g2([observation], "2026-12-15T12:00:00Z")
        self.assertTrue(all(week["carryovers"] == () for week in result["weeks"]))

    def test_overdue_carryover_deduped_once_per_week(self) -> None:
        stuck = [
            _g2_obs(HEAD_A, pr=1, verdicts=[]) for _ in range(3)  # the same pin, replayed
        ]
        result = evaluate_g2(stuck, "2026-12-08T12:00:00Z")
        key = f"org/repo#1@{HEAD_A}"
        week0 = _g2_week(result, WEEK_0)
        week1 = _g2_week(result, WEEK_1)
        week2 = _g2_week(result, WEEK_2)
        self.assertEqual(week0["n"], 1)  # duplicates are one observation
        self.assertEqual(week0["carryovers"], ())
        self.assertEqual(week1["carryovers"], (key,))
        self.assertEqual(week1["n"], 1)
        self.assertEqual(week2["carryovers"], (key,))
        self.assertEqual(week2["n"], 1)
        self.assertEqual(week0["misses"], 1)

    def test_superseded_is_a_miss_only_when_unjudged(self) -> None:
        now = "2026-12-01T20:00:00Z"
        superseded_judged = _g2_obs(
            _head(50),
            pr=50,
            superseded=True,
            verdicts=[_g2_verdict(_head(50), "2026-11-24T13:00:00Z")],
        )
        result = evaluate_g2(
            [*_judged_cohort(10, start=100), superseded_judged], now
        )
        week = _g2_week(result, WEEK_0)
        self.assertEqual(week["superseded"], 1)
        self.assertEqual(week["superseded_unjudged"], 0)
        self.assertEqual(week["misses"], 0)
        self.assertEqual(week["status"], "QUALIFYING")

        superseded_unjudged = _g2_obs(
            _head(51), pr=51, superseded=True, verdicts=[]
        )
        result = evaluate_g2(
            [*_judged_cohort(10, start=100), superseded_unjudged], now
        )
        week = _g2_week(result, WEEK_0)
        self.assertEqual(week["superseded"], 1)
        self.assertEqual(week["superseded_unjudged"], 1)
        self.assertEqual(week["misses"], 1)
        self.assertEqual(week["status"], "FAIL")
        # A superseded pin is reported, never carried forward.
        self.assertEqual(_g2_week(result, WEEK_1)["carryovers"], ())


class G2ParkedTests(unittest.TestCase):
    """D-04: parked head changes start on eligible exit; zero parked cycles."""

    def test_parked_head_change_starts_on_eligible_exit_and_reports_excluded_duration(
        self,
    ) -> None:
        head = _head(702)
        parked = _g2_obs(
            head,
            pr=702,
            committer="2026-11-24T12:00:00Z",
            census="2026-11-24T12:00:00Z",
            parked=("2026-11-23T00:00:00Z", "2026-11-25T00:00:00Z"),
            verdicts=[_g2_verdict(head, "2026-11-25T20:00:00Z")],
        )
        result = evaluate_g2(
            [parked, *_judged_cohort(9, start=720)], "2026-12-01T20:00:00Z"
        )
        week = _g2_week(result, WEEK_0)
        entry = next(
            item for item in week["observations"] if item["key"].endswith(head)
        )
        self.assertEqual(entry["start_source"], "parked_exit")
        self.assertEqual(entry["latency_seconds"], 20 * 3600)
        # Only the parked overlap after the head timestamp is excluded: 12h.
        self.assertEqual(week["excluded_parked_seconds"], 12 * 3600)
        self.assertEqual(week["status"], "QUALIFYING")

    def test_still_parked_head_change_has_no_clock_until_exit(self) -> None:
        now = "2026-12-01T20:00:00Z"
        no_exit = _g2_obs(_head(703), pr=703)
        no_exit["parked_from_utc"] = "2026-11-20T00:00:00Z"
        future_exit = _g2_obs(_head(704), pr=704)
        future_exit["parked_from_utc"] = "2026-11-20T00:00:00Z"
        future_exit["parked_to_utc"] = "2026-12-05T00:00:00Z"
        result = evaluate_g2([no_exit, future_exit], now)
        self.assertEqual(result["status"], "NOT_EVALUABLE")
        self.assertEqual(
            sum(1 for reason in result["reasons"] if reason.startswith("pending_parked_exit:")),
            2,
        )
        # Neither has started a clock, so neither enters a cohort.
        for week in result["weeks"]:
            self.assertEqual(week["n"], 0)

    def test_parked_interval_before_clock_start_never_pauses_a_started_clock(self) -> None:
        # P1-1: the clock starts (census 2026-11-24T06:00Z) AFTER the parked
        # interval (11-24T12:00Z -> 11-25T12:00Z) began but BEFORE it ended. Only a
        # head change DURING the parked interval starts on eligible exit, so this
        # one keeps its census start, its 48h latency and zero excluded time.
        head = _head(705)
        observation = _g2_obs(
            head,
            pr=705,
            census="2026-11-24T06:00:00Z",
            committer="2026-11-24T06:00:00Z",
            parked=("2026-11-24T12:00:00Z", "2026-11-25T12:00:00Z"),
            verdicts=[_g2_verdict(head, "2026-11-26T06:00:00Z")],
        )
        result = evaluate_g2(
            [observation, *_judged_cohort(9, start=720)], "2026-12-01T20:00:00Z"
        )
        week = _g2_week(result, WEEK_0)
        entry = next(
            item for item in week["observations"] if item["key"].endswith(head)
        )
        self.assertEqual(entry["start_source"], "census")
        self.assertEqual(entry["start_utc"], "2026-11-24T06:00:00Z")
        self.assertEqual(entry["latency_seconds"], 48 * 3600)
        self.assertEqual(week["excluded_parked_seconds"], 0)
        self.assertFalse(week["p95_within_threshold"])
        self.assertEqual(week["status"], "FAIL")

    def test_still_parked_after_a_started_clock_keeps_the_clock(self) -> None:
        # P1-1: no recorded exit, but the clock started (2026-11-20) before the
        # parked interval began (11-23). Parked does not erase a started clock:
        # the observation stays in its cohort (counted, a miss while unjudged)
        # instead of vanishing as parked_pending.
        now = "2026-12-01T20:00:00Z"
        unjudged = _g2_obs(
            _head(706),
            pr=706,
            census="2026-11-20T06:00:00Z",
            committer="2026-11-20T05:00:00Z",
        )
        unjudged["parked_from_utc"] = "2026-11-23T00:00:00Z"
        judged_head = _head(707)
        judged = _g2_obs(
            judged_head,
            pr=707,
            census="2026-11-20T06:00:00Z",
            committer="2026-11-20T05:00:00Z",
            verdicts=[_g2_verdict(judged_head, "2026-11-24T13:00:00Z")],
        )
        judged["parked_from_utc"] = "2026-11-23T00:00:00Z"
        cohort = _judged_cohort(9, start=740, committer="2026-11-20T06:00:00Z")
        result = evaluate_g2([unjudged, judged, *cohort], now)
        self.assertFalse(
            any(
                reason.startswith("pending_parked_exit:")
                for reason in result["reasons"]
            )
        )
        week = _g2_week(result, "2026-11-16")
        self.assertEqual(week["n"], 11)
        self.assertEqual(week["misses"], 1)
        self.assertTrue(week["p95_infinite"])
        self.assertEqual(week["status"], "FAIL")
        week1 = _g2_week(result, WEEK_0)
        # 707 was judged late, after this week began, so it carries too.
        self.assertEqual(
            week1["carryovers"],
            (f"org/repo#706@{_head(706)}", f"org/repo#707@{judged_head}"),
        )
        self.assertEqual(week1["n"], 2)

    def test_head_committed_after_recorded_exit_keeps_the_earlier_start(self) -> None:
        # M23: a head committed AFTER the recorded parked exit must not be
        # relocated to the exit; its start stays the earlier census/committer.
        head = _head(708)
        observation = _g2_obs(
            head,
            pr=708,
            census="2026-11-25T18:00:00Z",
            committer="2026-11-25T18:00:00Z",
            parked=("2026-11-23T00:00:00Z", "2026-11-24T00:00:00Z"),
            verdicts=[_g2_verdict(head, "2026-11-25T20:00:00Z")],
        )
        result = evaluate_g2([observation], "2026-12-01T20:00:00Z")
        week = _g2_week(result, WEEK_0)
        entry = week["observations"][0]
        self.assertEqual(entry["start_source"], "census")
        self.assertEqual(entry["start_utc"], "2026-11-25T18:00:00Z")
        self.assertEqual(entry["latency_seconds"], 2 * 3600)
        self.assertEqual(week["excluded_parked_seconds"], 0)

    def test_parked_interval_boundary_equality(self) -> None:
        # base == parked_from is inside the park (inclusive); base == parked_to
        # is at/after exit (no relocation, no exclusion).
        from_head = _head(709)
        at_from = _g2_obs(
            from_head,
            pr=709,
            census="2026-11-24T12:00:00Z",
            committer="2026-11-24T12:00:00Z",
            parked=("2026-11-24T12:00:00Z", "2026-11-25T12:00:00Z"),
            verdicts=[_g2_verdict(from_head, "2026-11-25T20:00:00Z")],
        )
        entry = _g2_week(
            evaluate_g2([at_from], "2026-12-01T20:00:00Z"), WEEK_0
        )["observations"][0]
        self.assertEqual(entry["start_source"], "parked_exit")
        self.assertEqual(entry["latency_seconds"], 8 * 3600)

        to_head = _head(712)
        at_to = _g2_obs(
            to_head,
            pr=712,
            census="2026-11-25T12:00:00Z",
            committer="2026-11-25T12:00:00Z",
            parked=("2026-11-24T12:00:00Z", "2026-11-25T12:00:00Z"),
            verdicts=[_g2_verdict(to_head, "2026-11-25T20:00:00Z")],
        )
        week = _g2_week(evaluate_g2([at_to], "2026-12-01T20:00:00Z"), WEEK_0)
        entry = week["observations"][0]
        self.assertEqual(entry["start_source"], "census")
        self.assertEqual(entry["latency_seconds"], 8 * 3600)
        self.assertEqual(week["excluded_parked_seconds"], 0)

    def test_parked_cycle_fails_the_week(self) -> None:
        cohort = _judged_cohort(10)
        now = "2026-12-01T20:00:00Z"
        cycle = {
            "repo": "org/repo",
            "pr": 1,
            "head_sha": HEAD_A,
            "started_at_utc": "2026-11-24T00:00:00Z",
            "parked": True,
        }
        result = evaluate_g2(cohort, now, cycles=[cycle])
        week = _g2_week(result, WEEK_0)
        self.assertEqual(week["parked_cycles"], 1)
        self.assertEqual(week["status"], "FAIL")
        self.assertEqual(result["status"], "FAIL")

        control = evaluate_g2(cohort, now, cycles=[dict(cycle, parked=False)])
        self.assertEqual(_g2_week(control, WEEK_0)["parked_cycles"], 0)
        self.assertEqual(_g2_week(control, WEEK_0)["status"], "QUALIFYING")


class G2VerdictValidityTests(unittest.TestCase):
    """D-04: a verdict is valid only with pin, seat, findings decision and oracle."""

    def _week_with_verdict(self, verdict: dict) -> dict:
        head = _head(800)
        observation = _g2_obs(head, pr=800, verdicts=[verdict])
        result = evaluate_g2(
            [observation, *_judged_cohort(9, start=820)], "2026-12-01T20:00:00Z"
        )
        return _g2_week(result, WEEK_0)

    def test_invalid_pin_verdict_is_excluded_and_fails_pin_gate(self) -> None:
        week = self._week_with_verdict(
            _g2_verdict(_head(801), "2026-11-24T13:00:00Z")  # verdict for another head
        )
        self.assertEqual(week["invalid_verdicts"], 1)
        self.assertEqual(week["misses"], 1)
        self.assertTrue(week["p95_infinite"])
        self.assertEqual(week["status"], "FAIL")
        self.assertTrue(
            any(reason.startswith("invalid_verdict:") for reason in week["reasons"])
        )

    def test_verdict_requires_seat_findings_decision_and_consequential_oracle(
        self,
    ) -> None:
        head = _head(800)
        empty_findings_without_decision = _g2_verdict(
            head, "2026-11-24T13:00:00Z", no_findings=False
        )
        findings_absent = _g2_verdict(head, "2026-11-24T13:00:00Z")
        findings_absent.pop("findings")
        no_seat = _g2_verdict(head, "2026-11-24T13:00:00Z", seat="")
        consequential_without_oracle = _g2_verdict(
            head, "2026-11-24T13:00:00Z", verdict="MERGE-READY"
        )
        for label, verdict in (
            ("empty_findings_without_decision", empty_findings_without_decision),
            ("findings_absent", findings_absent),
            ("no_seat", no_seat),
            ("consequential_without_oracle", consequential_without_oracle),
        ):
            with self.subTest(case=label):
                week = self._week_with_verdict(verdict)
                self.assertEqual(week["invalid_verdicts"], 1)
                self.assertEqual(week["status"], "FAIL")

        # Controls: recorded no-findings decision and a passing oracle are valid.
        valid_empty = self._week_with_verdict(
            _g2_verdict(head, "2026-11-24T13:00:00Z")
        )
        self.assertEqual(valid_empty["invalid_verdicts"], 0)
        self.assertEqual(valid_empty["status"], "QUALIFYING")
        valid_consequential = self._week_with_verdict(
            _g2_verdict(
                head, "2026-11-24T13:00:00Z", verdict="MERGE-READY", oracle=dict(ORACLE)
            )
        )
        self.assertEqual(valid_consequential["invalid_verdicts"], 0)
        self.assertEqual(valid_consequential["status"], "QUALIFYING")

    def test_blank_pin_fields_are_not_a_valid_pin(self) -> None:
        head = _head(800)
        for label, over in (("patch_id", {"patch": "   "}), ("base_tree_sha", {"base": "\t"})):
            with self.subTest(case=label):
                week = self._week_with_verdict(
                    _g2_verdict(head, "2026-11-24T13:00:00Z", **over)
                )
                self.assertEqual(week["invalid_verdicts"], 1)
                self.assertEqual(week["status"], "FAIL")

    def test_non_empty_findings_are_a_valid_judgement(self) -> None:
        week = self._week_with_verdict(
            _g2_verdict(
                _head(800), "2026-11-24T13:00:00Z", findings=["F-1"], no_findings=False
            )
        )
        self.assertEqual(week["invalid_verdicts"], 0)
        self.assertEqual(week["misses"], 0)

    def test_invalid_pin_is_load_bearing_even_with_a_later_valid_verdict(self) -> None:
        # P2-2: n = 20, every latency finite and within 24h, but one observation
        # stores an invalid (foreign-head) verdict before a valid one. Only the
        # pin gate catches it: invalid_verdicts == 1 and the week FAILs.
        head = _head(802)
        observation = _g2_obs(
            head,
            pr=802,
            verdicts=[
                _g2_verdict(_head(803), "2026-11-24T13:00:00Z"),
                _g2_verdict(head, "2026-11-24T14:00:00Z"),
            ],
        )
        result = evaluate_g2(
            [observation, *_judged_cohort(19, start=820)], "2026-12-01T20:00:00Z"
        )
        week = _g2_week(result, WEEK_0)
        self.assertEqual(week["n"], 20)
        self.assertEqual(week["misses"], 0)
        self.assertTrue(week["p95_within_threshold"])
        self.assertEqual(week["invalid_verdicts"], 1)
        self.assertEqual(week["status"], "FAIL")

    def test_verdict_pin_tuple_judged_at_and_earliest_valid_wins(self) -> None:
        # P3-1: patch_id/base_tree_sha are part of the pin; a future judged_at is
        # not a latency; the earliest valid verdict wins over a later one.
        # Verdicts are built on _head(800) so they match the observation head in
        # _week_with_verdict: only the tuple component under test can invalidate.
        head = _head(800)
        no_patch = _g2_verdict(head, "2026-11-24T13:00:00Z", patch="")
        no_base = _g2_verdict(head, "2026-11-24T13:00:00Z", base="")
        for label, verdict in (("no_patch", no_patch), ("no_base", no_base)):
            with self.subTest(case=label):
                week = self._week_with_verdict(verdict)
                self.assertEqual(week["invalid_verdicts"], 1)
                self.assertEqual(week["status"], "FAIL")

        future = _g2_obs(
            _head(805),
            pr=805,
            census="2026-11-24T18:00:00Z",
            committer="2026-11-24T18:00:00Z",
            verdicts=[
                _g2_verdict(_head(805), "2026-12-05T00:00:00Z"),  # after now: invalid
                _g2_verdict(_head(805), "2026-11-24T19:00:00Z"),
                _g2_verdict(_head(805), "2026-11-24T23:00:00Z"),
            ],
        )
        result = evaluate_g2(
            [future, *_judged_cohort(9, start=820)], "2026-12-01T20:00:00Z"
        )
        week = _g2_week(result, WEEK_0)
        entry = next(
            item for item in week["observations"] if item["key"].endswith(_head(805))
        )
        self.assertEqual(week["invalid_verdicts"], 1)  # only the future one
        self.assertEqual(entry["latency_seconds"], 1 * 3600)  # earliest verdict wins

    def test_partial_current_week_maturity(self) -> None:
        # P3-1: a mature partial week is evaluated (INSUFFICIENT at n<10); an
        # immature one is IMMATURE and is not scored.
        now = "2026-12-01T20:00:00Z"
        mature_partial = _judged_cohort(2, start=830)
        week = _g2_week(evaluate_g2(mature_partial, now), WEEK_0)
        self.assertTrue(week["mature"])
        self.assertEqual(week["n"], 2)
        self.assertEqual(week["status"], "INSUFFICIENT")

        recent = _g2_obs(
            _head(840),
            pr=840,
            census="2026-12-01T12:00:00Z",
            committer="2026-12-01T12:00:00Z",
        )
        week = _g2_week(evaluate_g2([recent], now), WEEK_1)
        self.assertFalse(week["mature"])
        self.assertEqual(week["status"], "IMMATURE")
        self.assertIn(
            f"immature_observation:org/repo#840@{_head(840)}", week["reasons"]
        )

        # Separating case: past start+24h but before week end. Per-observation
        # maturity is mature here; week-end maturity would still say immature.
        mid_week_head = _head(841)
        mid_week = _g2_obs(
            mid_week_head,
            pr=841,
            census="2026-11-30T07:00:00Z",
            committer="2026-11-30T07:00:00Z",
            verdicts=[_g2_verdict(mid_week_head, "2026-11-30T08:00:00Z")],
        )
        week = _g2_week(evaluate_g2([mid_week], now), WEEK_1)
        self.assertTrue(week["mature"])
        self.assertEqual(week["n"], 1)
        self.assertEqual(week["status"], "INSUFFICIENT")


class G2SuccessiveWeeksTests(unittest.TestCase):
    def test_two_successive_qualifying_weeks_pass_and_one_week_does_not(self) -> None:
        now = "2026-12-08T00:00:00Z"
        two = [
            *_judged_cohort(10, start=500),
            *_judged_cohort(10, start=520, committer="2026-12-01T12:00:00Z"),
        ]
        result = evaluate_g2(two, now)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["ok"])
        self.assertTrue(result["two_successive_nonempty_weeks"])
        self.assertEqual(result["longest_qualifying_streak"], 2)

        one = evaluate_g2(_judged_cohort(10, start=500), now)
        self.assertEqual(one["status"], "NOT_EVALUABLE")
        self.assertFalse(one["two_successive_nonempty_weeks"])
        self.assertEqual(one["longest_qualifying_streak"], 1)


class G2PurityTests(unittest.TestCase):
    def test_g2_uses_no_filesystem_network_or_process_access(self) -> None:
        head = _head(900)
        observations = [
            _g2_obs(head, pr=900, verdicts=[_g2_verdict(head, "2026-11-24T13:00:00Z")])
        ]
        cycles = [
            {
                "repo": "org/repo",
                "pr": 900,
                "head_sha": head,
                "started_at_utc": "2026-11-24T00:00:00Z",
                "parked": False,
            }
        ]
        with _no_external_access():
            result = evaluate_g2(observations, "2026-12-01T20:00:00Z", cycles=cycles)
        self.assertEqual(result["status"], "NOT_EVALUABLE")

    def test_g2_constants_match_the_ratified_policy(self) -> None:
        self.assertEqual(G2_MIN_WEEK_N, 10)
        self.assertEqual(G2_MATURITY_HOURS, 24)
        self.assertEqual(G2_P95_MAX_HOURS, 24)
        self.assertEqual(G2_REQUIRED_SUCCESSIVE_WEEKS, 2)


# ---------------------------------------------------------------------------
# G-4 pilot policy (MS-3.4 / F-09 / D-09)
# ---------------------------------------------------------------------------

G4_NOW = "2026-12-12T18:00:00Z"


def _g4_authorization(
    finding_id: str,
    *,
    authorized: bool = True,
    evidence: str = "owner-auth-1",
    at: str | None = None,
) -> dict:
    return {
        "finding_id": finding_id,
        "authorized": authorized,
        "evidence": evidence,
        "authorized_at_utc": at,
    }


def _g4_reservation(
    finding_id: str,
    *,
    ticket: str | None = None,
    state: str = "FINAL",
    seq: int | None = None,
) -> dict:
    return {
        "ticket_id": ticket or f"T-{finding_id}",
        "finding_id": finding_id,
        "state": state,
        "seq": seq,
        "reserved_at_utc": G4_NOW,
    }


def _g4_disposition(
    finding_id: str,
    state: str,
    *,
    posted: str | None = None,
    at: str | None = None,
    retracted: bool = False,
) -> dict:
    return {
        "finding_id": finding_id,
        "disposition": state,
        "posted_at_utc": posted,
        "disposition_at_utc": at,
        "retracted": retracted,
    }


def _g4_explicit(count: int, accepted: int, *, start: int = 0) -> list[dict]:
    """``count`` explicit dispositions, the first ``accepted`` accepted, latest wins."""
    rows = []
    for index in range(count):
        rows.append(
            _g4_disposition(
                f"F-1-aa-{start + index}",
                "ACCEPTED" if index < accepted else "DISPUTED",
                posted="2026-11-01T00:00:00Z",
                at=f"2026-11-30T00:{index:02d}:00Z",
            )
        )
    return rows


def _g4_posted(finding_id: str, *, posted: str, retracted: str | None = None) -> dict:
    return {
        "finding_id": finding_id,
        "posted_at_utc": posted,
        "retracted_at_utc": retracted,
    }


def _g4_distinct(reservations) -> int:
    return len({reservation.finding_id for reservation in reservations})


class G4ReservationTests(unittest.TestCase):
    """D-09: per-finding authorization, global cap ten, ambiguous sends count."""

    def test_tenth_finding_admitted_and_eleventh_refused(self) -> None:
        existing = [_g4_reservation(f"F-1-aa-{index}") for index in range(9)]
        tenth = decide_reservation(
            "F-1-aa-9", _g4_authorization("F-1-aa-9"), existing, now_utc=G4_NOW
        )
        self.assertEqual(tenth["decision"], "RESERVE")
        self.assertTrue(tenth["ok"])
        self.assertEqual(tenth["distinct_reserved"], 9)
        self.assertEqual(tenth["reserved_remaining"], 1)
        applied = apply_reservation(existing, tenth)
        self.assertTrue(applied["applied"])
        self.assertEqual(_g4_distinct(applied["reservations"]), 10)
        eleventh = decide_reservation(
            "F-1-aa-10",
            _g4_authorization("F-1-aa-10"),
            applied["reservations"],
            now_utc=G4_NOW,
        )
        self.assertEqual(eleventh["decision"], "REFUSE")
        self.assertIn("cap_reached:10/10", eleventh["reasons"])
        self.assertIsNone(eleventh["ticket"])

    def test_concurrent_decisions_on_same_snapshot_cannot_exceed_cap(self) -> None:
        snapshot = [_g4_reservation(f"F-1-aa-{index}") for index in range(9)]
        first = decide_reservation(
            "F-1-aa-100", _g4_authorization("F-1-aa-100"), snapshot, now_utc=G4_NOW
        )
        second = decide_reservation(
            "F-1-aa-101", _g4_authorization("F-1-aa-101"), snapshot, now_utc=G4_NOW
        )
        # Both executors read the same stale snapshot, so both decisions may say RESERVE...
        self.assertEqual(first["decision"], "RESERVE")
        self.assertEqual(second["decision"], "RESERVE")
        # ...but the serialized single-writer append admits only up to the cap.
        applied = apply_reservation(snapshot, first)
        self.assertTrue(applied["applied"])
        self.assertEqual(_g4_distinct(applied["reservations"]), 10)
        refused = apply_reservation(applied["reservations"], second)
        self.assertFalse(refused["applied"])
        self.assertIn("cap_reached:10/10", refused["reasons"])
        self.assertEqual(_g4_distinct(refused["reservations"]), 10)

    def test_ambiguous_send_counts_against_cap(self) -> None:
        existing = [
            _g4_reservation(f"F-1-aa-{index}", state="FINAL") for index in range(5)
        ] + [
            _g4_reservation(f"F-1-bb-{index}", state="AMBIGUOUS") for index in range(5)
        ]
        decision = decide_reservation(
            "F-1-cc-0", _g4_authorization("F-1-cc-0"), existing, now_utc=G4_NOW
        )
        self.assertEqual(decision["decision"], "REFUSE")
        self.assertEqual(decision["distinct_reserved"], 10)
        self.assertEqual(decision["ambiguous_reserved"], 5)
        self.assertIn("cap_reached:10/10", decision["reasons"])

    def test_duplicate_reservations_for_one_finding_count_once(self) -> None:
        existing = [
            _g4_reservation("F-1-aa-0", ticket="T-1"),
            _g4_reservation("F-1-aa-0", ticket="T-2"),
        ]
        decision = decide_reservation(
            "F-1-aa-1", _g4_authorization("F-1-aa-1"), existing, now_utc=G4_NOW
        )
        self.assertEqual(decision["distinct_reserved"], 1)
        self.assertEqual(decision["decision"], "RESERVE")

    def test_already_reserved_finding_refused(self) -> None:
        existing = [_g4_reservation("F-1-aa-0")]
        decision = decide_reservation(
            "F-1-aa-0", _g4_authorization("F-1-aa-0"), existing, now_utc=G4_NOW
        )
        self.assertEqual(decision["decision"], "REFUSE")
        self.assertIn("already_reserved:F-1-aa-0", decision["reasons"])

    def test_unauthorized_finding_refused(self) -> None:
        for authorization, reason in (
            (_g4_authorization("F-1-aa-0", authorized=False), "owner_authorization_not_granted"),
            (_g4_authorization("F-1-aa-0", evidence=""), "authorization_evidence_missing"),
            (_g4_authorization("F-1-bb-0"), "authorization_finding_mismatch"),
            (_g4_authorization(""), "authorization_finding_missing"),
            (None, "missing_owner_authorization"),
        ):
            with self.subTest(reason=reason):
                decision = decide_reservation(
                    "F-1-aa-0", authorization, [], now_utc=G4_NOW
                )
                self.assertEqual(decision["decision"], "REFUSE")
                self.assertFalse(decision["ok"])
                self.assertTrue(
                    any(item.startswith(reason) for item in decision["reasons"]),
                    decision["reasons"],
                )

    def test_future_authorization_is_refused(self) -> None:
        decision = decide_reservation(
            "F-1-aa-0",
            _g4_authorization("F-1-aa-0", at="2026-12-12T18:00:01Z"),
            [],
            now_utc=G4_NOW,
        )
        self.assertEqual(decision["decision"], "REFUSE")
        self.assertIn("authorization_from_future", decision["reasons"])

    def test_authorization_must_be_strict_true(self) -> None:
        # P3-1: only the boolean True grants authorization. Truthy strings such as
        # "false"/"no" and any other non-boolean are never a grant.
        for value in ("false", "no", "true", 1, 0.5, ["yes"], {"ok": True}):
            with self.subTest(authorized=value):
                decision = decide_reservation(
                    "F-1-aa-0",
                    _g4_authorization("F-1-aa-0", authorized=value),
                    [],
                    now_utc=G4_NOW,
                )
                self.assertEqual(decision["decision"], "REFUSE")
                self.assertIn("owner_authorization_not_granted", decision["reasons"])
        granted = decide_reservation(
            "F-1-aa-0", _g4_authorization("F-1-aa-0", authorized=True), [], now_utc=G4_NOW
        )
        self.assertEqual(granted["decision"], "RESERVE")

    def test_authorization_exactly_at_now_is_admitted(self) -> None:
        # P3-5: the boundary is inclusive; only a strictly future stamp refuses.
        decision = decide_reservation(
            "F-1-aa-0",
            _g4_authorization("F-1-aa-0", at=G4_NOW),
            [],
            now_utc=G4_NOW,
        )
        self.assertEqual(decision["decision"], "RESERVE")
        refused = decide_reservation(
            "F-1-aa-0",
            _g4_authorization("F-1-aa-0", at="2026-12-12T18:00:01Z"),
            [],
            now_utc=G4_NOW,
        )
        self.assertEqual(refused["decision"], "REFUSE")

    def test_unparseable_authorization_timestamp_is_refused(self) -> None:
        # P3-7: a present-but-unparseable authorized_at is malformed, never absent.
        for value in ("not-a-timestamp", 123, ["2026-12-01"], {"at": "2026-12-01"}):
            with self.subTest(value=value):
                decision = decide_reservation(
                    "F-1-aa-0",
                    {
                        "finding_id": "F-1-aa-0",
                        "authorized": True,
                        "evidence": "owner-auth-1",
                        "authorized_at_utc": value,
                    },
                    [],
                    now_utc=G4_NOW,
                )
                self.assertEqual(decision["decision"], "REFUSE")
                self.assertIn("authorization_timestamp_malformed", decision["reasons"])

    def test_cap_above_pilot_cap_is_refused(self) -> None:
        # P3-2: the pilot cap is a ceiling, not a default that callers may raise.
        decision = decide_reservation(
            "F-1-aa-0",
            _g4_authorization("F-1-aa-0"),
            [],
            now_utc=G4_NOW,
            cap=G4_PILOT_CAP + 1,
        )
        self.assertEqual(decision["decision"], "REFUSE")
        self.assertFalse(decision["ok"])
        self.assertIsNone(decision["ticket"])
        self.assertIn(
            f"cap_exceeds_pilot_cap:{G4_PILOT_CAP + 1}", decision["reasons"]
        )
        control = decide_reservation(
            "F-1-aa-0",
            _g4_authorization("F-1-aa-0"),
            [],
            now_utc=G4_NOW,
            cap=G4_PILOT_CAP,
        )
        self.assertEqual(control["decision"], "RESERVE")

    def test_apply_reservation_reverifies_ticket_authorization(self) -> None:
        # P3-3: a forged RESERVE mapping is never trusted on its decision label.
        def forged(**ticket_over):
            ticket = {
                "ticket_id": "T-forged",
                "finding_id": "F-1-aa-0",
                "state": "FINAL",
                "reserved_at": G4_NOW,
                "authorized": True,
                "authorization_finding_id": "F-1-aa-0",
                "authorized_at_utc": None,
            }
            ticket.update(ticket_over)
            return {"decision": "RESERVE", "ticket": ticket}

        cases = (
            ("missing_authorization", {"authorized": None}, "ticket_authorization_not_granted"),
            ("string_authorization", {"authorized": "true"}, "ticket_authorization_not_granted"),
            (
                "finding_mismatch",
                {"authorization_finding_id": "F-1-bb-0"},
                "ticket_authorization_finding_mismatch",
            ),
            (
                "future_authorization",
                {"authorized_at_utc": "2026-12-13T00:00:00Z"},
                "ticket_authorization_from_future",
            ),
            (
                "malformed_authorization",
                {"authorized_at_utc": "not-a-timestamp"},
                "ticket_authorization_timestamp_malformed",
            ),
        )
        for label, override, reason in cases:
            with self.subTest(case=label):
                applied = apply_reservation([], forged(**override))
                self.assertFalse(applied["applied"])
                self.assertEqual(applied["reservations"], ())
                self.assertTrue(
                    any(item.startswith(reason) for item in applied["reasons"]),
                    applied["reasons"],
                )
        # A real decision from decide_reservation still applies.
        decision = decide_reservation(
            "F-1-aa-0", _g4_authorization("F-1-aa-0"), [], now_utc=G4_NOW
        )
        self.assertTrue(apply_reservation([], decision)["applied"])

    def test_non_reserve_decision_never_applies(self) -> None:
        refused = decide_reservation(
            "F-1-aa-0", _g4_authorization("F-1-aa-0", authorized=False), [], now_utc=G4_NOW
        )
        applied = apply_reservation([], refused)
        self.assertFalse(applied["applied"])
        self.assertEqual(applied["reservations"], ())
        self.assertIn("decision_not_reserve", applied["reasons"])


class G4DispositionTests(unittest.TestCase):
    """D-09: NO_RESPONSE maturity, ten-disposition pilot sample, 90% precision."""

    def test_sample_sizes_nine_ten_and_twenty(self) -> None:
        nine = evaluate_pilot_dispositions(_g4_explicit(9, 9), G4_NOW)
        ten = evaluate_pilot_dispositions(_g4_explicit(10, 9), G4_NOW)
        twenty = evaluate_pilot_dispositions(
            _g4_explicit(20, 19), G4_NOW, cap_lifted=True
        )
        self.assertEqual(nine["status"], "NOT_EVALUABLE")
        self.assertEqual(ten["status"], "PASS")
        self.assertEqual(twenty["status"], "PASS")
        self.assertEqual(
            (nine["sample_size"], ten["sample_size"], twenty["sample_size"]),
            (10, 10, 20),
        )

    def test_ten_explicit_nine_accepted_passes_at_boundary(self) -> None:
        result = evaluate_pilot_dispositions(_g4_explicit(10, 9), G4_NOW)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["ok"])
        self.assertEqual(result["evaluated_n"], 10)
        self.assertEqual(result["accepted"], 9)
        self.assertEqual(result["precision"], 0.9)
        self.assertEqual(result["min_accepted_ratio"], G4_PRECISION_MIN)

    def test_eight_of_ten_accepted_fails(self) -> None:
        result = evaluate_pilot_dispositions(_g4_explicit(10, 8), G4_NOW)
        self.assertEqual(result["status"], "FAIL")
        self.assertFalse(result["ok"])

    def test_twenty_explicit_unlifted_evaluates_latest_ten(self) -> None:
        # Older ten disputed, latest ten accepted: the pilot sample is the latest ten.
        rows = [
            _g4_disposition(
                f"F-1-aa-{index}",
                "ACCEPTED" if index >= 10 else "DISPUTED",
                posted="2026-11-01T00:00:00Z",
                at=f"2026-11-30T00:{index:02d}:00Z",
            )
            for index in range(20)
        ]
        unlifted = evaluate_pilot_dispositions(rows, G4_NOW)
        self.assertEqual(unlifted["sample_size"], G4_PRECISION_SAMPLE)
        self.assertEqual(unlifted["evaluated_n"], 10)
        self.assertEqual(unlifted["status"], "PASS")
        self.assertIn("cap_lift_ruling_required_for_n20", unlifted["reasons"])
        lifted = evaluate_pilot_dispositions(rows, G4_NOW, cap_lifted=True)
        self.assertEqual(lifted["sample_size"], G4_PRECISION_SAMPLE_LIFTED)
        self.assertEqual(lifted["evaluated_n"], 20)
        self.assertEqual(lifted["status"], "FAIL")  # 10 of 20 accepted

    def test_twenty_sample_unreachable_without_cap_lift(self) -> None:
        result = evaluate_pilot_dispositions(_g4_explicit(10, 10), G4_NOW, cap_lifted=True)
        self.assertEqual(result["status"], "NOT_EVALUABLE")
        self.assertEqual(result["sample_size"], 20)
        self.assertIn("insufficient_explicit_dispositions:10<20", result["reasons"])

    def test_cap_lift_requires_an_explicit_true_ruling(self) -> None:
        result = evaluate_pilot_dispositions(_g4_explicit(10, 10), G4_NOW, cap_lifted=1)
        self.assertEqual(result["sample_size"], 10)
        self.assertFalse(result["cap_lifted"])

    def test_missing_response_matures_to_no_response_at_thirty_days(self) -> None:
        explicit = _g4_explicit(10, 9)
        pending_29 = _g4_disposition(
            "F-1-bb-0", "PENDING", posted="2026-11-13T18:00:01Z"
        )
        blocked = evaluate_pilot_dispositions([*explicit, pending_29], G4_NOW)
        self.assertEqual(blocked["status"], "WAITING_FOR_DISPOSITIONS")
        self.assertEqual(blocked["pending"], 1)
        self.assertEqual(blocked["no_response"], 0)
        pending_30 = _g4_disposition("F-1-bb-0", "PENDING", posted="2026-11-12T18:00:00Z")
        matured = evaluate_pilot_dispositions([*explicit, pending_30], G4_NOW)
        self.assertEqual(matured["status"], "PASS")
        self.assertEqual(matured["no_response"], 1)
        self.assertEqual(matured["evaluated_n"], 10)
        self.assertEqual(matured["precision"], 0.9)
        self.assertGreater(matured["non_response_rate"], 0)
        self.assertEqual(G4_NO_RESPONSE_DAYS, 30)

    def test_explicit_no_response_still_respects_maturity(self) -> None:
        # P2-1: an explicit NO_RESPONSE label is evidence of silence, not an
        # instant exclusion. Maturity is decided by the posted age only.
        explicit = _g4_explicit(10, 9)
        today = _g4_disposition(
            "F-1-bb-0", "NO_RESPONSE", posted="2026-12-12T00:00:00Z"
        )
        blocked = evaluate_pilot_dispositions([*explicit, today], G4_NOW)
        self.assertEqual(blocked["status"], "WAITING_FOR_DISPOSITIONS")
        self.assertEqual(blocked["pending"], 1)
        self.assertEqual(blocked["no_response"], 0)
        self.assertTrue(
            any(reason.startswith("early_no_response:") for reason in blocked["reasons"]),
            blocked["reasons"],
        )
        # Exactly thirty days old matures and is excluded, never accepted.
        matured = _g4_disposition(
            "F-1-bb-0", "NO_RESPONSE", posted="2026-11-12T18:00:00Z"
        )
        result = evaluate_pilot_dispositions([*explicit, matured], G4_NOW)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["no_response"], 1)
        self.assertEqual(result["evaluated_n"], 10)
        # Undated and future-dated explicit labels block too.
        for label, posted in (("undated", None), ("future", "2026-12-13T00:00:00Z")):
            with self.subTest(case=label):
                outcome = evaluate_pilot_dispositions(
                    [
                        *explicit,
                        _g4_disposition("F-1-bb-0", "NO_RESPONSE", posted=posted),
                    ],
                    G4_NOW,
                )
                self.assertEqual(outcome["status"], "WAITING_FOR_DISPOSITIONS")
                self.assertEqual(outcome["no_response"], 0)
                self.assertTrue(
                    any(
                        reason.startswith("early_no_response:")
                        for reason in outcome["reasons"]
                    ),
                    outcome["reasons"],
                )

    def test_no_response_is_excluded_not_accepted_and_not_failed(self) -> None:
        # 9 accepted + 1 disputed + one matured non-response: 9/10 passes. If the
        # non-response were an acceptance it would be 10 accepted; if a failure 9/11.
        rows = _g4_explicit(10, 9)
        rows.append(
            _g4_disposition("F-1-bb-0", "PENDING", posted="2026-11-01T00:00:00Z")
        )
        result = evaluate_pilot_dispositions(rows, G4_NOW)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["accepted"], 9)
        self.assertEqual(result["evaluated_n"], 10)
        self.assertEqual(result["no_response"], 1)

    def test_unresolved_pending_disposition_blocks_even_with_full_sample(self) -> None:
        pending = _g4_disposition(
            "F-1-bb-0", "PENDING", posted="2026-12-01T00:00:00Z"
        )
        result = evaluate_pilot_dispositions([*_g4_explicit(10, 10), pending], G4_NOW)
        self.assertEqual(result["status"], "WAITING_FOR_DISPOSITIONS")
        self.assertFalse(result["ok"])
        self.assertNotEqual(result["status"], "FAIL")

    def test_unknown_disposition_state_blocks_instead_of_counting(self) -> None:
        rows = _g4_explicit(10, 10)
        rows.append(
            _g4_disposition("F-1-bb-0", "MAYBE", posted="2026-11-01T00:00:00Z")
        )
        result = evaluate_pilot_dispositions(rows, G4_NOW)
        self.assertEqual(result["status"], "WAITING_FOR_DISPOSITIONS")
        self.assertTrue(
            any(reason.startswith("unknown_disposition:") for reason in result["reasons"]),
            result["reasons"],
        )

    def test_future_disposition_blocks(self) -> None:
        rows = _g4_explicit(10, 9)
        rows.append(
            _g4_disposition(
                "F-1-bb-0",
                "ACCEPTED",
                posted="2026-11-01T00:00:00Z",
                at="2026-12-13T00:00:00Z",
            )
        )
        result = evaluate_pilot_dispositions(rows, G4_NOW)
        self.assertEqual(result["status"], "WAITING_FOR_DISPOSITIONS")
        self.assertTrue(
            any(reason.startswith("future_disposition:") for reason in result["reasons"])
        )

    def test_retracted_findings_are_excluded_from_precision(self) -> None:
        rows = _g4_explicit(10, 9)
        rows.append(
            _g4_disposition("F-1-bb-0", "DISPUTED", posted="2026-11-01T00:00:00Z",
                            at="2026-11-30T00:59:00Z", retracted=True)
        )
        result = evaluate_pilot_dispositions(rows, G4_NOW)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["retracted_excluded"], 1)

    def test_retracted_must_be_strict_bool(self) -> None:
        # P3-1: only the boolean True retracts. Any other value is malformed and
        # blocks: it can neither exclude the row nor silently count as a dispute.
        rows = _g4_explicit(10, 10)
        for value in ("false", "no", "true", 1, 0):
            with self.subTest(retracted=value):
                row = _g4_disposition(
                    "F-1-bb-0",
                    "ACCEPTED",
                    posted="2026-11-01T00:00:00Z",
                    at="2026-11-30T00:00:00Z",
                    retracted=value,
                )
                result = evaluate_pilot_dispositions([*rows, row], G4_NOW)
                self.assertEqual(result["status"], "WAITING_FOR_DISPOSITIONS")
                self.assertEqual(result["retracted_excluded"], 0)
                self.assertTrue(
                    any(
                        reason.startswith("malformed_retracted:")
                        for reason in result["reasons"]
                    ),
                    result["reasons"],
                )
        control = _g4_disposition(
            "F-1-bb-0",
            "ACCEPTED",
            posted="2026-11-01T00:00:00Z",
            at="2026-11-30T00:00:00Z",
            retracted=False,
        )
        self.assertEqual(
            evaluate_pilot_dispositions([*rows, control], G4_NOW)["status"], "PASS"
        )
        retracted = _g4_disposition(
            "F-1-bb-0",
            "ACCEPTED",
            posted="2026-11-01T00:00:00Z",
            at="2026-11-30T00:00:00Z",
            retracted=True,
        )
        result = evaluate_pilot_dispositions([*rows, retracted], G4_NOW)
        self.assertEqual(result["retracted_excluded"], 1)


class G4RetractionTests(unittest.TestCase):
    """D-09 / plan 7.3: every retraction alerts; >10% disputed at n>=10 pauses."""

    def test_every_retraction_alerts_below_sample(self) -> None:
        posted = [
            _g4_posted("F-1-aa-0", posted="2026-12-01T00:00:00Z",
                       retracted="2026-12-05T00:00:00Z"),
            _g4_posted("F-1-aa-1", posted="2026-12-02T00:00:00Z"),
            _g4_posted("F-1-aa-2", posted="2026-12-03T00:00:00Z"),
        ]
        result = evaluate_pilot_retractions(posted, G4_NOW)
        self.assertEqual(result["decision"], "ALERT_ONLY")
        self.assertTrue(result["alert"])
        self.assertEqual(result["posted_in_window"], 3)
        self.assertEqual(result["retracted_in_window"], 1)
        self.assertEqual([event["alert"] for event in result["events"]], [True])
        self.assertNotEqual(result["decision"], "PAUSE")
        self.assertEqual(G4_DISPUTED_MIN_SAMPLE, 10)

    def test_two_disputes_of_ten_pauses(self) -> None:
        posted = [
            _g4_posted(
                f"F-1-aa-{index}",
                posted="2026-12-01T00:00:00Z",
                retracted="2026-12-10T00:00:00Z" if index < 2 else None,
            )
            for index in range(10)
        ]
        result = evaluate_pilot_retractions(posted, G4_NOW)
        self.assertEqual(result["decision"], "PAUSE")
        self.assertFalse(result["ok"])
        self.assertTrue(result["alert"])
        self.assertEqual(result["posted_in_window"], 10)
        self.assertEqual(result["retracted_in_window"], 2)
        self.assertEqual(result["disputed_share"], 0.2)
        self.assertEqual(G4_DISPUTED_MAX_SHARE, 0.10)

    def test_one_dispute_of_ten_is_alert_only_at_boundary(self) -> None:
        posted = [
            _g4_posted(
                f"F-1-aa-{index}",
                posted="2026-12-01T00:00:00Z",
                retracted="2026-12-10T00:00:00Z" if index < 1 else None,
            )
            for index in range(10)
        ]
        result = evaluate_pilot_retractions(posted, G4_NOW)
        self.assertEqual(result["decision"], "ALERT_ONLY")
        self.assertEqual(result["disputed_share"], 0.1)
        self.assertTrue(result["alert"])

    def test_repeated_records_do_not_dilute_the_disputed_share(self) -> None:
        posted = [
            _g4_posted(
                f"F-1-aa-{index}",
                posted="2026-12-01T00:00:00Z",
                retracted="2026-12-10T00:00:00Z" if index < 2 else None,
            )
            for index in range(10)
        ]
        copies = [_g4_posted("F-1-aa-9", posted="2026-12-01T00:00:00Z")] * 10
        result = evaluate_pilot_retractions([*posted, *copies], G4_NOW)
        self.assertEqual(result["posted_in_window"], 10)
        self.assertEqual(result["retracted_in_window"], 2)
        self.assertEqual(result["decision"], "PAUSE")

    def test_retraction_on_any_record_of_a_finding_counts_once(self) -> None:
        posted = [
            _g4_posted("F-1-aa-0", posted="2026-12-01T00:00:00Z"),
            _g4_posted("F-1-aa-0", posted="2026-12-01T00:00:00Z",
                       retracted="2026-12-10T00:00:00Z"),
            _g4_posted("F-1-aa-0", posted="2026-12-01T00:00:00Z",
                       retracted="2026-12-11T00:00:00Z"),
        ]
        result = evaluate_pilot_retractions(posted, G4_NOW)
        self.assertEqual(result["posted_in_window"], 1)
        self.assertEqual(result["retracted_in_window"], 1)

    def test_no_retractions_is_clear(self) -> None:
        result = evaluate_pilot_retractions(
            [_g4_posted("F-1-aa-0", posted="2026-12-01T00:00:00Z")], G4_NOW
        )
        self.assertEqual(result["decision"], "CLEAR")
        self.assertFalse(result["alert"])
        self.assertTrue(result["ok"])

    def test_old_postings_fall_out_of_the_trailing_window(self) -> None:
        posted = [
            _g4_posted("F-old", posted="2026-10-01T00:00:00Z",
                       retracted="2026-12-01T00:00:00Z"),
            _g4_posted("F-new", posted="2026-12-01T00:00:00Z"),
        ]
        result = evaluate_pilot_retractions(posted, G4_NOW)
        self.assertEqual(result["posted_in_window"], 1)
        self.assertEqual(result["retracted_in_window"], 0)
        # The retraction event itself still alerts even outside the share window.
        self.assertTrue(result["alert"])

    def test_trailing_window_includes_post_exactly_at_thirty_day_boundary(self) -> None:
        # P3-5: window_start is inclusive; one second older falls out.
        at_boundary = _g4_posted("F-edge", posted="2026-11-12T18:00:00Z")
        just_outside = _g4_posted("F-old", posted="2026-11-12T17:59:59Z")
        result = evaluate_pilot_retractions([at_boundary, just_outside], G4_NOW)
        self.assertEqual(result["window_start"], "2026-11-12T18:00:00Z")
        self.assertEqual(result["posted_in_window"], 1)

    def test_invalid_threshold_parameters_fail_closed_to_pause(self) -> None:
        posted = [_g4_posted("F-1-aa-0", posted="2026-12-01T00:00:00Z")]
        for kwargs in ({"max_share": 1.5}, {"min_sample": 0}, {"window_days": 0}):
            with self.subTest(kwargs=kwargs):
                result = evaluate_pilot_retractions(posted, G4_NOW, **kwargs)
                self.assertEqual(result["decision"], "PAUSE")
                self.assertFalse(result["ok"])
                # P3-4: a malformed threshold always raises the alert too.
                self.assertTrue(result["alert"])
                self.assertTrue(
                    any(
                        reason.startswith("invalid_parameter:")
                        for reason in result["reasons"]
                    ),
                    result["reasons"],
                )


class G4OverallTests(unittest.TestCase):
    """D-09: CONTINUE / PAUSE / STOP_AWAITING_OWNER."""

    def test_precision_pass_stops_for_owner_ruling(self) -> None:
        result = decide_pilot(dispositions=_g4_explicit(10, 9), now_utc=G4_NOW)
        self.assertEqual(result["decision"], "STOP_AWAITING_OWNER")
        self.assertEqual(result["disposition"]["status"], "PASS")
        self.assertFalse(result["ok"])

    def test_precision_failure_pauses(self) -> None:
        result = decide_pilot(dispositions=_g4_explicit(10, 8), now_utc=G4_NOW)
        self.assertEqual(result["decision"], "PAUSE")
        self.assertFalse(result["ok"])
        self.assertTrue(
            any(reason.startswith("disposition:") for reason in result["reasons"])
        )

    def test_retraction_breach_pauses_immediately(self) -> None:
        posted = [
            _g4_posted(
                f"F-1-aa-{index}",
                posted="2026-12-01T00:00:00Z",
                retracted="2026-12-10T00:00:00Z" if index < 2 else None,
            )
            for index in range(10)
        ]
        result = decide_pilot(
            dispositions=_g4_explicit(10, 10), posted_findings=posted, now_utc=G4_NOW
        )
        self.assertEqual(result["decision"], "PAUSE")
        self.assertTrue(result["alert"])
        self.assertTrue(
            any(reason.startswith("retraction:") for reason in result["reasons"])
        )

    def test_in_progress_pilot_continues(self) -> None:
        result = decide_pilot(dispositions=_g4_explicit(3, 3), now_utc=G4_NOW)
        self.assertEqual(result["decision"], "CONTINUE")
        self.assertTrue(result["ok"])
        self.assertIn("pilot_in_progress:NOT_EVALUABLE", result["reasons"])

    def test_pending_dispositions_wait_without_pausing(self) -> None:
        pending = _g4_disposition(
            "F-1-bb-0", "PENDING", posted="2026-12-01T00:00:00Z"
        )
        result = decide_pilot(
            dispositions=[*_g4_explicit(10, 10), pending], now_utc=G4_NOW
        )
        self.assertEqual(result["decision"], "CONTINUE")
        self.assertEqual(
            result["disposition"]["status"], "WAITING_FOR_DISPOSITIONS"
        )

    def test_matured_non_response_never_lifts_precision(self) -> None:
        rows = _g4_explicit(10, 9)
        rows.append(
            _g4_disposition("F-1-bb-0", "PENDING", posted="2026-11-01T00:00:00Z")
        )
        result = decide_pilot(dispositions=rows, now_utc=G4_NOW)
        self.assertEqual(result["disposition"]["accepted"], 9)
        self.assertEqual(result["disposition"]["no_response"], 1)

    def test_reservation_summary_counts_ambiguous(self) -> None:
        reservations = [
            _g4_reservation(f"F-1-aa-{index}", state="FINAL") for index in range(8)
        ] + [_g4_reservation("F-1-bb-0", state="AMBIGUOUS")]
        result = decide_pilot(reservations=reservations, now_utc=G4_NOW)
        self.assertEqual(result["distinct_reserved"], 9)
        self.assertEqual(result["ambiguous_reserved"], 1)
        self.assertEqual(result["reserved_remaining"], 1)
        self.assertEqual(result["cap"], G4_PILOT_CAP)


class G4SurfaceTests(unittest.TestCase):
    """F-09: the policy module has no approval, review-request or merge surface."""

    FORBIDDEN = {"approve", "approval", "merge", "request_changes", "auto_merge"}

    @staticmethod
    def _normalized(text: str) -> str:
        return text.lower().replace("-", "_").replace(" ", "_")

    def test_no_approval_or_merge_surface_exists_anywhere_in_the_module(self) -> None:
        # P3-6: not just definition names -- every identifier, attribute, import,
        # parameter and non-docstring string is scanned for the forbidden tokens.
        source = (ROOT / "pr_review_loop" / "pilot_policy.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(
                node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            ):
                body = node.body
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    docstrings.add(id(body[0].value))
        surfaces: list[tuple[str, str]] = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Name):
                surfaces.append(("name", node.id))
            elif isinstance(node, ast.Attribute):
                surfaces.append(("attribute", node.attr))
            elif isinstance(node, ast.arg):
                surfaces.append(("argument", node.arg))
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                surfaces.append(("definition", node.name))
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    surfaces.append(("module", alias.name))
            elif isinstance(node, ast.ImportFrom):
                surfaces.append(("module", node.module or ""))
                for alias in node.names:
                    surfaces.append(("module", alias.name))
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstrings
            ):
                surfaces.append(("string", node.value))
        for kind, text in surfaces:
            lowered = self._normalized(text)
            for forbidden in self.FORBIDDEN:
                self.assertNotIn(
                    forbidden,
                    lowered,
                    f"pilot_policy.py must not expose {forbidden!r} via {kind}: {text!r}",
                )


class G4PurityTests(unittest.TestCase):
    def test_g4_decisions_use_no_filesystem_network_or_process_access(self) -> None:
        with _no_external_access():
            reservation = decide_reservation(
                "F-1-aa-0", _g4_authorization("F-1-aa-0"), [], now_utc=G4_NOW
            )
            dispositions = evaluate_pilot_dispositions(_g4_explicit(10, 9), G4_NOW)
            retractions = evaluate_pilot_retractions(
                [_g4_posted("F-1-aa-0", posted="2026-12-01T00:00:00Z")], G4_NOW
            )
            overall = decide_pilot(dispositions=_g4_explicit(10, 9), now_utc=G4_NOW)
        self.assertEqual(reservation["decision"], "RESERVE")
        self.assertEqual(dispositions["status"], "PASS")
        self.assertEqual(retractions["decision"], "CLEAR")
        self.assertEqual(overall["decision"], "STOP_AWAITING_OWNER")

    def test_pilot_policy_source_is_pure(self) -> None:
        source = (ROOT / "pr_review_loop" / "pilot_policy.py").read_text(
            encoding="utf-8"
        )
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module.split(".")[0])
        self.assertEqual(
            imported
            & {
                "os", "pathlib", "socket", "subprocess", "urllib", "http",
                "io", "shutil", "tempfile", "fcntl", "builtins",
            },
            set(),
        )
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if isinstance(func, ast.Name):
                self.assertNotIn(func.id, {"open", "__import__", "eval", "exec"})
            elif isinstance(func, ast.Attribute):
                self.assertNotIn(
                    func.attr,
                    {"open", "popen", "system", "read_text", "write_text", "create_connection"},
                )


if __name__ == "__main__":
    unittest.main()
