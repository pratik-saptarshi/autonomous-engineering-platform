"""MS-4.4 rollback rehearsal guards: freeze promotion, refuse stale state, no signals.

The rehearsal itself runs in a temporary state directory against retained evidence
(``tests/test_rollback_rehearsal.py``). This module holds only the small pure core
those steps assert:

* a **freeze marker** (``promotion_freeze.json``) and the checked promotion path:
  while the marker exists, :func:`commit_generation_checked` refuses to stage a
  bundle or move the generation pointer at all, so the current generation stays
  current and every retained generation keeps its bytes. The freeze guard itself
  lives in :mod:`pr_review_loop.snapshot_commit` (checked before staging and
  re-checked before the pointer write); :func:`promotion_frozen` here is the
  state-dir form of it, and the checked path delegates instead of duplicating it;
* a **snapshot restore guard**: :func:`restore_state_snapshot` returns a
  snapshot's index payload only when its recorded ledger head is exactly the
  live head. A snapshot behind the ledger (stale state over newer evidence),
  ahead of it (foreign state) or forked at the same seq (broken hash chain) is
  refused and nothing is written;
* an **unsafe-signal refusal**: :func:`assert_no_unsafe_signals` fails on any
  recorded call to a process-signalling entry point, because rollback recovery
  must defer an ambiguous lease, never signal a stored PID;
* a **checklist runner** so the rehearsal records each step's evidence in order
  and can require that none is missing before it reports success.

Nothing here reads live state, starts a process, sends a signal, or touches the
network. Legacy PID-based recovery stays disabled: the recovery path used by the
rehearsal is :func:`pr_review_loop.storage.reap_expired_lease`, which fences a
grant without consulting any process ID and defers an ambiguous one.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from .canonical import atomic_write_json
from .snapshot_commit import commit_generation
from .snapshot_commit import promotion_frozen as _marker_frozen

__all__ = [
    "FREEZE_MARKER_NAME",
    "PromotionFrozenError",
    "RollbackChecklist",
    "RollbackRehearsalError",
    "StaleSnapshotError",
    "UnsafeSignalError",
    "assert_no_unsafe_signals",
    "build_state_snapshot",
    "clear_freeze",
    "commit_generation_checked",
    "freeze_marker_path",
    "freeze_promotion",
    "promotion_frozen",
    "restore_state_snapshot",
]

FREEZE_MARKER_NAME = "promotion_freeze.json"

_SHA256_HEX = frozenset("0123456789abcdef")


class RollbackRehearsalError(Exception):
    """A rollback step would ignore a freeze, restore stale state or signal a process."""


class PromotionFrozenError(RollbackRehearsalError):
    """Generation promotion is frozen: the current generation must stay current."""


class StaleSnapshotError(RollbackRehearsalError):
    """A state snapshot is not the live ledger head and must never be restored."""


class UnsafeSignalError(RollbackRehearsalError):
    """A rollback path tried to signal a process instead of deferring."""


def _is_sha256_hex(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and set(value) <= _SHA256_HEX
    )


def _head_pair(head: Any, label: str) -> tuple[int, str]:
    """(seq, entry_hash) of a ledger/checkpoint head, or refuse a malformed one."""
    if not isinstance(head, Mapping):
        raise RollbackRehearsalError(f"{label} must be a mapping: {head!r}")
    seq = head.get("seq")
    if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
        raise RollbackRehearsalError(f"{label}.seq must be a non-negative int: {seq!r}")
    entry_hash = head.get("entry_hash")
    if not _is_sha256_hex(entry_hash):
        raise RollbackRehearsalError(
            f"{label}.entry_hash must be a lowercase sha256 digest: {entry_hash!r}"
        )
    return seq, entry_hash


# -- freeze marker and the checked promotion path -----------------------------


def freeze_marker_path(state_dir: Path | str) -> Path:
    return Path(state_dir) / FREEZE_MARKER_NAME


def freeze_promotion(state_dir: Path | str, *, reason: str, frozen_at: str) -> dict[str, Any]:
    """Write the freeze marker; nothing may promote a generation until it is cleared."""
    if not isinstance(reason, str) or not reason.strip():
        raise RollbackRehearsalError("a freeze needs a reason")
    marker = {"version": 1, "frozen": True, "reason": reason, "frozen_at": frozen_at}
    atomic_write_json(freeze_marker_path(state_dir), marker)
    return marker


def promotion_frozen(state_dir: Path | str) -> bool:
    """Fail closed: any marker file freezes, even an empty or corrupt one.

    The state-dir form of :func:`pr_review_loop.snapshot_commit.promotion_frozen`;
    the marker check itself is defined once, in the promotion path.
    """
    return _marker_frozen(freeze_marker_path(state_dir))


def clear_freeze(state_dir: Path | str) -> bool:
    """Owner repair action: remove the marker. Returns whether one was present."""
    path = freeze_marker_path(state_dir)
    if not path.exists():
        return False
    path.unlink()
    return True


def _freeze_reason(state_dir: Path | str) -> str:
    try:
        marker = json.loads(freeze_marker_path(state_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unreadable freeze marker"
    if isinstance(marker, Mapping) and isinstance(marker.get("reason"), str):
        return marker["reason"]
    return "freeze marker present"


def commit_generation_checked(
    artifacts: Mapping[str, bytes] | Path,
    *,
    state_dir: Path | str,
    generation: str,
    adapter: Any,
    local_chain: Sequence[Mapping[str, Any]] | None,
    release: str,
    bundles_dir: Path,
    pointer_path: Path,
    after_ack_hook: Callable[[dict[str, Any]], None] | None = None,
    pointer_writer: Callable[[Path, dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    """The candidate promotion path: refuse entirely while promotion is frozen.

    Delegates the freeze guard to :func:`pr_review_loop.snapshot_commit.commit_generation`
    (checked before staging and re-checked before the pointer write), so a frozen
    attempt leaves the bundle directory, the witness and the generation pointer
    byte-identical, and a freeze set mid-call still blocks the pointer move. The
    raised hold is this module's :class:`PromotionFrozenError` for the pre-check;
    a mid-call freeze raises ``snapshot_commit.PromotionFrozen``.
    """
    if promotion_frozen(state_dir):
        raise PromotionFrozenError(
            f"generation promotion is frozen in {Path(state_dir)}: {_freeze_reason(state_dir)}"
        )
    return commit_generation(
        artifacts,
        generation=generation,
        adapter=adapter,
        local_chain=local_chain,
        release=release,
        bundles_dir=bundles_dir,
        pointer_path=pointer_path,
        after_ack_hook=after_ack_hook,
        pointer_writer=pointer_writer,
        freeze_marker=freeze_marker_path(state_dir),
    )


# -- stale-state restore guard ------------------------------------------------


def build_state_snapshot(
    *, index: Mapping[str, Any], ledger_head: Mapping[str, Any]
) -> dict[str, Any]:
    """Capture a restorable index snapshot bound to the ledger head it was taken at."""
    seq, entry_hash = _head_pair(ledger_head, "ledger head")
    if not isinstance(index, Mapping) or not isinstance(index.get("prs"), Mapping):
        raise RollbackRehearsalError("a snapshot needs an index payload with a prs map")
    return {
        "version": 1,
        "ledger_head": {"seq": seq, "entry_hash": entry_hash},
        "index": dict(index),
    }


def _head_relation(snapshot_head: Any, ledger_head: Any) -> str:
    """Classify a snapshot head against the live head: current, behind, ahead or forked."""
    snap_seq, snap_hash = _head_pair(snapshot_head, "snapshot head")
    live_seq, live_hash = _head_pair(ledger_head, "ledger head")
    if snap_seq < live_seq:
        return "behind"
    if snap_seq > live_seq:
        return "ahead"
    if snap_hash != live_hash:
        return "forked"
    return "current"


def restore_state_snapshot(
    snapshot: Mapping[str, Any], ledger_head: Mapping[str, Any]
) -> dict[str, Any]:
    """Return a snapshot's index payload only when it is exactly the live ledger head.

    Refuses, with no side effects, when the snapshot is behind the ledger (stale
    state over newer evidence), ahead of it (foreign/future state) or forked at
    the same seq (the snapshot's hash chain is not the ledger's). The caller
    applies the returned payload under its own locks.
    """
    if not isinstance(snapshot, Mapping):
        raise StaleSnapshotError(f"snapshot must be a mapping: {snapshot!r}")
    try:
        relation = _head_relation(snapshot.get("ledger_head"), ledger_head)
    except RollbackRehearsalError as exc:
        raise StaleSnapshotError(str(exc)) from exc
    if relation != "current":
        snap = snapshot.get("ledger_head")
        snap = snap if isinstance(snap, Mapping) else {}
        live = ledger_head if isinstance(ledger_head, Mapping) else {}
        raise StaleSnapshotError(
            f"snapshot head seq={snap.get('seq')!r} hash={snap.get('entry_hash')!r} is "
            f"{relation} the ledger head seq={live.get('seq')!r} "
            f"hash={live.get('entry_hash')!r}; refusing to restore stale state"
        )
    index = snapshot.get("index")
    if not isinstance(index, Mapping) or not isinstance(index.get("prs"), Mapping):
        raise StaleSnapshotError("snapshot carries no index payload")
    return dict(index)


# -- unsafe signalling --------------------------------------------------------


def assert_no_unsafe_signals(calls: Iterable[Any]) -> None:
    """A rollback recovery that signalled any process fails; the only pass is silence."""
    recorded = tuple(calls)
    if recorded:
        raise UnsafeSignalError(
            f"rollback recovery invoked a process-signalling entry point: {recorded!r}"
        )


# -- checklist runner ---------------------------------------------------------


class RollbackChecklist:
    """Ordered, append-only record of rehearsal steps and their evidence."""

    def __init__(self) -> None:
        self._items: list[dict[str, Any]] = []

    def record(self, step: str, **evidence: Any) -> None:
        if not isinstance(step, str) or not step.strip():
            raise RollbackRehearsalError("a checklist step needs a name")
        if any(item["step"] == step for item in self._items):
            raise RollbackRehearsalError(f"checklist step {step!r} was already recorded")
        self._items.append({"step": step, "ok": True, **evidence})

    def items(self) -> tuple[dict[str, Any], ...]:
        return tuple(dict(item) for item in self._items)

    def steps(self) -> tuple[str, ...]:
        return tuple(item["step"] for item in self._items)

    def require(self, *steps: str) -> None:
        missing = [step for step in steps if step not in self.steps()]
        if missing:
            raise RollbackRehearsalError(f"checklist is missing steps: {missing}")
