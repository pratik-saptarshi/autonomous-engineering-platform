"""Canonical JSON serialization, hashing, UTC timestamps, and atomic I/O helpers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence
from zoneinfo import ZoneInfo

CHICAGO_TZ = ZoneInfo("America/Chicago")

EVIDENCE_SCHEMA_VERSION = 2
RELEASE_ID = "v2.3-m2"

_UTC_HOUR_SLOT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}Z$")


def canonical_json(obj: Any) -> str:
    """Serialize obj as canonical compact ASCII UTF-8 JSON per Plan v2.2 §8."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_canonical(obj: Any) -> str:
    """Return SHA-256 hex digest of canonical_json(obj)."""
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 Z format (second precision)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def chicago_hour_slot(dt: datetime | None = None) -> str:
    """Return current America/Chicago hourly slot string YYYY-MM-DDTHH (display/scheduling only)."""
    ref = dt.astimezone(CHICAGO_TZ) if dt else datetime.now(CHICAGO_TZ)
    return ref.strftime("%Y-%m-%dT%H")


def utc_hour_slot(dt: datetime | None = None) -> str:
    """Return the canonical UTC hourly slot YYYY-MM-DDTHHZ (DST-unambiguous)."""
    if dt is None:
        ref = datetime.now(timezone.utc)
    elif dt.tzinfo is None:
        ref = dt.replace(tzinfo=timezone.utc)
    else:
        ref = dt.astimezone(timezone.utc)
    return ref.strftime("%Y-%m-%dT%HZ")


def _parse_utc_hour_value(value: Any) -> datetime | None:
    if not isinstance(value, str) or not _UTC_HOUR_SLOT_RE.fullmatch(value):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%dT%HZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def is_utc_hour_slot(value: Any) -> bool:
    """True iff value is a valid calendar UTC hour in exact YYYY-MM-DDTHHZ form."""
    return _parse_utc_hour_value(value) is not None


def parse_utc_hour_slot(value: Any) -> datetime | None:
    """Parse a strict UTC hourly slot; legacy Chicago strings, offsets and bad hours give None."""
    return _parse_utc_hour_value(value)


def resolve_utc_hour_slot(
    hour_slot: str | None, now_utc: str | None = None
) -> tuple[str, datetime, datetime]:
    """Resolve an explicit or default UTC hour slot to (slot, slot_dt, current_hour_dt)."""
    now_dt = parse_utc_iso(now_utc) if now_utc else datetime.now(timezone.utc)
    if hour_slot is None:
        resolved = utc_hour_slot(now_dt)
    elif is_utc_hour_slot(hour_slot):
        resolved = hour_slot
    else:
        raise ValueError(f"invalid hour_slot (expected YYYY-MM-DDTHHZ): {hour_slot!r}")
    return (
        resolved,
        parse_utc_hour_slot(resolved),
        parse_utc_hour_slot(utc_hour_slot(now_dt)),
    )


def scope_digest(repos: Iterable[str]) -> str:
    """Stable digest of the sorted unique repository scope."""
    return sha256_canonical(sorted({str(r) for r in repos}))


def population_digest(tuples: Iterable[Sequence[Any]]) -> str:
    """Stable digest of the sorted unique (repo, PR number, head SHA) population."""
    normalized = sorted({(str(t[0]), int(t[1]), str(t[2])) for t in tuples})
    return sha256_canonical([[repo, pr, head] for repo, pr, head in normalized])


def parse_utc_iso(value: str) -> datetime:
    """Parse an ISO-8601 timestamp into a timezone-aware UTC datetime."""
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _fsync_dir(dir_path: Path) -> None:
    try:
        fd = os.open(str(dir_path), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_bytes(path: Path, data: bytes, mode: int | None = 0o600) -> None:
    """Atomically write bytes via same-directory temp file, fsync, and os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent),
        prefix=f".{path.name}.",
        suffix=".tmp",
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(tmp_path, mode)
        os.replace(tmp_path, path)
        _fsync_dir(path.parent)
    except BaseException:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_json(
    path: Path,
    obj: Any,
    *,
    indent: int | None = 2,
    mode: int | None = 0o600,
) -> None:
    """Atomically serialize JSON to path with trailing newline and fsync."""
    if indent is None:
        text = canonical_json(obj) + "\n"
    else:
        text = json.dumps(obj, indent=indent, sort_keys=True, ensure_ascii=True) + "\n"
    atomic_write_bytes(path, text.encode("utf-8"), mode=mode)


def ensure_state_dir(state_dir: Path) -> Path:
    """Create state_dir and pr_lock subdirectory with mode 0o700."""
    state_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(state_dir, 0o700)
    pr_lock_dir = state_dir / "pr_lock"
    pr_lock_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(pr_lock_dir, 0o700)
    return state_dir
