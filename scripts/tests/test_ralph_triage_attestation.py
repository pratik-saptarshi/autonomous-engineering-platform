"""Unit tests for the C3 (F-B9-1) same-event triage disposition."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ralph_stage_c import triage_attestation as ta
from ralph_stage_c.triage_attestation import (
    ADMIT,
    ATTESTS_EXISTING,
    DUPLICATE_BY_SPAN,
    EXCLUDE,
    FOLD,
    TriageLog,
    TriageSignal,
    ValidationError,
)

SCRIPT = Path(__file__).resolve().parent.parent / "ralph_stage_c" / "triage_attestation.py"


def signal(
    span_id: str,
    *,
    failure_class: str = "test_failure",
    source_task: str = "RALPH-011",
    event_date: str = "2026-11-27",
    source: str = "backlog-thread",
    attestations: tuple[str, ...] = ("L",),
    **extra,
) -> TriageSignal:
    payload = {
        "span_id": span_id,
        "failure_class": failure_class,
        "source_task": source_task,
        "event_date": event_date,
        "source": source,
        "attestations": list(attestations),
    }
    payload.update(extra)
    return TriageSignal.from_mapping(payload)


def rehearsal_backlog_signals() -> list[TriageSignal]:
    """Seven backlog signals attesting one already-enumerated REHEARSAL-1 event.

    Mirrors the Stage B close-out: the verdict finding was admitted first,
    then its backlog thread and learnings rule arrived on other spans. All
    seven share (failure_class, source_task, event_date) with the verdict.
    """
    return [
        signal(f"span-backlog-{n}", source=f"backlog-thread-{n}") for n in range(1, 8)
    ]


class AdmitTests(unittest.TestCase):
    def test_new_event_is_admitted_and_mints_one_occurrence(self):
        log = TriageLog()
        decision = log.triage(signal("span-a"))
        self.assertEqual(decision.disposition, ADMIT)
        self.assertIsNotNone(decision.occurrence_id)
        self.assertEqual(len(log.occurrences), 1)
        self.assertEqual(log.occurrences[0].occurrence_id, decision.occurrence_id)
        self.assertEqual(log.occurrences[0].first_span_id, "span-a")
        self.assertEqual(log.occurrence_for_span("span-a"), decision.occurrence_id)

    def test_different_event_date_is_admitted(self):
        log = TriageLog()
        first = log.triage(signal("span-a", event_date="2026-11-27"))
        second = log.triage(signal("span-b", event_date="2026-11-28"))
        self.assertEqual(first.disposition, ADMIT)
        self.assertEqual(second.disposition, ADMIT)
        self.assertNotEqual(first.occurrence_id, second.occurrence_id)
        self.assertEqual(len(log.occurrences), 2)

    def test_different_source_task_is_admitted(self):
        log = TriageLog()
        first = log.triage(signal("span-a", source_task="RALPH-011"))
        second = log.triage(signal("span-b", source_task="RALPH-012"))
        self.assertEqual(first.disposition, ADMIT)
        self.assertEqual(second.disposition, ADMIT)
        self.assertEqual(len(log.occurrences), 2)

    def test_different_failure_class_is_admitted(self):
        log = TriageLog()
        first = log.triage(signal("span-a", failure_class="test_failure"))
        second = log.triage(signal("span-b", failure_class="lint_failure"))
        self.assertEqual(first.disposition, ADMIT)
        self.assertEqual(second.disposition, ADMIT)
        self.assertEqual(len(log.occurrences), 2)


class DuplicateBySpanTests(unittest.TestCase):
    def test_identical_span_is_duplicate_and_mints_nothing(self):
        log = TriageLog()
        first = log.triage(signal("span-a"))
        second = log.triage(signal("span-a", source="verdict-finding"))
        self.assertEqual(first.disposition, ADMIT)
        self.assertEqual(second.disposition, DUPLICATE_BY_SPAN)
        self.assertEqual(second.existing_occurrence_id, first.occurrence_id)
        self.assertIsNone(second.occurrence_id)
        self.assertEqual(len(log.occurrences), 1)

    def test_duplicate_span_does_not_append_attestation(self):
        log = TriageLog()
        first = log.triage(signal("span-a"))
        log.triage(signal("span-a", source="verdict-finding"))
        self.assertEqual(len(log.occurrence(first.occurrence_id).attestations), 1)

    def test_span_already_claimed_by_excluded_signal_stays_duplicate(self):
        log = TriageLog()
        log.triage(signal("span-a"), exclude_reason="out of scope")
        second = log.triage(signal("span-a"))
        self.assertEqual(second.disposition, DUPLICATE_BY_SPAN)
        self.assertEqual(len(log.occurrences), 0)


class AttestsExistingTests(unittest.TestCase):
    def test_different_span_same_event_attests_existing(self):
        log = TriageLog()
        first = log.triage(signal("span-verdict", source="verdict-finding"))
        second = log.triage(signal("span-thread", source="backlog-thread"))
        self.assertEqual(first.disposition, ADMIT)
        self.assertEqual(second.disposition, ATTESTS_EXISTING)
        self.assertEqual(second.existing_occurrence_id, first.occurrence_id)
        self.assertIsNone(second.occurrence_id)
        self.assertEqual(len(log.occurrences), 1)
        self.assertEqual(log.occurrence_for_span("span-thread"), first.occurrence_id)

    def test_attests_existing_preserves_additional_provenance(self):
        log = TriageLog()
        first = log.triage(signal("span-verdict", source="verdict-finding", attestations=("V",)))
        log.triage(
            signal(
                "span-thread",
                source="backlog-thread",
                attestations=("I", "H", "L"),
                extra={"thread": "rw-prog#F-B9-1"},
            )
        )
        occurrence = log.occurrence(first.occurrence_id)
        self.assertEqual(len(occurrence.attestations), 2)
        thread_record = occurrence.attestations[1]
        self.assertEqual(thread_record["span_id"], "span-thread")
        self.assertEqual(thread_record["source"], "backlog-thread")
        self.assertEqual(thread_record["attestations"], ["I", "H", "L"])
        self.assertEqual(thread_record["extra"], {"thread": "rw-prog#F-B9-1"})
        # C1: H is treated as absent, unverified I' is discounted.
        self.assertEqual(thread_record["confidence"]["H"], ta.CONFIDENCE_FAIL_CLOSED)
        self.assertEqual(thread_record["confidence"]["I"], ta.CONFIDENCE_DISCOUNTED)
        self.assertEqual(thread_record["usable_evidence"], ["L"])

    def test_rehearsal_seven_undecided_backlog_signals_attest_one_occurrence(self):
        log = TriageLog()
        verdict = log.triage(signal("span-verdict", source="verdict-finding", attestations=("V",)))
        decisions = log.triage_all(rehearsal_backlog_signals())
        self.assertEqual(len(decisions), 7)
        self.assertTrue(all(d.disposition == ATTESTS_EXISTING for d in decisions))
        self.assertTrue(all(d.existing_occurrence_id == verdict.occurrence_id for d in decisions))
        self.assertTrue(all(d.occurrence_id is None for d in decisions))
        self.assertEqual(len(log.occurrences), 1)
        self.assertEqual(len(log.occurrence(verdict.occurrence_id).attestations), 8)

    def test_rehearsal_signals_in_any_order_mint_one_occurrence(self):
        log = TriageLog()
        log.triage_all(reversed(rehearsal_backlog_signals()))
        self.assertEqual(len(log.occurrences), 1)
        dispositions = [d.disposition for d in log.decisions]
        self.assertEqual(dispositions.count(ADMIT), 1)
        self.assertEqual(dispositions.count(ATTESTS_EXISTING), 6)


class ExcludeTests(unittest.TestCase):
    def test_explicit_exclude_mints_nothing_and_is_recorded(self):
        log = TriageLog()
        decision = log.triage(signal("span-a"), exclude_reason="off-topic noise")
        self.assertEqual(decision.disposition, EXCLUDE)
        self.assertIsNone(decision.occurrence_id)
        self.assertEqual(decision.reason, "off-topic noise")
        self.assertEqual(len(log.occurrences), 0)

    def test_heavy_only_signal_is_excluded_by_c1(self):
        log = TriageLog()
        decision = log.triage(signal("span-h", attestations=("H",)))
        self.assertEqual(decision.disposition, EXCLUDE)
        self.assertIn("C1", decision.reason)
        self.assertEqual(len(log.occurrences), 0)

    def test_unverified_inferred_only_signal_is_excluded_by_c1(self):
        log = TriageLog()
        decision = log.triage(signal("span-i", attestations=("I",)))
        self.assertEqual(decision.disposition, EXCLUDE)
        self.assertEqual(len(log.occurrences), 0)

    def test_verified_inferred_signal_is_admitted(self):
        log = TriageLog()
        decision = log.triage(signal("span-i", attestations=("I",), verified=True))
        self.assertEqual(decision.disposition, ADMIT)

    def test_light_attestation_survives(self):
        log = TriageLog()
        decision = log.triage(signal("span-l", attestations=("L",)))
        self.assertEqual(decision.disposition, ADMIT)

    def test_excluded_signal_does_not_block_later_admission_of_its_event(self):
        log = TriageLog()
        log.triage(signal("span-h", attestations=("H",)))
        decision = log.triage(signal("span-v", attestations=("V",)))
        self.assertEqual(decision.disposition, ADMIT)
        self.assertEqual(len(log.occurrences), 1)


class FoldTests(unittest.TestCase):
    def test_fold_into_existing_occurrence_mints_nothing(self):
        log = TriageLog()
        first = log.triage(signal("span-a"))
        decision = log.triage(signal("span-b"), fold_into=first.occurrence_id)
        self.assertEqual(decision.disposition, FOLD)
        self.assertEqual(decision.existing_occurrence_id, first.occurrence_id)
        self.assertIsNone(decision.occurrence_id)
        self.assertEqual(len(log.occurrences), 1)
        self.assertEqual(log.occurrence_for_span("span-b"), first.occurrence_id)

    def test_fold_requires_enumerated_target(self):
        log = TriageLog()
        with self.assertRaises(ValidationError):
            log.triage(signal("span-a"), fold_into="occ-9999")

    def test_fold_requires_same_event(self):
        log = TriageLog()
        first = log.triage(signal("span-a", source_task="RALPH-011"))
        with self.assertRaises(ValidationError):
            log.triage(signal("span-b", source_task="RALPH-012"), fold_into=first.occurrence_id)

    def test_exclude_and_fold_are_mutually_exclusive(self):
        log = TriageLog()
        first = log.triage(signal("span-a"))
        with self.assertRaises(ValidationError):
            log.triage(
                signal("span-b"),
                exclude_reason="noise",
                fold_into=first.occurrence_id,
            )


class VocabularyTests(unittest.TestCase):
    def test_full_vocabulary_is_exported(self):
        self.assertEqual(
            set(ta.DISPOSITIONS),
            {ADMIT, DUPLICATE_BY_SPAN, ATTESTS_EXISTING, EXCLUDE, FOLD},
        )

    def test_every_disposition_is_reachable(self):
        log = TriageLog()
        minted = log.triage(signal("s1"))
        seen = {
            minted.disposition,
            log.triage(signal("s1")).disposition,
            log.triage(signal("s2")).disposition,
            log.triage(signal("s3"), exclude_reason="noise").disposition,
            log.triage(signal("s4"), fold_into=minted.occurrence_id).disposition,
        }
        self.assertEqual(seen, {ADMIT, DUPLICATE_BY_SPAN, ATTESTS_EXISTING, EXCLUDE, FOLD})

    def test_decision_record_shape(self):
        log = TriageLog()
        log.triage(signal("span-a"))
        record = log.decisions[0].to_record()
        self.assertEqual(record["disposition"], ADMIT)
        self.assertEqual(
            set(record),
            {
                "disposition",
                "span_id",
                "occurrence_id",
                "existing_occurrence_id",
                "reason",
                "provenance",
            },
        )


class ValidationTests(unittest.TestCase):
    def _mapping(self, **overrides) -> dict:
        base = {
            "span_id": "span-a",
            "failure_class": "test_failure",
            "source_task": "RALPH-011",
            "event_date": "2026-11-27",
            "source": "backlog-thread",
        }
        base.update(overrides)
        return base

    def test_missing_key_fields_fail_closed(self):
        for field in ("span_id", "failure_class", "source_task", "event_date", "source"):
            with self.subTest(field=field):
                payload = self._mapping()
                del payload[field]
                with self.assertRaises(ValidationError):
                    TriageSignal.from_mapping(payload)

    def test_empty_key_fields_fail_closed(self):
        for field in ("span_id", "failure_class", "source_task", "event_date", "source"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    TriageSignal.from_mapping(self._mapping(**{field: "  "}))

    def test_malformed_date_fails_closed(self):
        for value in ("2026/11/27", "27-11-2026", "2026-13-01", "2026-02-30", "yesterday", 20261127):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    TriageSignal.from_mapping(self._mapping(event_date=value))

    def test_directly_constructed_signal_is_validated_on_triage(self):
        # from_mapping validates; an adapter that builds TriageSignal directly
        # must not bypass the same checks at the admission boundary.
        log = TriageLog()
        bad = TriageSignal(
            span_id="",
            failure_class="test_failure",
            source_task="RALPH-011",
            event_date="2026-11-27",
            source="backlog-thread",
        )
        with self.assertRaises(ValidationError):
            log.triage(bad)

    def test_directly_constructed_signal_with_bad_date_is_validated_on_triage(self):
        log = TriageLog()
        bad = TriageSignal(
            span_id="span-x",
            failure_class="test_failure",
            source_task="RALPH-011",
            event_date="2026-02-30",
            source="backlog-thread",
        )
        with self.assertRaises(ValidationError):
            log.triage(bad)

    def test_valid_directly_constructed_signal_is_admitted(self):
        log = TriageLog()
        direct = TriageSignal(
            span_id="span-direct",
            failure_class="test_failure",
            source_task="RALPH-011",
            event_date="2026-11-27",
            source="backlog-thread",
            attestations=("L",),
        )
        decision = log.triage(direct)
        self.assertEqual(decision.disposition, ADMIT)

    def test_non_mapping_signal_fails_closed(self):
        for value in (None, "span-a", ["span-a"], 7):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    TriageSignal.from_mapping(value)

    def test_malformed_attestations_fail_closed(self):
        for value in (5, {"a": 1}, [5], [""]):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    TriageSignal.from_mapping(self._mapping(attestations=value))

    def test_non_boolean_verified_fails_closed(self):
        for value in ("yes", 1, None):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    TriageSignal.from_mapping(self._mapping(verified=value))

    def test_failed_signal_does_not_mutate_log(self):
        log = TriageLog()
        with self.assertRaises(ValidationError):
            log.triage(TriageSignal.from_mapping(self._mapping(event_date="bad")))
        self.assertEqual(log.occurrences, ())
        self.assertEqual(log.decisions, ())

    def test_find_occurrence_validates_arguments(self):
        log = TriageLog()
        with self.assertRaises(ValidationError):
            log.find_occurrence("", "RALPH-011", "2026-11-27")
        with self.assertRaises(ValidationError):
            log.find_occurrence("test_failure", "RALPH-011", "nope")


class ProvenanceTests(unittest.TestCase):
    def test_admitted_occurrence_keeps_full_provenance(self):
        log = TriageLog()
        decision = log.triage(
            signal(
                "span-a",
                attestations=("V", "H", "I"),
                extra={"lane": "files/2026-11-28-stage-b-gb-evidence-pack.html"},
            )
        )
        record = log.occurrence(decision.occurrence_id).attestations[0]
        self.assertEqual(record["span_id"], "span-a")
        self.assertEqual(record["attestations"], ["V", "H", "I"])
        self.assertEqual(record["confidence"]["V"], ta.CONFIDENCE_VERIFIED)
        self.assertEqual(record["confidence"]["H"], ta.CONFIDENCE_FAIL_CLOSED)
        self.assertEqual(record["confidence"]["I"], ta.CONFIDENCE_DISCOUNTED)
        self.assertEqual(record["usable_evidence"], ["V"])
        self.assertEqual(
            record["extra"], {"lane": "files/2026-11-28-stage-b-gb-evidence-pack.html"}
        )

    def test_same_event_key_is_the_identity(self):
        one = signal("span-a")
        two = signal("span-b")
        self.assertEqual(ta.same_event_key(one), ta.same_event_key(two))
        self.assertEqual(ta.same_event_key(one), ("test_failure", "RALPH-011", "2026-11-27"))


class CliTests(unittest.TestCase):
    def _run(self, payload, *args, raw: bool = False):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "signals.json"
            path.write_text(payload if raw else json.dumps(payload), encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-B", str(SCRIPT), str(path), *args],
                capture_output=True,
                text=True,
                timeout=120,
            )

    def test_cli_triages_and_reports_attests_existing(self):
        payload = [
            {
                "span_id": "span-verdict",
                "failure_class": "test_failure",
                "source_task": "RALPH-011",
                "event_date": "2026-11-27",
                "source": "verdict-finding",
                "attestations": ["V"],
            },
            {
                "span_id": "span-thread",
                "failure_class": "test_failure",
                "source_task": "RALPH-011",
                "event_date": "2026-11-27",
                "source": "backlog-thread",
                "attestations": ["L"],
            },
        ]
        result = self._run(payload, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        records = json.loads(result.stdout)
        self.assertEqual([r["disposition"] for r in records], [ADMIT, ATTESTS_EXISTING])
        self.assertEqual(records[1]["existing_occurrence_id"], records[0]["occurrence_id"])
        self.assertIsNone(records[1]["occurrence_id"])

    def test_cli_accepts_wrapped_signals(self):
        payload = {
            "signals": [
                {
                    "span_id": "span-a",
                    "failure_class": "test_failure",
                    "source_task": "RALPH-011",
                    "event_date": "2026-11-27",
                    "source": "backlog-thread",
                }
            ]
        }
        result = self._run(payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("admit", result.stdout)

    def test_cli_fails_closed_on_malformed_signal(self):
        payload = [{"span_id": "span-a"}]
        result = self._run(payload)
        self.assertEqual(result.returncode, 2)
        self.assertIn("error", result.stderr)

    def test_cli_fails_closed_on_invalid_json(self):
        result = self._run("{not json", raw=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn("error", result.stderr)

    def test_main_returns_two_on_missing_file(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = ta.main(["/nonexistent/signals.json"])
        self.assertEqual(code, 2)
        self.assertIn("error", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
