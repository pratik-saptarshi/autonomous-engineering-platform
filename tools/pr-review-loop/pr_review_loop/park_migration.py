"""Tracker-only park migration before Stage 4 (MS-3.3 / F-08 / plan §6.1).

Stages 2-3 arm ``AWAITING_AUTHOR`` on the programme's own judged tracker record;
Stage 4 onward arms only on a posted review. Before Stage 4 can run, every park that
was armed on a tracker verdict alone is inventoried and moved, exactly once per
``(migration_id, pin)``, to the revalidation queue. Posted parks, owner holds and
quarantines are preserved untouched, and ambiguous provenance is escalated instead.

This module splits into two halves:

* :func:`plan_migration` is pure: rows, frozen publication evidence and an injected
  clock in, an immutable :class:`MigrationPlan` out. It performs no I/O and reads no
  clock of its own.
* :func:`apply_migration` executes a plan only through injected per-PR lock,
  row-save and ledger-append callables, so it owns no storage and no lock itself.

No Stage-4 publication or scheduler wiring lives here.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from datetime import datetime
from types import MappingProxyType
from typing import Any

from pr_review_loop.canonical import parse_utc_iso
from pr_review_loop.storage import PRLockBusyError

# --- Classifications -------------------------------------------------------

#: Tracker-only arming: a judged record at the pin and no posted review for it.
CONFIRMED_UNPUBLISHED = "CONFIRMED_UNPUBLISHED"
#: A posted review exists for the pin: Stage 4 provenance, preserved as is.
POSTED_PARK = "POSTED_PARK"
#: ``AWAITING_OWNER``: an owner hold, always preserved.
OWNER_HOLD = "OWNER_HOLD"
#: ``QUARANTINED``: always preserved.
QUARANTINED = "QUARANTINED"
#: Missing or contradictory provenance: a human decides, nothing moves.
AMBIGUOUS_PROVENANCE = "AMBIGUOUS_PROVENANCE"
#: This ``(migration_id, pin)`` was already migrated: replay is inert.
ALREADY_MIGRATED = "ALREADY_MIGRATED"

# --- Actions ---------------------------------------------------------------

#: Queue for revalidation at the current head (the only mutating action).
MOVE_TO_REVALIDATION = "MOVE_TO_REVALIDATION"
#: Leave the row byte-for-byte unchanged.
PRESERVE = "PRESERVE"
# --- Plan-only dispositions, recorded on ambiguous or already-migrated rows ---
#: Escalate to the owner with no mutation.
OWNER_REVIEW = "OWNER_REVIEW"
#: Nothing to do: already migrated.
NO_ACTION = "NO_ACTION"

# --- Executor skip reasons -------------------------------------------------
LOCK_UNAVAILABLE = "LOCK_UNAVAILABLE"
ROW_CHANGED = "ROW_CHANGED"
SAVE_FAILED = "SAVE_FAILED"
EVENT_APPEND_FAILED = "EVENT_APPEND_FAILED"

#: Owner holds are never migrated, whatever the provenance looks like.
PRESERVED_LOOP_STATES = {
    "AWAITING_OWNER": OWNER_HOLD,
    "QUARANTINED": QUARANTINED,
}

#: Loop state the revalidation queue marker uses (an existing admission convention).
REVALIDATION_LOOP_STATE = "QUEUED"

#: Row field recording every completed migration, one entry per ``(migration_id, pin)``.
MIGRATION_MARKER_FIELD = "park_migrations"

#: Ledger event appended for each applied move.
MIGRATION_EVENT = "PARK_MIGRATED"

#: Posting evidence record types that establish a review was actually published.
POSTED_RECORD_TYPES = frozenset({"confirm", "posted_review"})
#: Evidence record types that explicitly say nothing was posted.
UNPOSTED_RECORD_TYPES = frozenset({"intent", "aborted"})
#: Every record type the evidence reader understands.
KNOWN_RECORD_TYPES = POSTED_RECORD_TYPES | UNPOSTED_RECORD_TYPES

#: ``park_provenance`` values the planner understands; anything else is ambiguous.
TRACKER_PROVENANCE = "tracker_judged"
POSTED_PROVENANCE = "posted_review"

#: Loop states that are not parks: outside the migration inventory entirely.
NON_PARK_LOOP_STATES = frozenset({"QUEUED", "STALE", "IN REVIEW"})

#: Posting-evidence states for one pin, from :func:`_posted_state`.
_POSTED = "posted"
_UNPOSTED = "unposted"
_POSTED_AMBIGUOUS = "ambiguous"
#: Internal replay states: an open intent, and an aborted (withdrawn) attempt.
_POSTED_PENDING = "pending"
_UNPOSTED_WITHDRAWN = "withdrawn"

_PIN_KEYS = ("head_sha", "patch_id", "base_tree_sha")


class LockUnavailable(Exception):
    """Raised by an injected ``lock_acquire`` when the per-PR lock is held elsewhere."""


def _freeze(value: Any) -> Any:
    """Deep-freeze caller data: dict -> MappingProxyType, list -> tuple."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    """Inverse of :func:`_freeze`, for the write-side patch the executor hands out."""
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    if isinstance(value, frozenset):
        return set(value)
    return value


def _pin_of(source: Mapping[str, Any]) -> dict[str, Any] | None:
    """The pin carried by ``source`` or its ``pin`` sub-record, or None if incomplete."""
    nested = source.get("pin")
    pin_source = nested if isinstance(nested, Mapping) else source
    pin = {key: pin_source.get(key) for key in _PIN_KEYS}
    if all(isinstance(value, str) and value.strip() for value in pin.values()):
        return pin
    return None


def _evidence_posted(record: Mapping[str, Any], head_sha: str) -> bool | None:
    """Whether one evidence record proves a posted review at ``head_sha``.

    ``True`` for a confirm/posted record, ``False`` for an intent/aborted one, and
    ``None`` when the record is unknown or malformed (fail closed to ambiguity).
    """
    record_type = record.get("record_type")
    if record_type not in KNOWN_RECORD_TYPES:
        return None
    if record.get("head_sha") != head_sha:
        return None
    if record.get("retracted"):
        return None
    return record_type in POSTED_RECORD_TYPES


def _posted_state(
    evidence: Sequence[Mapping[str, Any]], repo: str, pr: int, head_sha: str
) -> str:
    """Posting evidence for one PR pin: posted, unposted, or ambiguous.

    Posting proceeds intent -> confirm (or intent -> aborted) in order, so the
    records are replayed as one sequence: a confirm resolves an open intent to
    posted, an aborted resolves it to unposted. Contradictory markers (confirm and
    aborted at once, a retraction, a malformed record, a fresh intent after a
    posting, an intent with no outcome) are ambiguous, never "unposted": an
    unresolved intent outranks an earlier abort, because the last word on
    publication is unknown. Evidence is matched by ``head_sha`` only: a record for
    another head is neither proof of posting nor of non-posting at the judged pin,
    so it is ambiguous (fail closed), never silently ignored.
    """
    state = _UNPOSTED
    for record in evidence:
        if record.get("repo") != repo or record.get("pr") != pr:
            continue
        seen = _evidence_posted(record, head_sha)
        if seen is None:
            return _POSTED_AMBIGUOUS
        record_type = record.get("record_type")
        if record_type in POSTED_RECORD_TYPES:
            if state == _UNPOSTED_WITHDRAWN:
                return _POSTED_AMBIGUOUS  # posted, then withdrawn, then posted again
            state = _POSTED
        elif record_type == "aborted":
            if state == _POSTED:
                return _POSTED_AMBIGUOUS  # posted then withdrawn: contradictory
            state = _UNPOSTED_WITHDRAWN
        else:  # an intent: a new attempt opens
            if state == _POSTED:
                return _POSTED_AMBIGUOUS  # a second attempt after posting
            state = _POSTED_PENDING
    if state == _POSTED_PENDING:
        return _POSTED_AMBIGUOUS
    if state == _POSTED:
        return _POSTED
    return _UNPOSTED


def _marker_history(row: Mapping[str, Any]) -> list[Any] | None:
    """The row's migration marker list, or None when the field is not a list."""
    history = row.get(MIGRATION_MARKER_FIELD)
    if history is None:
        return []
    if not isinstance(history, (list, tuple)):
        return None
    return list(history)


