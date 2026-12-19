"""Independent witness client (MS-2.3a / F-07): offline checkpoint protocol.

The authoritative checkpoint store is the remote append-only witness ruled in D-02
(the GitHub checkpoint repository in the real deployment). Local mirrors such as
``witness_head.json`` or tracker workbook cells are never read here: a gate decision
comes only from the remote head and exact equality with the local ledger head.

The client speaks to an adapter with two operations:

* ``read_head()`` returns the current protected checkpoint (or ``None``).
* ``append(record, parent=<head hash>)`` appends only when ``parent`` equals the head
  hash just read (compare-and-set, non-force) and returns an acknowledgement.

Adapters raise :class:`CheckpointUnavailable` when custody cannot be reached and
:class:`CheckpointConflict` when a compare-and-set loses to another writer, would
regress, or duplicates a seq with a different ``entry_hash``.

The adapter is a head-only read surface: ``read_head()`` returns just the current
checkpoint, so this client proves the remote head equals the local ledger head but
cannot verify the remote chain's ``prev_hash`` linkage behind it. Full-chain
verification against retained evidence is MS-2.3b/2.5 work; callers must not assume
the remote chain was verified here.

Real custody enrollment and owner attestation are MS-2.3b. :func:`enroll` here is a
fake-mode guard only: it refuses to bootstrap over a missing or regressed checkpoint.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .canonical import atomic_write_json, parse_utc_iso, sha256_canonical
from .storage import GENESIS_PREV_HASH

__all__ = [
    "CheckpointConflict",
    "CheckpointUnavailable",
    "WitnessError",
    "WitnessHold",
    "append_checkpoint",
    "build_checkpoint",
    "check_witness",
    "checkpoint_hash",
    "enroll",
    "verify_head",
]

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class WitnessError(Exception):
    """Base class for witness protocol failures."""


class WitnessHold(WitnessError):
    """Raised when the witness cannot be trusted or advanced safely.

    ``reason`` is a stable machine-readable code used by the gate and alerts.
    """

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}" if detail else reason)


class CheckpointConflict(Exception):
    """Adapter-side compare-and-set rejection (parent mismatch, regression, duplicate)."""


class CheckpointUnavailable(Exception):
    """The custody backend cannot be read or written."""


def checkpoint_hash(record: Mapping[str, Any]) -> str:
    """Ledger-style hash of a checkpoint record; ``prev_hash`` chains checkpoints."""
    return sha256_canonical(
        {key: value for key, value in record.items() if key != "checkpoint_hash"}
    )


def _sha256(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ValueError(f"{label} must be a lowercase sha256 hex digest: {value!r}")
    return value


def _seq(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{label} must be a non-negative int: {value!r}")
    return value


def _text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{label} must be a non-empty string: {value!r}")
    return value


def _timestamp(value: Any) -> str:
    text = _text(value, "ts_utc")
    parse_utc_iso(text)
    return text


def _head_pair(head: Any, label: str) -> tuple[int, str]:
    if not isinstance(head, Mapping):
        raise ValueError(f"{label} must be a mapping: {head!r}")
    return _seq(head.get("seq"), f"{label}.seq"), _sha256(
        head.get("entry_hash"), f"{label}.entry_hash"
    )


def _remote_pair(remote: Any) -> tuple[int, str]:
    try:
        return _head_pair(remote, "witness head")
    except ValueError as exc:
        raise WitnessHold("malformed_checkpoint", str(exc)) from exc


def _chain_head(entries: Sequence[Mapping[str, Any]]) -> Mapping[str, Any]:
    """Validate the local ledger chain from GENESIS and return its head.

    Every ``entry_hash`` is recomputed from the record body, ``seq`` must be
    contiguous from 0 and ``prev_hash`` must link each entry to its predecessor.
    An absent or malformed chain is a hold, never something to attest.
    """
    if not entries:
        raise WitnessHold(
            "missing_prior_checkpoint", "local_chain has no GENESIS record"
        )
    expected_prev = GENESIS_PREV_HASH
    for index, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise WitnessHold("malformed_chain", f"entry {index} is not a mapping")
        seq = entry.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) or seq != index:
            raise WitnessHold("malformed_chain", f"entry {index} has seq={seq!r}")
        if entry.get("prev_hash") != expected_prev:
            raise WitnessHold(
                "malformed_chain",
                f"seq {index}: prev_hash does not link to the prior entry",
            )
        recorded = entry.get("entry_hash")
        recomputed = sha256_canonical(
            {key: value for key, value in entry.items() if key != "entry_hash"}
        )
        if recorded != recomputed:
            raise WitnessHold(
                "malformed_chain",
                f"seq {index}: entry_hash does not match the record body",
            )
        expected_prev = recorded
    return entries[-1]


def build_checkpoint(
    *,
    seq: int,
    entry_hash: str,
    ts_utc: str,
    release: str,
    generation: str,
    bundle_root: str,
    prev_hash: str,
) -> dict[str, Any]:
    """Build one D-02 checkpoint record: seq/hash/time/release/generation/root + linkage."""
    return {
        "seq": _seq(seq, "seq"),
        "entry_hash": _sha256(entry_hash, "entry_hash"),
        "ts_utc": _timestamp(ts_utc),
        "release": _text(release, "release"),
        "generation": _text(generation, "generation"),
        "bundle_root": _sha256(bundle_root, "bundle_root"),
        "prev_hash": _sha256(prev_hash, "prev_hash"),
    }


def verify_head(
    local_head: Mapping[str, Any] | None,
    remote_head: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Require exact equality between the witness head and the local ledger head.

    A witness that is merely a prefix of the local chain is not enough: ahead means
    truncation, behind means regression, and a same-seq disagreement is a conflict.
    """
    if local_head is None:
        raise WitnessHold("missing_prior_checkpoint", "local ledger has no head")
    local_seq, local_hash = _head_pair(local_head, "local head")
    if remote_head is None:
        raise WitnessHold(
            "missing_prior_checkpoint", "the witness holds no checkpoint"
        )
    remote_seq, remote_hash = _remote_pair(remote_head)
    if remote_seq > local_seq:
        raise WitnessHold(
            "truncation",
            f"witness seq={remote_seq} is ahead of local seq={local_seq}",
        )
    if remote_seq < local_seq:
        raise WitnessHold(
            "regression",
            f"witness seq={remote_seq} is behind local seq={local_seq}",
        )
    if remote_hash != local_hash:
        raise WitnessHold(
            "duplicate_seq_conflict",
            f"seq={local_seq} witness={remote_hash} local={local_hash}",
        )
    return dict(remote_head)


