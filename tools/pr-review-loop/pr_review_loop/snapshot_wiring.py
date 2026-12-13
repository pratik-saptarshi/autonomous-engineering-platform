"""Stage-1 snapshot-commit wiring (MS-2.5b): injected committer, default off.

The Stage-1 jobs refresh the tracker as their last step, so a crash between the
refresh and the durable checkpoint used to leave a published artifact with no
committed generation. This module gives :mod:`pr_review_loop.stage1` an injected
``snapshot_committer`` seam: when one is supplied, the reconcile cycle stages the
hourly bundle from the artifacts it actually produced, commits it through the
committer (which owns the witness adapter, the bundle directory, the generation
pointer and any freeze marker), and records the outcome in the cycle result.

Default off
    ``snapshot_committer=None`` is the production default until cutover: the
    cycle behaves exactly as before and no snapshot directory or pointer is
    created.

Failure never fails the cycle
    A hold, a freeze or any committer exception is recorded as a loud
    ``DEFERRED`` outcome under :data:`SNAPSHOT_COMMIT_RESULT` in the returned
    cycle result (with the hold reason and detail); the census/validate/reconcile
    results stand, and no gate evidence is committed. Only a successful pointer
    move is reported as ``COMMITTED``.

Gate check hook
    :meth:`SnapshotCommitter.verify_bundle_root` is the minimal integration
    point for a gate check; :func:`verify_committed_generation` calls it and does
    nothing else. Consuming the committed generation inside ``check_g1`` /
    ``gate_policy`` (historical roots on every gate check, MS-2.6/4.6) is not
    wired in this subtask and ``check_g1`` semantics are unchanged.

Artifacts
    :func:`collect_cycle_artifacts` stages only what the cycle produced on disk:
    the census manifest (immutable generation file and current pointer), the
    three receipt bytes, the tracker artifacts (snapshot, workbook, CSV mirrors)
    and the ledger head witness. Nothing is fabricated; a missing file is simply
    absent. The remote acknowledgement and the derived gate report are excluded
    by :mod:`pr_review_loop.snapshot_commit` even if they are added to the inputs.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

from .snapshot_commit import commit_generation, recover_generation, verify_bundle_root

__all__ = [
    "SNAPSHOT_COMMIT_RESULT",
    "SnapshotCommitter",
    "WitnessSnapshotCommitter",
    "collect_cycle_artifacts",
    "commit_cycle_snapshot",
    "generation_name",
    "verify_committed_generation",
]

#: The cycle-result field carrying the snapshot-commit outcome (only when injected).
SNAPSHOT_COMMIT_RESULT = "snapshot_commit"

#: ``status`` values of that field. ``DEFERRED`` covers every hold/freeze/failure.
COMMITTED = "COMMITTED"
DEFERRED = "DEFERRED"

#: Default freeze marker, colocated with the generation pointer it guards.
PROMOTION_FREEZE_FILENAME = "promotion_freeze.json"

_UNSAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class SnapshotCommitter(Protocol):
    """The injected interface Stage-1 uses; it is commit_generation-compatible.

    A structural protocol: any object with these methods is accepted, and nothing
    does an isinstance check (``runtime_checkable`` is deliberately not used - a
    method-shape check would say nothing about behaviour). An implementation owns
    everything the witness path needs (adapter, bundle directory, pointer path,
    freeze marker), so the job only supplies the artifacts, the generation, the
    local chain and the release.
    """

    def commit_generation(
        self,
        artifacts: Mapping[str, bytes] | Path,
        *,
        generation: str,
        local_chain: Sequence[Mapping[str, Any]] | None,
        release: str,
    ) -> Mapping[str, Any]:
        """Stage, bind to the checkpoint, read back, then move the pointer."""
        ...

    def verify_bundle_root(self, generation: str) -> str:
        """Recompute a committed generation's root for a gate check."""
        ...