def _migrated(row: Mapping[str, Any], migration_id: str, pin: Mapping[str, Any]) -> bool:
    """Whether ``row`` already carries the marker for ``(migration_id, pin)``."""
    history = _marker_history(row)
    if history is None:
        return False
    for marker in history:
        if (
            isinstance(marker, Mapping)
            and marker.get("migration_id") == migration_id
            and marker.get("pin") == pin
        ):
            return True
    return False


@dataclass(frozen=True)
class MigrationAction:
    """One classified row. Only ``MOVE_TO_REVALIDATION`` carries a ``patch``."""

    repo: str
    pr: int
    classification: str
    action: str
    pin: Mapping[str, Any]
    loop_state: str
    stale_pin: bool = False
    requires_revalidation_at_current_head: bool = False
    current_head_sha: str | None = None
    reasons: tuple[str, ...] = ()
    patch: Mapping[str, Any] | None = None
    event: Mapping[str, Any] | None = None

    @property
    def key(self) -> tuple[str, int]:
        return (self.repo, self.pr)


@dataclass(frozen=True)
class MigrationPlan:
    """Immutable, deterministic plan: actions sorted by ``(repo, PR)``."""

    migration_id: str
    now: str
    actions: tuple[MigrationAction, ...] = field(default=())

    @property
    def moves(self) -> tuple[MigrationAction, ...]:
        return tuple(a for a in self.actions if a.action == MOVE_TO_REVALIDATION)

    @property
    def preserved(self) -> tuple[MigrationAction, ...]:
        return tuple(a for a in self.actions if a.action == PRESERVE)

    @property
    def escalations(self) -> tuple[MigrationAction, ...]:
        return tuple(a for a in self.actions if a.action == OWNER_REVIEW)

    def by_key(self) -> dict[tuple[str, int], MigrationAction]:
        return {action.key: action for action in self.actions}


