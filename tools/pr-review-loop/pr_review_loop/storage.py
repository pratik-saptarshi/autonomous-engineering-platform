"""Durable state, hash-chained audit ledger, kernel flock PR locks, and posting intents."""

from __future__ import annotations

import errno
import fcntl
import json
import os
import re
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from .canonical import (
    atomic_write_json,
    canonical_json,
    ensure_state_dir,
    parse_utc_iso,
    sha256_canonical,
    utc_now_iso,
)

GENESIS_PREV_HASH = "0" * 64

LOOP_STATES = frozenset(
    {
        "QUEUED",
        "IN REVIEW",
        "STALE",
        "AWAITING_AUTHOR",
        "AWAITING_OWNER",
        "QUARANTINED",
    }
)
NON_ADMISSIBLE_STATES = frozenset(
    {
        "AWAITING_AUTHOR",
        "AWAITING_OWNER",
        "QUARANTINED",
    }
)
# Fields the census owns. On a leased row only these may change; the grant, fence,
# counters, loop state and pin of the lease stay untouched (P3-1).
CENSUS_OWNED_FIELDS = frozenset(
    {
        "repo", "pr_number", "title", "url", "author", "state", "head_sha", "base_ref",
        "draft", "created_at", "updated_at", "coverage_tier", "auto_merge_armed",
        "auto_merge_method", "vanished_at", "verdict", "clean_rounds", "patch_id",
        "base_tree_sha",
    }
)

VERDICTS = frozenset(
    {
        "MERGE-READY",
        "MERGE WITH FIXES",
        "DO NOT MERGE",
        "SUPERSEDED",
    }
)
POSTING_INTENT_TYPES = frozenset({"intent", "confirm", "aborted"})
OWNER_UNPARK_EVENTS = frozenset({"OWNER_UNPARK", "OWNER_ORACLE_PASS", "OWNER_CLEAR"})

GLOBAL_IN_FLIGHT_CAP = 2
DEFAULT_LEASE_TTL_SECONDS = 1800  # 30 minutes
DEFAULT_MAX_RUN_CAP_SECONDS = 14400  # 4 hours
POISON_ATTEMPT_CAP = 2

REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+/[A-Za-z0-9._-]+$")


class LedgerError(Exception):
    """Raised on ledger corruption, missing GENESIS, or invalid sequence."""


class PRLockBusyError(Exception):
    """Raised when non-blocking pr_lock acquisition finds an active holder."""


class StaleFencingTokenError(Exception):
    """Raised when a state mutation presents an outdated fencing_token."""


class JobLockBusyError(Exception):
    """Raised when a per-job single-flight flock is already held."""


class StateValidationError(ValueError):
    """Raised when a state update violates Plan v2.2 invariants."""


def _validate_repo_pr(repo: str, pr_number: int) -> tuple[str, int]:
    if not isinstance(repo, str) or not REPO_NAME_RE.match(repo):
        raise ValueError(f"invalid repository slug: {repo!r}")
    if (
        not isinstance(pr_number, int)
        or isinstance(pr_number, bool)
        or pr_number <= 0
    ):
        raise ValueError(f"invalid PR number: {pr_number!r}")
    return repo, pr_number


def pr_key(repo: str, pr_number: int) -> str:
    """Canonical key for StateIndex PR map."""
    r, n = _validate_repo_pr(repo, pr_number)
    return f"{r}#{n}"


