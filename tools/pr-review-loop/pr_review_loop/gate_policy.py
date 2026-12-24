"""Pure gate decisions: data in, dict out, zero I/O.

Covers G-1 (MS-2.4 / F-01), the one-confirmation-round policy (MS-3.1 / F-04) and the
G-2 cohort policy (MS-3.2 / F-10). This module never touches the filesystem, the network
or a process. Callers freeze their evidence and inject the UTC clock; each decision is a
deterministic function of those inputs only.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from types import MappingProxyType
from typing import Any

from pr_review_loop.canonical import (
    CHICAGO_TZ,
    EVIDENCE_SCHEMA_VERSION,
    parse_utc_hour_slot,
    parse_utc_iso,
    utc_hour_slot,
)

G1_REQUIRED_HOURS = 7
G1_DEADLINE_MINUTE = 32

#: At most two infrastructure retries of the same confirmation pass per pin (D-03).
CONFIRMATION_INFRA_RETRY_LIMIT = 2

#: Loop states that make a PR non-admissible (parked): no confirmation credit.
PARKED_LOOP_STATES = frozenset({"AWAITING_AUTHOR", "AWAITING_OWNER", "QUARANTINED"})

#: Verdicts that are never a clean round: adverse outcomes end the pair.
ADVERSE_VERDICTS = frozenset({"DO NOT MERGE", "MERGE WITH FIXES"})

#: Second-pass verdicts that convene the panel (§4.2); a first-pass one goes to delta.
PANEL_TRIGGER_VERDICTS = frozenset({"MERGE-READY", "DO NOT MERGE"})

#: Consequential verdicts always need a passing external oracle (§7.4).
CONSEQUENTIAL_VERDICTS = frozenset({"MERGE-READY", "DO NOT MERGE", "MERGE WITH FIXES"})

#: Accepted external-oracle types (§7.4). Mirrors ``github_wrapper.ALLOWED_ORACLE_TYPES``
#: (duplicated here to keep this module import-free of the storage layer; parity is tested).
ALLOWED_ORACLE_TYPES = frozenset(
    {
        "different_family_model",
        "reproducible_test",
        "owner_spot_check",
    }
)

_PIN_KEYS = ("head_sha", "patch_id", "base_tree_sha")

#: Normalized value for a missing or empty pass status: malformed, never COMPLETE.
_MISSING_STATUS = "UNSPECIFIED"


def most_recent_due_utc_hour(
    now_dt: datetime, *, deadline_minute: int = G1_DEADLINE_MINUTE
) -> datetime:
    """The latest UTC hour whose evidence is due at ``deadline_minute`` past the hour."""
    if (
        isinstance(deadline_minute, bool)
        or not isinstance(deadline_minute, int)
        or not 0 <= deadline_minute < 60
    ):
        raise ValueError(
            f"deadline_minute must be an int in [0, 60): {deadline_minute!r}"
        )
    current_hour = now_dt.replace(minute=0, second=0, microsecond=0)
    if now_dt.minute >= deadline_minute:
        return current_hour
    return current_hour - timedelta(hours=1)


def _freeze(value: Any) -> Any:
    """Deep-freeze caller data: dict -> MappingProxyType, list/set -> tuple/frozenset."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(item) for item in value)
    return value


def _freeze_rows(rows: Iterable[Mapping[str, Any]]) -> tuple[Mapping[str, Any], ...]:
    return tuple(_freeze(row) for row in rows)


@dataclass(frozen=True)
class G1EvidenceSnapshot:
    """Immutable evidence for one G-1 decision.

    ``stored_gate_report`` is deliberately ignored by :func:`check_g1`: a stored PASS
    alone admits nothing.
    """

    census_history: tuple[Mapping[str, Any], ...]
    validate_history: tuple[Mapping[str, Any], ...]
    reconcile_history: tuple[Mapping[str, Any], ...]
    ledger_verified: bool
    witness_matched: bool
    population_verified: bool
    ledger_errors: tuple[str, ...] = ()
    witness_errors: tuple[str, ...] = ()
    population_errors: tuple[str, ...] = ()
    proven_empty_population: bool = False
    repo_identities_verified: bool = False
    open_pr_counts: Mapping[str, int] = field(
        default_factory=lambda: MappingProxyType({})
    )
    tracker_commit_verified: bool = True
    tracker_commit_errors: tuple[str, ...] = ()
    committed_generation: Mapping[str, Any] | None = None
    corrupt_history_errors: tuple[str, ...] = ()
    stored_gate_report: Mapping[str, Any] | None = None
    resolved_invariant_failures: frozenset[str] = frozenset()

    @classmethod
    def from_raw(
        cls,
        *,
        census_history: Iterable[Mapping[str, Any]] = (),
        validate_history: Iterable[Mapping[str, Any]] = (),
        reconcile_history: Iterable[Mapping[str, Any]] = (),
        ledger_verified: bool,
        witness_matched: bool,
        population_verified: bool,
        ledger_errors: Iterable[str] = (),
        witness_errors: Iterable[str] = (),
        population_errors: Iterable[str] = (),
        proven_empty_population: bool = False,
        repo_identities_verified: bool = False,
        open_pr_counts: Mapping[str, int] | None = None,
        tracker_commit_verified: bool = True,
        tracker_commit_errors: Iterable[str] = (),
        committed_generation: Mapping[str, Any] | None = None,
        corrupt_history_errors: Iterable[str] = (),
        stored_gate_report: Mapping[str, Any] | None = None,
        resolved_invariant_failures: Iterable[str] = frozenset(),
    ) -> "G1EvidenceSnapshot":
        """Build a deep-frozen snapshot from ordinary JSON-shaped data."""
        return cls(
            census_history=_freeze_rows(census_history),
            validate_history=_freeze_rows(validate_history),
            reconcile_history=_freeze_rows(reconcile_history),
            ledger_verified=bool(ledger_verified),
            witness_matched=bool(witness_matched),
            population_verified=bool(population_verified),
            ledger_errors=tuple(str(error) for error in ledger_errors),
            witness_errors=tuple(str(error) for error in witness_errors),
            population_errors=tuple(str(error) for error in population_errors),
            proven_empty_population=bool(proven_empty_population),
            repo_identities_verified=bool(repo_identities_verified),
            open_pr_counts=_freeze(open_pr_counts or {}),
            tracker_commit_verified=bool(tracker_commit_verified),
            tracker_commit_errors=tuple(str(error) for error in tracker_commit_errors),
            committed_generation=(
                _freeze(committed_generation) if committed_generation is not None else None
            ),
            corrupt_history_errors=tuple(str(error) for error in corrupt_history_errors),
            stored_gate_report=(
                _freeze(stored_gate_report) if stored_gate_report is not None else None
            ),
            resolved_invariant_failures=frozenset(resolved_invariant_failures),
        )