@dataclass(frozen=True)
class MigrationResult:
    """What the executor actually did: applied keys, skipped keys with reasons, events.

    ``event_failed`` lists moves that were committed to the row but whose ledger
    event could not be appended; each entry carries the event payload so
    :func:`reconcile_missing_events` can emit it exactly once on a later pass.
    """

    migration_id: str
    applied: tuple[tuple[str, int], ...] = ()
    skipped: tuple[Mapping[str, Any], ...] = ()
    events_appended: int = 0
    event_failed: tuple[Mapping[str, Any], ...] = ()


def _classify(
    row: Mapping[str, Any],
    *,
    posted_evidence: Sequence[Mapping[str, Any]],
    migration_id: str,
    now: str,
) -> MigrationAction:
    repo = row.get("repo")
    pr = row.get("pr_number")
    loop_state = row.get("loop_state")
    reasons: list[str] = []

    def result(classification, action, *, pin=None, stale=False, current_head=None,
               patch=None, event=None):
        return MigrationAction(
            repo=repo,
            pr=pr,
            classification=classification,
            action=action,
            pin=_freeze(pin) if pin is not None else MappingProxyType({}),
            loop_state=loop_state,
            stale_pin=stale,
            requires_revalidation_at_current_head=stale and action == MOVE_TO_REVALIDATION,
            current_head_sha=current_head,
            reasons=tuple(reasons),
            patch=_freeze(patch) if patch is not None else None,
            event=_freeze(event) if event is not None else None,
        )

    # 0. Identity first: a row without a usable (repo, PR) can never be moved or
    #    sorted, so it is ambiguous before anything else is read.
    if not (
        isinstance(repo, str)
        and repo.strip()
        and isinstance(pr, int)
        and not isinstance(pr, bool)
        and pr > 0
    ):
        reasons.append(f"missing_row_identity:repo={repo!r},pr_number={pr!r}")
        return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW)

    # 1. Owner holds and quarantines are preserved whatever the provenance.
    preserved_class = PRESERVED_LOOP_STATES.get(loop_state)
    if preserved_class is not None:
        return result(preserved_class, PRESERVE)

    # 2. Anything that is not a park is outside the inventory: nothing to decide.
    if loop_state in NON_PARK_LOOP_STATES:
        reasons.append(f"not_a_park:{loop_state}")
        return result(NO_ACTION, NO_ACTION)

    # 3. Only an AWAITING_AUTHOR park is a migration candidate; an unknown loop
    #    state is ambiguous, never silently migrated.
    if loop_state != "AWAITING_AUTHOR":
        reasons.append(f"unknown_loop_state:{loop_state!r}")
        return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW)

    # 4. The judged pin is the identity of the park.
    judged_pin = row.get("last_judged_pin")
    pin = _pin_of({"pin": judged_pin}) if isinstance(judged_pin, Mapping) else None
    if pin is None:
        reasons.append("missing_judged_pin")
        return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW)

    # 5. Posting evidence for that pin.
    posted_state = _posted_state(posted_evidence, repo, pr, pin["head_sha"])
    if posted_state == _POSTED_AMBIGUOUS:
        reasons.append("contradictory_posted_evidence")
        return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW, pin=pin)
    posted = posted_state == _POSTED

    # 6. Declared provenance, when present, must agree with the evidence.
    provenance = row.get("park_provenance")
    if provenance is not None:
        if provenance == POSTED_PROVENANCE and not posted:
            reasons.append("posted_provenance_without_posting")
            return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW, pin=pin)
        if provenance == TRACKER_PROVENANCE and posted:
            reasons.append("tracker_provenance_but_posted")
            return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW, pin=pin)
        if provenance not in (POSTED_PROVENANCE, TRACKER_PROVENANCE):
            reasons.append(f"unknown_park_provenance:{provenance!r}")
            return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW, pin=pin)

    # 7. A posted review is a Stage-4 park: preserve.
    if posted:
        return result(POSTED_PARK, PRESERVE, pin=pin)

    # 8. Tracker-only arming confirmed. Replay of the same migration is inert.
    #    A malformed marker field is ambiguous, never silently treated as unmigrated.
    history = _marker_history(row)
    if history is None:
        reasons.append(f"malformed_marker_field:{type(row.get(MIGRATION_MARKER_FIELD)).__name__}")
        return result(AMBIGUOUS_PROVENANCE, OWNER_REVIEW, pin=pin)
    if _migrated(row, migration_id, pin):
        reasons.append("already_migrated")
        return result(ALREADY_MIGRATED, NO_ACTION, pin=pin)

    # 9. Stale pin: the head moved since the judgement. Migrate, but revalidate.
    head_pin = _pin_of(row)
    stale = head_pin is None or head_pin != pin
    current_head = row.get("head_sha")
    marker = {
        "migration_id": migration_id,
        "pin": dict(pin),
        "from_loop_state": loop_state,
        "to_loop_state": REVALIDATION_LOOP_STATE,
        "migrated_at": now,
        "stale_pin": stale,
        "requires_revalidation_at_current_head": stale,
        "current_head_sha": current_head,
        "open_finding_ids": list(row.get("open_finding_ids") or ()),
        "judged_verdict": row.get("verdict"),
        "previous_attempt_count": row.get("attempt_count"),
    }
    patch = {
        "loop_state": REVALIDATION_LOOP_STATE,
        "awaiting_owner_reason": None,
        "parked_since": None,
        "attempt_count": 0,
        "last_migrated_pin": dict(pin),
        MIGRATION_MARKER_FIELD: [*history, marker],
    }
    event = {
        "event_type": MIGRATION_EVENT,
        "migration_id": migration_id,
        "repo": repo,
        "pr": pr,
        "pin": dict(pin),
        "previous_state": loop_state,
        "new_state": REVALIDATION_LOOP_STATE,
        "stale_pin": stale,
        "requires_revalidation_at_current_head": stale,
        "current_head_sha": current_head,
        "open_finding_ids": list(row.get("open_finding_ids") or ()),
        "migrated_at": now,
    }
    return result(
        CONFIRMED_UNPUBLISHED,
        MOVE_TO_REVALIDATION,
        pin=pin,
        stale=stale,
        current_head=current_head,
        patch=patch,
        event=event,
    )


