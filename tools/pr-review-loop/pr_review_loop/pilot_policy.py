"""Pure G-4 pilot decisions: reservations, dispositions and retractions.

MS-3.4 / F-09 / D-09. This module never touches the filesystem, the network or a
process. Callers freeze their evidence and inject the UTC clock; every decision is
a deterministic function of those inputs only.

The pilot posts at most one non-gating issue comment per finding, only with
per-finding owner authorization, under a global cap of ten distinct findings.
Ambiguous sends count against the cap. This module decides only: it reserves
tickets and reads dispositions and retractions. It has no approve, request-changes
or merge concept, and it offers no path that could approve or land a change.

Concurrency
    :func:`decide_reservation` is pure over an ordered reservation snapshot, so
    two executors deciding from the same snapshot may both be told ``RESERVE``
    for different findings. Appending a ticket MUST be serialized by the executor
    (single-writer ledger, e.g. ``flock(2)`` + ``fsync``).
    :func:`apply_reservation` re-checks the cap against the current list at
    append time, so a stale concurrent decision can never admit an eleventh
    finding.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from pr_review_loop.canonical import parse_utc_iso

#: Global cap on distinct findings reserved in the pilot (D-09).
G4_PILOT_CAP = 10
#: Explicit dispositions needed for a pilot precision verdict while unlifted (D-09).
G4_PRECISION_SAMPLE = 10
#: Explicit dispositions needed after a separate cap-lift ruling (D-09).
G4_PRECISION_SAMPLE_LIFTED = 20
#: Minimum accepted share of the evaluated sample (plan §9 G-4).
G4_PRECISION_MIN = 0.9
#: Days without a maintainer disposition before a finding matures to NO_RESPONSE.
G4_NO_RESPONSE_DAYS = 30
#: Trailing disputed-share window and threshold (plan §7.3 / §9 G-4).
G4_DISPUTED_WINDOW_DAYS = 30
G4_DISPUTED_MAX_SHARE = 0.10
#: Minimum posted sample before the disputed share can pause publication.
G4_DISPUTED_MIN_SAMPLE = 10

RESERVATION_FINAL = "FINAL"
RESERVATION_AMBIGUOUS = "AMBIGUOUS"

DISPOSITION_ACCEPTED = "ACCEPTED"
DISPOSITION_DISPUTED = "DISPUTED"
DISPOSITION_PENDING = "PENDING"
DISPOSITION_NO_RESPONSE = "NO_RESPONSE"

_DISPOSITION_ALIASES = {
    "ACCEPTED": DISPOSITION_ACCEPTED,
    "ACCEPT": DISPOSITION_ACCEPTED,
    "DISPUTED": DISPOSITION_DISPUTED,
    "REJECTED": DISPOSITION_DISPUTED,
    "DECLINED": DISPOSITION_DISPUTED,
    "PENDING": DISPOSITION_PENDING,
    "UNRESOLVED": DISPOSITION_PENDING,
    "OPEN": DISPOSITION_PENDING,
    "NO_RESPONSE": DISPOSITION_NO_RESPONSE,
    "NO-RESPONSE": DISPOSITION_NO_RESPONSE,
    "NORESPONSE": DISPOSITION_NO_RESPONSE,
}


def _timestamp(value: Any) -> datetime | None:
    """Parse a caller timestamp to aware UTC, or None; never reads a clock."""
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if not isinstance(value, str) or not value:
        return None
    try:
        return parse_utc_iso(value)
    except (TypeError, ValueError):
        return None


def _iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _strict_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


@dataclass(frozen=True)
class OwnerAuthorization:
    """Per-finding owner authorization evidence (D-09).

    ``authorized`` is True only for the literal boolean True: a truthy string
    such as ``"false"`` or ``"no"`` is never a grant. A present but unparseable
    ``authorized_at`` is recorded as malformed and refused, never treated as
    absent.
    """

    finding_id: str
    authorized: bool = False
    evidence: str = ""
    authorized_at: datetime | None = None
    authorized_at_malformed: bool = False

    @classmethod
    def from_raw(cls, raw: Any) -> "OwnerAuthorization":
        if isinstance(raw, cls):
            return raw
        data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        raw_at = data.get("authorized_at_utc")
        if raw_at is None:
            raw_at = data.get("authorized_at")
        if raw_at is None or raw_at == "":
            authorized_at: datetime | None = None
            authorized_at_malformed = False
        else:
            authorized_at = _timestamp(raw_at)
            authorized_at_malformed = authorized_at is None
        return cls(
            finding_id=str(data.get("finding_id") or "").strip(),
            authorized=data.get("authorized") is True,
            evidence=str(
                data.get("evidence")
                or data.get("authorization_id")
                or data.get("authorized_by")
                or ""
            ).strip(),
            authorized_at=authorized_at,
            authorized_at_malformed=authorized_at_malformed,
        )


@dataclass(frozen=True)
class PilotReservation:
    """One reserved slot: a finding identity, its ticket and its send state.

    ``state`` is ``FINAL`` for a confirmed send or ``AMBIGUOUS`` for a send that
    may have happened but was not confirmed. Both consume one distinct slot: an
    ambiguous send is never free.
    """

    ticket_id: str
    finding_id: str
    state: str = RESERVATION_FINAL
    seq: int = 0
    reserved_at: datetime | None = None

    @classmethod
    def from_raw(cls, raw: Any) -> "PilotReservation":
        if isinstance(raw, cls):
            return raw
        data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        state = (
            str(data.get("state") or data.get("send_state") or RESERVATION_FINAL)
            .strip()
            .upper()
        )
        seq = _strict_int(data.get("seq"))
        return cls(
            ticket_id=str(data.get("ticket_id") or "").strip(),
            finding_id=str(data.get("finding_id") or "").strip(),
            state=state or RESERVATION_FINAL,
            seq=seq if seq is not None else 0,
            reserved_at=_timestamp(
                data.get("reserved_at_utc") or data.get("reserved_at")
            ),
        )

    def identity(self, position: int) -> str:
        """Distinct-finding identity; a malformed row still occupies a slot."""
        return self.finding_id or self.ticket_id or f"anonymous-{position}"

    def is_ambiguous(self) -> bool:
        return self.state == RESERVATION_AMBIGUOUS


def _normalize_reservations(
    reservations: Iterable[Any],
) -> tuple[PilotReservation, ...]:
    rows = []
    for raw in reservations:
        if isinstance(raw, PilotReservation):
            rows.append(raw)
        elif isinstance(raw, Mapping):
            rows.append(PilotReservation.from_raw(raw))
        else:
            raise TypeError(f"unsupported G-4 reservation: {raw!r}")
    return tuple(rows)


def _reservation_summary(
    reservations: tuple[PilotReservation, ...],
) -> dict[str, int]:
    identities = {
        reservation.identity(position)
        for position, reservation in enumerate(reservations)
    }
    ambiguous = {
        reservation.identity(position)
        for position, reservation in enumerate(reservations)
        if reservation.is_ambiguous()
    }
    return {
        "distinct_reserved": len(identities),
        "ambiguous_reserved": len(ambiguous),
    }


def _cap_problem(cap: Any) -> str | None:
    """Refusal reason for an invalid or above-pilot cap, else None."""
    if not isinstance(cap, int) or isinstance(cap, bool) or cap <= 0:
        return f"invalid_cap:{cap!r}"
    if cap > G4_PILOT_CAP:
        return f"cap_exceeds_pilot_cap:{cap}"
    return None


def decide_reservation(
    finding_id: Any,
    authorization: Any,
    reservations: Iterable[Any] = (),
    *,
    now_utc: str,
    cap: int = G4_PILOT_CAP,
) -> dict[str, Any]:
    """Decide whether one finding may reserve a pilot slot (D-09).

    RESERVE requires: a finding identity, per-finding owner authorization with
    recorded evidence dated no later than ``now_utc``, no existing reservation
    for the same identity, and fewer than ``cap`` distinct reserved findings.
    Ambiguous sends already reserved count like final ones. ``cap`` may not
    exceed :data:`G4_PILOT_CAP`: the pilot ceiling is not raisable by a caller.

    The returned ticket is a proposal for the executor's serialized append; see
    :func:`apply_reservation`. Pure: no filesystem, network, clock or process.
    """
    now = parse_utc_iso(now_utc)
    finding = str(finding_id or "").strip()
    entries = _normalize_reservations(reservations)
    summary = _reservation_summary(entries)
    reasons: list[str] = []

    cap_problem = _cap_problem(cap)
    cap_ok = cap_problem is None
    if cap_problem:
        reasons.append(cap_problem)
    if not finding:
        reasons.append("missing_finding_identity")

    auth: OwnerAuthorization | None = None
    if authorization is None:
        reasons.append("missing_owner_authorization")
    else:
        auth = OwnerAuthorization.from_raw(authorization)
        if not auth.authorized:
            reasons.append("owner_authorization_not_granted")
        if not auth.finding_id:
            reasons.append("authorization_finding_missing")
        elif finding and auth.finding_id != finding:
            reasons.append(
                f"authorization_finding_mismatch:{auth.finding_id}!={finding}"
            )
        if not auth.evidence:
            reasons.append("authorization_evidence_missing")
        if auth.authorized_at_malformed:
            reasons.append("authorization_timestamp_malformed")
        if auth.authorized_at is not None and auth.authorized_at > now:
            reasons.append("authorization_from_future")

    if finding and any(
        reservation.identity(position) == finding
        for position, reservation in enumerate(entries)
    ):
        reasons.append(f"already_reserved:{finding}")

    if cap_ok and summary["distinct_reserved"] >= cap:
        reasons.append(f"cap_reached:{summary['distinct_reserved']}/{cap}")

    decision = "RESERVE" if not reasons else "REFUSE"
    ticket: dict[str, Any] | None = None
    if decision == "RESERVE":
        ticket = {
            "ticket_id": f"G4-{finding}",
            "finding_id": finding,
            "state": RESERVATION_FINAL,
            "seq": len(entries) + 1,
            "reserved_at": now_utc,
            "authorized": auth.authorized if auth is not None else False,
            "authorization_finding_id": auth.finding_id if auth is not None else "",
            "authorization_evidence": auth.evidence if auth is not None else "",
            "authorized_at_utc": (
                _iso_utc(auth.authorized_at)
                if auth is not None and auth.authorized_at is not None
                else None
            ),
        }
    return {
        "ok": decision == "RESERVE",
        "decision": decision,
        "finding_id": finding,
        "reasons": tuple(dict.fromkeys(reasons)),
        "cap": cap if cap_ok else None,
        "distinct_reserved": summary["distinct_reserved"],
        "ambiguous_reserved": summary["ambiguous_reserved"],
        "reserved_remaining": (
            max(0, cap - summary["distinct_reserved"]) if cap_ok else 0
        ),
        "ticket": ticket,
        "decided_at": now_utc,
    }


def apply_reservation(
    reservations: Iterable[Any],
    decision: Mapping[str, Any],
    *,
    cap: int = G4_PILOT_CAP,
    now_utc: str | None = None,
) -> dict[str, Any]:
    """Serialized single-writer append of a RESERVE ticket.

    The executor must hold its reservation ledger lock while calling this and
    persisting the result. A RESERVE label is never trusted on its own: the
    ticket's authorization claims are re-verified (literal True, same finding,
    not future-dated against ``now_utc`` or, if omitted, the ticket's
    ``reserved_at``). The cap is re-checked against the current list. Returns
    the unchanged tuple with ``applied=False`` and named reasons otherwise --
    so applying two decisions made from one stale snapshot can never exceed the
    cap. Pure.
    """
    entries = _normalize_reservations(reservations)
    summary = _reservation_summary(entries)
    ticket = decision.get("ticket") if isinstance(decision, Mapping) else None
    if (
        not isinstance(decision, Mapping)
        or decision.get("decision") != "RESERVE"
        or not isinstance(ticket, Mapping)
    ):
        return {
            "applied": False,
            "reservations": entries,
            "reasons": ("decision_not_reserve",),
        }

    finding = str(ticket.get("finding_id") or "").strip()
    reasons: list[str] = []
    if not finding:
        reasons.append("missing_finding_identity")
    if ticket.get("authorized") is not True:
        reasons.append("ticket_authorization_not_granted")
    ticket_finding = str(ticket.get("authorization_finding_id") or "").strip()
    if not ticket_finding:
        reasons.append("ticket_authorization_finding_missing")
    elif finding and ticket_finding != finding:
        reasons.append(
            f"ticket_authorization_finding_mismatch:{ticket_finding}!={finding}"
        )
    raw_authorized_at = ticket.get("authorized_at_utc")
    if raw_authorized_at is not None and raw_authorized_at != "":
        authorized_at = _timestamp(raw_authorized_at)
        if authorized_at is None:
            reasons.append("ticket_authorization_timestamp_malformed")
        else:
            reference = (
                _timestamp(now_utc)
                if now_utc is not None
                else _timestamp(ticket.get("reserved_at"))
            )
            if reference is None:
                reasons.append("ticket_authorization_time_unverifiable")
            elif authorized_at > reference:
                reasons.append("ticket_authorization_from_future")
    if finding and any(
        reservation.identity(position) == finding
        for position, reservation in enumerate(entries)
    ):
        reasons.append(f"already_reserved:{finding}")
    cap_problem = _cap_problem(cap)
    if cap_problem:
        reasons.append(cap_problem)
    elif summary["distinct_reserved"] >= cap:
        reasons.append(f"cap_reached:{summary['distinct_reserved']}/{cap}")
    if reasons:
        return {
            "applied": False,
            "reservations": entries,
            "reasons": tuple(dict.fromkeys(reasons)),
        }

    appended = PilotReservation(
        ticket_id=str(ticket.get("ticket_id") or f"G4-{finding}"),
        finding_id=finding,
        state=str(ticket.get("state") or RESERVATION_FINAL),
        seq=len(entries) + 1,
        reserved_at=_timestamp(ticket.get("reserved_at")),
    )
    return {
        "applied": True,
        "reservations": (*entries, appended),
        "reasons": (),
    }


@dataclass(frozen=True)
class FindingDisposition:
    """One tracked finding's disposition state, timestamps and retraction mark.

    ``retracted`` is True only for the literal boolean True; any other non-null
    value is malformed (``retracted_malformed``) and blocks evaluation.
    """

    finding_id: str
    state: str
    posted_at: datetime | None = None
    disposition_at: datetime | None = None
    retracted: bool = False
    retracted_malformed: bool = False

    @classmethod
    def from_raw(cls, raw: Any) -> "FindingDisposition":
        if isinstance(raw, cls):
            return raw
        data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        raw_state = (
            str(data.get("disposition") or data.get("state") or data.get("status") or "")
            .strip()
            .upper()
        )
        raw_retracted = data.get("retracted")
        return cls(
            finding_id=str(data.get("finding_id") or "").strip(),
            state=_DISPOSITION_ALIASES.get(raw_state, raw_state or DISPOSITION_PENDING),
            posted_at=_timestamp(data.get("posted_at_utc") or data.get("posted_at")),
            disposition_at=_timestamp(
                data.get("disposition_at_utc")
                or data.get("disposition_at")
                or data.get("responded_at_utc")
                or data.get("responded_at")
            ),
            retracted=raw_retracted is True,
            retracted_malformed=(
                raw_retracted is not None and not isinstance(raw_retracted, bool)
            ),
        )


def evaluate_pilot_dispositions(
    dispositions: Iterable[Any],
    now_utc: str,
    *,
    cap_lifted: bool = False,
    min_accepted_ratio: float = G4_PRECISION_MIN,
) -> dict[str, Any]:
    """Evaluate pilot precision from maintainer dispositions (D-09).

    * A finding without a maintainer disposition matures to ``NO_RESPONSE`` once
      it is ``G4_NO_RESPONSE_DAYS`` old. An explicit ``NO_RESPONSE`` label is
      evidence of silence, not an instant exclusion, so it follows the same
      posted-age rule. Non-responses are excluded from the precision numerator
      and denominator and reported as a non-response rate; they are never
      acceptance.
    * Retracted findings are excluded from precision entirely; retraction
      pressure is measured by the disputed share of the trailing window in
      :func:`evaluate_pilot_retractions`, never by counting a retracted row.
    * The sample is the latest ``10`` explicit dispositions (``20`` only when the
      separate cap-lift ruling sets ``cap_lifted``). Fewer explicit dispositions
      than the sample is ``NOT_EVALUABLE``: Stage 4 stays held.
    * Any unresolved finding (pending and not mature, undated, future-dated or an
      unknown state) blocks evaluation as ``WAITING_FOR_DISPOSITIONS``; it is not
      a failure.
    * ``PASS`` requires at least ``min_accepted_ratio`` of the sample accepted.

    Pure: the injected clock is the only source of "now".
    """
    now = parse_utc_iso(now_utc)
    rows = tuple(
        row if isinstance(row, FindingDisposition) else FindingDisposition.from_raw(row)
        for row in dispositions
    )
    reasons: list[str] = []
    # A cap lift is a ruling: only an explicit True lifts the pilot sample.
    lifted = cap_lifted is True
    if (
        isinstance(min_accepted_ratio, bool)
        or not isinstance(min_accepted_ratio, (int, float))
        or not 0 <= min_accepted_ratio <= 1
    ):
        return {
            "ok": False,
            "status": "NOT_EVALUABLE",
            "reasons": (f"invalid_parameter:min_accepted_ratio={min_accepted_ratio!r}",),
            "checked_at": now_utc,
            "cap_lifted": lifted,
            "sample_size": G4_PRECISION_SAMPLE_LIFTED if lifted else G4_PRECISION_SAMPLE,
            "evaluated_n": 0,
            "explicit_total": 0,
            "accepted": 0,
            "disputed": 0,
            "precision": None,
            "min_accepted_ratio": min_accepted_ratio,
            "no_response": 0,
            "non_response_rate": None,
            "pending": 0,
            "retracted_excluded": 0,
            "sample_ids": (),
        }

    sample_size = G4_PRECISION_SAMPLE_LIFTED if lifted else G4_PRECISION_SAMPLE
    explicit: list[tuple[datetime, str, FindingDisposition]] = []
    no_response: list[str] = []
    pending: list[str] = []
    retracted: list[str] = []
    blocking: list[str] = []
    seen: set[str] = set()
    for position, row in enumerate(rows):
        finding = row.finding_id or f"anonymous-{position}"
        if finding in seen:
            blocking.append(f"duplicate_finding:{finding}")
            continue
        seen.add(finding)
        if row.retracted:
            retracted.append(finding)
            continue
        if row.retracted_malformed:
            blocking.append(f"malformed_retracted:{finding}")
            pending.append(finding)
            continue
        if row.state in (DISPOSITION_ACCEPTED, DISPOSITION_DISPUTED):
            if row.disposition_at is None:
                blocking.append(f"undated_disposition:{finding}")
                pending.append(finding)
            elif row.disposition_at > now:
                blocking.append(f"future_disposition:{finding}")
                pending.append(finding)
            else:
                explicit.append((row.disposition_at, finding, row))
        elif row.state in (DISPOSITION_NO_RESPONSE, DISPOSITION_PENDING):
            # An explicit NO_RESPONSE is evidence of silence: maturity is decided
            # by the posted age exactly like a pending row, never by the label.
            explicit_silence = row.state == DISPOSITION_NO_RESPONSE
            if row.posted_at is None:
                blocking.append(
                    f"early_no_response:{finding}"
                    if explicit_silence
                    else f"missing_posted_at:{finding}"
                )
                pending.append(finding)
            elif row.posted_at > now:
                blocking.append(
                    f"early_no_response:{finding}"
                    if explicit_silence
                    else f"future_posted_at:{finding}"
                )
                pending.append(finding)
            elif now - row.posted_at >= timedelta(days=G4_NO_RESPONSE_DAYS):
                no_response.append(finding)
            else:
                blocking.append(
                    f"early_no_response:{finding}"
                    if explicit_silence
                    else f"awaiting_disposition:{finding}"
                )
                pending.append(finding)
        else:
            blocking.append(f"unknown_disposition:{finding}:{row.state}")
            pending.append(finding)

    explicit.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    sample = explicit[:sample_size]
    accepted = sum(
        1 for _, _, row in sample if row.state == DISPOSITION_ACCEPTED
    )
    evaluated_n = len(sample)
    precision = accepted / evaluated_n if evaluated_n else None
    resolved = len(explicit) + len(no_response)
    non_response_rate = len(no_response) / resolved if resolved else None

    reasons.extend(blocking)
    if blocking:
        status = "WAITING_FOR_DISPOSITIONS"
    elif len(explicit) < sample_size:
        status = "NOT_EVALUABLE"
        reasons.append(
            f"insufficient_explicit_dispositions:{len(explicit)}<{sample_size}"
        )
    elif precision is not None and precision >= min_accepted_ratio:
        status = "PASS"
    else:
        status = "FAIL"
        reasons.append(
            f"precision_below_minimum:{precision:.3f}<{min_accepted_ratio}"
        )

    if len(explicit) >= G4_PRECISION_SAMPLE_LIFTED and not lifted:
        reasons.append("cap_lift_ruling_required_for_n20")

    return {
        "ok": status == "PASS",
        "status": status,
        "reasons": tuple(dict.fromkeys(reasons)),
        "checked_at": now_utc,
        "cap_lifted": lifted,
        "sample_size": sample_size,
        "evaluated_n": evaluated_n,
        "explicit_total": len(explicit),
        "accepted": accepted,
        "disputed": evaluated_n - accepted,
        "precision": precision,
        "min_accepted_ratio": min_accepted_ratio,
        "no_response": len(no_response),
        "non_response_rate": non_response_rate,
        "pending": len(pending),
        "retracted_excluded": len(retracted),
        "sample_ids": tuple(finding for _, finding, _ in sample),
    }


@dataclass(frozen=True)
class PostedFinding:
    """One posted pilot finding: when it was posted and whether it was retracted."""

    finding_id: str
    posted_at: datetime | None = None
    retracted_at: datetime | None = None

    @classmethod
    def from_raw(cls, raw: Any) -> "PostedFinding":
        if isinstance(raw, cls):
            return raw
        data: Mapping[str, Any] = raw if isinstance(raw, Mapping) else {}
        return cls(
            finding_id=str(data.get("finding_id") or "").strip(),
            posted_at=_timestamp(data.get("posted_at_utc") or data.get("posted_at")),
            retracted_at=_timestamp(
                data.get("retracted_at_utc") or data.get("retracted_at")
            ),
        )


def evaluate_pilot_retractions(
    posted_findings: Iterable[Any],
    now_utc: str,
    *,
    min_sample: int = G4_DISPUTED_MIN_SAMPLE,
    max_share: float = G4_DISPUTED_MAX_SHARE,
    window_days: int = G4_DISPUTED_WINDOW_DAYS,
) -> dict[str, Any]:
    """Evaluate the trailing-window disputed share and the retraction alert (D-09).

    Every retraction event is returned with ``alert=True`` immediately, whatever
    the sample size. The disputed share is retracted findings among findings
    posted in the trailing ``window_days``, each finding counted once however
    many records name it: once at least ``min_sample`` findings
    were posted in the window, a share strictly above ``max_share`` decides
    ``PAUSE`` in the same call. Below the sample (or without retractions) the
    decision is alert-only or clear. Pure: the injected clock is the only "now".
    """
    now = parse_utc_iso(now_utc)
    problems: list[str] = []
    if not (
        isinstance(min_sample, int)
        and not isinstance(min_sample, bool)
        and min_sample >= 1
    ):
        problems.append(f"invalid_parameter:min_sample={min_sample!r}")
    if (
        isinstance(max_share, bool)
        or not isinstance(max_share, (int, float))
        or not 0 <= max_share <= 1
    ):
        problems.append(f"invalid_parameter:max_share={max_share!r}")
    if not (
        isinstance(window_days, int)
        and not isinstance(window_days, bool)
        and window_days >= 1
    ):
        problems.append(f"invalid_parameter:window_days={window_days!r}")
    if problems:
        # A malformed pause threshold can never silently disable the pause rule,
        # and it always raises the alert rather than passing as a quiet pause.
        return {
            "ok": False,
            "decision": "PAUSE",
            "alert": True,
            "reasons": tuple(problems),
            "checked_at": now_utc,
            "window_days": window_days,
            "window_start": None,
            "posted_in_window": 0,
            "retracted_in_window": 0,
            "disputed_share": None,
            "max_share": max_share,
            "min_sample": min_sample,
            "events": (),
        }
    window_start = now - timedelta(days=window_days)
    rows = tuple(
        row if isinstance(row, PostedFinding) else PostedFinding.from_raw(row)
        for row in posted_findings
    )
    reasons: list[str] = []
    events: list[dict[str, Any]] = []
    # Counted per finding, not per record: repeats must not dilute the share.
    in_window: set[str] = set()
    retracted: set[str] = set()
    for position, row in enumerate(rows):
        finding = row.finding_id or f"anonymous-{position}"
        posted_in_window = (
            row.posted_at is not None and window_start <= row.posted_at <= now
        )
        if row.retracted_at is not None:
            events.append(
                {
                    "finding_id": finding,
                    "retracted_at": _iso_utc(row.retracted_at),
                    "in_window": posted_in_window,
                    "alert": True,
                }
            )
            if row.retracted_at > now:
                reasons.append(f"future_retraction:{finding}")
            else:
                retracted.add(finding)
        if row.posted_at is None:
            reasons.append(f"undated_posted:{finding}")
            continue
        if row.posted_at > now:
            reasons.append(f"future_posted:{finding}")
            continue
        if posted_in_window:
            in_window.add(finding)

    posted_count = len(in_window)
    retracted_count = len(in_window & retracted)
    share = retracted_count / posted_count if posted_count else None
    breach = (
        posted_count >= min_sample
        and share is not None
        and share > max_share
    )
    if breach:
        reasons.append(
            f"disputed_share_exceeded:{retracted_count}/{posted_count}>{max_share}"
        )
    elif events:
        reasons.append("retraction_alert_only")
        if posted_count < min_sample:
            reasons.append(f"below_min_sample:{posted_count}<{min_sample}")

    decision = "PAUSE" if breach else ("ALERT_ONLY" if events else "CLEAR")
    return {
        "ok": not breach,
        "decision": decision,
        "alert": bool(events),
        "reasons": tuple(dict.fromkeys(reasons)),
        "checked_at": now_utc,
        "window_days": window_days,
        "window_start": _iso_utc(window_start),
        "posted_in_window": posted_count,
        "retracted_in_window": retracted_count,
        "disputed_share": share,
        "max_share": max_share,
        "min_sample": min_sample,
        "events": tuple(events),
    }


def decide_pilot(
    *,
    reservations: Iterable[Any] = (),
    dispositions: Iterable[Any] = (),
    posted_findings: Iterable[Any] = (),
    now_utc: str,
    cap_lifted: bool = False,
    cap: int = G4_PILOT_CAP,
) -> dict[str, Any]:
    """Overall pilot decision: ``CONTINUE``, ``PAUSE`` or ``STOP_AWAITING_OWNER``.

    * ``PAUSE`` on any breach: the trailing disputed share above threshold at
      sample, or precision below the minimum at the pilot sample.
    * ``STOP_AWAITING_OWNER`` when the pilot sample has been evaluated and passes:
      the next step (cap lift or pilot outcome) is an owner ruling.
    * ``CONTINUE`` while the pilot is still accumulating evidence, including
      while dispositions are pending or the evaluation is not yet possible.

    ``ok`` is True only for ``CONTINUE``. Missing maintainer responses can never
    raise precision: they are excluded by :func:`evaluate_pilot_dispositions`.
    Pure: no filesystem, network, clock or process access.
    """
    entries = _normalize_reservations(reservations)
    summary = _reservation_summary(entries)
    disposition = evaluate_pilot_dispositions(
        dispositions, now_utc, cap_lifted=cap_lifted
    )
    retraction = evaluate_pilot_retractions(posted_findings, now_utc)
    reasons: list[str] = []
    if retraction["decision"] == "PAUSE":
        decision = "PAUSE"
        reasons.extend(
            f"retraction:{reason}" for reason in retraction["reasons"]
        )
    elif disposition["status"] == "FAIL":
        decision = "PAUSE"
        reasons.extend(
            f"disposition:{reason}" for reason in disposition["reasons"]
        )
    elif disposition["status"] == "PASS":
        decision = "STOP_AWAITING_OWNER"
        reasons.append("pilot_evaluation_complete:owner_ruling_required")
    else:
        decision = "CONTINUE"
        reasons.append(f"pilot_in_progress:{disposition['status']}")

    cap_ok = _cap_problem(cap) is None
    return {
        "ok": decision == "CONTINUE",
        "decision": decision,
        "reasons": tuple(dict.fromkeys(reasons)),
        "checked_at": now_utc,
        "cap": cap if cap_ok else None,
        "distinct_reserved": summary["distinct_reserved"],
        "ambiguous_reserved": summary["ambiguous_reserved"],
        "reserved_remaining": (
            max(0, cap - summary["distinct_reserved"]) if cap_ok else 0
        ),
        "alert": retraction["alert"],
        "disposition": disposition,
        "retraction": retraction,
    }