def check_witness(adapter: Any, local_head: Mapping[str, Any] | None) -> dict[str, Any]:
    """Gate check: read the authoritative head and verify exact equality."""
    try:
        remote = adapter.read_head()
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    return verify_head(local_head, remote)


def _write_pointer(path: Path | None, record: Mapping[str, Any]) -> None:
    """Write the non-authoritative acknowledgement cache; never read for a decision."""
    if path is not None:
        atomic_write_json(Path(path), dict(record))


def append_checkpoint(
    adapter: Any,
    *,
    local_chain: Sequence[Mapping[str, Any]] | None,
    release: str,
    generation: str,
    bundle_root: str,
    pointer_path: Path | None = None,
) -> dict[str, Any]:
    """Validate the prior checkpoint, CAS-append the local head, and read it back.

    The checkpoint timestamp is the local head's ``ts_utc``; there is no override,
    so a retry against the same head is byte-identical. Returns the verified
    read-back checkpoint. Raises :class:`WitnessHold` on any disagreement,
    regression, truncation, stale acknowledgement or unavailable custody; the local
    pointer is written only after verified read-back.
    """
    entries = list(local_chain or ())
    head = _chain_head(entries)
    head_seq, head_hash = _head_pair(head, "local head")
    try:
        ts = _timestamp(head.get("ts_utc"))
    except ValueError as exc:
        raise WitnessHold("malformed_chain", str(exc)) from exc
    try:
        remote = adapter.read_head()
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    if remote is None:
        raise WitnessHold(
            "missing_prior_checkpoint",
            "no enrolled checkpoint; refusing to bootstrap from local state",
        )
    remote_seq, remote_hash = _remote_pair(remote)

    if remote_seq > head_seq:
        raise WitnessHold(
            "truncation",
            f"witness seq={remote_seq} is ahead of local seq={head_seq}",
        )
    if remote_seq == head_seq:
        if remote_hash != head_hash:
            raise WitnessHold(
                "duplicate_seq_conflict",
                f"seq={head_seq} witness={remote_hash} local={head_hash}",
            )
        try:
            prev_hash = _sha256(remote.get("prev_hash"), "witness head.prev_hash")
        except ValueError as exc:
            raise WitnessHold("malformed_checkpoint", str(exc)) from exc
        intended = build_checkpoint(
            seq=head_seq,
            entry_hash=head_hash,
            ts_utc=ts,
            release=release,
            generation=generation,
            bundle_root=bundle_root,
            prev_hash=prev_hash,
        )
        if dict(remote) != intended:
            raise WitnessHold(
                "checkpoint_conflict",
                f"seq={head_seq} is already witnessed with different metadata",
            )
        _write_pointer(pointer_path, intended)
        return dict(remote)
    if remote_seq != head_seq - 1:
        raise WitnessHold(
            "regression",
            f"witness seq={remote_seq} is not the parent of local seq={head_seq}",
        )

    prior = entries[remote_seq]
    if prior.get("entry_hash") != remote_hash:
        raise WitnessHold(
            "prior_checkpoint_mismatch",
            f"witness seq={remote_seq} does not match the local chain",
        )

    parent = checkpoint_hash(remote)
    intended = build_checkpoint(
        seq=head_seq,
        entry_hash=head_hash,
        ts_utc=ts,
        release=release,
        generation=generation,
        bundle_root=bundle_root,
        prev_hash=parent,
    )
    try:
        ack = adapter.append(intended, parent=parent)
    except CheckpointConflict as exc:
        raise WitnessHold("cas_conflict", str(exc)) from exc
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    if not isinstance(ack, Mapping) or dict(ack) != intended:
        raise WitnessHold(
            "stale_acknowledgement",
            f"ack does not match appended seq={head_seq}",
        )
    try:
        readback = adapter.read_head()
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    if not isinstance(readback, Mapping) or dict(readback) != intended:
        raise WitnessHold(
            "readback_mismatch",
            f"read-back does not equal appended seq={head_seq}",
        )
    _write_pointer(pointer_path, intended)
    return dict(readback)