class WitnessSnapshotCommitter:
    """The D-02 snapshot committer over an injected witness adapter.

    ``adapter`` speaks the MS-2.3a witness protocol (a fake in tests, the enrolled
    GitHub checkpoint repository after MS-2.3b). ``freeze_marker`` is optional:
    it defaults to ``promotion_freeze.json`` beside ``pointer_path`` (MS-2.5b
    P3-1), so a caller that owns the pointer cannot lose the freeze by omission;
    an explicit path overrides the default. When the marker exists, promotion is
    refused (checked before staging and re-checked before the pointer write, see
    :func:`pr_review_loop.snapshot_commit.commit_generation`).
    """

    def __init__(
        self,
        *,
        adapter: Any,
        bundles_dir: Path,
        pointer_path: Path,
        freeze_marker: Path | str | None = None,
    ) -> None:
        self.adapter = adapter
        self.bundles_dir = Path(bundles_dir)
        self.pointer_path = Path(pointer_path)
        if freeze_marker is None:
            freeze_marker = self.pointer_path.parent / PROMOTION_FREEZE_FILENAME
        self.freeze_marker = Path(freeze_marker)

    def commit_generation(
        self,
        artifacts: Mapping[str, bytes] | Path,
        *,
        generation: str,
        local_chain: Sequence[Mapping[str, Any]] | None,
        release: str,
    ) -> dict[str, Any]:
        return commit_generation(
            artifacts,
            generation=generation,
            adapter=self.adapter,
            local_chain=local_chain,
            release=release,
            bundles_dir=self.bundles_dir,
            pointer_path=self.pointer_path,
            freeze_marker=self.freeze_marker,
        )

    def verify_bundle_root(self, generation: str) -> str:
        return verify_bundle_root(
            generation,
            bundles_dir=self.bundles_dir,
            pointer_path=self.pointer_path,
            adapter=self.adapter,
        )

    def recover_generation(
        self,
        *,
        generation: str,
        pointer_writer: Callable[[Path, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Recover a bundle this committer preserved after a lost acknowledgement.

        The committer's freeze marker is passed through, so recovery cannot move
        the pointer while promotion is frozen (see
        :func:`pr_review_loop.snapshot_commit.recover_generation`).
        """
        return recover_generation(
            generation=generation,
            adapter=self.adapter,
            bundles_dir=self.bundles_dir,
            pointer_path=self.pointer_path,
            pointer_writer=pointer_writer,
            freeze_marker=self.freeze_marker,
        )


def _put(items: dict[str, bytes], name: str, path: Path) -> None:
    """Collect one artifact. An unreadable file is a TOCTOU race, not a crash.

    ``is_file`` then ``read_bytes`` can lose: the file may be removed or made
    unreadable in between. The read is not guarded here; it runs inside
    :func:`commit_cycle_snapshot`'s try, so such a race becomes a ``DEFERRED``
    outcome instead of escaping the cycle, and nothing is staged for it.
    """
    if path.is_file():
        items[name] = path.read_bytes()


def collect_cycle_artifacts(
    state_dir: Path | str, *, census_generation: str | None = None
) -> dict[str, bytes]:
    """The smallest honest bundle input: what this cycle actually wrote to disk."""
    state_dir = Path(state_dir)
    items: dict[str, bytes] = {}
    if isinstance(census_generation, str) and census_generation.strip():
        _put(
            items,
            f"manifests/{census_generation}.json",
            state_dir / "manifests" / f"{census_generation}.json",
        )
    _put(items, "manifests/current.json", state_dir / "census_manifest.json")
    for name in ("census_receipt.json", "validate_receipt.json", "reconcile_receipt.json"):
        _put(items, f"receipts/{name}", state_dir / name)
    _put(items, "tracker/tracker_snapshot.json", state_dir / "tracker_snapshot.json")
    _put(
        items,
        "tracker/standing-pr-review-tracker.xlsx",
        state_dir / "standing-pr-review-tracker.xlsx",
    )
    csv_dir = state_dir / "tracker_csv"
    if csv_dir.is_dir():
        for csv_path in sorted(csv_dir.glob("*.csv")):
            _put(items, f"tracker/csv/{csv_path.name}", csv_path)
    _put(items, "ledger/head.json", state_dir / "witness_head.json")
    return items


def generation_name(slot_id: str, head: Mapping[str, Any] | None) -> str:
    """A write-once generation name: sanitized slot plus the ledger head seq.

    The seq makes a replay at a moved ledger head a new generation; a replay at
    the same head collides with the staged bundle and is reported as DEFERRED
    (the existing generation is never overwritten).
    """
    seq = head.get("seq") if isinstance(head, Mapping) else None
    seq = seq if isinstance(seq, int) and not isinstance(seq, bool) else 0
    safe = _UNSAFE_NAME.sub("-", slot_id).strip("-.") or "cycle"
    return f"{safe}-h{seq}"


def commit_cycle_snapshot(
    committer: SnapshotCommitter,
    *,
    state_dir: Path | str,
    ledger: Any,
    slot_id: str,
    release: str,
    census_generation: str | None = None,
) -> dict[str, Any]:
    """Commit this cycle's generation; never raise, always return the outcome.

    Success is only reported when the committer returned after moving the pointer
    (the committer itself raises instead of returning on any hold). Every
    exception - from reading the ledger, naming the generation, collecting the
    artifacts or the commit itself - becomes a ``DEFERRED`` outcome with its hold
    ``reason``; only ``BaseException`` (a real interrupt) escapes.

    The ledger is read exactly once: the head that names the generation and the
    chain handed to the witness come from the same snapshot, so a concurrent
    append cannot make them disagree.
    """
    outcome: dict[str, Any] = {"status": DEFERRED, "generation": None, "artifacts": []}
    try:
        chain = ledger.read_all()
        head = chain[-1] if chain else None
        generation = generation_name(slot_id, head)
        outcome["generation"] = generation
        artifacts = collect_cycle_artifacts(state_dir, census_generation=census_generation)
        outcome["artifacts"] = sorted(artifacts)
        record = committer.commit_generation(
            artifacts,
            generation=generation,
            local_chain=chain,
            release=release,
        )
    except Exception as exc:  # noqa: BLE001 - a hold must never fail the cycle
        reason = getattr(exc, "reason", None)
        detail = getattr(exc, "detail", None)
        outcome.update(
            reason=reason or type(exc).__name__,
            detail=detail or str(exc),
        )
        return outcome
    if not isinstance(record, Mapping):
        outcome.update(reason="malformed_committer_result", detail=repr(record))
        return outcome
    checkpoint = record.get("checkpoint")
    outcome.update(
        status=COMMITTED,
        bundle_root=record.get("bundle_root"),
        checkpoint=(
            {"seq": checkpoint.get("seq"), "entry_hash": checkpoint.get("entry_hash")}
            if isinstance(checkpoint, Mapping)
            else None
        ),
    )
    return outcome


def verify_committed_generation(committer: SnapshotCommitter, generation: str) -> str:
    """Gate-check hook: verify a committed generation's root through the committer.

    This is the integration point for MS-2.6/4.6; wiring it into ``check_g1`` is
    out of scope here and its semantics are unchanged.
    """
    return committer.verify_bundle_root(generation)