def plan_migration(
    rows: Iterable[Mapping[str, Any]],
    *,
    posted_evidence: Iterable[Mapping[str, Any]] = (),
    migration_id: str,
    now: str,
) -> MigrationPlan:
    """Classify every row and return the deterministic migration plan.

    ``rows`` are StateIndex PR rows; ``posted_evidence`` is the frozen publication
    evidence (posting-intent records and any recorded posted reviews); ``now`` is the
    injected UTC clock; ``migration_id`` names the batch, so replay of one batch at
    one pin is inert. Actions are sorted by ``(repo, PR)``.
    """
    if not isinstance(migration_id, str) or not migration_id.strip():
        raise ValueError(f"migration_id must be a non-empty string: {migration_id!r}")
    _require_aware_utc(now)
    row_list = list(rows)
    evidence = list(posted_evidence)
    actions = [
        _classify(
            row,
            posted_evidence=evidence,
            migration_id=migration_id,
            now=now,
        )
        for row in row_list
    ]
    actions.sort(key=lambda action: _sort_key(action))
    return MigrationPlan(migration_id=migration_id, now=now, actions=tuple(actions))


def _sort_key(action: MigrationAction) -> tuple[str, int, str]:
    """Total order over actions that tolerates a malformed identity.

    A valid identity sorts by ``(repo, PR)``; a row missing one sorts after every
    valid row, grouped by its reason text so the order stays deterministic.
    """
    if (
        isinstance(action.repo, str)
        and isinstance(action.pr, int)
        and not isinstance(action.pr, bool)
    ):
        return (action.repo, action.pr, "")
    return ("\uffff", 0, f"{action.repo!r}#{action.pr!r}")


