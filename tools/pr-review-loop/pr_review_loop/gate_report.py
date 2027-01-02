"""Gate report projection, status-only reads and atomic publication (MS-2.6a / F-06).

The report is a *projection* of one G-1 decision: :func:`build_gate_report` re-derives the
verdict and reasons from snapshot evidence through the pure
:func:`pr_review_loop.gate_policy.check_g1`, so a stored PASS field in the snapshot is
never trusted. The clock is always injected; no function here reads the wall clock.

:func:`read_gate_status` is a read-only path: it recomputes freshness and expiry from the
injected snapshot and clock and never writes (it only calls the injected store reader).

:func:`publish_gate_report` writes only through an injected writer callable (default:
the codebase's atomic same-directory temp-file + ``os.replace``), so a failed or partial
write can never leave a readable new report: the previous report bytes stay intact.

Publication is not wired into the CLI, scheduler, stage1 runtime or live state in this
subtask; that is MS-2.6 proper, gated on the committed generation from MS-2.5.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .canonical import (
    RELEASE_ID,
    atomic_write_bytes,
    canonical_json,
    parse_utc_hour_slot,
    parse_utc_iso,
    utc_hour_slot,
)
from .gate_policy import (
    G1_DEADLINE_MINUTE,
    G1_REQUIRED_HOURS,
    G1EvidenceSnapshot,
    check_g1,
)

GATE_REPORT_FILENAME = "g1_gate_report.json"
GATE_REPORT_SCHEMA_VERSION = 1

STATUS_PASS = "PASS"
STATUS_FAIL = "FAIL"
STATUS_IN_PROGRESS = "IN_PROGRESS"
STATUS_EXPIRED = "EXPIRED"

_SHA256_HEX = frozenset("0123456789abcdef")


def _freeze(value: Any) -> Any:
    if isinstance(value, Mapping):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(item) for item in value)
    if isinstance(value, (set, frozenset)):
        return frozenset(_freeze(item) for item in value)
    return value


def _thaw(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _thaw(item) for key, item in value.items()}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    if isinstance(value, frozenset):
        return sorted(_thaw(item) for item in value)
    return value


def _is_sha256_hex(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in _SHA256_HEX for ch in value)
    )


def _normalize_head(head: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """Validate an injected ledger head ``{seq, entry_hash}`` and freeze it."""
    if head is None:
        return None
    if not isinstance(head, Mapping):
        raise ValueError(f"head must be a mapping: {head!r}")
    seq = head.get("seq")
    entry_hash = head.get("entry_hash")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise ValueError(f"head.seq must be a non-negative int: {seq!r}")
    if not _is_sha256_hex(entry_hash):
        raise ValueError(f"head.entry_hash must be a sha256 hex digest: {entry_hash!r}")
    return MappingProxyType({"seq": seq, "entry_hash": entry_hash})


def _latest_evidence_hour(snapshot: G1EvidenceSnapshot) -> str | None:
    """Most recent UTC hour with any census, validation or reconcile row.

    Hour keys match :func:`check_g1`: census rows are keyed by ``hour_slot`` only,
    validation and reconcile rows by ``hour_slot_utc`` then ``hour_slot``.
    """
    latest = None
    for rows, hour_keys in (
        (snapshot.census_history, ("hour_slot",)),
        (snapshot.validate_history, ("hour_slot_utc", "hour_slot")),
        (snapshot.reconcile_history, ("hour_slot_utc", "hour_slot")),
    ):
        for row in rows:
            hour = next((row.get(key) for key in hour_keys if row.get(key)), None)
            parsed = parse_utc_hour_slot(hour)
            if parsed is not None and (latest is None or parsed > latest):
                latest = parsed
    return utc_hour_slot(latest) if latest is not None else None


@dataclass(frozen=True)
class GateReport:
    """Immutable projection of one G-1 decision, with injected head and clock."""

    status: str
    gating: bool
    expired: bool
    release: str
    generated_at: str
    due_hour: str
    latest_evidence_hour: str | None
    window: tuple[str, ...]
    reasons: tuple[str, ...]
    errors: tuple[str, ...]
    counts: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))
    head: Mapping[str, Any] | None = None
    schema_version: int = GATE_REPORT_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "release": self.release,
            "status": self.status,
            "ok": self.gating,
            "gating": self.gating,
            "expired": self.expired,
            "generated_at": self.generated_at,
            "due_hour": self.due_hour,
            "latest_evidence_hour": self.latest_evidence_hour,
            "window": list(self.window),
            "reasons": list(self.reasons),
            "errors": list(self.errors),
            "counts": _thaw(self.counts),
            "head": _thaw(self.head),
        }


@dataclass(frozen=True)
class GateStatus:
    """Read-only freshness view. ``status``/``gating`` are recomputed, never stored."""

    report: GateReport
    stored: Mapping[str, Any] | None
    stored_status: str | None
    stored_matches_current: bool

    @property
    def status(self) -> str:
        return self.report.status

    @property
    def gating(self) -> bool:
        return self.report.gating

    @property
    def expired(self) -> bool:
        return self.report.expired

    def to_dict(self) -> dict[str, Any]:
        return {
            "current": self.report.to_dict(),
            "stored_status": self.stored_status,
            "stored_matches_current": self.stored_matches_current,
        }


def build_gate_report(
    snapshot: G1EvidenceSnapshot,
    clock: str,
    *,
    head: Mapping[str, Any] | None = None,
    release: str = RELEASE_ID,
    required_hours: int = G1_REQUIRED_HOURS,
    deadline_minute: int = G1_DEADLINE_MINUTE,
) -> GateReport:
    """Project one G-1 decision into an immutable report.

    ``snapshot.stored_gate_report`` is ignored by :func:`check_g1`, so a stored PASS can
    never admit work. ``EXPIRED`` means the snapshot's window ends before the most recent
    due hour at ``clock``: such a report can never gate, whatever its stored status.
    """
    decision = check_g1(
        snapshot,
        clock,
        required_hours=required_hours,
        deadline_minute=deadline_minute,
    )
    now_dt = parse_utc_iso(clock)
    if now_dt.tzinfo is None:  # pragma: no cover - parse_utc_iso always returns aware
        raise ValueError(f"clock must be timezone-aware: {clock!r}")
    due_hour = decision["most_recent_due_hour"]
    window = tuple(decision["window_hours"])
    latest_evidence = _latest_evidence_hour(snapshot)

    due_dt = parse_utc_hour_slot(due_hour)
    latest_dt = parse_utc_hour_slot(latest_evidence)
    stale_evidence = latest_dt is not None and due_dt is not None and latest_dt < due_dt

    reasons = list(decision["window_reasons"])
    if stale_evidence:
        reasons.append(
            f"expired_window: latest evidence {latest_evidence} "
            f"is before due hour {due_hour}"
        )

    base_status = decision["status"]
    if base_status == STATUS_FAIL:
        status = STATUS_FAIL
    elif stale_evidence:
        status = STATUS_EXPIRED
    else:
        status = base_status
    gating = status == STATUS_PASS and bool(decision["ok"])

    checks = decision["checks"]
    counts = MappingProxyType(
        {
            "window_slots": len(window),
            "consecutive_complete_hours": checks["consecutive_complete_hours"],
            "required_hours": checks["required_hours"],
            "reconcile_passes": checks["reconcile_passes"],
            "reconcile_failures": checks["reconcile_failures"],
            "error_count": len(decision["errors"]),
            "reason_count": len(dict.fromkeys(reasons)),
            "due_slot_complete": checks["due_slot_complete"],
        }
    )
    return GateReport(
        status=status,
        gating=gating,
        expired=stale_evidence,
        release=release,
        generated_at=clock,
        due_hour=due_hour,
        latest_evidence_hour=latest_evidence,
        window=window,
        reasons=tuple(dict.fromkeys(reasons)),
        errors=tuple(decision["errors"]),
        counts=counts,
        head=_normalize_head(head),
    )


def _load_stored(reader: Callable[[], Any]) -> Mapping[str, Any] | None:
    raw = reader()
    if raw is None:
        return None
    try:
        if isinstance(raw, (bytes, bytearray)):
            raw = bytes(raw).decode("utf-8")
        if isinstance(raw, str):
            raw = json.loads(raw)
    except (TypeError, ValueError):
        # Includes UnicodeDecodeError and json.JSONDecodeError: a corrupt store
        # reads as no stored report, never as an exception out of a status read.
        return None
    return _freeze(raw) if isinstance(raw, Mapping) else None


def read_gate_status(
    snapshot: G1EvidenceSnapshot,
    clock: str,
    *,
    reader: Callable[[], Any],
    head: Mapping[str, Any] | None = None,
) -> GateStatus:
    """Recompute freshness/expiry over an injected snapshot without writing.

    ``reader`` returns the stored report (text, bytes, parsed mapping or ``None``) from
    the injected report store. It is the only external call; nothing here writes.
    """
    report = build_gate_report(snapshot, clock, head=head)
    stored = _load_stored(reader)
    stored_status = stored.get("status") if stored is not None else None
    stored_window = stored.get("window") if stored is not None else None
    stored_head = stored.get("head") if stored is not None else None
    stored_matches_current = bool(
        stored is not None
        and stored_status == report.status
        and isinstance(stored_window, tuple)
        and stored_window == report.window
        and (report.head is None or _thaw(stored_head) == _thaw(report.head))
    )
    return GateStatus(
        report=report,
        stored=stored,
        stored_status=stored_status if isinstance(stored_status, str) else None,
        stored_matches_current=stored_matches_current,
    )


def _canonical_bytes(report: GateReport) -> bytes:
    return (canonical_json(report.to_dict()) + "\n").encode("utf-8")


def publish_gate_report(
    report: GateReport,
    *,
    directory: Path,
    writer: Callable[[Path, bytes], None] | None = None,
) -> Path:
    """Write ``report`` to ``directory/GATE_REPORT_FILENAME`` via an injected writer.

    With no writer the codebase's atomic convention is used
    (:func:`pr_review_loop.canonical.atomic_write_bytes`). A custom writer receives a
    same-directory temporary path and the full canonical bytes; publication renames it
    over the target only after verifying the full payload, and removes the temporary
    file on any failure, so a failed or partial write leaves the previous report intact.
    The injected-writer path does not fsync (it is a test seam); the default writer does,
    and any real writer wired in MS-2.6 must.
    """
    directory = Path(directory)
    target = directory / GATE_REPORT_FILENAME
    payload = _canonical_bytes(report)
    if writer is None:
        atomic_write_bytes(target, payload)
        return target

    directory.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(directory), prefix=f".{GATE_REPORT_FILENAME}.", suffix=".tmp"
    )
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        writer(tmp, payload)
        if tmp.read_bytes() != payload:
            raise OSError(f"writer did not produce the full report at {tmp}")
        os.replace(tmp, target)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return target