def enroll(
    adapter: Any,
    *,
    local_chain: Sequence[Mapping[str, Any]] | None,
    release: str,
    generation: str,
    bundle_root: str,
    owner_attested: bool = False,
) -> dict[str, Any]:
    """Fake-mode enrollment guard: attest the initial head, never bootstrap.

    This is a stand-in for MS-2.3b. It refuses to run without owner attestation or
    when the witness already holds any checkpoint (including a regressed one). The
    checkpoint timestamp is the local head's ``ts_utc``; there is no override.
    """
    entries = list(local_chain or ())
    head = _chain_head(entries)
    head_seq, head_hash = _head_pair(head, "local head")
    try:
        ts = _timestamp(head.get("ts_utc"))
    except ValueError as exc:
        raise WitnessHold("malformed_chain", str(exc)) from exc
    if not owner_attested:
        raise WitnessHold("attestation_required", "the owner must attest the initial head")
    try:
        remote = adapter.read_head()
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    if remote is not None:
        remote_seq, _ = _remote_pair(remote)
        raise WitnessHold(
            "already_enrolled",
            f"the witness already holds seq={remote_seq}",
        )
    intended = build_checkpoint(
        seq=head_seq,
        entry_hash=head_hash,
        ts_utc=ts,
        release=release,
        generation=generation,
        bundle_root=bundle_root,
        prev_hash=GENESIS_PREV_HASH,
    )
    try:
        ack = adapter.append(intended, parent=GENESIS_PREV_HASH)
    except CheckpointConflict as exc:
        raise WitnessHold("cas_conflict", str(exc)) from exc
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    if not isinstance(ack, Mapping) or dict(ack) != intended:
        raise WitnessHold("stale_acknowledgement", "enrollment acknowledgement is stale")
    try:
        readback = adapter.read_head()
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    if not isinstance(readback, Mapping) or dict(readback) != intended:
        raise WitnessHold("readback_mismatch", "enrollment read-back does not match")
    return dict(readback)