def _require_aware_utc(value: Any) -> datetime:
    """Parse ``value`` as an explicit-offset timestamp, rejecting a naive one.

    The planner must be deterministic, so the clock is injected, and an injected
    clock without a timezone is a caller bug: a naive timestamp would be read as
    local time. Accepts a trailing ``Z`` or any explicit UTC offset; rejects naive
    and malformed values with :class:`ValueError`.
    """
    if not isinstance(value, str):
        raise ValueError(f"now must be an ISO-8601 string: {value!r}")
    try:
        parsed = parse_utc_iso(value)
    except ValueError as exc:
        raise ValueError(f"now is not an ISO-8601 timestamp: {value!r}") from exc
    # parse_utc_iso assumes UTC for a naive value; an aware parse keeps the offset,
    # so compare the text's own offset presence instead of trusting the fallback.
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    if datetime.fromisoformat(normalized).tzinfo is None:
        raise ValueError(f"now must be timezone-aware (Z or an offset): {value!r}")
    return parsed


def repark_allowed(posted_confirmation: Any, *, pin: Any, retracted: bool = False) -> bool:
    """Stage 4 rule: re-park only on confirmed posting evidence for ``pin``.

    A tracker verdict, an intent, an aborted attempt or anything malformed is never
    enough. The confirmation must be a complete pin matching ``pin`` exactly, of a
    posted record type, and not retracted.

    ``retracted`` is the caller's knowledge of a retraction for this finding; the
    caller sources it from ``Ledger.has_retraction_for`` (this predicate reads no
    ledger itself). Pure predicate: no state, no clock, no I/O.
    """
    if retracted:
        return False
    if not isinstance(posted_confirmation, Mapping):
        return False
    if posted_confirmation.get("record_type") not in POSTED_RECORD_TYPES:
        return False
    if posted_confirmation.get("retracted"):
        return False
    confirmation_pin = _pin_of(posted_confirmation)
    expected_pin = _pin_of({"pin": pin})
    if confirmation_pin is None or expected_pin is None:
        return False
    return confirmation_pin == expected_pin


def _save_row(repo, pr, patch, *, expected_row, save_row) -> None:
    if expected_row is None:
        save_row(repo, pr, patch)
    else:
        save_row(repo, pr, patch, expected_row=expected_row)


