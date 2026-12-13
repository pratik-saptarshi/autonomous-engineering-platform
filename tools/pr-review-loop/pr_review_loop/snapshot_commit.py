"""Snapshot commit: one immutable hourly bundle bound to the witness (MS-2.5a / F-07).

The old Stage-1 path refreshed the tracker before the success of the hour was
durable, so a crash could leave a published artifact with no committed generation.
This module stages one immutable hourly bundle instead, hashes it, binds the root
to the independent D-02 checkpoint (through the MS-2.3a client in
:mod:`pr_review_loop.witness`), reads the checkpoint back, and only then moves the
generation pointer. A crash before the pointer move can never make a generation
current.

Failure split: a provably pre-acknowledgement failure discards this call's staged
bundle, so the generation is simply retried. A post-acknowledgement or
lost-acknowledgement failure (the witness accepted the checkpoint but the read-back
failed), or a failure whose witness head cannot be re-read, KEEPS the bundle for
:func:`recover_generation`; recovery requires the witness head to name this
generation and bundle root, and commits the preserved bundle exactly once.

Bundle root
    ``sha256_canonical([[relative_name, sha256_hex], ...])`` over the sorted
    (name, digest) pairs of every staged artifact, using the
    :mod:`pr_review_loop.canonical` conventions. Because the name is part of every
    pair, the root covers names as well as bytes: a rename or a swap with an equal
    digest multiset changes the root, and an altered outcome with an equal tuple
    shape changes it too.

Excluded from the root (and never staged)
    The remote acknowledgement (:data:`EXCLUDED_ARTIFACT_NAMES`: ``witness_ack.json``,
    ``checkpoint_ack.json``, ``checkpoint_pointer.json``) and the derived gate report
    (``g1_gate_report.json``). The acknowledgement is written by the remote, and the
    gate report is a projection of the committed generation published later
    (MS-2.6); hashing either into the bundle would make the root depend on its own
    binding or on a derived view.

    Exclusion is by exact relative name, not basename: ``witness_ack.json`` at the
    bundle top level is dropped, while a nested ``outcomes/witness_ack.json`` is an
    ordinary artifact and is staged and hashed. ``bundle_manifest.json`` is the
    reserved manifest name and is rejected as an input, never silently dropped.

Staging
    A bundle is written into a sibling temporary directory, its root recomputed
    from that tree and required to equal the computed root, and only then renamed
    into ``bundles/<generation>`` with the parent directory fsynced after the
    rename. ``os.rename`` fails if the target exists, so a
    concurrent restage can never overwrite a committed generation. Inputs whose
    names collide on a case-insensitive filesystem (``Case.json`` vs ``case.json``)
    are rejected when staging would overwrite one artifact with another. Directory
    inputs may not contain symlinks: a link is rejected rather than followed, so
    out-of-tree bytes are never copied into a bundle and broken links are not
    silently skipped.

Generation pointer
    A small injected JSON file naming the current generation, bundle root and
    checkpoint ``(seq, entry_hash)``. It is written atomically only after the
    witness read-back equals the appended head, so a torn pointer is impossible.

Promotion freeze
    ``commit_generation`` and ``recover_generation`` accept an optional
    ``freeze_marker`` path (MS-4.4 P2-1 carry, wired in MS-2.5b). It is checked
    before any work and re-checked immediately before the pointer write. A freeze
    set mid-call after the witness acknowledged raises :class:`PromotionFrozen`
    and keeps the bundle: the pointer never moves while frozen, through commit or
    through recovery. The check fails closed: an unreadable marker (or a stat
    error other than absence) freezes just like an empty or corrupt one.

Recovery window
    A preserved bundle is recoverable only while the witness head still names
    it: recover before the next cycle commits; thereafter the head names a later
    checkpoint and :func:`recover_generation` holds with
    ``witness_bundle_mismatch``.

This is MS-2.5a plus the MS-2.5b stage1 wiring seam; gate-policy consumption of
the committed generation is MS-2.6/4.6, and real GitHub read-back remains gated on
MS-2.3b enrollment.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .canonical import _fsync_dir, atomic_write_json, sha256_canonical
from .witness import (
    CheckpointUnavailable,
    WitnessHold,
    _remote_pair,
    append_checkpoint,
    check_witness,
)

__all__ = [
    "EXCLUDED_ARTIFACT_NAMES",
    "PromotionFrozen",
    "StagedBundle",
    "commit_generation",
    "discard_staged",
    "promotion_frozen",
    "read_generation_pointer",
    "recover_generation",
    "stage_bundle",
    "verify_bundle_root",
]

#: The reserved manifest name: written by staging, never an input artifact.
_MANIFEST_NAME = "bundle_manifest.json"

#: Artifacts that never enter the bundle root: the remote acknowledgement (owned
#: by the witness) and the derived gate report (a projection of this generation).
EXCLUDED_ARTIFACT_NAMES = frozenset(
    {
        "g1_gate_report.json",
        "witness_ack.json",
        "checkpoint_ack.json",
        "checkpoint_pointer.json",
    }
)


class PromotionFrozen(WitnessHold):
    """Generation promotion is frozen: the current generation must stay current.

    A ``WitnessHold`` with ``reason == "promotion_frozen"``, so a caller that
    already holds on witness failures also holds here, and the freeze detail
    (the marker's reason when readable) travels in ``detail``.
    """

    def __init__(self, detail: str = "") -> None:
        super().__init__("promotion_frozen", detail)


def promotion_frozen(freeze_marker: Path | str | None) -> bool:
    """Fail closed: any marker file freezes, even an empty or corrupt one.

    Presence is decided by ``os.stat``: only a missing marker (``FileNotFoundError``,
    which also covers a missing parent directory) means not frozen. Any other
    ``OSError`` - a permission denial, an unreadable or unsearchable directory -
    means the marker cannot be ruled out, so it freezes.
    """
    if freeze_marker is None:
        return False
    try:
        os.stat(freeze_marker)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _freeze_detail(freeze_marker: Path | str) -> str:
    try:
        marker = json.loads(Path(freeze_marker).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"promotion is frozen by {Path(freeze_marker)} (unreadable marker)"
    if isinstance(marker, Mapping) and isinstance(marker.get("reason"), str):
        return f"promotion is frozen by {Path(freeze_marker)}: {marker['reason']}"
    return f"promotion is frozen by {Path(freeze_marker)}"


def _check_freeze(freeze_marker: Path | str | None) -> None:
    if promotion_frozen(freeze_marker):
        raise PromotionFrozen(_freeze_detail(Path(freeze_marker)))


@dataclass(frozen=True)
class StagedBundle:
    """One immutable staged generation: its directory, sorted digests and root."""

    generation: str
    directory: Path
    artifacts: tuple[tuple[str, str], ...]
    bundle_root: str

    def manifest(self) -> dict[str, Any]:
        return {
            "generation": self.generation,
            "bundle_root": self.bundle_root,
            "artifacts": [[name, digest] for name, digest in self.artifacts],
        }


def _normalize_name(name: Any) -> str:
    """Reject anything that is not a clean relative POSIX artifact name."""
    if not isinstance(name, str) or not name:
        raise ValueError(f"artifact name must be a non-empty string: {name!r}")
    if "\\" in name or name.startswith("/"):
        raise ValueError(f"artifact name must be a relative POSIX path: {name!r}")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"artifact name is not normalized: {name!r}")
    return name


def _generation_dir(root: Path, generation: str) -> Path:
    if not isinstance(generation, str) or not generation.strip():
        raise ValueError(f"generation must be a non-empty string: {generation!r}")
    if "/" in generation or "\\" in generation or generation in (".", ".."):
        raise ValueError(f"generation must be a single path component: {generation!r}")
    return Path(root) / generation


def _collect(source: Mapping[str, bytes] | Path) -> dict[str, bytes]:
    """Named artifacts from an injected mapping or directory (recursive, relative).

    Directory inputs may not contain symlinks: a link is rejected instead of
    followed (out-of-tree bytes) or skipped (broken links).
    """
    if isinstance(source, Mapping):
        items = {_normalize_name(name): bytes(data) for name, data in source.items()}
    else:
        base = Path(source)
        if not base.is_dir():
            raise ValueError(f"artifact source is not a directory: {base}")
        items = {}
        for path in sorted(base.rglob("*")):
            if path.is_symlink():
                raise ValueError(
                    f"artifact source contains a symlink: {path.relative_to(base).as_posix()}"
                )
            if path.is_file():
                items[_normalize_name(path.relative_to(base).as_posix())] = path.read_bytes()
    return {
        name: data for name, data in items.items() if name not in EXCLUDED_ARTIFACT_NAMES
    }


def _root(artifacts: Sequence[tuple[str, str]]) -> str:
    return sha256_canonical([[name, digest] for name, digest in sorted(artifacts)])


def _fsync_tree(directory: Path) -> None:
    """Fsync every staged file and directory so the rename publishes durable bytes."""
    for path in sorted(directory.rglob("*")):
        if path.is_file():
            fd = os.open(str(path), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    for path in sorted(directory.rglob("*"), reverse=True):
        if path.is_dir():
            fd = os.open(str(path), os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def stage_bundle(
    artifacts: Mapping[str, bytes] | Path,
    *,
    bundles_dir: Path,
    generation: str,
) -> StagedBundle:
    """Stage one immutable bundle and compute its root from the sorted name+digest list.

    The tree is built in a sibling temporary directory, self-verified (its root
    recomputed from disk must equal the computed root), fsynced, renamed into
    ``bundles/<generation>``, and the parent directory is fsynced after the
    rename, so the published name is durable and not only its bytes;
    ``os.rename`` refuses an existing target, so a committed generation is never
    overwritten. The generation directory must not already exist: a staged bundle
    is write-once. Excluded artifacts (exact relative names) are dropped before
    staging, so adding them to the inputs cannot change the root;
    ``bundle_manifest.json`` is rejected as an input because staging owns it. A
    partially staged tree is removed on failure.
    """
    directory = _generation_dir(bundles_dir, generation)
    if directory.exists():
        raise ValueError(f"generation {generation!r} is already staged at {directory}")
    items = _collect(artifacts)
    if _MANIFEST_NAME in items:
        raise ValueError(f"{_MANIFEST_NAME!r} is reserved and cannot be an input artifact")
    if not items:
        raise ValueError("a bundle needs at least one retained artifact")
    digests: dict[str, str] = {}
    folded_names: set[str] = set()
    for name, data in items.items():
        folded = name.casefold()
        if folded in folded_names:
            raise ValueError(f"artifact names collide case-insensitively: {name!r}")
        folded_names.add(folded)
        digests[name] = hashlib.sha256(data).hexdigest()
    artifacts_sorted = tuple(sorted(digests.items()))
    bundle_root = _root(artifacts_sorted)
    directory.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=directory.parent, prefix=f".{generation}."))
    try:
        for name, data in items.items():
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        _fsync_tree(staging)
        staged = _hashed_artifacts(staging)
        if staged != artifacts_sorted or _root(staged) != bundle_root:
            raise WitnessHold(
                "staging_mismatch",
                f"staged tree at {staging} does not reproduce the computed root",
            )
        atomic_write_json(
            staging / _MANIFEST_NAME,
            StagedBundle(
                generation=generation,
                directory=directory,
                artifacts=artifacts_sorted,
                bundle_root=bundle_root,
            ).manifest(),
        )
        os.rename(staging, directory)
        _fsync_dir(directory.parent)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return StagedBundle(
        generation=generation,
        directory=directory,
        artifacts=artifacts_sorted,
        bundle_root=bundle_root,
    )


def _hashed_artifacts(directory: Path) -> tuple[tuple[str, str], ...]:
    """Recompute (name, sha256) for every retained artifact, excluding the manifest."""
    if not directory.is_dir():
        raise WitnessHold("missing_bundle", f"no staged bundle at {directory}")
    entries: list[tuple[str, str]] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        name = path.relative_to(directory).as_posix()
        if name == "bundle_manifest.json":
            continue
        entries.append((name, hashlib.sha256(path.read_bytes()).hexdigest()))
    return tuple(entries)


def _load_manifest(directory: Path) -> dict[str, Any]:
    path = directory / "bundle_manifest.json"
    if not path.is_file():
        raise WitnessHold("missing_bundle", f"no bundle manifest at {path}")
    import json

    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WitnessHold("malformed_manifest", str(exc)) from exc
    if not isinstance(manifest, dict):
        raise WitnessHold("malformed_manifest", "manifest is not an object")
    return manifest


def _recompute_root(directory: Path) -> str:
    """Recompute the root from retained bytes and require the manifest to agree.

    The root is derived from the bytes on disk, and the manifest is then required
    to agree on both the root and the artifact list, so a deleted, added, renamed
    or altered artifact always fails here.
    """
    manifest = _load_manifest(directory)
    hashed = _hashed_artifacts(directory)
    root = _root(hashed)
    if root != manifest.get("bundle_root"):
        raise WitnessHold(
            "bundle_root_mismatch",
            f"retained bytes at {directory} do not match the staged root",
        )
    recorded = manifest.get("artifacts")
    if not isinstance(recorded, list) or recorded != [[name, digest] for name, digest in hashed]:
        raise WitnessHold(
            "malformed_manifest",
            f"manifest artifact list at {directory} does not match retained bytes",
        )
    return root


def read_generation_pointer(pointer_path: Path) -> dict[str, Any] | None:
    """Read the current generation pointer, or ``None`` when no generation is current."""
    path = Path(pointer_path)
    if not path.is_file():
        return None
    import json

    try:
        pointer = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise WitnessHold("malformed_pointer", str(exc)) from exc
    if not isinstance(pointer, dict):
        raise WitnessHold("malformed_pointer", "pointer is not an object")
    return pointer


def _append(
    adapter: Any,
    *,
    local_chain: Sequence[Mapping[str, Any]] | None,
    release: str,
    generation: str,
    bundle_root: str,
) -> dict[str, Any]:
    """Bind the root to the checkpoint and return the verified read-back head."""
    return append_checkpoint(
        adapter,
        local_chain=local_chain,
        release=release,
        generation=generation,
        bundle_root=bundle_root,
        # No acknowledgement cache here: the witness is the only authority and the
        # generation pointer moves only after this returns the verified read-back.
        pointer_path=None,
    )


def _checkpoint_pair(head: Mapping[str, Any]) -> dict[str, Any]:
    return {"seq": head["seq"], "entry_hash": head["entry_hash"]}


def _write_pointer(
    pointer_path: Path,
    record: Mapping[str, Any],
    writer: Callable[[Path, dict[str, Any]], None] | None,
) -> None:
    payload = dict(record)
    if writer is None:
        atomic_write_json(Path(pointer_path), payload)
    else:
        writer(Path(pointer_path), payload)


def discard_staged(
    *, bundles_dir: Path, generation: str, pointer_path: Path | None = None
) -> bool:
    """Remove a pre-acknowledgement staged bundle, identity-checked by generation.

    Only ``bundles/<generation>`` is removed, never another generation. When a
    ``pointer_path`` is given, a generation the pointer names is committed
    evidence and is left in place. Returns ``True`` when a directory was removed,
    ``False`` when none was staged (or it was protected).

    A pre-ack staged bundle is *discardable*, not *recoverable*:
    :func:`recover_generation` requires the witness head to name the generation,
    so after a pre-ack failure the generation can only be re-staged.
    """
    directory = _generation_dir(bundles_dir, generation)
    if not directory.is_dir():
        return False
    if pointer_path is not None:
        pointer = read_generation_pointer(pointer_path)
        if pointer is not None and pointer.get("generation") == generation:
            return False
    shutil.rmtree(directory)
    return True


def _discard_after_failed_append(
    adapter: Any,
    bundle: StagedBundle,
    *,
    bundles_dir: Path,
    pointer_path: Path,
) -> None:
    """Best-effort discard of the staged bundle only when the failure is provably pre-ack.

    The witness head is re-read after the failure. The bundle is removed only when
    that head proves the checkpoint was never accepted: no head at all, or a
    readable head that does not name this generation and bundle root. When the
    head names this bundle (the append landed even though the call failed) or
    cannot be read or interpreted, the bundle is kept as evidence for
    :func:`recover_generation`. Never raises: the original failure must propagate,
    so a corrupt pointer or an unreadable head cannot mask it.
    """
    try:
        head = adapter.read_head()
    except BaseException:
        return
    if head:
        if not isinstance(head, Mapping):
            return
        if (
            head.get("generation") == bundle.generation
            and head.get("bundle_root") == bundle.bundle_root
        ):
            return
        if "generation" not in head or "bundle_root" not in head:
            return
    try:
        discard_staged(
            bundles_dir=bundles_dir,
            generation=bundle.generation,
            pointer_path=pointer_path,
        )
    except BaseException:
        pass


def commit_generation(
    artifacts: Mapping[str, bytes] | Path,
    *,
    generation: str,
    adapter: Any,
    local_chain: Sequence[Mapping[str, Any]] | None,
    release: str,
    bundles_dir: Path,
    pointer_path: Path,
    after_ack_hook: Callable[[dict[str, Any]], None] | None = None,
    pointer_writer: Callable[[Path, dict[str, Any]], None] | None = None,
    freeze_marker: Path | str | None = None,
) -> dict[str, Any]:
    """Stage, bind to the checkpoint, read back, then move the generation pointer.

    Any failure before the pointer write leaves the generation not current. A
    provably pre-acknowledgement failure discards this call's staged directory
    (identity-checked by generation), so the same generation can simply be
    retried. A post-acknowledgement or lost-acknowledgement failure, or any
    failure whose witness head cannot be re-read, keeps the staged directory for
    :func:`recover_generation`, which requires the witness head to name this
    generation and bundle root. ``after_ack_hook`` and ``pointer_writer`` are
    crash-injection seams for tests.

    With a ``freeze_marker`` path, promotion is refused entirely while it exists:
    checked before staging (nothing is written, the witness is untouched) and
    re-checked immediately before the pointer write. A freeze that arrives after
    the witness acknowledged raises :class:`PromotionFrozen` and keeps the bundle
    for recovery; the pointer is not moved. Recovery has the same window: recover
    before the next cycle commits; thereafter the head names a later checkpoint
    and :func:`recover_generation` holds with ``witness_bundle_mismatch``.
    """
    _check_freeze(freeze_marker)
    bundle = stage_bundle(artifacts, bundles_dir=bundles_dir, generation=generation)
    try:
        head = _append(
            adapter,
            local_chain=local_chain,
            release=release,
            generation=generation,
            bundle_root=bundle.bundle_root,
        )
    except BaseException:
        _discard_after_failed_append(
            adapter, bundle, bundles_dir=bundles_dir, pointer_path=pointer_path
        )
        raise
    if after_ack_hook is not None:
        after_ack_hook(head)
    # Re-check immediately before the pointer write: a freeze set mid-call must not
    # be overtaken by a promotion the witness already acknowledged. The bundle is
    # kept (the head names it), so recover_generation can commit it once later.
    _check_freeze(freeze_marker)
    record = {
        "generation": generation,
        "bundle_root": bundle.bundle_root,
        "checkpoint": _checkpoint_pair(head),
    }
    _write_pointer(pointer_path, record, pointer_writer)
    return record


def recover_generation(
    *,
    generation: str,
    adapter: Any,
    bundles_dir: Path,
    pointer_path: Path,
    pointer_writer: Callable[[Path, dict[str, Any]], None] | None = None,
    freeze_marker: Path | str | None = None,
) -> dict[str, Any]:
    """Recover after a lost acknowledgement: query the same generation once.

    If the witness head names this generation with exactly the staged bundle root,
    the preserved bundle is committed once (idempotent if the pointer already moved).
    The head is validated with the witness helpers, so a malformed checkpoint is a
    hold. A different root, a missing bundle or unavailable custody is a hold and
    never moves the pointer. Unlike a pre-ack leftover (see :func:`discard_staged`),
    a bundle is only recoverable when the witness names it. This never appends:
    recovery only confirms.

    With a ``freeze_marker`` path, recovery is refused entirely while it exists
    (checked at entry and re-checked immediately before the pointer write), so a
    freeze that kept a bundle from committing also keeps recovery from moving the
    pointer; the bundle is retained and the pointer untouched. Recover before the
    next cycle commits: once the witness head names a later checkpoint, the
    retained bundle is no longer recoverable (``witness_bundle_mismatch`` hold).
    """
    _check_freeze(freeze_marker)
    directory = _generation_dir(bundles_dir, generation)
    bundle_root = _recompute_root(directory)
    try:
        head = adapter.read_head()
    except (CheckpointUnavailable, OSError) as exc:
        raise WitnessHold("unavailable_custody", str(exc)) from exc
    if head is None:
        raise WitnessHold("missing_prior_checkpoint", "the witness holds no checkpoint")
    _remote_pair(head)
    if head.get("generation") != generation or head.get("bundle_root") != bundle_root:
        raise WitnessHold(
            "witness_bundle_mismatch",
            f"witness head names generation {head.get('generation')!r} "
            f"root {head.get('bundle_root')}",
        )
    record = {
        "generation": generation,
        "bundle_root": bundle_root,
        "checkpoint": _checkpoint_pair(head),
    }
    current = read_generation_pointer(pointer_path)
    if current != record:
        # Re-check immediately before the pointer write: a freeze arriving during
        # the witness read must not be overtaken by recovery either.
        _check_freeze(freeze_marker)
        _write_pointer(pointer_path, record, pointer_writer)
    return record


def verify_bundle_root(
    generation: str,
    *,
    bundles_dir: Path,
    pointer_path: Path,
    adapter: Any | None = None,
) -> str:
    """Recompute a generation's root and compare it to the pointer and checkpoint.

    Historical generations are verified from retained bytes; a mismatch, missing
    bytes or a witness head that disagrees is a hold. With an injected ``adapter``
    the pointer's checkpoint is also required to be the exact witness head, and
    that head must name this root. This is the check a later gate policy (MS-2.5b)
    will call; it is not wired in here.
    """
    pointer = read_generation_pointer(pointer_path)
    if pointer is None:
        raise WitnessHold("missing_pointer", "no generation is current")
    if pointer.get("generation") != generation:
        raise WitnessHold(
            "generation_mismatch",
            f"pointer names {pointer.get('generation')!r}, not {generation!r}",
        )
    directory = _generation_dir(bundles_dir, generation)
    root = _recompute_root(directory)
    if root != pointer.get("bundle_root"):
        raise WitnessHold(
            "bundle_root_mismatch", "retained bytes do not match the pointer root"
        )
    checkpoint = pointer.get("checkpoint")
    if not isinstance(checkpoint, Mapping):
        raise WitnessHold("malformed_pointer", "pointer has no checkpoint pair")
    if adapter is not None:
        head = check_witness(adapter, checkpoint)
        if head.get("generation") != generation or head.get("bundle_root") != root:
            raise WitnessHold(
                "witness_bundle_mismatch",
                "witness head does not name this generation and root",
            )
    return root