def _is_sha256_hex(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _strict_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _safe_int(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _reconcile_has_discrepancies(row: Mapping[str, Any]) -> bool:
    """Any reported discrepancy fails; a malformed count fails closed, never as zero."""
    if row.get("discrepancies"):
        return True
    raw_count = row.get("discrepancies_count")
    if raw_count is None:
        return False
    strict = _strict_int(raw_count)
    return strict is None or strict > 0


#: Deferred reasons ``run_reconcile_job`` (stage1.py) can record, mapped to
#: whether the deferral leaves a required reconcile check unfinished.
#:
#:   - ``comment_read_incomplete``: a comment page could not be read, so a live
#:     finding may be unseen; the intent check is unfinished. BLOCKS.
#:   - ``intent_log_busy``: the intent log could not be read, so no intent was
#:     checked. BLOCKS.
#:   - ``intent_busy``: a PR lock was busy, so that PR's intents were not
#:     checked. BLOCKS.
#:   - ``missing_pr``: a leased PR vanished mid-recovery; lease recovery was
#:     not proven. BLOCKS.
#:   - ``ambiguous``: the lease cannot be classified safely; recovery needs an
#:     owner. BLOCKS.
#:   - ``lease_changed``: the row changed during recovery; recovery was not
#:     proven. BLOCKS.
#:   - ``busy``: the PR lock was busy during recovery. BLOCKS.
#:
#: Any other reason is unrecognised and fails closed (BLOCKS): a new deferral
#: must be classified here before it can count as complete evidence.
_RECONCILE_DEFERRAL_BLOCKS: Mapping[str, bool] = {
    "comment_read_incomplete": True,
    "intent_log_busy": True,
    "intent_busy": True,
    "missing_pr": True,
    "ambiguous": True,
    "lease_changed": True,
    "busy": True,
}


def reconcile_evidence_complete(row: Mapping[str, Any]) -> bool:
    """Whether a reconcile receipt proves every required check ran.

    ``ok=True`` alone is not enough: the receipt may list deferred work. A
    missing ``deferred`` key keeps legacy receipts complete; an empty list is
    complete; every reason recognised today blocks; unknown or malformed
    entries fail closed.
    """
    deferred = row.get("deferred")
    if deferred is None:
        return True
    if isinstance(deferred, (str, bytes, Mapping)) or not isinstance(deferred, Iterable):
        return False
    for item in deferred:
        if not isinstance(item, Mapping):
            return False
        reason = item.get("reason")
        blocks = _RECONCILE_DEFERRAL_BLOCKS.get(reason) if isinstance(reason, str) else None
        if blocks is None or blocks:
            return False
    return True


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return parse_utc_iso(value)
    except (TypeError, ValueError):
        return None


def _slot_id(row: Mapping[str, Any], position: int) -> str:
    for key in ("slot_id", "hour_slot_utc", "hour_slot"):
        value = row.get(key)
        if isinstance(value, str) and value:
            return value
    return f"row{position}"


def _is_resolved(error: str, resolved: frozenset[str]) -> bool:
    for token in resolved:
        if isinstance(token, str) and token and (
            error == token or error.startswith(token + ":")
        ):
            return True
    return False


def _scan_row_times(
    rows: Iterable[Mapping[str, Any]],
    label: str,
    *,
    hour_keys: tuple[str, ...],
    timestamp_key: str,
    now_dt: datetime,
    current_hour_dt: datetime,
    errors: list[str],
) -> None:
    """Name future/unparseable timestamps without rejecting readable legacy hours."""
    for row in rows:
        for key in hour_keys:
            value = row.get(key)
            parsed_hour = parse_utc_hour_slot(value)
            if parsed_hour is None:
                continue
            if parsed_hour > current_hour_dt:
                errors.append(f"future_timestamp:{label}.{value}")
            break
        stamp = row.get(timestamp_key)
        if stamp is None or stamp == "":
            continue
        parsed_stamp = _parse_timestamp(stamp)
        if parsed_stamp is None:
            errors.append(f"invalid_timestamp:{label}.{timestamp_key}")
        elif parsed_stamp > now_dt:
            errors.append(f"future_timestamp:{label}.{timestamp_key}")


def _v2_rows_by_hour(
    rows: Iterable[Mapping[str, Any]],
) -> dict[str, list[Mapping[str, Any]]]:
    out: dict[str, list[Mapping[str, Any]]] = {}
    for row in rows:
        hour = row.get("hour_slot_utc") or row.get("hour_slot")
        schema = row.get("schema_version")
        if (
            parse_utc_hour_slot(hour) is None
            or isinstance(schema, bool)
            or schema != EVIDENCE_SCHEMA_VERSION
        ):
            continue
        out.setdefault(hour, []).append(row)
    return out


@dataclass(frozen=True)
class ReviewPass:
    """One completed (or attempted) reviewer + verifier pass over one pin (F-04).

    ``from_raw`` deep-freezes caller data and normalizes the fields the confirmation
    policy reads, so the decision never depends on dictionary ordering or mutability.
    """

    pass_id: str
    seat: str
    model: str
    head_sha: str
    patch_id: str
    base_tree_sha: str
    status: str = "COMPLETE"
    reviewer_complete: bool = True
    verifier_complete: bool = True
    findings: tuple[str, ...] = ()
    external_oracle: Mapping[str, Any] | None = None
    panel_triggered: bool = False
    panel_complete: bool = False
    failure_kind: str | None = None
    verdict: str | None = None

    @classmethod
    def from_raw(
        cls,
        *,
        pass_id: Any,
        seat: Any,
        head_sha: Any,
        patch_id: Any,
        base_tree_sha: Any,
        model: Any = None,
        status: Any = "COMPLETE",
        reviewer_complete: Any = True,
        verifier_complete: Any = True,
        findings: Iterable[Any] = (),
        external_oracle: Mapping[str, Any] | None = None,
        panel_triggered: Any = False,
        panel_complete: Any = False,
        failure_kind: Any = None,
        verdict: Any = None,
    ) -> "ReviewPass":
        return cls(
            pass_id=str(pass_id) if pass_id is not None else "",
            seat=str(seat) if seat is not None else "",
            model=str(model if model is not None else seat or ""),
            head_sha=str(head_sha) if head_sha is not None else "",
            patch_id=str(patch_id) if patch_id is not None else "",
            base_tree_sha=str(base_tree_sha) if base_tree_sha is not None else "",
            status=str(status) if status not in (None, "") else _MISSING_STATUS,
            reviewer_complete=bool(reviewer_complete),
            verifier_complete=bool(verifier_complete),
            findings=tuple(str(item) for item in findings),
            external_oracle=(
                _freeze(external_oracle) if external_oracle is not None else None
            ),
            panel_triggered=bool(panel_triggered),
            panel_complete=bool(panel_complete),
            failure_kind=str(failure_kind) if failure_kind is not None else None,
            verdict=str(verdict) if verdict is not None else None,
        )

    def pin(self) -> tuple[str, str, str]:
        return (self.head_sha, self.patch_id, self.base_tree_sha)

    def pin_complete(self) -> bool:
        """Every pin field is present and non-blank: an incomplete pin identifies no content."""
        return all(isinstance(field, str) and field.strip() for field in self.pin())

    def identity_complete(self) -> bool:
        """Pass ID, seat and model are non-blank: independence cannot rest on missing evidence."""
        return all(field.strip() for field in (self.pass_id, self.seat, self.model))

    def status_is_malformed(self) -> bool:
        """A missing or empty status is malformed: it is never read as COMPLETE."""
        return self.status == _MISSING_STATUS

    def is_consequential(self) -> bool:
        return self.verdict in CONSEQUENTIAL_VERDICTS

    def is_adverse(self) -> bool:
        """An adverse verdict ends the pair: it never earns or keeps confirmation credit."""
        return self.verdict in ADVERSE_VERDICTS

    def needs_panel(self) -> bool:
        """Per-round panel trigger (§4.2): recorded trigger, or a second-pass consequential verdict.

        Whether this is the first or the second pass is the caller's to decide: a
        first-pass consequential verdict goes to delta review, not to a panel.
        """
        return self.panel_triggered or self.verdict in PANEL_TRIGGER_VERDICTS

    def oracle_passes(self) -> bool:
        """A passing oracle in the §7.4 record shape (validated here without importing storage).

        Fail-closed: a non-Mapping oracle or a malformed field is a failure, never an error.
        """
        oracle = self.external_oracle
        if not isinstance(oracle, Mapping):
            return False
        oracle_type = oracle.get("type")
        verifier_id = oracle.get("verifier_id")
        artifact_hash = oracle.get("artifact_hash")
        return (
            oracle.get("verdict") == "PASS"
            and isinstance(oracle_type, str)
            and oracle_type in ALLOWED_ORACLE_TYPES
            and isinstance(verifier_id, str)
            and bool(verifier_id.strip())
            and isinstance(artifact_hash, str)
            and bool(artifact_hash.strip())
        )

    def is_infrastructure_failure(self) -> bool:
        """No verdict and no finding was produced: error, timeout or cancellation.

        This is the distinction D-03 caps: an infra failure consumes an infrastructure
        retry, while a pass that substantively failed (a verdict, findings, a failed
        oracle, failed evidence) resets the pair instead and never spends a retry.
        """
        if self.status == "COMPLETE":
            return False
        if self.verdict is not None or self.findings:
            return False
        if self.status == "FAILED":
            return self.failure_kind in (None, "infrastructure")
        return True

    def completed_clean(self) -> bool:
        return (
            self.status == "COMPLETE"
            and self.reviewer_complete
            and self.verifier_complete
            and not self.findings
            and not self.is_adverse()
            and self.oracle_passes()
            and not (self.panel_triggered and not self.panel_complete)
        )


def _attempt_identity(attempt: ReviewPass) -> tuple[str, str, str, str, str]:
    """Attempt identity: one pass at one pin, whatever status or seat a replay claims."""
    return (attempt.pass_id, *attempt.pin())


def evaluate_confirmation(
    first: ReviewPass,
    second: ReviewPass | None = None,
    *,
    parked: Any = None,
    weekly_adverse_evidence: Iterable[Any] = (),
    retracted: bool = False,
    confirmation_attempts: Iterable[ReviewPass] = (),
) -> dict[str, Any]:
    """Decide the one-confirmation-round policy for one PR pin (MS-3.1 / F-04 / D-03).

    Inputs
        ``first``
            The clean full pass that opened the pair.
        ``second``
            The single independent confirmation pass at the identical
            ``(head_sha, patch_id, base_tree_sha)``, or ``None`` before it runs.
        ``confirmation_attempts``
            Every recorded attempt of the confirmation pass for this pin, including
            the first failed one. Only attempts at the first pass's pin count, and
            retries are deduplicated by attempt identity ``(pass_id, pin)``: a replay
            of one pass with an altered status or seat is still one attempt.
        ``parked``
            The PR's loop state when parked (``AWAITING_AUTHOR``, ``AWAITING_OWNER``,
            ``QUARANTINED``), or ``False``/``None`` when admissible. Other loop states
            (``QUEUED``, ``IN REVIEW``, ``STALE``) remain admissible. Any truthy
            non-string marker is non-admissible (fail closed).
        ``weekly_adverse_evidence``
            Names of weekly coverage evidence entries that came back adverse.
    ``retracted``
            A retraction for this PR's findings.

    Model
        A clean round is a completed pass with full reviewer and verifier work, no
        surviving verified finding, a non-adverse verdict, a passing external oracle
        and a completed panel whenever one was triggered. A weekly coverage pass is not
        a :class:`ReviewPass` and is accepted here at all: it can never grant
        confirmation credit.

    Distinctions (D-03)
        * A distinct diff commit (``patch_id`` change) is a NEW pin: fresh first round.
        * A re-pin (identical ``patch_id`` and ``base_tree_sha``, new ``head_sha``) is
          history only: no confirmation credit, no round increment.
        * Infrastructure failure (error/timeout/no verdict, no finding) consumes a
          retry; a pass that produced a verdict or a finding, or whose oracle failed,
          resets the pair instead and never spends a retry.
        * An adverse verdict (``DO NOT MERGE``, ``MERGE WITH FIXES``) in either round
          earns no credit and resets the pair.
        * Only a reset trigger (finding, failed oracle, adverse verdict, changed pin,
          weekly adverse evidence, retraction) drops ``clean_rounds`` to zero. A
          confirmation that is merely ineligible (duplicate pass ID, same seat,
          incomplete work, incomplete triggered panel) leaves the first round's single
          clean round standing.
        * Both passes need a non-blank pass ID, seat and model.
        * Once the retry budget is exceeded, a later successful pass earns no credit
          until an owner unparks the PR.
        * Retraction resets BOTH credits.

    Pure: no filesystem, network, clock or process access.
    """
    # 0. Admission: only parked loop states are non-admissible and keep no credit.
    #    A truthy non-string marker is never a known admissible state: fail closed.
    parked_reason: str | None = None
    if parked:
        if isinstance(parked, str):
            if parked in PARKED_LOOP_STATES:
                parked_reason = f"parked:{parked}"
        else:
            parked_reason = f"parked:non_string:{parked!r}"
    if parked_reason is not None:
        return {
            "ok": False,
            "status": "NON_ADMISSIBLE",
            "reasons": (parked_reason,),
            "clean_rounds": 0,
            "first_round_credit": False,
            "confirmation_credit": False,
            "confirmation_retries_used": 0,
            "confirmation_retries_remaining": CONFIRMATION_INFRA_RETRY_LIMIT,
            "fresh_first_round_required": False,
            "first_round_clean": False,
        }

    reasons: list[str] = []

    # 1. The first pass must itself be one clean full reviewer + verifier pass.
    first_pin_complete = first.pin_complete()
    first_identity_complete = first.identity_complete()
    first_clean = first.completed_clean() and first_pin_complete and first_identity_complete
    if not first_clean:
        if not first_identity_complete:
            reasons.append("first_round_identity_incomplete")
        if not first_pin_complete:
            reasons.append("first_round_pin_incomplete")
        if first.status != "COMPLETE":
            reasons.append(f"first_round_incomplete:{first.status or 'UNSPECIFIED'}")
        if not first.reviewer_complete or not first.verifier_complete:
            reasons.append("first_round_work_incomplete")
        if first.findings:
            reasons.append("first_round_verified_finding")
        if first.is_adverse():
            reasons.append(f"first_round_adverse_verdict:{first.verdict}")
        if not first.oracle_passes():
            reasons.append("oracle_not_passing")
        if first.panel_triggered and not first.panel_complete:
            reasons.append("panel_required_incomplete")
        reasons.append("first_round_not_clean")

    # 2. Weekly coverage: cannot grant credit, invalidates readiness on adverse evidence.
    adverse = tuple(str(item) for item in weekly_adverse_evidence)
    reasons.extend(f"weekly_adverse_evidence:{item}" for item in adverse)

    # 3. Retraction resets BOTH credits and requires a new pair.
    if retracted:
        reasons.append("retraction")

    # 4. Pin identity. An incomplete pin identifies nothing, so it is never
    #    compared: completeness is reported separately and no content change is
    #    claimed from a blank field.
    pin_changed = False
    repin = False
    if second is not None and first.pin_complete() and second.pin_complete():
        if second.patch_id != first.patch_id:
            pin_changed = True
            reasons.append(f"pin_changed:patch_id:{first.patch_id}->{second.patch_id}")
        if second.base_tree_sha != first.base_tree_sha:
            pin_changed = True
            reasons.append(
                f"pin_changed:base_tree_sha:{first.base_tree_sha}->{second.base_tree_sha}"
            )
        if not pin_changed and second.head_sha != first.head_sha:
            repin = True
            reasons.append("repin_history_only")

    # 5. Confirmation pass: exactly one additional independent completed pass.
    second_valid = False
    second_adverse = second is not None and second.is_adverse()
    if second is not None and not pin_changed and not repin:
        if second.pass_id == first.pass_id:
            reasons.append(f"confirmation_pass_duplicate:{second.pass_id}")
        elif second.seat == first.seat or second.model == first.model:
            reasons.append("confirmation_seat_not_distinct")
        elif not second.pin_complete():
            reasons.append("confirmation_pin_incomplete")
        elif second.status != "COMPLETE":
            reasons.append(f"confirmation_incomplete:{second.status or 'UNSPECIFIED'}")
        elif not second.reviewer_complete or not second.verifier_complete:
            reasons.append("confirmation_work_incomplete")
        else:
            # Independent causes: each is reported, and any one blocks validity.
            if second.findings:
                reasons.append("confirmation_verified_finding")
            if second_adverse:
                reasons.append(f"confirmation_adverse_verdict:{second.verdict}")
            if not second.oracle_passes():
                reasons.append("oracle_not_passing")
            if second.needs_panel() and not second.panel_complete:
                # Per-round trigger (§4.2): only this round's trigger counts, and a
                # triggered panel must complete in this round.
                reasons.append("panel_required_incomplete")
            if not second.identity_complete():
                reasons.append("confirmation_identity_incomplete")
            second_valid = not (
                not second.identity_complete()
                or second.findings
                or second_adverse
                or not second.oracle_passes()
                or (second.needs_panel() and not second.panel_complete)
            )

    # A substantive confirmation failure resets the pair whatever the status: a
    # verdict or finding was produced, or the oracle failed. A pure infrastructure
    # failure (no verdict, no finding) is not substantive; it is counted below.
    oracle_failed_second = (
        second is not None and not second.is_infrastructure_failure() and not second.oracle_passes()
    )
    substantive_failure = second is not None and (
        second_adverse or bool(second.findings) or oracle_failed_second
    )

    # 6. Infrastructure retries, deduplicated by attempt identity (one pass at one pin).
    #    Only attempts at the current pin count; the first distinct failure is the
    #    attempt and each further distinct failure is one retry.
    attempts: list[ReviewPass] = [
        attempt for attempt in confirmation_attempts if attempt.pin() == first.pin()
    ]
    if (
        second is not None
        and second.is_infrastructure_failure()
        and second.pin() == first.pin()
    ):
        attempts.append(second)
    seen: set[tuple[str, str, str, str, str]] = set()
    distinct_infra = 0
    for attempt in attempts:
        identity = _attempt_identity(attempt)
        if identity in seen or not attempt.is_infrastructure_failure():
            continue
        seen.add(identity)
        distinct_infra += 1
    retries_used = max(0, distinct_infra - 1)
    retries_remaining = max(0, CONFIRMATION_INFRA_RETRY_LIMIT - retries_used)
    retries_exhausted = retries_remaining == 0 and retries_used > 0

    # 7. Credits: a reset trigger clears the first round; a valid second pass adds one.
    reset = pin_changed or bool(adverse) or retracted or substantive_failure
    first_round_credit = first_clean and not reset
    confirmation_credit = first_round_credit and second_valid and not retries_exhausted
    clean_rounds = 2 if confirmation_credit else (1 if first_round_credit else 0)

    # 8. Status, most specific first.
    if confirmation_credit:
        status = "CONFIRMED"
    elif pin_changed:
        status = "PIN_CHANGED"
    elif repin:
        status = "REPIN_HISTORY_ONLY"
    elif retries_exhausted:
        status = "AWAITING_OWNER"
        reasons.append(
            f"confirmation_retries_exhausted:{retries_used}/{CONFIRMATION_INFRA_RETRY_LIMIT}"
        )
    elif not first_clean or reset:
        status = "FRESH_FIRST_ROUND_REQUIRED"
    elif second is None or second.is_infrastructure_failure():
        status = "AWAITING_CONFIRMATION"
    else:
        status = "CONFIRMATION_REJECTED"

    return {
        "ok": status == "CONFIRMED",
        "status": status,
        "reasons": tuple(dict.fromkeys(reasons)),
        "clean_rounds": clean_rounds,
        "first_round_credit": first_round_credit,
        "confirmation_credit": confirmation_credit,
        "confirmation_retries_used": retries_used,
        "confirmation_retries_remaining": retries_remaining,
        "fresh_first_round_required": status in ("FRESH_FIRST_ROUND_REQUIRED", "PIN_CHANGED"),
        "first_round_clean": first_clean,
    }


def check_g1(
    snapshot: G1EvidenceSnapshot,
    now_utc: str,
    *,
    required_hours: int = G1_REQUIRED_HOURS,
    deadline_minute: int = G1_DEADLINE_MINUTE,
) -> dict[str, Any]:
    """Decide G-1 from an immutable snapshot and an injected UTC clock."""
    hard_errors: list[str] = []
    window_reasons: list[str] = []

    def retain(error: str) -> None:
        if not _is_resolved(error, snapshot.resolved_invariant_failures):
            hard_errors.append(error)

    # 1. Shortened production windows can never pass, even with enough slots.
    shortened = (
        isinstance(required_hours, bool)
        or not isinstance(required_hours, int)
        or required_hours < G1_REQUIRED_HOURS
    )
    if shortened:
        hard_errors.append(
            f"shortened_window_rejected: required_hours={required_hours!r} < {G1_REQUIRED_HOURS}"
        )
    window_len = max(
        required_hours
        if isinstance(required_hours, int) and not isinstance(required_hours, bool)
        else G1_REQUIRED_HOURS,
        1,
    )

    # 2. Clock and the consecutive window ending at the most recent due hour.
    now_dt = parse_utc_iso(now_utc)
    current_hour_dt = parse_utc_hour_slot(utc_hour_slot(now_dt))
    deadline_valid = (
        isinstance(deadline_minute, int)
        and not isinstance(deadline_minute, bool)
        and 0 <= deadline_minute < 60
    )
    if not deadline_valid:
        hard_errors.append(
            f"invalid_deadline_minute: {deadline_minute!r} is not an int in [0, 60)"
        )
    due_hour_dt = most_recent_due_utc_hour(
        now_dt, deadline_minute=deadline_minute if deadline_valid else G1_DEADLINE_MINUTE
    )
    expected_hours = [
        utc_hour_slot(due_hour_dt - timedelta(hours=offset))
        for offset in range(window_len - 1, -1, -1)
    ]

    # 3. Retained global invariants (explicit resolution only).
    for group in (
        snapshot.corrupt_history_errors,
        snapshot.population_errors,
        snapshot.ledger_errors,
        snapshot.witness_errors,
        snapshot.tracker_commit_errors,
    ):
        for error in group:
            retain(error)
    if not snapshot.ledger_verified and not snapshot.ledger_errors:
        retain("ledger_verification_failed")
    if not snapshot.witness_matched and not snapshot.witness_errors:
        retain("witness_mismatch")
    if not snapshot.population_verified and not snapshot.population_errors:
        retain("population_verification_failed")
    if not snapshot.tracker_commit_verified and not snapshot.tracker_commit_errors:
        retain("tracker_commit_unverified")

    vanish_observed = False
    for position, row in enumerate(snapshot.census_history):
        if row.get("status") == "COMPLETE":
            continue
        if _safe_int(row.get("vanished_count")) > 0 or bool(row.get("vanished_keys")):
            vanish_observed = True
            retain(f"non_complete_census_vanish:{_slot_id(row, position)}")

    _scan_row_times(
        snapshot.census_history,
        "census_history",
        hour_keys=("hour_slot",),
        timestamp_key="completed_at",
        now_dt=now_dt,
        current_hour_dt=current_hour_dt,
        errors=hard_errors,
    )
    _scan_row_times(
        snapshot.validate_history,
        "validate_history",
        hour_keys=("hour_slot_utc", "hour_slot"),
        timestamp_key="checked_at",
        now_dt=now_dt,
        current_hour_dt=current_hour_dt,
        errors=hard_errors,
    )
    _scan_row_times(
        snapshot.reconcile_history,
        "reconcile_history",
        hour_keys=("hour_slot_utc", "hour_slot"),
        timestamp_key="checked_at",
        now_dt=now_dt,
        current_hour_dt=current_hour_dt,
        errors=hard_errors,
    )

    reconcile_passes = 0
    reconcile_failures = 0
    reconcile_incomplete = 0
    for row in snapshot.reconcile_history:
        if row.get("ok") is not True:
            reconcile_failures += 1
        elif not reconcile_evidence_complete(row):
            reconcile_incomplete += 1
        else:
            reconcile_passes += 1
        hour = row.get("hour_slot_utc") or row.get("hour_slot")
        schema = row.get("schema_version")
        if (
            isinstance(schema, bool)
            or schema != EVIDENCE_SCHEMA_VERSION
            or not isinstance(hour, str)
            or parse_utc_hour_slot(hour) is None
        ):
            continue
        if row.get("ok") is not True:
            retain(f"failed_reconcile:{hour}")
        if _reconcile_has_discrepancies(row):
            retain(f"reconcile_discrepancies:{hour}")

    # 4. Legacy/v1 rows stay readable but can never satisfy a window slot.
    legacy_ineligible = 0
    v2_census_by_hour: dict[str, list[Mapping[str, Any]]] = {}
    for row in snapshot.census_history:
        hour = row.get("hour_slot")
        schema = row.get("schema_version")
        if (
            parse_utc_hour_slot(hour) is None
            or isinstance(schema, bool)
            or schema != EVIDENCE_SCHEMA_VERSION
        ):
            legacy_ineligible += 1
            continue
        v2_census_by_hour.setdefault(hour, []).append(row)
    v2_validate_by_hour = _v2_rows_by_hour(snapshot.validate_history)
    v2_reconcile_by_hour = _v2_rows_by_hour(snapshot.reconcile_history)

    # 5. Per-slot validation for every hour the due window requires.
    slot_valid: dict[str, bool] = {}
    due_census: Mapping[str, Any] | None = None
    for slot_hour in expected_hours:
        slot_dt = parse_utc_hour_slot(slot_hour)
        valid = True

        def fail(error: str, *, reason: bool = False) -> None:
            nonlocal valid
            valid = False
            if reason:
                window_reasons.append(error)
            else:
                retain(error)

        rows = v2_census_by_hour.get(slot_hour, [])
        complete_censuses = [row for row in rows if row.get("status") == "COMPLETE"]
        census: Mapping[str, Any] | None = None
        if not complete_censuses:
            fail(f"slot_missing_census:{slot_hour}", reason=True)
            if rows and rows[-1].get("status") == "PARTIAL":
                window_reasons.append(f"census_not_complete:{slot_hour}")
        elif len(complete_censuses) > 1:
            fail(f"duplicate_complete_census:{slot_hour}")
            census = complete_censuses[-1]
        else:
            census = complete_censuses[0]
            if rows[-1].get("status") != "COMPLETE":
                fail(f"census_not_latest_complete:{slot_hour}", reason=True)

        generation: str | None = None
        scope_sha: Any = None
        population_sha: Any = None
        census_completed_dt: datetime | None = None
        if census is not None:
            raw_generation = census.get("generation_id")
            if (
                not isinstance(raw_generation, str)
                or not raw_generation
                or raw_generation != raw_generation.strip()
                or (
                    "census_generation" in census
                    and census.get("census_generation") != raw_generation
                )
            ):
                fail(f"invalid_census_generation:{slot_hour}")
                generation = raw_generation if isinstance(raw_generation, str) else None
            else:
                generation = raw_generation
            scope_sha = census.get("scope_sha256")
            population_sha = census.get("population_sha256")
            if not _is_sha256_hex(scope_sha) or not _is_sha256_hex(population_sha):
                fail(f"invalid_census_digest:{slot_hour}")
            repos_total = _strict_int(census.get("repos_total"))
            repos_verified = _strict_int(census.get("repos_verified"))
            if repos_total is None or repos_total <= 0 or repos_verified != repos_total:
                fail(f"incomplete_census_coverage:{slot_hour}")
            census_completed_dt = _parse_timestamp(census.get("completed_at"))
            if census_completed_dt is None:
                fail(f"invalid_census_completed_at:{slot_hour}")

        validate_rows = v2_validate_by_hour.get(slot_hour, [])
        complete_validates = [row for row in validate_rows if row.get("status") == "COMPLETE"]
        validation: Mapping[str, Any] | None = None
        validate_checked_dt: datetime | None = None
        if not complete_validates:
            fail(f"slot_missing_validate:{slot_hour}", reason=True)
        elif len(complete_validates) > 1:
            fail(f"duplicate_complete_validate:{slot_hour}")
            validation = complete_validates[-1]
        else:
            validation = complete_validates[0]
        if validation is not None:
            if (
                validation.get("evidence_eligible") is not True
                or validation.get("unknown_evidence")
                or validation.get("reason") is not None
            ):
                fail(f"validate_not_evidence_eligible:{slot_hour}")
            if census is not None:
                validate_generation_id = validation.get("generation_id")
                validate_census_generation = validation.get("census_generation")
                validate_generation = (
                    validate_generation_id or validate_census_generation
                )
                if (
                    (
                        validate_generation_id is not None
                        and validate_census_generation is not None
                        and validate_generation_id != validate_census_generation
                    )
                    or validate_generation != generation
                    or validation.get("scope_sha256") != scope_sha
                    or validation.get("population_sha256") != population_sha
                    or validation.get("checked_population_sha256") != population_sha
                ):
                    fail(f"slot_generation_mismatch:validate:{slot_hour}")
            census_hour = validation.get("census_hour_slot_utc")
            if census_hour is not None and census_hour != slot_hour:
                fail(f"cross_hour_validation:{slot_hour}")
            validate_checked_dt = _parse_timestamp(validation.get("checked_at"))
            if validate_checked_dt is None:
                fail(f"invalid_validate_checked_at:{slot_hour}")

        reconcile_rows = v2_reconcile_by_hour.get(slot_hour, [])
        # A deferred receipt is not passing evidence, and is not a duplicate of a
        # later complete one: only complete receipts compete for the slot.
        passing_reconciles = [
            row
            for row in reconcile_rows
            if row.get("ok") is True and reconcile_evidence_complete(row)
        ]
        incomplete_reconciles = [
            row
            for row in reconcile_rows
            if row.get("ok") is True and not reconcile_evidence_complete(row)
        ]
        reconcile: Mapping[str, Any] | None = None
        reconcile_checked_dt: datetime | None = None
        if not passing_reconciles:
            if incomplete_reconciles:
                fail(f"reconcile_incomplete:{slot_hour}", reason=True)
            else:
                fail(f"slot_missing_reconcile:{slot_hour}", reason=True)
        elif len(passing_reconciles) > 1:
            fail(f"duplicate_complete_reconcile:{slot_hour}")
            reconcile = passing_reconciles[-1]
        else:
            reconcile = passing_reconciles[0]
        if reconcile is not None:
            if census is not None:
                reconcile_generation_id = reconcile.get("generation_id")
                reconcile_census_generation = reconcile.get("census_generation")
                reconcile_generation = (
                    reconcile_generation_id or reconcile_census_generation
                )
                if (
                    (
                        reconcile_generation_id is not None
                        and reconcile_census_generation is not None
                        and reconcile_generation_id != reconcile_census_generation
                    )
                    or reconcile_generation != generation
                    or reconcile.get("scope_sha256") != scope_sha
                    or reconcile.get("population_sha256") != population_sha
                ):
                    fail(f"slot_generation_mismatch:reconcile:{slot_hour}")
            if _reconcile_has_discrepancies(reconcile):
                fail(f"reconcile_discrepancies:{slot_hour}")
            reconcile_checked_dt = _parse_timestamp(reconcile.get("checked_at"))
            if reconcile_checked_dt is None:
                fail(f"invalid_reconcile_checked_at:{slot_hour}")

        stamps = (census_completed_dt, validate_checked_dt, reconcile_checked_dt)
        if all(stamp is not None for stamp in stamps):
            if not (
                slot_dt
                <= census_completed_dt
                <= validate_checked_dt
                <= reconcile_checked_dt
                <= now_dt
            ):
                fail(f"slot_order_violation:{slot_hour}")

        slot_valid[slot_hour] = valid
        if expected_hours and slot_hour == expected_hours[-1]:
            due_census = census

    # 5b. The committed tracker document must belong to the due slot's generation.
    committed = snapshot.committed_generation
    if committed is not None and expected_hours:
        due_hour_str = expected_hours[-1]
        committed_hour = committed.get("hour_slot_utc")
        if committed_hour != due_hour_str:
            retain(
                f"tracker_commit_mismatch: committed.hour_slot_utc "
                f"({committed_hour!r} != due:{due_hour_str})"
            )
        if due_census is not None:
            for field in ("generation_id", "scope_sha256", "population_sha256"):
                if committed.get(field) != due_census.get(field):
                    retain(
                        f"tracker_commit_mismatch: committed.{field} != due:{due_hour_str}"
                    )

    # 6. Contiguity backwards from the most recent due hour.
    consecutive_complete_hours = 0
    trailing_complete_hours: list[str] = []
    for slot_hour in reversed(expected_hours):
        if not slot_valid.get(slot_hour, False):
            break
        consecutive_complete_hours += 1
        trailing_complete_hours.append(slot_hour)
    trailing_complete_hours.reverse()

    if expected_hours and not slot_valid.get(expected_hours[-1], False):
        window_reasons.append(f"stale_tail:{expected_hours[-1]}")
    for position, slot_hour in enumerate(expected_hours):
        if slot_valid.get(slot_hour, False):
            continue
        if any(slot_valid.get(later, False) for later in expected_hours[position + 1 :]):
            window_reasons.append(f"window_gap:{slot_hour}")

    # 7. Verdict.
    streak_met = False
    if (
        isinstance(required_hours, int)
        and not isinstance(required_hours, bool)
        and required_hours >= G1_REQUIRED_HOURS
    ):
        streak_met = consecutive_complete_hours >= required_hours
    invariants_ok = not hard_errors
    g1_ok = invariants_ok and streak_met
    status = "PASS" if g1_ok else ("FAIL" if not invariants_ok else "IN_PROGRESS")
    due_hour = expected_hours[-1] if expected_hours else ""

    return {
        "ok": g1_ok,
        "status": status,
        "invariants_ok": invariants_ok,
        "checked_at": now_utc,
        "most_recent_due_hour": due_hour,
        "window_hours": list(expected_hours),
        "window_reasons": list(dict.fromkeys(window_reasons)),
        "checks": {
            "consecutive_complete_hours": consecutive_complete_hours,
            "required_hours": required_hours,
            "trailing_complete_hours": trailing_complete_hours,
            "legacy_ineligible_entries": legacy_ineligible,
            "zero_vanish_on_incomplete": not vanish_observed,
            "zero_untraceable_rows": snapshot.population_verified,
            "population_verified": snapshot.population_verified,
            "repo_identities_verified": snapshot.repo_identities_verified,
            "proven_empty_population": snapshot.proven_empty_population,
            "open_pr_counts": dict(snapshot.open_pr_counts),
            "ledger_verified": snapshot.ledger_verified,
            "witness_matched": snapshot.witness_matched,
            "tracker_commit_verified": (
                snapshot.tracker_commit_verified
                and not any(
                    error.startswith("tracker_commit_") for error in hard_errors
                )
            ),
            "reconcile_passes": reconcile_passes,
            "reconcile_failures": reconcile_failures,
            "reconcile_incomplete": reconcile_incomplete,
            "due_slot_complete": bool(
                expected_hours and slot_valid.get(expected_hours[-1], False)
            ),
        },
        "errors": list(hard_errors),
    }


# ---------------------------------------------------------------------------
# G-2 cohort policy (MS-3.2 / F-10 / D-04)
# ---------------------------------------------------------------------------

#: Minimum observations in a week before its p95 is meaningful (D-04).
G2_MIN_WEEK_N = 10
#: Every observation must have had this long before its week is evaluated (D-04).
G2_MATURITY_HOURS = 24
#: The G-2 p95 latency ceiling (plan §9, ruled).
G2_P95_MAX_HOURS = 24
#: Two successive nonempty qualifying weeks are required (plan §9, ruled).
G2_REQUIRED_SUCCESSIVE_WEEKS = 2
G2_PERCENTILE = 95


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _chicago_week_start(dt: datetime) -> datetime:
    """Chicago Monday 00:00 of the week containing ``dt`` (DST-safe wall clock)."""
    local = dt.astimezone(CHICAGO_TZ)
    monday = local.date() - timedelta(days=local.weekday())
    return datetime(monday.year, monday.month, monday.day, tzinfo=CHICAGO_TZ)


def _p95_rank(n: int) -> int:
    """``ceil(0.95 * n)`` in exact integer arithmetic (at n <= 19 this equals n)."""
    return (G2_PERCENTILE * n + 99) // 100


def _key_label(key: tuple[str, int, str]) -> str:
    repo, pr, head_sha = key
    return f"{repo}#{pr}@{head_sha}"


@dataclass(frozen=True)
class G2Verdict:
    """One stored verdict on one pin, in the shared MS-3.1 review-pass shape.

    ``findings_recorded`` distinguishes an explicit findings array from an absent
    one, and ``no_findings_decision`` is the recorded decision that makes an empty
    array a valid judgement. ``judged_at`` is the verdict timestamp used for
    latency. Pin, seat and oracle validity reuse :class:`ReviewPass` exactly.
    """

    review: ReviewPass
    findings_recorded: bool = False
    no_findings_decision: bool = False
    judged_at: datetime | None = None

    @classmethod
    def from_raw(cls, raw: Any) -> "G2Verdict":
        if isinstance(raw, cls):
            return raw
        data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        findings_value = data.get("findings")
        findings_recorded = isinstance(findings_value, (list, tuple))
        review = ReviewPass.from_raw(
            pass_id=data.get("pass_id"),
            seat=data.get("seat"),
            head_sha=data.get("head_sha"),
            patch_id=data.get("patch_id"),
            base_tree_sha=data.get("base_tree_sha"),
            findings=findings_value if findings_recorded else (),
            external_oracle=data.get("external_oracle"),
            verdict=data.get("verdict"),
        )
        judged_at = _parse_timestamp(
            data.get("judged_at")
            or data.get("judged_at_utc")
            or data.get("verdict_at_utc")
        )
        return cls(
            review=review,
            findings_recorded=findings_recorded,
            no_findings_decision=bool(data.get("no_findings_decision")),
            judged_at=judged_at,
        )

    def valid_on(self, head_sha: str) -> bool:
        """A valid verdict: stored pin tuple, seat, findings decision, oracle."""
        review = self.review
        if not review.head_sha or review.head_sha != head_sha:
            return False
        if not review.patch_id or not review.base_tree_sha:
            return False
        if not review.seat.strip():
            return False
        if not self.findings_recorded:
            return False
        if not review.findings and not self.no_findings_decision:
            return False
        if review.is_consequential() and not review.oracle_passes():
            return False
        return self.judged_at is not None


@dataclass(frozen=True)
class G2Observation:
    """One eligible deep-PR head transition, with any parked interval.

    The clock start is the earlier of the first census observation and the head
    commit committer timestamp, clamped to the evaluation clock (D-04). A head
    change that happened while parked starts at eligible exit; the parked overlap
    after the raw start is excluded and reported.
    """

    repo: str
    pr: int
    head_sha: str
    first_census_observed_at: datetime | None = None
    head_committer_at: datetime | None = None
    parked_from: datetime | None = None
    parked_to: datetime | None = None
    superseded: bool = False
    verdicts: tuple[G2Verdict, ...] = ()

    @classmethod
    def from_raw(cls, **raw: Any) -> "G2Observation":
        return cls(
            repo=str(raw.get("repo") or ""),
            pr=_safe_int(raw.get("pr")),
            head_sha=str(raw.get("head_sha") or ""),
            first_census_observed_at=_parse_timestamp(
                raw.get("first_census_observation_ts_utc")
                or raw.get("first_census_observed_at")
            ),
            head_committer_at=_parse_timestamp(
                raw.get("head_commit_committer_ts_utc") or raw.get("head_committer_at")
            ),
            parked_from=_parse_timestamp(raw.get("parked_from_utc")),
            parked_to=_parse_timestamp(raw.get("parked_to_utc")),
            superseded=bool(raw.get("superseded")),
            verdicts=tuple(
                G2Verdict.from_raw(verdict) for verdict in raw.get("verdicts") or ()
            ),
        )

    def key(self) -> tuple[str, int, str]:
        return (self.repo, self.pr, self.head_sha)

    def start_info(
        self, now: datetime
    ) -> tuple[datetime | None, str, bool, timedelta]:
        """Return ``(start, source, clamped, excluded_parked)`` for this observation.

        ``source`` is ``census`` or ``committer`` (the earlier timestamp, census on
        a tie), ``parked_exit`` when a head change made DURING a parked interval
        starts on eligible exit, ``parked_pending`` when such a head change is
        still parked (no clock yet) and ``none`` when no timestamp exists at all.

        Parking never pauses a clock that already started: the restart and the
        exclusion apply only when the parked interval covers the raw start.
        """
        candidates: list[tuple[datetime, str]] = []
        if self.first_census_observed_at is not None:
            candidates.append((self.first_census_observed_at, "census"))
        if self.head_committer_at is not None:
            candidates.append((self.head_committer_at, "committer"))
        if not candidates:
            return None, "none", False, timedelta(0)
        base, source = min(candidates, key=lambda item: item)
        clamped = base > now
        if clamped:
            base = now
        parked_covers_start = (
            self.parked_from is not None
            and self.parked_from <= base
            and (self.parked_to is None or base <= self.parked_to)
        )
        excluded = timedelta(0)
        if self.parked_from is not None and self.parked_to is None:
            if not parked_covers_start:
                # A started clock is never erased by a later parked interval.
                return base, source, clamped, excluded
            # Still parked: eligible exit has not happened, so no clock yet.
            elapsed = now - self.parked_from if now > self.parked_from else timedelta(0)
            return None, "parked_pending", clamped, elapsed
        if (
            self.parked_from is not None
            and self.parked_to is not None
            and self.parked_to > self.parked_from
        ):
            if self.parked_to > now and base < self.parked_to:
                # The recorded exit is still in the future: as of now, still parked.
                elapsed = now - max(self.parked_from, base)
                if elapsed < timedelta(0):
                    elapsed = timedelta(0)
                if not parked_covers_start:
                    return base, source, clamped, excluded
                return None, "parked_pending", clamped, elapsed
            if self.parked_to > base and parked_covers_start:
                excluded = self.parked_to - max(self.parked_from, base)
                base = self.parked_to
                source = "parked_exit"
        return base, source, clamped, excluded


@dataclass(frozen=True)
class G2Cycle:
    """One review cycle admission; a parked cycle fails its week (D-04).

    ``parked`` means the PR was in a non-admissible parked state while this review
    cycle was admitted: the plan's "tracker-parked PRs consume zero review cycles".
    """

    repo: str
    pr: int
    head_sha: str
    started_at: datetime | None
    parked: bool

    @classmethod
    def from_raw(cls, raw: Any) -> "G2Cycle":
        if isinstance(raw, cls):
            return raw
        data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        return cls(
            repo=str(data.get("repo") or ""),
            pr=_safe_int(data.get("pr")),
            head_sha=str(data.get("head_sha") or ""),
            started_at=_parse_timestamp(
                data.get("started_at_utc") or data.get("started_at")
            ),
            parked=bool(data.get("parked")),
        )

    def key_label(self) -> str:
        return f"{self.repo}#{self.pr}@{self.head_sha}"


def _g2_judge(
    observation: G2Observation, start: datetime | None, now: datetime
) -> tuple[datetime | None, int]:
    """Earliest valid verdict timestamp on this pin, plus the invalid count."""
    valid: list[datetime] = []
    invalid = 0
    for verdict in observation.verdicts:
        judged_at = verdict.judged_at
        if (
            not verdict.valid_on(observation.head_sha)
            or judged_at is None
            or judged_at > now
            or (start is not None and judged_at < start)
        ):
            invalid += 1
            continue
        valid.append(judged_at)
    return (min(valid) if valid else None), invalid


def _empty_g2_report(now_utc: str, reasons: Iterable[str], **fields: Any) -> dict[str, Any]:
    return {
        "ok": False,
        "status": "NOT_EVALUABLE",
        "reasons": tuple(dict.fromkeys(reasons)),
        "checked_at": now_utc,
        "weeks": (),
        "qualifying_weeks": 0,
        "longest_qualifying_streak": 0,
        "two_successive_nonempty_weeks": False,
        "carryover_total": 0,
        **fields,
    }


def evaluate_g2(
    observations: Iterable[Any],
    now_utc: str,
    *,
    cycles: Iterable[Any] = (),
    min_n: int = G2_MIN_WEEK_N,
    threshold_hours: float = G2_P95_MAX_HOURS,
    maturity_hours: float = G2_MATURITY_HOURS,
    required_successive_weeks: int = G2_REQUIRED_SUCCESSIVE_WEEKS,
) -> dict[str, Any]:
    """Decide G-2 over Chicago Monday-Monday cohorts (MS-3.2 / F-10 / D-04).

    Inputs
        ``observations``
            One entry per eligible deep-PR head transition (mappings or
            :class:`G2Observation`): the pin, the first census observation, the
            head commit committer timestamp, an optional parked interval, the
            superseded flag and the stored verdicts on that pin.
        ``now_utc``
            The injected UTC clock: the only source of "now".
        ``cycles``
            Review cycle admissions (mappings or :class:`G2Cycle`), each with its
            start and whether the PR was parked during the cycle.

    Model
        * Week = Chicago Monday-to-Monday, keyed by its Monday date. An observation
          belongs to the week of its start; a parked head change starts on eligible
          exit. No clock ever pauses.
        * Latency = UTC elapsed start -> earliest valid verdict on that pin. A
          verdict is valid with the stored pin tuple, a seat, an explicit findings
          array (empty only with a recorded no-findings decision) and a passing
          oracle where consequential.
        * An observation still unresolved when a later week begins, and unjudged or
          judged over the threshold, carries into it, once per week, deduped by ``(repo, pr, head_sha)``. Superseded observations are reported
          separately and are misses only if unjudged; they never carry.
        * A week is evaluated only after every observation in it is 24h old;
          unfinished at evaluation is infinite latency.
        * Rank = ``ceil(0.95 * n)``; at n <= 19 that is the maximum, disclosed per
          week. A week needs n >= 10 (below that it is nonempty but insufficient,
          not qualifying), 100% valid pins, zero parked cycles and a rank value
          <= 24h. Two successive qualifying weeks pass.

    Output
        Overall ``PASS``/``FAIL``/``NOT_EVALUABLE`` plus per-week n, rank, p95 rank
        value, misses, superseded-unjudged count and carryovers.

    Pure: no filesystem, network, clock or process access.
    """
    now = parse_utc_iso(now_utc)
    reasons: list[str] = []

    for name, value, minimum in (
        ("min_n", min_n, 1),
        ("threshold_hours", threshold_hours, 1),
        ("maturity_hours", maturity_hours, 1),
        ("required_successive_weeks", required_successive_weeks, 1),
    ):
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or value < minimum
        ):
            reasons.append(f"invalid_parameter:{name}={value!r}")
    if reasons:
        return _empty_g2_report(
            now_utc,
            reasons,
            min_n=min_n,
            threshold_hours=threshold_hours,
            maturity_hours=maturity_hours,
            required_successive_weeks=required_successive_weeks,
        )

    # 1. One entry per pin: duplicates of the same head transition are one observation.
    observations_by_key: dict[tuple[str, int, str], G2Observation] = {}
    for raw in observations:
        if isinstance(raw, G2Observation):
            observation = raw
        elif isinstance(raw, Mapping):
            observation = G2Observation.from_raw(**dict(raw))
        else:
            raise TypeError(f"unsupported G2 observation: {raw!r}")
        observations_by_key.setdefault(observation.key(), observation)
    cycle_list = tuple(
        cycle if isinstance(cycle, G2Cycle) else G2Cycle.from_raw(cycle)
        for cycle in cycles
    )

    # 2. Resolve each observation's clock start, judgement and validity once.
    starts: dict[tuple[str, int, str], dict[str, Any]] = {}
    for key, observation in observations_by_key.items():
        start, source, clamped, excluded = observation.start_info(now)
        judged_at, invalid = _g2_judge(observation, start, now)
        starts[key] = {
            "observation": observation,
            "start": start,
            "source": source,
            "clamped": clamped,
            "excluded": excluded,
            "judged_at": judged_at,
            "invalid": invalid,
            "superseded": observation.superseded,
        }

    blocking = False
    for key, info in starts.items():
        label = _key_label(key)
        if info["start"] is None and info["source"] == "none":
            blocking = True
            reasons.append(f"missing_start:{label}")
        elif info["start"] is None:
            reasons.append(f"pending_parked_exit:{label}")
        if info["start"] is None and info["invalid"]:
            blocking = True
            reasons.append(f"invalid_verdict:{label}")
    for cycle in cycle_list:
        if cycle.started_at is not None:
            continue
        if cycle.parked:
            blocking = True
            reasons.append(f"parked_cycle_undated:{cycle.key_label()}")
        else:
            reasons.append(f"cycle_undated:{cycle.key_label()}")

    # 3. Every week from the earliest relevant week to the latest one seen.
    week_set: set[datetime] = {_chicago_week_start(now)}
    for info in starts.values():
        if info["start"] is not None:
            week_set.add(_chicago_week_start(info["start"]))
    for cycle in cycle_list:
        if cycle.started_at is not None:
            week_set.add(_chicago_week_start(cycle.started_at))
    weeks: list[datetime] = []
    cursor, last = min(week_set), max(week_set)
    while cursor <= last:
        weeks.append(cursor)
        cursor += timedelta(days=7)

    # 4. Per-week cohort: this week's new observations plus deduped carryover.
    week_results: list[dict[str, Any]] = []
    threshold_seconds = float(threshold_hours) * 3600
    for week in weeks:
        entries: list[tuple[tuple[str, int, str], dict[str, Any], bool]] = []
        carryovers: list[str] = []
        for key, info in starts.items():
            start = info["start"]
            if start is None:
                continue
            start_week = _chicago_week_start(start)
            if start_week == week:
                carried = False
            elif (
                start_week < week
                # Open when this week began: a late verdict must not erase it.
                and (
                    info["judged_at"] is None
                    or (
                        info["judged_at"] >= week
                        and (info["judged_at"] - start).total_seconds() > threshold_seconds
                    )
                )
                and not info["superseded"]
            ):
                carried = True
            else:
                continue
            if carried:
                carryovers.append(_key_label(key))
            entries.append((key, info, carried))
        entries.sort(key=lambda entry: _key_label(entry[0]))

        latencies: list[float] = []
        misses = 0
        superseded_count = 0
        superseded_unjudged = 0
        invalid_verdicts = 0
        excluded_seconds = 0.0
        mature = True
        observation_rows: list[dict[str, Any]] = []
        week_reasons: list[str] = []
        for key, info, carried in entries:
            label = _key_label(key)
            start = info["start"]
            judged_at = info["judged_at"]
            latency = (
                (judged_at - start).total_seconds()
                if judged_at is not None
                else float("inf")
            )
            latencies.append(latency)
            miss = judged_at is None
            if miss:
                misses += 1
            if info["superseded"]:
                superseded_count += 1
                if miss:
                    superseded_unjudged += 1
            if info["invalid"]:
                invalid_verdicts += info["invalid"]
                week_reasons.append(f"invalid_verdict:{label}")
            excluded_seconds += info["excluded"].total_seconds()
            if now < start + timedelta(hours=maturity_hours):
                mature = False
                week_reasons.append(f"immature_observation:{label}")
            observation_rows.append(
                {
                    "key": label,
                    "start_utc": _iso_utc(start),
                    "start_source": info["source"],
                    "clamped_to_now": info["clamped"],
                    "carried": carried,
                    "latency_seconds": None if miss else latency,
                    "miss": miss,
                    "superseded": info["superseded"],
                }
            )

        n = len(latencies)
        rank = _p95_rank(n) if n else 0
        rank_is_max = n > 0 and rank == n
        ordered = sorted(latencies)
        p95 = ordered[rank - 1] if n else None
        p95_infinite = p95 is not None and p95 == float("inf")
        p95_within = None if p95 is None else p95 <= threshold_seconds

        week_cycles = [
            cycle
            for cycle in cycle_list
            if cycle.started_at is not None
            and _chicago_week_start(cycle.started_at) == week
        ]
        parked_cycles = [cycle for cycle in week_cycles if cycle.parked]
        for cycle in parked_cycles:
            week_reasons.append(f"parked_cycle:{cycle.key_label()}")

        if parked_cycles or invalid_verdicts:
            status = "FAIL"
        elif n == 0:
            status = "EMPTY"
        elif not mature:
            status = "IMMATURE"
        elif n < min_n:
            status = "INSUFFICIENT"
            week_reasons.append(f"insufficient_n:{n}<{min_n}")
        elif p95_infinite or not p95_within:
            status = "FAIL"
            if p95_infinite:
                week_reasons.append(f"p95_infinite:rank={rank}/{n}")
            else:
                week_reasons.append(
                    f"p95_exceeds_threshold:{p95:g}s>{threshold_seconds:g}s"
                )
        else:
            status = "QUALIFYING"
        if rank_is_max:
            week_reasons.append(f"rank_equals_max:n={n}")

        week_results.append(
            {
                "week": week.astimezone(CHICAGO_TZ).date().isoformat(),
                "week_start_utc": _iso_utc(week),
                "week_end_utc": _iso_utc(week + timedelta(days=7)),
                "n": n,
                "rank": rank,
                "rank_is_max": rank_is_max,
                "p95_rank_seconds": (
                    None if p95 is None or p95_infinite else p95
                ),
                "p95_infinite": bool(p95_infinite),
                "p95_within_threshold": p95_within,
                "misses": misses,
                "superseded": superseded_count,
                "superseded_unjudged": superseded_unjudged,
                "carryovers": tuple(sorted(carryovers)),
                "invalid_verdicts": invalid_verdicts,
                "parked_cycles": len(parked_cycles),
                "excluded_parked_seconds": excluded_seconds,
                "mature": mature,
                "observations": tuple(observation_rows),
                "status": status,
                "reasons": tuple(dict.fromkeys(week_reasons)),
            }
        )

    # 5. Overall verdict: any failed week fails; otherwise two successive
    #    qualifying weeks pass; anything less is not evaluable yet.
    longest = 0
    run = 0
    for entry in week_results:
        if entry["status"] == "QUALIFYING":
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    failed_weeks = [entry["week"] for entry in week_results if entry["status"] == "FAIL"]
    reasons.extend(f"week_failed:{week}" for week in failed_weeks)
    if failed_weeks:
        status = "FAIL"
    elif blocking:
        status = "NOT_EVALUABLE"
    elif longest >= required_successive_weeks:
        status = "PASS"
    else:
        status = "NOT_EVALUABLE"
        reasons.append(
            f"insufficient_successive_qualifying_weeks:"
            f"{longest}<{required_successive_weeks}"
        )

    return {
        "ok": status == "PASS",
        "status": status,
        "reasons": tuple(dict.fromkeys(reasons)),
        "checked_at": now_utc,
        "weeks": tuple(week_results),
        "qualifying_weeks": sum(
            1 for entry in week_results if entry["status"] == "QUALIFYING"
        ),
        "longest_qualifying_streak": longest,
        "two_successive_nonempty_weeks": longest >= required_successive_weeks,
        "required_successive_weeks": required_successive_weeks,
        "min_n": min_n,
        "threshold_hours": threshold_hours,
        "maturity_hours": maturity_hours,
        "carryover_total": sum(len(entry["carryovers"]) for entry in week_results),
    }
