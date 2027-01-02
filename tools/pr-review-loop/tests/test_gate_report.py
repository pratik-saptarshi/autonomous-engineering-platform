"""MS-2.6a / F-06: pure gate-report projection, status reads and atomic publication.

Every case injects an immutable snapshot, a UTC clock, a report-store reader and (for
publication) a writer callable. No test touches the network, credentials or live state.
"""

from __future__ import annotations

import builtins
import hashlib
import json
import os
import pathlib
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pr_review_loop import gate_report
from pr_review_loop.canonical import EVIDENCE_SCHEMA_VERSION, RELEASE_ID, utc_hour_slot
from pr_review_loop.gate_policy import (
    G1_REQUIRED_HOURS,
    G1EvidenceSnapshot,
    most_recent_due_utc_hour,
)
from pr_review_loop.gate_report import (
    GATE_REPORT_FILENAME,
    build_gate_report,
    publish_gate_report,
    read_gate_status,
)

NOW = "2026-12-10T18:35:00Z"  # >= :32 -> due hour 18Z, window 12Z..18Z
GEN = "g-window"
SCOPE = "a" * 64
POP = "b" * 64
HEAD = {"seq": 41, "entry_hash": "e" * 64}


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


def _dir_digest(directory: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(directory.rglob("*")):
        if path.is_dir():
            continue
        digest.update(str(path.relative_to(directory)).encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


class FreshReportTests(unittest.TestCase):
    def test_fresh_complete_snapshot_builds_pass_report(self) -> None:
        report = build_gate_report(_snapshot(), NOW, head=HEAD)
        self.assertEqual(report.status, "PASS")
        self.assertTrue(report.gating)
        self.assertFalse(report.expired)
        self.assertEqual(report.release, RELEASE_ID)
        self.assertEqual(report.generated_at, NOW)
        self.assertEqual(list(report.window), _slots())
        self.assertEqual(report.due_hour, _slots()[-1])
        self.assertEqual(report.latest_evidence_hour, _slots()[-1])
        self.assertEqual(dict(report.head), HEAD)
        self.assertEqual(report.counts["consecutive_complete_hours"], G1_REQUIRED_HOURS)
        self.assertEqual(report.counts["required_hours"], G1_REQUIRED_HOURS)
        self.assertEqual(report.counts["window_slots"], G1_REQUIRED_HOURS)
        self.assertEqual(report.counts["reconcile_failures"], 0)
        self.assertEqual(report.reasons, ())
        self.assertEqual(report.errors, ())

    def test_report_is_immutable_and_serializes_to_plain_json(self) -> None:
        report = build_gate_report(_snapshot(), NOW, head=HEAD)
        with self.assertRaises(AttributeError):
            report.status = "FAIL"  # type: ignore[misc]
        with self.assertRaises(TypeError):
            report.counts["consecutive_complete_hours"] = 0  # type: ignore[index]
        with self.assertRaises(TypeError):
            report.head["seq"] = 0  # type: ignore[index]
        payload = report.to_dict()
        self.assertEqual(json.loads(json.dumps(payload)), payload)
        self.assertEqual(payload["status"], "PASS")

    def test_head_is_validated_when_injected(self) -> None:
        for bad in (
            {"seq": -1, "entry_hash": HEAD["entry_hash"]},
            {"seq": True, "entry_hash": HEAD["entry_hash"]},
            {"seq": 1, "entry_hash": "not-a-digest"},
            {"seq": 1},
        ):
            with self.subTest(head=bad):
                with self.assertRaises(ValueError):
                    build_gate_report(_snapshot(), NOW, head=bad)

    def test_absent_head_stays_none(self) -> None:
        report = build_gate_report(_snapshot(), NOW)
        self.assertIsNone(report.head)
        self.assertIsNone(report.to_dict()["head"])

    def test_deadline_default_is_32_not_30(self) -> None:
        # 18:31 is after :30 but before :32, so the due hour is still 17Z.
        clock = "2026-12-10T18:31:00Z"
        report = build_gate_report(_snapshot(hours=_slots(clock)), clock)
        self.assertEqual(report.due_hour, "2026-12-10T17Z")
        self.assertEqual(report.status, "PASS")


class StoredPassIsNeverTrustedTests(unittest.TestCase):
    def test_stored_pass_with_failing_evidence_is_not_pass(self) -> None:
        snapshot = _snapshot(
            census=[],
            validate=[],
            reconcile=[],
            stored_gate_report={"ok": True, "status": "PASS"},
        )
        report = build_gate_report(snapshot, NOW)
        self.assertNotEqual(report.status, "PASS")
        self.assertFalse(report.gating)

    def test_stored_pass_with_expired_evidence_cannot_gate(self) -> None:
        snapshot = _snapshot(stored_gate_report={"ok": True, "status": "PASS"})
        report = build_gate_report(snapshot, "2026-12-10T21:35:00Z")
        self.assertEqual(report.status, "EXPIRED")
        self.assertFalse(report.gating)
        self.assertTrue(report.expired)


class FailingEvidenceTests(unittest.TestCase):
    def test_missing_middle_slot_and_failed_reconcile_are_named(self) -> None:
        hours = _slots()
        middle = hours[3]
        failed = hours[5]
        census = [_census(h) for h in hours if h != middle]
        validate = [_validate(h) for h in hours if h != middle]
        reconcile = [
            _reconcile(h, ok=False, discrepancies=["pr 7 head changed"]) if h == failed else _reconcile(h)
            for h in hours
            if h != middle
        ]
        report = build_gate_report(
            _snapshot(census=census, validate=validate, reconcile=reconcile), NOW
        )
        self.assertEqual(report.status, "FAIL")
        self.assertFalse(report.gating)
        self.assertIn(f"window_gap:{middle}", report.reasons)
        self.assertIn(f"slot_missing_census:{middle}", report.reasons)
        self.assertIn(f"failed_reconcile:{failed}", report.errors)
        self.assertIn(f"reconcile_discrepancies:{failed}", report.errors)
        self.assertGreater(report.counts["reconcile_failures"], 0)

    def test_invariant_failure_dominates_expiry(self) -> None:
        report = build_gate_report(
            _snapshot(ledger_verified=False), "2026-12-10T21:35:00Z"
        )
        self.assertEqual(report.status, "FAIL")
        self.assertFalse(report.gating)
        self.assertTrue(report.expired)
        self.assertIn("ledger_verification_failed", report.errors)


class ExpiryTests(unittest.TestCase):
    def test_due_hour_census_keyed_only_by_hour_slot_utc_is_not_evidence(self) -> None:
        clock = "2026-12-10T19:35:00Z"
        hours = _slots(clock)  # window 13Z..19Z
        stray = _census(hours[-1])
        del stray["hour_slot"]  # only hour_slot_utc remains
        report = build_gate_report(
            _snapshot(
                hours=hours[:-1],
                census=[_census(h) for h in hours[:-1]] + [stray],
            ),
            clock,
        )
        # check_g1 keys census rows by hour_slot only, so the stray row is not
        # due-hour evidence and the report agrees with the decision: EXPIRED.
        self.assertEqual(report.latest_evidence_hour, hours[-2])
        self.assertEqual(report.status, "EXPIRED")
        self.assertTrue(report.expired)
        self.assertFalse(report.gating)
        self.assertFalse(report.counts["due_slot_complete"])

    def test_expired_evidence_at_injected_clock_cannot_gate(self) -> None:
        report = build_gate_report(_snapshot(), "2026-12-10T21:35:00Z")
        self.assertEqual(report.status, "EXPIRED")
        self.assertFalse(report.gating)
        self.assertTrue(report.expired)
        self.assertEqual(report.due_hour, "2026-12-10T21Z")
        self.assertEqual(report.latest_evidence_hour, "2026-12-10T18Z")
        self.assertTrue(
            any(reason.startswith("expired_window:") for reason in report.reasons),
            report.reasons,
        )

    def test_empty_evidence_is_in_progress_not_expired(self) -> None:
        report = build_gate_report(
            _snapshot(census=[], validate=[], reconcile=[]), NOW
        )
        self.assertEqual(report.status, "IN_PROGRESS")
        self.assertFalse(report.gating)
        self.assertFalse(report.expired)

    def test_clock_injection_changes_freshness_not_wall_clock(self) -> None:
        snapshot = _snapshot()
        fresh = build_gate_report(snapshot, NOW)
        later = build_gate_report(snapshot, "2026-12-10T19:35:00Z")
        much_later = build_gate_report(snapshot, "2026-12-10T21:35:00Z")
        self.assertEqual(fresh.status, "PASS")
        self.assertFalse(fresh.expired)
        self.assertTrue(later.expired)
        self.assertTrue(much_later.expired)
        self.assertNotEqual(later.status, fresh.status)
        self.assertEqual(fresh.generated_at, NOW)
        self.assertEqual(later.generated_at, "2026-12-10T19:35:00Z")
        # Repeated calls at one clock are identical: no wall-clock dependence.
        self.assertEqual(fresh.to_dict(), build_gate_report(snapshot, NOW).to_dict())


class PublicationTests(unittest.TestCase):
    def test_replacement_is_all_or_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            target = directory / GATE_REPORT_FILENAME
            publish_gate_report(build_gate_report(_snapshot(), NOW), directory=directory)
            first = target.read_bytes()
            self.assertEqual(json.loads(first)["status"], "PASS")

            failing = _snapshot(
                reconcile=[_reconcile(h, ok=False) for h in _slots()]
            )
            publish_gate_report(
                build_gate_report(failing, NOW), directory=directory
            )
            second = target.read_bytes()
            self.assertNotEqual(first, second)
            self.assertEqual(json.loads(second)["status"], "FAIL")
            self.assertEqual([p.name for p in directory.iterdir()], [GATE_REPORT_FILENAME])

    def test_failed_or_partial_writer_leaves_previous_report_intact(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            target = directory / GATE_REPORT_FILENAME
            publish_gate_report(build_gate_report(_snapshot(), NOW), directory=directory)
            previous = target.read_bytes()
            failing = build_gate_report(
                _snapshot(reconcile=[_reconcile(h, ok=False) for h in _slots()]), NOW
            )

            def partial_writer(path: Path, data: bytes) -> None:
                path.write_bytes(data[: len(data) // 2])
                raise OSError("disk full")

            def half_writer(path: Path, data: bytes) -> None:
                # Returns normally after writing half: only the payload guard can
                # stop the short file from being published.
                path.write_bytes(data[: len(data) // 2])

            def full_then_fail(path: Path, data: bytes) -> None:
                path.write_bytes(data)
                raise OSError("fsync failed")

            for writer in (partial_writer, half_writer, full_then_fail):
                with self.subTest(writer=writer.__name__):
                    with self.assertRaises(OSError):
                        publish_gate_report(failing, directory=directory, writer=writer)
                    self.assertEqual(target.read_bytes(), previous)
                    self.assertEqual(
                        [p.name for p in directory.iterdir()], [GATE_REPORT_FILENAME]
                    )

    def test_publication_replaces_once_from_a_same_directory_temp_file(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw) / "not-yet-created" / "store"
            target = directory / GATE_REPORT_FILENAME
            real_replace = os.replace
            with mock.patch.object(
                gate_report.os, "replace", wraps=real_replace
            ) as replace_spy:
                result = publish_gate_report(
                    build_gate_report(_snapshot(), NOW),
                    directory=directory,
                    writer=lambda path, data: path.write_bytes(data),
                )

            self.assertEqual(result, target)
            self.assertEqual(replace_spy.call_count, 1)
            source_raw, destination_raw = replace_spy.call_args.args
            source = Path(source_raw)
            destination = Path(destination_raw)
            self.assertEqual(destination, target)
            self.assertEqual(source.parent, directory)
            self.assertNotEqual(source, target)
            self.assertTrue(source.name.startswith(f".{GATE_REPORT_FILENAME}."))
            self.assertTrue(source.name.endswith(".tmp"))
            self.assertFalse(source.exists())
            self.assertEqual(
                [p.name for p in directory.iterdir()], [GATE_REPORT_FILENAME]
            )

    def test_custom_writer_receives_full_bytes_for_the_target(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            seen: list[tuple[Path, bytes]] = []

            def capturing_writer(path: Path, data: bytes) -> None:
                seen.append((path, data))
                path.write_bytes(data)

            report = build_gate_report(_snapshot(), NOW)
            result = publish_gate_report(
                report, directory=directory, writer=capturing_writer
            )
            self.assertEqual(result, directory / GATE_REPORT_FILENAME)
            self.assertEqual(len(seen), 1)
            tmp_path, data = seen[0]
            self.assertEqual(tmp_path.parent, directory)
            self.assertNotEqual(tmp_path, result)
            self.assertEqual(json.loads(data), report.to_dict())


class StatusOnlyTests(unittest.TestCase):
    def test_status_reads_leave_directory_byte_identical_and_repeat(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            publish_gate_report(
                build_gate_report(_snapshot(), NOW, head=HEAD), directory=directory
            )
            target = directory / GATE_REPORT_FILENAME
            reader = target.read_text
            before = _dir_digest(directory)

            first = read_gate_status(_snapshot(), NOW, reader=reader, head=HEAD)
            second = read_gate_status(_snapshot(), NOW, reader=reader, head=HEAD)

            self.assertEqual(_dir_digest(directory), before)
            self.assertEqual(first.to_dict(), second.to_dict())
            self.assertEqual(first.status, "PASS")
            self.assertTrue(first.gating)
            self.assertEqual(first.stored_status, "PASS")
            self.assertTrue(first.stored_matches_current)

    def test_expired_status_is_distinct_from_pass_and_never_gates(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            publish_gate_report(build_gate_report(_snapshot(), NOW), directory=directory)
            target = directory / GATE_REPORT_FILENAME
            reader = target.read_text
            before = _dir_digest(directory)

            fresh = read_gate_status(_snapshot(), NOW, reader=reader)
            expired = read_gate_status(
                _snapshot(), "2026-12-10T21:35:00Z", reader=reader
            )

            self.assertEqual(_dir_digest(directory), before)
            self.assertEqual(fresh.status, "PASS")
            self.assertEqual(expired.status, "EXPIRED")
            self.assertNotEqual(fresh.status, expired.status)
            self.assertFalse(expired.gating)
            self.assertEqual(expired.stored_status, "PASS")
            self.assertFalse(expired.stored_matches_current)

    def test_missing_store_reads_as_no_stored_report(self) -> None:
        status = read_gate_status(_snapshot(), NOW, reader=lambda: None)
        self.assertIsNone(status.stored)
        self.assertIsNone(status.stored_status)
        self.assertFalse(status.stored_matches_current)
        self.assertEqual(status.status, "PASS")
        self.assertTrue(status.gating)

    def test_advancing_head_makes_stored_report_stale(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            directory = Path(raw)
            publish_gate_report(
                build_gate_report(_snapshot(), NOW, head=HEAD), directory=directory
            )
            reader = (directory / GATE_REPORT_FILENAME).read_text
            advanced = {"seq": HEAD["seq"] + 1, "entry_hash": "f" * 64}

            same = read_gate_status(_snapshot(), NOW, reader=reader, head=HEAD)
            moved = read_gate_status(
                _snapshot(), NOW, reader=reader, head=advanced
            )

            # Same status and window, but the stored head is one entry behind.
            self.assertTrue(same.stored_matches_current)
            self.assertFalse(moved.stored_matches_current)
            # Gating is recomputed from evidence, never from the stored copy.
            self.assertTrue(moved.gating)

    def test_corrupt_utf8_store_reads_as_no_stored_report(self) -> None:
        status = read_gate_status(
            _snapshot(), NOW, reader=lambda: b"\xff\xfe\x00not utf-8"
        )
        self.assertIsNone(status.stored)
        self.assertIsNone(status.stored_status)
        self.assertFalse(status.stored_matches_current)
        self.assertEqual(status.status, "PASS")
        self.assertTrue(status.gating)

    def test_stored_pass_never_makes_a_failing_status_gate(self) -> None:
        stored = json.dumps({"status": "PASS", "ok": True, "window": _slots()})
        status = read_gate_status(
            _snapshot(census=[], validate=[], reconcile=[]),
            NOW,
            reader=lambda: stored,
        )
        self.assertEqual(status.stored_status, "PASS")
        self.assertFalse(status.gating)
        self.assertNotEqual(status.status, "PASS")


class PurityTests(unittest.TestCase):
    def test_build_gate_report_performs_no_external_access(self) -> None:
        boom = AssertionError("pure projection attempted external access")
        with (
            mock.patch.object(builtins, "open", side_effect=boom),
            mock.patch.object(os, "open", side_effect=boom),
            mock.patch.object(os, "replace", side_effect=boom),
            mock.patch.object(pathlib.Path, "open", side_effect=boom),
            mock.patch.object(pathlib.Path, "read_text", side_effect=boom),
            mock.patch.object(pathlib.Path, "write_text", side_effect=boom),
            mock.patch.object(socket, "socket", side_effect=boom),
            mock.patch.object(subprocess, "run", side_effect=boom),
            mock.patch.object(time, "sleep", side_effect=boom),
        ):
            report = build_gate_report(_snapshot(), NOW, head=HEAD)
        self.assertEqual(report.status, "PASS")

    def test_read_gate_status_performs_no_external_access(self) -> None:
        boom = AssertionError("status read attempted external access")
        stored = json.dumps({"status": "PASS", "window": _slots(), "head": HEAD})
        with (
            mock.patch.object(builtins, "open", side_effect=boom),
            mock.patch.object(os, "open", side_effect=boom),
            mock.patch.object(os, "replace", side_effect=boom),
            mock.patch.object(os, "mkdir", side_effect=boom),
            mock.patch.object(os, "rename", side_effect=boom),
            mock.patch.object(pathlib.Path, "open", side_effect=boom),
            mock.patch.object(pathlib.Path, "read_text", side_effect=boom),
            mock.patch.object(pathlib.Path, "write_text", side_effect=boom),
            mock.patch.object(pathlib.Path, "write_bytes", side_effect=boom),
            mock.patch.object(socket, "socket", side_effect=boom),
            mock.patch.object(subprocess, "run", side_effect=boom),
            mock.patch.object(time, "sleep", side_effect=boom),
        ):
            status = read_gate_status(_snapshot(), NOW, reader=lambda: stored, head=HEAD)
        self.assertEqual(status.status, "PASS")
        self.assertEqual(status.stored_status, "PASS")
        self.assertTrue(status.stored_matches_current)


if __name__ == "__main__":
    unittest.main()