@contextmanager
def _exclusive_file_lock(lock_path: Path, *, non_blocking=False):
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | (fcntl.LOCK_NB if non_blocking else 0))
        yield fd
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class Ledger:
    """Append-only SHA-256 hash-chained JSONL ledger serialized via ledger.lock."""

    def __init__(self, state_dir: Path):
        self.state_dir = ensure_state_dir(Path(state_dir))
        self.ledger_path = self.state_dir / "ledger.jsonl"
        self.lock_path = self.state_dir / "ledger.lock"

    def _read_lines_locked(self) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        raw = self.ledger_path.read_text(encoding="utf-8")
        if not raw.strip():
            return []
        entries: list[dict[str, Any]] = []
        for idx, line in enumerate(raw.splitlines()):
            if not line.strip():
                raise LedgerError(f"blank line in ledger at line {idx + 1}")
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as exc:
                raise LedgerError(f"corrupt JSON at line {idx + 1}: {exc}") from exc
            entries.append(rec)
        return entries

    @staticmethod
    def _compute_entry_hash(record_without_hash: dict[str, Any]) -> str:
        return sha256_canonical(record_without_hash)

    def _append_record_locked(self, record_body: dict[str, Any]) -> dict[str, Any]:
        entry_hash = self._compute_entry_hash(record_body)
        record = {**record_body, "entry_hash": entry_hash}
        line = canonical_json(record) + "\n"
        fd = os.open(str(self.ledger_path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", closefd=False) as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            os.close(fd)
        return record

    def init_genesis(
        self,
        slot_id: str,
        *,
        payload: dict[str, Any] | None = None,
        ts_utc: str | None = None,
    ) -> dict[str, Any]:
        """Seed Stage 0 GENESIS record at seq=0 (idempotent if already seeded cleanly)."""
        with _exclusive_file_lock(self.lock_path):
            entries = self._read_lines_locked()
            if entries:
                first = entries[0]
                expected_hash = self._compute_entry_hash(
                    {k: v for k, v in first.items() if k != "entry_hash"}
                )
                if (
                    first.get("seq") != 0
                    or first.get("prev_hash") != GENESIS_PREV_HASH
                    or first.get("event_type") != "GENESIS"
                    or first.get("entry_hash") != expected_hash
                ):
                    raise LedgerError("existing ledger head is not a valid GENESIS record")
                return entries[-1]
            body = {
                "seq": 0,
                "ts_utc": ts_utc or utc_now_iso(),
                "slot_id": slot_id,
                "job_type": "stage0",
                "event_type": "GENESIS",
                "prev_hash": GENESIS_PREV_HASH,
                "payload": payload if payload is not None else {"plan_version": "2.2", "stage": 0},
            }
            return self._append_record_locked(body)

    def append(
        self,
        *,
        slot_id: str,
        job_type: str,
        event_type: str,
        payload: dict[str, Any],
        ts_utc: str | None = None,
    ) -> dict[str, Any]:
        """Append a new chained record under ledger.lock."""
        if not event_type:
            raise ValueError("event_type must be non-empty")
        with _exclusive_file_lock(self.lock_path):
            entries = self._read_lines_locked()
            if not entries:
                raise LedgerError("cannot append before GENESIS record is seeded")
            last = entries[-1]
            last_seq = last.get("seq")
            last_hash = last.get("entry_hash")
            if not isinstance(last_seq, int) or last_seq != len(entries) - 1:
                raise LedgerError(f"corrupt sequence number before append: {last_seq!r}")
            expected_last_hash = self._compute_entry_hash(
                {k: v for k, v in last.items() if k != "entry_hash"}
            )
            if last_hash != expected_last_hash:
                raise LedgerError("tail entry_hash mismatch before append")
            body = {
                "seq": last_seq + 1,
                "ts_utc": ts_utc or utc_now_iso(),
                "slot_id": slot_id,
                "job_type": job_type,
                "event_type": event_type,
                "prev_hash": last_hash,
                "payload": payload,
            }
            return self._append_record_locked(body)

    def read_all(self) -> list[dict[str, Any]]:
        """Read all ledger entries cleanly under shared/exclusive lock."""
        with _exclusive_file_lock(self.lock_path):
            return self._read_lines_locked()

    def head(self) -> dict[str, Any] | None:
        """Return latest head witness summary {seq, entry_hash, ts_utc, event_type} or None."""
        entries = self.read_all()
        if not entries:
            return None
        last = entries[-1]
        return {
            "seq": last["seq"],
            "entry_hash": last["entry_hash"],
            "ts_utc": last["ts_utc"],
            "event_type": last["event_type"],
        }

    def write_witness(self, witness_path: Path | None = None) -> dict[str, Any]:
        """Persist current head witness atomically for verify_ledger.py external checks."""
        target = witness_path or (self.state_dir / "witness_head.json")
        current = self.head()
        if current is None:
            raise LedgerError("cannot write witness for empty ledger")
        atomic_write_json(target, current)
        return current

    def has_retraction_for(self, finding_id: str, repo: str | None = None, pr_number: int | None = None) -> bool:
        """Return True iff ledger contains a recorded RETRACTION event for finding_id."""
        for rec in self.read_all():
            if rec.get("event_type") != "RETRACTION":
                continue
            payload = rec.get("payload") or {}
            if payload.get("finding_id") != finding_id:
                continue
            if repo is not None and payload.get("repo") not in (None, repo):
                continue
            if pr_number is not None and payload.get("pr") not in (None, pr_number):
                continue
            return True
        return False


class PRLock:
    """Per-PR kernel-managed flock(2) exclusive lock. Legacy sidecars are read-only evidence."""

    def __init__(self, state_dir: Path, repo: str, pr_number: int):
        self.state_dir = ensure_state_dir(Path(state_dir))
        self.repo, self.pr_number = _validate_repo_pr(repo, pr_number)
        slug = self.repo.replace("/", "__")
        lock_dir = self.state_dir / "pr_lock"
        self.lock_path = lock_dir / f"{slug}#{self.pr_number}.lock"
        self.meta_path = lock_dir / f"{slug}#{self.pr_number}.meta.json"
        self._fd: int | None = None

    def acquire(
        self,
        *,
        non_blocking: bool = False,
        job_type: str | None = None,
        slot_id: str | None = None,
        fencing_token: int | None = None,
        lease_holder: str | None = None,
    ) -> None:
        if self._fd is not None:
            raise RuntimeError("PRLock is already held by this instance")
        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        flags = fcntl.LOCK_EX | (fcntl.LOCK_NB if non_blocking else 0)
        try:
            fcntl.flock(fd, flags)
        except OSError as exc:
            os.close(fd)
            if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                raise PRLockBusyError(
                    f"pr_lock busy for {self.repo}#{self.pr_number}"
                ) from exc
            raise
        self._fd = fd

    def read_metadata(self) -> dict[str, Any] | None:
        if not self.meta_path.exists():
            return None
        return json.loads(self.meta_path.read_text(encoding="utf-8"))

    def release(self) -> None:
        if self._fd is None:
            return
        fd = self._fd
        self._fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    @contextmanager
    def hold(self, *, non_blocking: bool = False, **context: Any):
        self.acquire(non_blocking=non_blocking, **context)
        try:
            yield
        finally:
            self.release()


def _validate_job_name(job_name: str) -> str:
    if not isinstance(job_name, str) or not re.match(r"^[A-Za-z0-9_-]+$", job_name):
        raise ValueError(f"invalid job name: {job_name!r}")
    return job_name


class JobSingleFlightLock:
    """Per-job single-flight exclusive flock(2) per §3.1 Rule 4."""

    def __init__(self, state_dir: Path, job_name: str):
        self.state_dir = ensure_state_dir(Path(state_dir))
        self.job_name = _validate_job_name(job_name)
        self.lock_path = self.state_dir / f"job_{self.job_name}.lock"
        self.meta_path = self.state_dir / f"job_{self.job_name}.meta.json"
        self._fd: int | None = None

    def acquire(self, *, slot_id: str) -> dict[str, Any]:
        if self._fd is not None:
            raise RuntimeError(f"JobSingleFlightLock({self.job_name}) already held")
        fd = os.open(str(self.lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(fd)
            if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                raise JobLockBusyError(
                    f"job lock busy for {self.job_name}"
                ) from exc
            raise
        self._fd = fd
        meta = {
            "job_name": self.job_name,
            "slot_id": slot_id,
            "pid": os.getpid(),
            "started_at": utc_now_iso(),
        }
        atomic_write_json(self.meta_path, meta)
        return meta

    def release(self) -> None:
        if self._fd is None:
            return
        try:
            self.meta_path.unlink(missing_ok=True)
        except OSError:
            pass
        fd = self._fd
        self._fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)

    @contextmanager
    def hold(self, *, slot_id: str):
        meta = self.acquire(slot_id=slot_id)
        try:
            yield meta
        finally:
            self.release()


def is_job_running(state_dir: Path, job_name: str) -> bool:
    """Return True iff another process currently holds JobSingleFlightLock(job_name)."""
    _validate_job_name(job_name)
    lock_path = Path(state_dir) / f"job_{job_name}.lock"
    if not lock_path.exists():
        return False
    fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(fd)
        if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
            return True
        raise
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
    return False


_PIN_FIELDS = ("head_sha", "patch_id", "base_tree_sha")


def _pin(row):
    return {k: row.get(k) for k in _PIN_FIELDS}


def _pin_shape(pin) -> bool:
    return isinstance(pin, dict) and set(pin) == set(_PIN_FIELDS)


def _full_pin(pin) -> bool:
    """A complete pin, the only shape a grant may bind to."""
    return _pin_shape(pin) and all(isinstance(v, str) and v.strip() for v in pin.values())


def _observed_pin(pin) -> bool:
    """A row pin census may leave behind: head known, derived fields cleared until re-review."""
    return (
        _pin_shape(pin)
        and isinstance(pin["head_sha"], str)
        and bool(pin["head_sha"].strip())
        and all(pin[k] is None or (isinstance(pin[k], str) and pin[k].strip())
                for k in ("patch_id", "base_tree_sha"))
    )


def _deadline(stamp: str) -> str:
    expiry = parse_utc_iso(stamp) + timedelta(seconds=DEFAULT_LEASE_TTL_SECONDS)
    return expiry.isoformat().replace("+00:00", "Z")


def _lease_status(row: dict[str, Any], lock: PRLock, now: datetime) -> str:
    try:
        StateIndex._validate_row(row)
    except (StateValidationError, TypeError):
        return "ambiguous"
    # The entire grant lives in the row. A second (legacy) authority is ambiguous.
    if lock.meta_path.exists() or row.get("lease_holder_pid") is not None:
        return "ambiguous"
    lease = row.get("worker_lease")
    if lease is None and row.get("loop_state") != "IN REVIEW" and all(
        row.get(k) is None for k in ("lease_holder", "lease_expires_at")
    ):
        return "idle"
    if not isinstance(lease, dict) or row.get("loop_state") != "IN REVIEW":
        return "ambiguous"
    try:
        row_pin = _pin(row)
        lease_pin = lease["pin"]
        if (row["repo"] != lock.repo or row["pr_number"] != lock.pr_number
                or type(row["fencing_token"]) is not int or row["fencing_token"] < 1
                or type(row["attempt_count"]) is not int or row["attempt_count"] < 0
                or not isinstance(row["lease_holder"], str) or not row["lease_holder"].strip()
                or not _observed_pin(row_pin)
                or not _full_pin(lease_pin)
                or UUID(lease["lease_id"]).version != 4
                or any(lease[k] != row[k] or type(lease[k]) != type(row[k])
                       for k in ("repo", "pr_number", "fencing_token", "lease_holder", "lease_expires_at"))):
            return "ambiguous"
        if not all(lease[k].endswith("Z") for k in ("heartbeat_at", "granted_at")):
            return "ambiguous"
        granted = parse_utc_iso(lease["granted_at"])
        heartbeat = parse_utc_iso(lease["heartbeat_at"])
        if not granted <= heartbeat <= now or _deadline(lease["heartbeat_at"]) != lease["lease_expires_at"]:
            return "ambiguous"
        # A pin-only difference is what census leaves after a push. It never gives the
        # old worker authority; it only lets reconcile recover the slot at normal expiry.
        superseded = lease_pin != row_pin
        if (now - granted).total_seconds() > DEFAULT_MAX_RUN_CAP_SECONDS:
            return "superseded_max_runtime" if superseded else "max_runtime"
        if now > parse_utc_iso(lease["lease_expires_at"]):
            return "superseded_expired" if superseded else "heartbeat_expired"
        return "superseded" if superseded else "active"
    except (KeyError, AttributeError, ValueError, TypeError, OverflowError):
        return "ambiguous"


def reap_expired_lease(
    state_index: "StateIndex", ledger: Ledger, repo: str, pr_number: int, *,
    slot_id: str, now_utc: str | None = None,
) -> dict[str, Any]:
    """Fence an unchanged expired grant without consulting any process ID."""
    key = pr_key(repo, pr_number)
    lock = PRLock(state_index.state_dir, repo, pr_number)
    observed = state_index.get_pr(key)

    def defer(reason):
        alert = {"key": key, "reason": reason, "owner_alert": True}
        ledger.append(slot_id=slot_id, job_type="reconcile", event_type="LEASE_DEFERRED",
                      payload=alert)
        return {"reaped": False, "deferred": True, **alert}

    if observed is None:
        return defer("missing_pr")
    status = _lease_status(observed, lock, parse_utc_iso(now_utc or utc_now_iso()))
    if status == "ambiguous":
        return defer(status)
    if status in ("idle", "active", "superseded"):
        return {"reaped": False, "key": key}
    reason = status
    try:
        with state_index._edit_lease(key, lock) as (row, _):
            if row != observed or _lease_status(row, lock, parse_utc_iso(now_utc or utc_now_iso())) != status:
                return defer("lease_changed")
            if status in ("superseded_expired", "superseded_max_runtime"):
                # Census already invalidated the old pin's verdict and clean rounds. Queue
                # at the new pin without charging the wasted attempt against it.
                attempts = 0
                reason = "superseded"
                row.update(worker_lease=None, lease_holder=None, lease_expires_at=None,
                           fencing_token=row["fencing_token"] + 1, attempt_count=attempts,
                           attempt_pin=_pin(row), verdict=None, clean_rounds=0,
                           loop_state="QUEUED", awaiting_owner_reason=None)
            else:
                attempts = row["attempt_count"] + 1
                park = attempts >= POISON_ATTEMPT_CAP
                row.update(worker_lease=None, lease_holder=None, lease_expires_at=None,
                           fencing_token=row["fencing_token"] + 1, attempt_count=attempts,
                           attempt_pin=_pin(row), loop_state="AWAITING_OWNER" if park else "QUEUED",
                           awaiting_owner_reason="POISON_ATTEMPT_CAP" if park else None)
    except (PRLockBusyError, BlockingIOError):
        return defer("busy")
    except KeyError:
        return defer("missing_pr")
    ledger.append(slot_id=slot_id, job_type="reconcile", event_type="LEASE_EXPIRED",
                  payload={"repo": repo, "pr": pr_number, "reason": reason,
                           "lease_id": observed["worker_lease"]["lease_id"],
                           "old_fencing_token": observed["fencing_token"],
                           "new_fencing_token": row["fencing_token"],
                           "attempt_count": attempts, "next_state": row["loop_state"]})
    return {"reaped": True, "key": key, "pr": row}


REQUIRED_STATE_INDEX_FIELDS = (
    "loop_state",
    "last_judged_pin",
    "patch_id",
    "base_tree_sha",
    "open_finding_ids",
    "clean_rounds",
    "last_clean_round_slot",
    "last_clean_round_pin",
    "disputed_flag",
    "case_watch",
    "queue_priority",
    "lease_holder",
    "lease_holder_pid",
    "lease_expires_at",
    "fencing_token",
    "attempt_count",
)


def default_pr_record(
    *,
    repo: str,
    pr_number: int,
    head_sha: str,
    title: str = "",
    url: str = "",
    author: str = "",
    base_ref: str = "main",
    draft: bool = False,
    created_at: str = "",
    updated_at: str = "",
    coverage_tier: str = "mechanical only, unreviewed",
    auto_merge_armed: bool = False,
    auto_merge_method: str | None = None,
) -> dict[str, Any]:
    """Construct a StateIndex PR record carrying every §8 schema field."""
    return {
        "repo": repo,
        "pr_number": pr_number,
        "title": title,
        "url": url,
        "author": author,
        "state": "open",
        "head_sha": head_sha,
        "base_ref": base_ref,
        "draft": draft,
        "created_at": created_at,
        "updated_at": updated_at,
        "queued_at": updated_at or created_at or utc_now_iso(),
        "coverage_tier": coverage_tier,
        "auto_merge_armed": auto_merge_armed,
        "auto_merge_method": auto_merge_method,
        "auto_merge_enabled_at": None,
        "auto_merge_enabled_by": None,
        "failing_checks": False,
        "ci_rollup_state": None,
        "mergeable": None,
        "merge_state_status": None,
        "has_conflict": False,
        "unresolved_threads": 0,
        "tripwire_flagged": False,
        "tripwire_reason": None,
        "tripwire_arming_count": 0,
        "pr_age_days": None,
        "stale_hours": None,
        "verdict": None,
        "vanished_at": None,
        "parked_since": None,
        "awaiting_owner_reason": None,
        # §8 required schema fields:
        "loop_state": "QUEUED",
        "last_judged_pin": None,
        "patch_id": None,
        "base_tree_sha": None,
        "open_finding_ids": [],
        "clean_rounds": 0,
        "last_clean_round_slot": None,
        "last_clean_round_pin": None,
        "disputed_flag": False,
        "case_watch": False,
        "queue_priority": 4,
        "lease_holder": None,
        "lease_holder_pid": None,
        "lease_expires_at": None,
        "fencing_token": 0,
        "attempt_count": 0,
    }


def compute_queue_priority(row: dict[str, Any]) -> int:
    """Compute Plan v2.2 §3.1 Rule 5 risk priority (1 highest .. 4 lowest)."""
    if row.get("case_watch"):
        return 1
    if row.get("auto_merge_armed") and (
        row.get("failing_checks")
        or row.get("open_finding_ids")
        or int(row.get("unresolved_threads") or 0) > 0
        or row.get("tripwire_flagged")
    ):
        return 2
    if row.get("verdict") == "DO NOT MERGE":
        return 3
    return 4


class StateIndex:
    """Atomic mirrored state_index.json manager with fencing_token & state-machine rules."""

    def __init__(self, state_dir: Path):
        self.state_dir = ensure_state_dir(Path(state_dir))
        self.path = self.state_dir / "state_index.json"
        self.lock_path = self.state_dir / "state_index.lock"

    def load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"version": 1, "updated_at": None, "prs": {}}
        return json.loads(self.path.read_text(encoding="utf-8"))

    @contextmanager
    def _locked_index(self, keys):
        """Acquire affected PRs in canonical order before rereading the index.

        Local comparison and commit only. Never call a locking writer or an API here.
        """
        with ExitStack() as locks:
            for key in sorted(keys):
                repo, number = key.split("#")
                lock = PRLock(self.state_dir, repo, int(number))
                locks.enter_context(lock.hold(non_blocking=True))
            locks.enter_context(_exclusive_file_lock(self.lock_path, non_blocking=True))
            yield self.load()

    def _save_locked(self, data: dict[str, Any]) -> None:
        data["version"] = 1
        data["updated_at"] = utc_now_iso()
        atomic_write_json(self.path, data)

    def get_pr(self, key: str) -> dict[str, Any] | None:
        return self.load()["prs"].get(key)

    @staticmethod
    def _validate_row(row: dict[str, Any]) -> None:
        state = row.get("loop_state")
        if state not in LOOP_STATES:
            raise StateValidationError(
                f"invalid loop_state {state!r}; allowed: {sorted(LOOP_STATES)}"
            )
        verdict = row.get("verdict")
        if verdict is not None and verdict not in VERDICTS:
            raise StateValidationError(f"invalid verdict {verdict!r}")
        for field in REQUIRED_STATE_INDEX_FIELDS:
            if field not in row:
                raise StateValidationError(f"missing §8 field {field!r}")
        if not isinstance(row["disputed_flag"], bool):
            raise StateValidationError("disputed_flag must be bool")

    def _put_locked(self, data, key, row, *, worker=False):
        existing = data["prs"].get(key) or {}
        if pr_key(row["repo"], row["pr_number"]) != key:
            raise StateValidationError(f"{key}: identity mismatch")
        if not worker:
            token = row.get("fencing_token")
            current = existing.get("fencing_token", 0)
            if type(token) is not int or type(current) is not int or token < current:
                raise StaleFencingTokenError(f"{key}: invalid fence")
            protected = ("worker_lease", "lease_holder", "lease_holder_pid", "lease_expires_at")
            if any(existing.get(k) is not None for k in protected):
                protected += ("fencing_token", "loop_state", "head_sha", "patch_id", "base_tree_sha",
                              "attempt_count", "attempt_pin")
            if any(canonical_json(row.get(k)) != canonical_json(existing.get(k)) for k in protected):
                raise StateValidationError(f"{key}: worker grant is protected")
        row["queue_priority"] = compute_queue_priority(row)
        self._validate_row(row)
        row["revision"] = str(uuid4())
        data["prs"][key] = row

    def _put_census_locked(self, data, key, row):
        """Commit census-owned fields; a worker grant keeps its bytes and loop state (P3-1)."""
        existing = data["prs"].get(key) or {}
        protected = ("worker_lease", "lease_holder", "lease_holder_pid", "lease_expires_at")
        if not any(existing.get(k) is not None for k in protected):
            self._put_locked(data, key, row)
            return
        if pr_key(row["repo"], row["pr_number"]) != key:
            raise StateValidationError(f"{key}: identity mismatch")
        merged = dict(existing)
        for field in CENSUS_OWNED_FIELDS:
            if field in row:
                merged[field] = row[field]
        # A leased row is never closed, vanished or moved out of its grant by census.
        merged["state"] = existing.get("state", "open")
        merged["vanished_at"] = existing.get("vanished_at")
        merged["queue_priority"] = compute_queue_priority(merged)
        self._validate_row(merged)
        merged["revision"] = str(uuid4())
        data["prs"][key] = merged

    def prune(self, allowed_repos: set[str]) -> list[str]:
        observed = self.load()["prs"]
        candidates = {k for k, r in observed.items() if r["repo"] not in allowed_repos}
        removed = []
        with self._locked_index(candidates) as data:
            for key in sorted(candidates):
                row = data["prs"].get(key)
                if (row is None or row != observed[key] or row.get("fencing_token") != 0
                        or row.get("loop_state") in NON_ADMISSIBLE_STATES):
                    continue
                lock = PRLock(self.state_dir, row["repo"], row["pr_number"])
                if _lease_status(row, lock, parse_utc_iso(utc_now_iso())) == "idle":
                    del data["prs"][key]
                    removed.append(key)
            if removed:
                self._save_locked(data)
        return removed

    @contextmanager
    def _edit_lease(self, key: str, lock: PRLock):
        """Serialize worker operations and commit grant, fence and counters together.

        Yields ``(row, data)``: the mutable copy of this PR's row and the whole
        index reread under the locks, so a grant can recheck global invariants
        against live state rather than a stale admission snapshot.
        """
        with lock.hold(non_blocking=True), _exclusive_file_lock(self.lock_path, non_blocking=True):
            data = self.load()
            row = dict(data["prs"][key])
            yield row, data
            if row != data["prs"][key]:
                self._put_locked(data, key, row, worker=True)
                self._save_locked(data)

    def grant_lease(self, key: str, *, pin: dict, lease_holder: str,
                    expected_fencing_token: int, now_utc: str | None = None) -> dict:
        repo, number = key.split("#")
        lock = PRLock(self.state_dir, repo, int(number))
        with self._edit_lease(key, lock) as (row, data):
            stamp = now_utc or utc_now_iso()
            now = parse_utc_iso(stamp)
            if (not self.is_admissible(row) or row["loop_state"] not in ("QUEUED", "STALE")
                    or _lease_status(row, lock, now) != "idle" or pin != _pin(row)
                    or type(row["fencing_token"]) is not int
                    or type(expected_fencing_token) is not int
                    or row["fencing_token"] != expected_fencing_token):
                raise StateValidationError("invalid or stale grant request")
            # Recheck the global cap under the state-index lock: the admission
            # snapshot that selected this PR may be stale. The target itself is
            # excluded, so re-granting or renewing a held lease is never newly
            # refused.
            in_flight = sum(
                1
                for other_key, other in data["prs"].items()
                if other_key != key
                and other.get("state", "open") == "open"
                and other.get("vanished_at") is None
                and other.get("loop_state") == "IN REVIEW"
            )
            if in_flight >= GLOBAL_IN_FLIGHT_CAP:
                raise StateValidationError(
                    f"global in-flight cap {GLOBAL_IN_FLIGHT_CAP} reached"
                )
            if row.get("attempt_pin", pin) != pin:
                row["attempt_count"] = 0
            lease = dict(repo=repo, pr_number=int(number), lease_id=str(uuid4()),
                         lease_holder=lease_holder, fencing_token=expected_fencing_token + 1,
                         pin=pin, granted_at=stamp, heartbeat_at=stamp, lease_expires_at=_deadline(stamp))
            row.update(worker_lease=lease, loop_state="IN REVIEW", lease_holder=lease_holder,
                       fencing_token=lease["fencing_token"], lease_expires_at=lease["lease_expires_at"])
            if _lease_status(row, lock, now) != "active":
                raise StateValidationError("invalid grant identity")
            return lease

    @contextmanager
    def _owned_lease(self, key, lease, now_utc):
        repo, number = key.split("#")
        lock = PRLock(self.state_dir, repo, int(number))
        with self._edit_lease(key, lock) as (row, _):
            stamp = now_utc or utc_now_iso()
            if (not stamp.endswith("Z") or _lease_status(row, lock, parse_utc_iso(stamp)) != "active"
                    or canonical_json(row["worker_lease"]) != canonical_json(lease)):
                raise StateValidationError("stale or unowned lease")
            yield row, stamp

    def heartbeat_lease(self, key: str, lease: dict, *, now_utc: str | None = None) -> dict:
        with self._owned_lease(key, lease, now_utc) as (row, stamp):
            renewed = dict(lease, heartbeat_at=stamp, lease_expires_at=_deadline(stamp))
            row.update(worker_lease=renewed, lease_expires_at=renewed["lease_expires_at"])
            return renewed

    def release_lease(self, key: str, lease: dict, *, now_utc: str | None = None) -> None:
        with self._owned_lease(key, lease, now_utc) as (row, _):
            row.update(worker_lease=None, lease_holder=None, lease_expires_at=None,
                       fencing_token=row["fencing_token"] + 1, loop_state="QUEUED")

    def upsert_pr(
        self,
        key: str,
        record: dict[str, Any],
        *,
        expected_fencing_token: int | None = None,
    ) -> dict[str, Any]:
        return self._write_pr(key, record, expected_fencing_token, replace=True)

    def update_pr(
        self,
        key: str,
        patch: dict[str, Any],
        *,
        expected_fencing_token: int | None = None,
        expected_row: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._write_pr(key, patch, expected_fencing_token, expected_row=expected_row)

    _SUPERSEDED_JUDGMENT_FIELDS = ("verdict", "clean_rounds", "last_judged_pin",
                                   "last_clean_round_pin")

    def _rejects_superseded_judgment(self, existing: dict[str, Any], fields: dict[str, Any]) -> bool:
        """A superseded grant may not create judgment at a head it never reviewed (P3-a).

        Clearing (``None``/``0``) stays allowed, and this only guards generic
        ``update_pr``/``upsert_pr`` writes: census, validation/tripwire and lease
        recovery use their own paths.
        """
        if not any(field in fields for field in self._SUPERSEDED_JUDGMENT_FIELDS):
            return False
        lock = PRLock(self.state_dir, existing["repo"], existing["pr_number"])
        status = _lease_status(existing, lock, parse_utc_iso(utc_now_iso()))
        if status not in ("superseded", "superseded_expired", "superseded_max_runtime"):
            return False
        for field in self._SUPERSEDED_JUDGMENT_FIELDS:
            if field not in fields:
                continue
            value = fields[field]
            cleared = value in (None, 0) if field == "clean_rounds" else value is None
            if not cleared and canonical_json(value) != canonical_json(existing.get(field)):
                return True
        return False

    def _write_pr(self, key, fields, expected_token, *, replace=False, expected_row=None):
        with self._locked_index([key]) as data:
            existing = data["prs"].get(key)
            if existing is None and not replace:
                raise KeyError(f"unknown PR in StateIndex: {key}")
            if expected_token is not None and (
                type(expected_token) is not int or expected_token != (existing or {}).get("fencing_token", 0)
            ):
                raise StaleFencingTokenError(f"{key}: fencing_token mismatch")
            if expected_row is not None and existing != expected_row:
                raise StateValidationError(f"{key}: stale snapshot")
            if existing is not None and self._rejects_superseded_judgment(existing, fields):
                raise StateValidationError(f"{key}: worker grant is superseded")
            if existing and (replace or "revision" in fields):
                # A row written before revisions existed is at revision zero, so a
                # caller carrying no revision may replace it once (the write below
                # stamps a real one). Any other supplied revision is stale.
                if (fields.get("revision") or "0") != (existing.get("revision") or "0"):
                    raise StateValidationError(f"{key}: stale revision")
            row = dict(fields) if replace else {**existing, **fields}
            self._put_locked(data, key, row)
            self._save_locked(data)
            return row

    @staticmethod
    def is_admissible(row: dict[str, Any]) -> bool:
        """Per §3.1/§4.0/§4.1: admissible iff loop_state not in NON_ADMISSIBLE_STATES (disputed_flag never blocks)."""
        return (
            row.get("state", "open") == "open"
            and row.get("vanished_at") is None
            and row.get("loop_state") not in NON_ADMISSIBLE_STATES
        )

    def in_flight_count(self) -> int:
        data = self.load()
        return sum(
            1
            for row in data["prs"].values()
            if row.get("state", "open") == "open"
            and row.get("vanished_at") is None
            and row.get("loop_state") == "IN REVIEW"
        )

    def select_admissible_queue(self, *, limit: int = GLOBAL_IN_FLIGHT_CAP) -> list[dict[str, Any]]:
        """Select admissible queued/stale PRs ordered by §3.1 Rule 5 risk priority up to free global slots."""
        data = self.load()
        rows = data["prs"].values()
        in_flight = sum(
            1
            for r in rows
            if r.get("state", "open") == "open"
            and r.get("vanished_at") is None
            and r.get("loop_state") == "IN REVIEW"
        )
        available = max(0, limit - in_flight)
        if available == 0:
            return []
        candidates = [
            r
            for r in rows
            if self.is_admissible(r) and r.get("loop_state") in ("QUEUED", "STALE")
        ]
        candidates.sort(
            key=lambda r: (
                compute_queue_priority(r),
                r.get("queued_at") or r.get("created_at") or "",
                pr_key(r["repo"], r["pr_number"]),
            )
        )
        return candidates[:available]

    def apply_head_change(
        self,
        key: str,
        *,
        new_head_sha: str,
        new_patch_id: str | None,
        new_base_tree_sha: str | None,
    ) -> dict[str, Any]:
        """Handle §5.2/§5.3/§6.4 head changes without incrementing clean_rounds on re-pin."""
        row = self.get_pr(key)
        if row is None:
            raise KeyError(f"unknown PR in StateIndex: {key}")
        old_head = row.get("head_sha")
        old_patch = row.get("patch_id")
        old_base_tree = row.get("base_tree_sha")

        if old_head == new_head_sha and old_patch == new_patch_id and old_base_tree == new_base_tree_sha:
            return row

        same_content = (
            old_patch is not None
            and new_patch_id == old_patch
            and old_base_tree is not None
            and new_base_tree_sha == old_base_tree
        )
        if same_content:
            # §5.2: Re-pin head_sha onto the same verdict without incrementing clean_rounds.
            patch: dict[str, Any] = {"head_sha": new_head_sha}
            if isinstance(row.get("last_judged_pin"), dict):
                patch["last_judged_pin"] = {
                    **row["last_judged_pin"],
                    "head_sha": new_head_sha,
                }
            return self.update_pr(key, patch, expected_row=row)

        # Substantive content or base_tree_sha changed: mark STALE & reset clean_rounds = 0.
        patch = {
            "head_sha": new_head_sha,
            "patch_id": new_patch_id,
            "base_tree_sha": new_base_tree_sha,
            "verdict": None,
            "clean_rounds": 0,
        }
        if row.get("loop_state") == "AWAITING_OWNER":
            # §6.4: substantive change resets attempt_count=0 and moves STALE -> QUEUED.
            patch["attempt_count"] = 0
            patch["awaiting_owner_reason"] = None
            patch["loop_state"] = "QUEUED"
        elif row.get("loop_state") != "QUARANTINED":
            patch["loop_state"] = "STALE"
        return self.update_pr(key, patch, expected_row=row)

    def promote_case_watch(
        self,
        key: str,
        ledger: Ledger,
        *,
        slot_id: str,
        note: str = "",
    ) -> dict[str, Any]:
        """Per §4.3/§6.2/§6.4: clear AWAITING_AUTHOR or AWAITING_OWNER, reset attempt_count=0, set priority 1."""
        row = self.get_pr(key)
        if row is None:
            raise KeyError(f"unknown PR in StateIndex: {key}")
        prev_state = row["loop_state"]
        patch: dict[str, Any] = {
            "case_watch": True,
            "attempt_count": 0,
            "awaiting_owner_reason": None,
            "parked_since": None,
        }
        if prev_state in ("AWAITING_AUTHOR", "AWAITING_OWNER", "STALE", "QUEUED"):
            patch["loop_state"] = "QUEUED"
        updated = self.update_pr(key, patch, expected_row=row)
        ledger.append(
            slot_id=slot_id,
            job_type="owner",
            event_type="CASE_WATCH_PROMOTED",
            payload={
                "repo": row["repo"],
                "pr": row["pr_number"],
                "previous_state": prev_state,
                "new_state": updated["loop_state"],
                "note": note,
            },
        )
        return updated

    def owner_unpark(
        self,
        key: str,
        ledger: Ledger,
        *,
        slot_id: str,
        event_type: str = "OWNER_UNPARK",
        external_oracle: dict[str, Any] | None = None,
        note: str = "",
    ) -> dict[str, Any]:
        """Per §6.4: owner unpark/oracle/clear exits AWAITING_OWNER cleanly."""
        if event_type not in OWNER_UNPARK_EVENTS:
            raise ValueError(f"invalid owner unpark event {event_type!r}")
        row = self.get_pr(key)
        if row is None:
            raise KeyError(f"unknown PR in StateIndex: {key}")
        updated = self.update_pr(
            key,
            {
                "loop_state": "QUEUED",
                "attempt_count": 0,
                "awaiting_owner_reason": None,
                "parked_since": None,
            },
            expected_row=row,
        )
        ledger.append(
            slot_id=slot_id,
            job_type="owner",
            event_type=event_type,
            payload={
                "repo": row["repo"],
                "pr": row["pr_number"],
                "previous_state": row["loop_state"],
                "external_oracle": external_oracle,
                "note": note,
            },
        )
        return updated


class PostingIntents:
    """Write-ahead append-only posting_intents.jsonl serialized via posting_intents.lock."""

    def __init__(self, state_dir: Path):
        self.state_dir = ensure_state_dir(Path(state_dir))
        self.intents_path = self.state_dir / "posting_intents.jsonl"
        self.lock_path = self.state_dir / "posting_intents.lock"

    def record(
        self,
        record_type: str,
        *,
        slot_id: str,
        repo: str,
        pr_number: int,
        head_sha: str,
        finding_id: str,
        meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if record_type not in POSTING_INTENT_TYPES:
            raise ValueError(f"invalid posting intent type {record_type!r}")
        _validate_repo_pr(repo, pr_number)
        entry = {
            "ts_utc": utc_now_iso(),
            "record_type": record_type,
            "slot_id": slot_id,
            "repo": repo,
            "pr": pr_number,
            "head_sha": head_sha,
            "finding_id": finding_id,
            "meta": meta or {},
        }
        line = canonical_json(entry) + "\n"
        with _exclusive_file_lock(self.lock_path):
            fd = os.open(
                str(self.intents_path),
                os.O_CREAT | os.O_WRONLY | os.O_APPEND,
                0o600,
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8", closefd=False) as handle:
                    handle.write(line)
                    handle.flush()
                    os.fsync(handle.fileno())
            finally:
                os.close(fd)
        return entry

    def _read_unlocked(self):
        if not self.intents_path.exists():
            return []
        raw = self.intents_path.read_text(encoding="utf-8")
        return [json.loads(line) for line in raw.splitlines() if line.strip()]

    def read_all(self) -> list[dict[str, Any]]:
        with _exclusive_file_lock(self.lock_path):
            return self._read_unlocked()

    @contextmanager
    def versions(self, *, non_blocking=False):
        """Hold the intent lock. Append position distinguishes identical repeated records."""
        with _exclusive_file_lock(self.lock_path, non_blocking=non_blocking):
            latest = {}
            for position, entry in enumerate(self._read_unlocked()):
                key = (entry["repo"], int(entry["pr"]), entry["head_sha"], entry["finding_id"])
                latest[key] = position, entry
            yield latest

    def latest_by_key(self) -> dict[tuple[str, int, str, str], dict[str, Any]]:
        with self.versions() as latest:
            return {key: entry for key, (_, entry) in latest.items()}

    def is_duplicate_or_in_flight(
        self,
        repo: str,
        pr_number: int,
        head_sha: str,
        finding_id: str,
    ) -> bool:
        """Return True when (repo, pr, head_sha, finding_id) has active 'intent' or 'confirm'."""
        latest = self.latest_by_key().get((repo, pr_number, head_sha, finding_id))
        return latest is not None and latest.get("record_type") in ("intent", "confirm")

    def pending_intents(self) -> list[dict[str, Any]]:
        """Return unresolved 'intent' records awaiting reconcile crash recovery."""
        return [
            entry
            for entry in self.latest_by_key().values()
            if entry.get("record_type") == "intent"
        ]