def apply_migration(
    plan: MigrationPlan,
    *,
    lock_acquire: Callable[[str, int], AbstractContextManager[Mapping[str, Any]]],
    save_row: Callable[..., None],
    append_event: Callable[[dict[str, Any]], None],
) -> MigrationResult:
    """Apply only the planner-approved moves, each under its injected per-PR lock.

    ``lock_acquire(repo, pr)`` yields the row as it is under the lock. It may raise
    :class:`LockUnavailable`, ``storage.PRLockBusyError``, or a busy-kernel-lock
    ``OSError``/``BlockingIOError``; those are caught around lock acquisition only,
    and the row is skipped as ``LOCK_UNAVAILABLE`` with no mutation while the rest of
    the batch continues.

    ``save_row(repo, pr, patch, *, expected_row=observed)`` persists the patch. The
    executor passes ``expected_row`` as the row observed under the lock so an
    adapter can do a compare-and-swap (the real StateIndex ``update_pr`` already
    accepts ``expected_row``). An adapter whose ``save_row`` does not accept the
    keyword can be wrapped to drop it, but then loses that CAS protection. A save
    failure is reported as ``SAVE_FAILED`` for that row only, and no marker was
    written, so a replay can retry.

    ``append_event(event)`` records the ledger event *after* the row is saved. If it
    fails, the move is still reported in ``applied`` (the row is committed) and the
    failure is listed in ``event_failed`` with the event payload; :func:`reconcile_missing_events`
    emits it exactly once later. A row whose marker already exists is inert, so a
    concurrent or replayed run produces no second move.
    """
    applied: list[tuple[str, int]] = []
    skipped: list[dict[str, Any]] = []
    event_failed: list[dict[str, Any]] = []
    events = 0
    for action in plan.moves:
        repo, pr = action.repo, action.pr
        # --- lock acquisition: the only scope where a busy lock is expected ---
        # ``entered`` marks the boundary: an error before it is a lock error, an
        # error after it is a body error and must not be mislabelled as one.
        entered = False
        try:
            with lock_acquire(repo, pr) as row:
                entered = True
                # A lock that yields no row (or a non-mapping) is never fabricated.
                if not isinstance(row, Mapping):
                    skipped.append(
                        {"repo": repo, "pr": pr, "reason": ROW_CHANGED,
                         "error": "lock yielded no row"}
                    )
                    continue
                observed = dict(row)
                history = _marker_history(observed)
                if history is None:
                    skipped.append(
                        {"repo": repo, "pr": pr, "reason": ROW_CHANGED,
                         "error": "malformed_marker_field"}
                    )
                    continue
                if _migrated(observed, plan.migration_id, action.pin):
                    skipped.append({"repo": repo, "pr": pr, "reason": ALREADY_MIGRATED})
                    continue
                # The observed row must still be the row the plan was made from: same
                # state, same judged pin, and the stale flag recomputed from it must
                # not have changed (fail closed rather than write a wrong marker).
                observed_pin = _pin_of(
                    {"pin": observed.get("last_judged_pin")}
                    if isinstance(observed.get("last_judged_pin"), Mapping)
                    else {}
                )
                observed_head_pin = _pin_of(observed)
                observed_stale = (
                    observed_head_pin is None or observed_head_pin != observed_pin
                )
                if (
                    observed.get("loop_state") != action.loop_state
                    or observed_pin != dict(action.pin)
                    or observed_stale != action.stale_pin
                ):
                    skipped.append({"repo": repo, "pr": pr, "reason": ROW_CHANGED})
                    continue
                try:
                    _save_row(repo, pr, _thaw(action.patch), expected_row=observed,
                              save_row=save_row)
                except Exception as exc:  # noqa: BLE001 - scoped: any save failure skips one row
                    skipped.append(
                        {"repo": repo, "pr": pr, "reason": SAVE_FAILED, "error": str(exc)}
                    )
                    continue
                # The row is committed from here on: report the move even if the
                # ledger append fails, and record the missing event for reconciliation.
                applied.append((repo, pr))
                if action.event is not None:
                    event = _thaw(action.event)
                    try:
                        append_event(event)
                    except Exception as exc:  # noqa: BLE001 - scoped to the event append
                        event_failed.append(
                            {"repo": repo, "pr": pr, "reason": EVENT_APPEND_FAILED,
                             "error": str(exc), "event": event}
                        )
                    else:
                        events += 1
        except (LockUnavailable, PRLockBusyError) as exc:
            if entered:
                raise
            skipped.append({"repo": repo, "pr": pr, "reason": LOCK_UNAVAILABLE,
                            "error": str(exc)})
        except (BlockingIOError, OSError) as exc:
            # A busy kernel lock surfaces as an errno on an injected real lock.
            if entered:
                raise
            skipped.append(
                {"repo": repo, "pr": pr, "reason": LOCK_UNAVAILABLE, "error": str(exc)}
            )
    return MigrationResult(
        migration_id=plan.migration_id,
        applied=tuple(applied),
        skipped=tuple(_freeze(entry) for entry in skipped),
        events_appended=events,
        event_failed=tuple(_freeze(entry) for entry in event_failed),
    )


def reconcile_missing_events(
    plan: MigrationPlan,
    rows: Iterable[Mapping[str, Any]],
    append_event: Callable[[dict[str, Any]], None],
    *,
    existing_events: Iterable[Mapping[str, Any]] = (),
) -> int:
    """Append the ledger event for moves whose row was saved but whose event was not.

    ``rows`` are the current StateIndex rows, ``existing_events`` the ledger events
    already present. A row that carries this plan's marker for a moved pin gets its
    ``PARK_MIGRATED`` event appended exactly once: only when no matching event
    exists yet. The row is never moved again. Returns the number of events appended.
    """
    seen = {
        (event.get("migration_id"), event.get("repo"), event.get("pr"))
        for event in existing_events
        if event.get("event_type") == MIGRATION_EVENT
    }
    by_key = {(row.get("repo"), row.get("pr_number")): row for row in rows}
    appended = 0
    for action in plan.moves:
        if action.event is None:
            continue
        row = by_key.get(action.key)
        if row is None or not _migrated(row, plan.migration_id, action.pin):
            continue
        event_key = (plan.migration_id, action.repo, action.pr)
        if event_key in seen:
            continue
        append_event(_thaw(action.event))
        seen.add(event_key)
        appended += 1
    return appended
