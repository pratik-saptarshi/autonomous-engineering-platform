#!/usr/bin/env python3
"""C3 (F-B9-1): triage disposition vocabulary with same-event attestation.

Stage B close-out found that collection emits several spans attesting one
event (a verdict finding, its backlog thread, a learnings rule). The triage
outcome vocabulary could not say "this signal attests an occurrence that is
already enumerated, on a different span", so seven REHEARSAL-1 backlog signals
stayed undecided and admitting them would have minted a second occurrence.

The law this module implements (rw-prog / rw-c06a.1 C3 spec): one event = one
occurrence. Same-event identity is keyed on ``(failure_class, source_task,
event_date)``.

Dispositions:

``admit``
    A new event: no occurrence shares its same-event key.
``duplicate-by-span``
    The signal's span ID is already enumerated (same span, same event).
``attests-existing``
    A different span, but an already-enumerated occurrence shares the
    signal's same-event key. The signal is linked to that occurrence's ID and
    its provenance is recorded as an additional attestation. No occurrence is
    minted.
``exclude``
    The signal is rejected by an explicit, recorded reason. It still claims
    its span ID (a verdict on a span is final) but mints no occurrence.
``fold``
    The signal is merged into an already-enumerated occurrence by an explicit,
    recorded selector. It mints no occurrence.

Confidence handling (G-B condition C1: H is treated as absent, I' discounted
unless verified): a signal crediting a heavy (H) attestation is treated as
absent, and an unverified inferred (I') attestation is discounted. The
disposition decision uses only the surviving evidence, while the raw claims
are preserved verbatim in the provenance record. A signal left with no
surviving evidence is ``exclude``.

Input is untrusted data. Missing or malformed key fields fail closed with
``ValidationError``; nothing is admitted on a guess.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Iterable, Mapping

__all__ = [
    "ADMIT",
    "ATTESTS_EXISTING",
    "CONFIDENCE_DISCOUNTED",
    "CONFIDENCE_FAIL_CLOSED",
    "CONFIDENCE_VERIFIED",
    "DISPOSITIONS",
    "DUPLICATE_BY_SPAN",
    "EXCLUDE",
    "FOLD",
    "HEAVY_ATTESTATIONS",
    "INFERRED_ATTESTATIONS",
    "LIGHT_ATTESTATIONS",
    "OCCURRENCE_ID_PREFIX",
    "TriageLog",
    "TriageSignal",
    "ValidationError",
    "same_event_key",
]

ADMIT = "admit"
ATTESTS_EXISTING = "attests-existing"
DUPLICATE_BY_SPAN = "duplicate-by-span"
EXCLUDE = "exclude"
FOLD = "fold"

DISPOSITIONS = (
    ADMIT,
    DUPLICATE_BY_SPAN,
    ATTESTS_EXISTING,
    EXCLUDE,
    FOLD,
)

OCCURRENCE_ID_PREFIX = "occ-"

# Attestation confidence classes (C1).
VERIFIED_ATTESTATIONS = frozenset({"V"})
INFERRED_ATTESTATIONS = frozenset({"I"})
HEAVY_ATTESTATIONS = frozenset({"H"})
LIGHT_ATTESTATIONS = frozenset({"L"})

CONFIDENCE_VERIFIED = "verified"
CONFIDENCE_DISCOUNTED = "discounted"  # unverified I' -- kept, not trusted for a decision
CONFIDENCE_FAIL_CLOSED = "fail-closed"  # H -- treated as absent

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ValidationError(ValueError):
    """A key field is missing or malformed; the signal cannot be triaged."""


def _require_text(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field_name} must be a non-empty string")
    if value != value.strip():
        raise ValidationError(f"{field_name} must not have surrounding whitespace")
    return value


def _require_date(value: Any, field_name: str = "event_date") -> str:
    text = _require_text(value, field_name)
    if not _DATE_RE.match(text):
        raise ValidationError(f"{field_name} must be YYYY-MM-DD, got {text!r}")
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise ValidationError(f"{field_name} is not a real date: {text!r}") from exc
    return text


def _normalise_attestations(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = (raw,)
    if not isinstance(raw, (list, tuple)):
        raise ValidationError("attestations must be a list of strings")
    result = []
    for item in raw:
        text = _require_text(item, "attestation")
        result.append(text)
    return tuple(result)


def same_event_key(signal: "TriageSignal") -> tuple[str, str, str]:
    """The same-event identity of a signal: (failure_class, source_task, event_date)."""
    return (signal.failure_class, signal.source_task, signal.event_date)


@dataclass(frozen=True)
class TriageSignal:
    """One collected signal (span) offered to triage."""

    span_id: str
    failure_class: str
    source_task: str
    event_date: str
    source: str
    attestations: tuple[str, ...] = ()
    verified_override: bool = False
    extra: Mapping[str, Any] = field(default_factory=dict, hash=False, compare=False)

    def validate(self) -> "TriageSignal":
        """Enforce the field invariants on this instance and return it.

        ``from_mapping`` validates while parsing, but an adapter may build a
        ``TriageSignal`` directly; admission re-checks so that path cannot
        bypass the same rules.
        """
        _require_text(self.span_id, "span_id")
        _require_text(self.failure_class, "failure_class")
        _require_text(self.source_task, "source_task")
        _require_date(self.event_date)
        _require_text(self.source, "source")
        _normalise_attestations(self.attestations)
        if not isinstance(self.verified_override, bool):
            raise ValidationError("verified must be a boolean")
        if not isinstance(self.extra, Mapping):
            raise ValidationError("extra must be a mapping")
        return self

    @classmethod
    def from_mapping(cls, raw: Any) -> "TriageSignal":
        if not isinstance(raw, Mapping):
            raise ValidationError("signal must be a mapping")
        span_id = _require_text(raw.get("span_id"), "span_id")
        failure_class = _require_text(raw.get("failure_class"), "failure_class")
        source_task = _require_text(raw.get("source_task"), "source_task")
        event_date = _require_date(raw.get("event_date"))
        source = _require_text(raw.get("source"), "source")
        attestations = _normalise_attestations(raw.get("attestations"))
        verified_override = raw.get("verified", False)
        if not isinstance(verified_override, bool):
            raise ValidationError("verified must be a boolean")
        extra = raw.get("extra", {})
        if not isinstance(extra, Mapping):
            raise ValidationError("extra must be a mapping")
        return cls(
            span_id=span_id,
            failure_class=failure_class,
            source_task=source_task,
            event_date=event_date,
            source=source,
            attestations=attestations,
            verified_override=verified_override,
            extra=dict(extra),
        ).validate()

    def confidence_classes(self) -> dict[str, str]:
        """Classify each attestation under C1: verified / discounted / fail-closed."""
        classes = {}
        for attestation in self.attestations:
            if attestation in VERIFIED_ATTESTATIONS:
                classes[attestation] = CONFIDENCE_VERIFIED
            elif attestation in HEAVY_ATTESTATIONS:
                classes[attestation] = CONFIDENCE_FAIL_CLOSED
            elif attestation in INFERRED_ATTESTATIONS:
                classes[attestation] = (
                    CONFIDENCE_VERIFIED if self.verified_override else CONFIDENCE_DISCOUNTED
                )
            else:
                # L (light) and unknown classes are usable but never "verified".
                classes[attestation] = CONFIDENCE_DISCOUNTED
        return classes

    def usable_evidence(self) -> tuple[str, ...]:
        """Attestations a decision may rely on.

        H is treated as absent, an unverified I' is discounted, and an
        unknown class is not trusted. V, verified I' and L survive.
        """
        classes = self.confidence_classes()
        return tuple(
            attestation
            for attestation in self.attestations
            if classes[attestation] == CONFIDENCE_VERIFIED
            or attestation in LIGHT_ATTESTATIONS
        )

    def is_excluded_by_confidence(self) -> bool:
        """A signal that carried claims but no usable evidence is excluded."""
        if not self.attestations:
            return False
        return not self.usable_evidence()

    def provenance(self) -> dict[str, Any]:
        """Raw claims preserved verbatim alongside the C1 classification."""
        record = {
            "span_id": self.span_id,
            "failure_class": self.failure_class,
            "source_task": self.source_task,
            "event_date": self.event_date,
            "source": self.source,
            "attestations": list(self.attestations),
            "confidence": self.confidence_classes(),
            "usable_evidence": list(self.usable_evidence()),
        }
        if self.extra:
            record["extra"] = dict(self.extra)
        return record


@dataclass
class Occurrence:
    """An enumerated event occurrence. One event has exactly one occurrence."""

    occurrence_id: str
    failure_class: str
    source_task: str
    event_date: str
    first_span_id: str
    attestations: list[dict[str, Any]] = field(default_factory=list)

    @property
    def same_event_key(self) -> tuple[str, str, str]:
        return (self.failure_class, self.source_task, self.event_date)


@dataclass
class TriageDecision:
    disposition: str
    span_id: str
    signal: TriageSignal
    occurrence_id: str | None = None
    existing_occurrence_id: str | None = None
    reason: str | None = None

    def to_record(self) -> dict[str, Any]:
        record = {
            "disposition": self.disposition,
            "span_id": self.span_id,
            "occurrence_id": self.occurrence_id,
            "existing_occurrence_id": self.existing_occurrence_id,
            "reason": self.reason,
            "provenance": self.signal.provenance(),
        }
        return record


class TriageLog:
    """Stateful triage: enumerate occurrences once, never twice per event."""

    def __init__(self) -> None:
        self._occurrences: dict[str, Occurrence] = {}
        self._by_same_event: dict[tuple[str, str, str], str] = {}
        self._span_to_occurrence: dict[str, str] = {}
        self._decisions: list[TriageDecision] = []
        self._minted = 0

    # -- read-only accessors -------------------------------------------------
    @property
    def occurrences(self) -> tuple[Occurrence, ...]:
        return tuple(self._occurrences.values())

    @property
    def decisions(self) -> tuple[TriageDecision, ...]:
        return tuple(self._decisions)

    def occurrence(self, occurrence_id: str) -> Occurrence:
        return self._occurrences[occurrence_id]

    def occurrence_for_span(self, span_id: str) -> str | None:
        return self._span_to_occurrence.get(span_id)

    def find_occurrence(self, failure_class: str, source_task: str, event_date: str) -> str | None:
        _require_text(failure_class, "failure_class")
        _require_text(source_task, "source_task")
        _require_date(event_date)
        return self._by_same_event.get((failure_class, source_task, event_date))

    # -- triage --------------------------------------------------------------
    def triage(
        self,
        signal: TriageSignal,
        *,
        exclude_reason: str | None = None,
        fold_into: str | None = None,
    ) -> TriageDecision:
        """Dispose of one signal and record the decision.

        ``exclude_reason`` forces ``exclude``; ``fold_into`` names an
        already-enumerated occurrence to fold into. The same-event and span
        identity checks run first so an identical signal is always reported as
        ``duplicate-by-span`` and never mints a second occurrence.
        """
        if not isinstance(signal, TriageSignal):
            raise ValidationError("signal must be a TriageSignal")
        signal.validate()
        if exclude_reason is not None and fold_into is not None:
            raise ValidationError("exclude_reason and fold_into are mutually exclusive")

        existing_by_span = self._span_to_occurrence.get(signal.span_id)
        if existing_by_span is not None:
            return self._record(
                TriageDecision(
                    disposition=DUPLICATE_BY_SPAN,
                    span_id=signal.span_id,
                    signal=signal,
                    existing_occurrence_id=existing_by_span,
                    reason=f"span {signal.span_id} already enumerated as {existing_by_span}",
                )
            )

        if exclude_reason is not None:
            reason = _require_text(exclude_reason, "exclude_reason")
            return self._record(
                TriageDecision(
                    disposition=EXCLUDE,
                    span_id=signal.span_id,
                    signal=signal,
                    occurrence_id=None,
                    reason=reason,
                ),
                claim_span=True,
            )

        if signal.is_excluded_by_confidence():
            return self._record(
                TriageDecision(
                    disposition=EXCLUDE,
                    span_id=signal.span_id,
                    signal=signal,
                    occurrence_id=None,
                    reason="C1: no usable evidence (H treated as absent, unverified I' discounted)",
                ),
                claim_span=True,
            )

        key = same_event_key(signal)
        existing_by_event = self._by_same_event.get(key)

        if fold_into is not None:
            target = _require_text(fold_into, "fold_into")
            occurrence = self._occurrences.get(target)
            if occurrence is None:
                raise ValidationError(f"fold target {target!r} is not an enumerated occurrence")
            if occurrence.same_event_key != key:
                raise ValidationError(
                    f"fold target {target!r} is a different event than the signal's {key!r}"
                )
            occurrence.attestations.append(signal.provenance())
            self._span_to_occurrence[signal.span_id] = target
            return self._record(
                TriageDecision(
                    disposition=FOLD,
                    span_id=signal.span_id,
                    signal=signal,
                    existing_occurrence_id=target,
                    reason=f"folded into {target}",
                )
            )

        if existing_by_event is not None:
            occurrence = self._occurrences[existing_by_event]
            occurrence.attestations.append(signal.provenance())
            self._span_to_occurrence[signal.span_id] = existing_by_event
            return self._record(
                TriageDecision(
                    disposition=ATTESTS_EXISTING,
                    span_id=signal.span_id,
                    signal=signal,
                    existing_occurrence_id=existing_by_event,
                    reason=(
                        "same event (failure_class, source_task, event_date) already "
                        f"enumerated as {existing_by_event}; span differs"
                    ),
                )
            )

        occurrence = self._mint(signal)
        return self._record(
            TriageDecision(
                disposition=ADMIT,
                span_id=signal.span_id,
                signal=signal,
                occurrence_id=occurrence.occurrence_id,
                reason="new event",
            )
        )

    def triage_all(
        self,
        signals: Iterable[TriageSignal],
        *,
        exclude_reasons: Mapping[str, str] | None = None,
        fold_targets: Mapping[str, str] | None = None,
    ) -> list[TriageDecision]:
        """Triage signals in order; ``{span_id: ...}`` maps select exclude/fold."""
        exclude_reasons = dict(exclude_reasons or {})
        fold_targets = dict(fold_targets or {})
        decisions = []
        for signal in signals:
            decisions.append(
                self.triage(
                    signal,
                    exclude_reason=exclude_reasons.get(signal.span_id),
                    fold_into=fold_targets.get(signal.span_id),
                )
            )
        return decisions

    # -- internals -----------------------------------------------------------
    def _mint(self, signal: TriageSignal) -> Occurrence:
        self._minted += 1
        occurrence_id = f"{OCCURRENCE_ID_PREFIX}{self._minted:04d}"
        occurrence = Occurrence(
            occurrence_id=occurrence_id,
            failure_class=signal.failure_class,
            source_task=signal.source_task,
            event_date=signal.event_date,
            first_span_id=signal.span_id,
            attestations=[signal.provenance()],
        )
        self._occurrences[occurrence_id] = occurrence
        self._by_same_event[same_event_key(signal)] = occurrence_id
        self._span_to_occurrence[signal.span_id] = occurrence_id
        return occurrence

    def _record(self, decision: TriageDecision, *, claim_span: bool = False) -> TriageDecision:
        if claim_span and decision.span_id in self._span_to_occurrence:
            raise ValidationError(f"span {decision.span_id} already claimed")
        if claim_span:
            self._span_to_occurrence[decision.span_id] = decision.occurrence_id or ""
        self._decisions.append(decision)
        return decision


def _load_signals(path: str) -> list[TriageSignal]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, Mapping):
        payload = payload.get("signals")
    if not isinstance(payload, list):
        raise ValidationError("input must be a list of signals or {\"signals\": [...]}")
    return [TriageSignal.from_mapping(item) for item in payload]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="C3 same-event triage disposition")
    parser.add_argument("signals", help="JSON file: list of signals or {\"signals\": [...]}")
    parser.add_argument("--json", action="store_true", help="emit records as JSON")
    args = parser.parse_args(argv)

    try:
        signals = _load_signals(args.signals)
    except (OSError, json.JSONDecodeError, ValidationError) as exc:
        print(f"triage_attestation: error: {exc}", file=sys.stderr)
        return 2

    log = TriageLog()
    try:
        decisions = log.triage_all(signals)
    except ValidationError as exc:
        print(f"triage_attestation: error: {exc}", file=sys.stderr)
        return 2

    records = [decision.to_record() for decision in decisions]
    if args.json:
        print(json.dumps(records, indent=2, sort_keys=True))
    else:
        for record in records:
            target = record["occurrence_id"] or record["existing_occurrence_id"] or "-"
            print(f"{record['disposition']:<18} span={record['span_id']} occurrence={target}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
