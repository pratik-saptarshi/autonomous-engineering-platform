"""MS-2.5a / F-07: snapshot commit against the fake witness interface.

One immutable hourly bundle is staged, its root is bound to a D-02 checkpoint
through the MS-2.3a witness client, and the generation pointer moves only after a
verified read-back. No network, credentials, real custody or stage1 runtime is
involved: the checkpoint remote is an in-memory fake adapter.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pr_review_loop.snapshot_commit as snapshot_commit
from pr_review_loop.canonical import sha256_canonical
from pr_review_loop.gate_report import GATE_REPORT_FILENAME
from pr_review_loop.snapshot_commit import (
    EXCLUDED_ARTIFACT_NAMES,
    commit_generation,
    discard_staged,
    read_generation_pointer,
    recover_generation,
    stage_bundle,
    verify_bundle_root,
)
from pr_review_loop.storage import GENESIS_PREV_HASH, Ledger
from pr_review_loop.witness import (
    CheckpointConflict,
    CheckpointUnavailable,
    WitnessHold,
    checkpoint_hash,
    enroll,
)


class FakeCheckpointAdapter:
    """In-memory append-only checkpoint remote exercising the witness protocol."""

    def __init__(self) -> None:
        self.records: list[dict] = []
        self.before_append = None
        self.fail_append = False

    def read_head(self) -> dict | None:
        return dict(self.records[-1]) if self.records else None

    def append(self, record: dict, *, parent: str) -> dict:
        if self.fail_append:
            raise CheckpointUnavailable("checkpoint append is unavailable")
        hook, self.before_append = self.before_append, None
        if hook is not None:
            hook(self)
        head = self.records[-1] if self.records else None
        expected_parent = checkpoint_hash(head) if head is not None else GENESIS_PREV_HASH
        if parent != expected_parent:
            raise CheckpointConflict("parent does not match the protected head")
        existing = next((row for row in self.records if row["seq"] == record["seq"]), None)
        if existing is not None:
            if existing["entry_hash"] != record["entry_hash"]:
                raise CheckpointConflict("duplicate seq with a different entry_hash")
            return dict(existing)
        if head is not None and record["seq"] <= head["seq"]:
            raise CheckpointConflict("non-fast-forward: seq must strictly increase")
        stored = dict(record)
        self.records.append(stored)
        return dict(stored)


class LostAckCheckpointAdapter:
    """Remote append succeeds, but the read-back immediately after it is lost once.

    The checkpoint is durable on the remote while the caller only sees
    ``CheckpointUnavailable``: the acknowledgement is lost, not the append.
    """

    def __init__(self, inner: FakeCheckpointAdapter) -> None:
        self.inner = inner
        self.lost = False

    def read_head(self) -> dict | None:
        if self.lost:
            self.lost = False
            raise CheckpointUnavailable("read-back lost after a successful append")
        return self.inner.read_head()

    def append(self, record: dict, *, parent: str) -> dict:
        ack = self.inner.append(record, parent=parent)
        self.lost = True
        return ack


def _ledger(state_dir: Path) -> Ledger:
    ledger = Ledger(state_dir)
    ledger.init_genesis("slot-0", ts_utc="2026-12-12T00:00:00Z")
    return ledger


def _advance(ledger: Ledger, seq: int) -> None:
    ledger.append(
        slot_id=f"slot-{seq}",
        job_type="stage0",
        event_type="TEST",
        payload={"seq": seq},
        ts_utc=f"2026-12-12T0{seq}:00:00Z",
    )


def _enroll(adapter: FakeCheckpointAdapter, ledger: Ledger) -> dict:
    return enroll(
        adapter,
        local_chain=ledger.read_all(),
        owner_attested=True,
        release="v2.3-m2",
        generation="gen-0",
        bundle_root="0" * 64,
    )


def _artifacts(over: dict | None = None) -> dict[str, bytes]:
    base = {
        "manifests/census.json": b'{"generation":"gen-1","repos":3}',
        "outcomes/census.json": b'{"status":"COMPLETE"}',
        "outcomes/validation.json": b'{"open_prs_checked":3,"status":"COMPLETE"}',
        "outcomes/reconcile.json": b'{"discrepancies":0,"ok":true}',
        "receipts/census_receipt.json": b'{"status":"COMPLETE"}',
        "receipts/validate_receipt.json": b'{"status":"COMPLETE"}',
        "tracker/tracker.json": b'{"prs":{},"version":1}',
        "ledger/head.json": b'{"seq":1}',
    }
    if over:
        base.update(over)
    return base


def _ready(base: Path) -> tuple[FakeCheckpointAdapter, Ledger, Path, Path]:
    """Enrolled witness at seq 0 plus one ledger entry, so a checkpoint can append."""
    ledger = _ledger(base / "state")
    adapter = FakeCheckpointAdapter()
    _enroll(adapter, ledger)
    _advance(ledger, 1)
    return adapter, ledger, base / "bundles", base / "state" / "generation_pointer.json"


def _commit(base: Path, **over) -> tuple[FakeCheckpointAdapter, Path, Path, dict]:
    adapter, ledger, bundles, pointer = _ready(base)
    fields = {
        "generation": "gen-1",
        "adapter": adapter,
        "local_chain": ledger.read_all(),
        "release": "v2.3-m2",
        "bundles_dir": bundles,
        "pointer_path": pointer,
    }
    fields.update(over)
    record = commit_generation(_artifacts(), **fields)
    return adapter, bundles, pointer, record


def _failing_writer(path: Path, record: dict) -> None:
    raise OSError("pointer store is unavailable")


def _crash_after_ack(checkpoint: dict) -> None:
    raise RuntimeError("simulated crash after witness acknowledgement")


class SnapshotCommitTests(unittest.TestCase):
    def test_happy_path_pointer_moves_only_after_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter, bundles, pointer, record = _commit(Path(tmp))

            head = adapter.read_head()
            self.assertEqual(record["bundle_root"], head["bundle_root"])
            self.assertEqual(record["generation"], head["generation"])
            self.assertEqual(
                record["checkpoint"],
                {"seq": head["seq"], "entry_hash": head["entry_hash"]},
            )
            self.assertEqual(read_generation_pointer(pointer), record)
            self.assertEqual(
                verify_bundle_root(
                    "gen-1", bundles_dir=bundles, pointer_path=pointer
                ),
                record["bundle_root"],
            )
            staged = bundles / "gen-1" / "outcomes" / "validation.json"
            self.assertTrue(staged.is_file())

    def test_altered_outcome_bytes_with_equal_tuple_shape_change_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            clean = stage_bundle(
                _artifacts(), bundles_dir=base / "a", generation="gen-1"
            )
            altered = stage_bundle(
                _artifacts(
                    {
                        "outcomes/validation.json": (
                            b'{"open_prs_checked":3,"status":"PARTIAL"}'
                        )
                    }
                ),
                bundles_dir=base / "b",
                generation="gen-1",
            )

            self.assertEqual(
                [name for name, _ in clean.artifacts],
                [name for name, _ in altered.artifacts],
            )
            self.assertNotEqual(clean.bundle_root, altered.bundle_root)

            renamed = stage_bundle(
                {"outcomes/other.json": b'{"open_prs_checked":3,"status":"COMPLETE"}'},
                bundles_dir=base / "c",
                generation="gen-1",
            )
            self.assertNotEqual(clean.bundle_root, renamed.bundle_root)

    def test_crash_before_acknowledgement_leaves_generation_not_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            adapter.fail_append = True

            with self.assertRaises(WitnessHold) as ctx:
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "unavailable_custody")
            self.assertIsNone(read_generation_pointer(pointer))
            self.assertEqual(adapter.read_head()["generation"], "gen-0")

    def test_crash_before_acknowledgement_keeps_prior_pointer(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            first = commit_generation(
                _artifacts(),
                generation="gen-1",
                adapter=adapter,
                local_chain=ledger.read_all(),
                release="v2.3-m2",
                bundles_dir=bundles,
                pointer_path=pointer,
            )
            pointer_before = pointer.read_bytes()
            _advance(ledger, 2)
            adapter.fail_append = True

            with self.assertRaises(WitnessHold) as ctx:
                commit_generation(
                    _artifacts({"ledger/head.json": b'{"seq":2}'}),
                    generation="gen-2",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "unavailable_custody")
            self.assertEqual(pointer.read_bytes(), pointer_before)
            self.assertEqual(read_generation_pointer(pointer), first)

    def test_crash_after_ack_recovers_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)

            with self.assertRaises(RuntimeError):
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                    after_ack_hook=_crash_after_ack,
                )

            self.assertIsNone(read_generation_pointer(pointer))
            self.assertEqual(adapter.read_head()["generation"], "gen-1")
            checkpoint_count = len(adapter.records)

            recovered = recover_generation(
                generation="gen-1",
                adapter=adapter,
                bundles_dir=bundles,
                pointer_path=pointer,
            )

            self.assertEqual(len(adapter.records), checkpoint_count)
            self.assertEqual(read_generation_pointer(pointer), recovered)
            self.assertEqual(recovered["bundle_root"], adapter.read_head()["bundle_root"])
            pointer_bytes = pointer.read_bytes()

            again = recover_generation(
                generation="gen-1",
                adapter=adapter,
                bundles_dir=bundles,
                pointer_path=pointer,
            )

            self.assertEqual(again, recovered)
            self.assertEqual(len(adapter.records), checkpoint_count)
            self.assertEqual(pointer.read_bytes(), pointer_bytes)

    def test_lost_acknowledgement_preserves_bundle_and_recovers_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            lost = LostAckCheckpointAdapter(adapter)

            with self.assertRaises(WitnessHold) as ctx:
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=lost,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "unavailable_custody")
            # The append landed remotely even though the read-back was lost: the
            # staged bundle is the only evidence and must be preserved.
            self.assertTrue((bundles / "gen-1").is_dir())
            self.assertFalse(pointer.exists())
            self.assertIsNone(read_generation_pointer(pointer))
            self.assertEqual(adapter.read_head()["generation"], "gen-1")
            checkpoint_count = len(adapter.records)

            recovered = recover_generation(
                generation="gen-1",
                adapter=lost,
                bundles_dir=bundles,
                pointer_path=pointer,
            )

            self.assertEqual(len(adapter.records), checkpoint_count)
            self.assertEqual(read_generation_pointer(pointer), recovered)
            self.assertEqual(recovered["bundle_root"], adapter.read_head()["bundle_root"])
            pointer_bytes = pointer.read_bytes()

            again = recover_generation(
                generation="gen-1",
                adapter=lost,
                bundles_dir=bundles,
                pointer_path=pointer,
            )

            self.assertEqual(again, recovered)
            self.assertEqual(len(adapter.records), checkpoint_count)
            self.assertEqual(pointer.read_bytes(), pointer_bytes)

    def test_failing_pointer_writer_recovers_exactly_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)

            with self.assertRaises(OSError):
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                    pointer_writer=_failing_writer,
                )

            self.assertIsNone(read_generation_pointer(pointer))
            count = len(adapter.records)
            recovered = recover_generation(
                generation="gen-1",
                adapter=adapter,
                bundles_dir=bundles,
                pointer_path=pointer,
            )
            self.assertEqual(len(adapter.records), count)
            self.assertEqual(read_generation_pointer(pointer), recovered)

    def test_recovery_after_pointer_moved_does_not_rewrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter, bundles, pointer, record = _commit(Path(tmp))
            writes: list[Path] = []

            def counting_writer(path: Path, payload: dict) -> None:
                writes.append(path)

            again = recover_generation(
                generation="gen-1",
                adapter=adapter,
                bundles_dir=bundles,
                pointer_path=pointer,
                pointer_writer=counting_writer,
            )

            self.assertEqual(again, record)
            self.assertEqual(writes, [])
            self.assertEqual(len(adapter.records), 2)

    def test_recovery_with_different_witness_root_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)

            with self.assertRaises(RuntimeError):
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                    after_ack_hook=_crash_after_ack,
                )
            adapter.records[-1]["bundle_root"] = "f" * 64

            with self.assertRaises(WitnessHold) as ctx:
                recover_generation(
                    generation="gen-1",
                    adapter=adapter,
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "witness_bundle_mismatch")
            self.assertIsNone(read_generation_pointer(pointer))

    def test_recovery_with_same_root_but_other_generation_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)

            with self.assertRaises(RuntimeError):
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                    after_ack_hook=_crash_after_ack,
                )
            adapter.records[-1]["generation"] = "gen-other"

            with self.assertRaises(WitnessHold) as ctx:
                recover_generation(
                    generation="gen-1",
                    adapter=adapter,
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "witness_bundle_mismatch")
            self.assertIsNone(read_generation_pointer(pointer))

    def test_recovery_with_missing_bundle_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)

            with self.assertRaises(RuntimeError):
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                    after_ack_hook=_crash_after_ack,
                )
            (bundles / "gen-1" / "outcomes" / "validation.json").unlink()

            with self.assertRaises(WitnessHold) as ctx:
                recover_generation(
                    generation="gen-1",
                    adapter=adapter,
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "bundle_root_mismatch")
            self.assertIsNone(read_generation_pointer(pointer))

    def test_verify_with_witness_cross_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter, bundles, pointer, record = _commit(Path(tmp))
            self.assertEqual(
                verify_bundle_root(
                    "gen-1", bundles_dir=bundles, pointer_path=pointer, adapter=adapter
                ),
                record["bundle_root"],
            )
            adapter.records[-1]["bundle_root"] = "e" * 64
            with self.assertRaises(WitnessHold) as ctx:
                verify_bundle_root(
                    "gen-1", bundles_dir=bundles, pointer_path=pointer, adapter=adapter
                )
            self.assertEqual(ctx.exception.reason, "witness_bundle_mismatch")

    def test_staging_a_generation_twice_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundles = Path(tmp) / "bundles"
            stage_bundle(_artifacts(), bundles_dir=bundles, generation="gen-1")
            with self.assertRaises(ValueError):
                stage_bundle(
                    _artifacts({"outcomes/validation.json": b"{}"}),
                    bundles_dir=bundles,
                    generation="gen-1",
                )

    def test_verify_holds_on_missing_or_tampered_bytes(self):
        for damage in ("deleted", "tampered", "missing_bundle", "missing_pointer"):
            with self.subTest(damage=damage), tempfile.TemporaryDirectory() as tmp:
                adapter, bundles, pointer, record = _commit(Path(tmp))
                artifact = bundles / "gen-1" / "outcomes" / "validation.json"
                if damage == "deleted":
                    artifact.unlink()
                    reason = "bundle_root_mismatch"
                elif damage == "tampered":
                    artifact.write_bytes(b'{"open_prs_checked":3,"status":"PARTIAL"}')
                    reason = "bundle_root_mismatch"
                elif damage == "missing_bundle":
                    import shutil

                    shutil.rmtree(bundles / "gen-1")
                    reason = "missing_bundle"
                else:
                    pointer.unlink()
                    reason = "missing_pointer"

                with self.assertRaises(WitnessHold) as ctx:
                    verify_bundle_root(
                        "gen-1", bundles_dir=bundles, pointer_path=pointer
                    )
                self.assertEqual(ctx.exception.reason, reason)

    def test_excluded_acknowledgement_and_report_are_not_staged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            plain = stage_bundle(
                _artifacts(), bundles_dir=base / "a", generation="gen-1"
            )
            extra = dict(_artifacts())
            extra[GATE_REPORT_FILENAME] = b'{"status":"PASS"}'
            extra["witness_ack.json"] = b'{"seq":1}'
            extra["checkpoint_ack.json"] = b'{"seq":1}'
            with_extra = stage_bundle(
                extra, bundles_dir=base / "b", generation="gen-1"
            )

            self.assertIn(GATE_REPORT_FILENAME, EXCLUDED_ARTIFACT_NAMES)
            self.assertEqual(plain.bundle_root, with_extra.bundle_root)
            for name in (GATE_REPORT_FILENAME, "witness_ack.json", "checkpoint_ack.json"):
                self.assertFalse((base / "b" / "gen-1" / name).exists())

    def test_parallel_refresh_loser_holds_winner_pointer_intact(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            winner: dict = {}

            def race(remote: FakeCheckpointAdapter) -> None:
                winner["record"] = commit_generation(
                    _artifacts({"outcomes/validation.json": b'{"status":"PARTIAL"}'}),
                    generation="gen-winner",
                    adapter=remote,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            adapter.before_append = race
            with self.assertRaises(WitnessHold) as ctx:
                commit_generation(
                    _artifacts(),
                    generation="gen-loser",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "cas_conflict")
            self.assertEqual(adapter.read_head()["generation"], "gen-winner")
            self.assertEqual(read_generation_pointer(pointer), winner["record"])
            self.assertEqual(json.loads(pointer.read_text(encoding="utf-8")), winner["record"])
            self.assertNotIn("gen-loser", pointer.read_text(encoding="utf-8"))

    def test_directory_input_matches_mapping_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            artifacts = _artifacts()
            for name, data in artifacts.items():
                target = source / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

            from_dir = stage_bundle(source, bundles_dir=base / "a", generation="gen-1")
            from_map = stage_bundle(
                artifacts, bundles_dir=base / "b", generation="gen-1"
            )

            self.assertEqual(from_dir.bundle_root, from_map.bundle_root)
            self.assertEqual(from_dir.artifacts, from_map.artifacts)

    def test_artifact_names_must_be_relative_and_normalized(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundles = Path(tmp) / "bundles"
            for name in ("../escape", "/absolute", "a/./b", "a//b"):
                with self.subTest(name=name):
                    with self.assertRaises(ValueError):
                        stage_bundle(
                            {name: b"x"}, bundles_dir=bundles, generation="gen-1"
                        )

    # -- P3-8: generation and artifact-name validation is parametrized ----------

    def test_generation_must_be_a_single_component(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundles = Path(tmp) / "bundles"
            for generation in ("../x", "/abs", "a/b", "a\\b", ".", "..", ""):
                with self.subTest(generation=generation):
                    with self.assertRaises(ValueError):
                        stage_bundle(_artifacts(), bundles_dir=bundles, generation=generation)

    def test_artifact_name_rejects_empty_backslash_and_escapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundles = Path(tmp) / "bundles"
            for name in ("", "a\\b", "../escape", "/abs"):
                with self.subTest(name=name):
                    with self.assertRaises(ValueError):
                        stage_bundle({name: b"x"}, bundles_dir=bundles, generation="gen-1")

    # -- P3-4: an empty (or fully excluded) input is not a bundle --------------

    def test_empty_and_all_excluded_inputs_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundles = Path(tmp) / "bundles"
            with self.assertRaises(ValueError):
                stage_bundle({}, bundles_dir=bundles, generation="gen-1")
            excluded_only = {name: b"{}" for name in EXCLUDED_ARTIFACT_NAMES}
            with self.assertRaises(ValueError):
                stage_bundle(excluded_only, bundles_dir=bundles, generation="gen-2")
            self.assertFalse((bundles / "gen-1").exists())
            self.assertFalse((bundles / "gen-2").exists())

    # -- P2-1: bundle_manifest.json is a reserved input name -------------------

    def test_bundle_manifest_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            bundles = Path(tmp) / "bundles"
            with self.assertRaises(ValueError):
                stage_bundle(
                    _artifacts({"bundle_manifest.json": b"{}"}),
                    bundles_dir=bundles,
                    generation="gen-1",
                )
            self.assertFalse((bundles / "gen-1").exists())

    # -- P2-1: staged tree is self-verified and root recomputed from disk ------

    def test_staged_tree_root_recomputed_from_disk_equals_returned_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle = stage_bundle(_artifacts(), bundles_dir=base / "bundles", generation="gen-1")
            on_disk = []
            for path in sorted(bundle.directory.rglob("*")):
                if path.is_file() and path.name != "bundle_manifest.json":
                    name = path.relative_to(bundle.directory).as_posix()
                    on_disk.append((name, hashlib.sha256(path.read_bytes()).hexdigest()))
            self.assertEqual(tuple(on_disk), bundle.artifacts)
            self.assertEqual(snapshot_commit._root(on_disk), bundle.bundle_root)

    def test_case_colliding_inputs_never_commit_unverifiable_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "probe").write_bytes(b"")
            case_insensitive = (base / "PROBE").exists()
            try:
                bundle = stage_bundle(
                    {"Case.json": b"upper", "case.json": b"lower"},
                    bundles_dir=base / "bundles",
                    generation="gen-1",
                )
            except ValueError:
                self.assertTrue(case_insensitive)
                return
            # Accepted: only valid on a case-sensitive FS, and the staged tree
            # must still verify to the returned root.
            self.assertFalse(case_insensitive)
            self.assertEqual(bundle.artifacts, snapshot_commit._hashed_artifacts(bundle.directory))
            self.assertEqual(bundle.bundle_root, snapshot_commit._root(bundle.artifacts))

    # -- P3-1: symlinks are rejected, never copied out of tree ----------------

    def test_symlinked_file_in_directory_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            outside = base / "outside-secret.txt"
            outside.write_bytes(b"secret")
            (source / "outcomes").mkdir(parents=True)
            (source / "outcomes" / "ok.json").write_bytes(b"{}")
            (source / "outcomes" / "link.json").symlink_to(outside)
            with self.assertRaises(ValueError):
                stage_bundle(source, bundles_dir=base / "bundles", generation="gen-1")
            self.assertFalse((base / "bundles" / "gen-1").exists())

    def test_broken_symlink_in_directory_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            (source / "outcomes").mkdir(parents=True)
            (source / "outcomes" / "ok.json").write_bytes(b"{}")
            (source / "outcomes" / "dangling.json").symlink_to(base / "does-not-exist")
            with self.assertRaises(ValueError):
                stage_bundle(source, bundles_dir=base / "bundles", generation="gen-1")

    # -- P3-6: exclusion is by exact relative name at any depth ---------------

    def test_exclusion_is_exact_relative_name_and_nested_same_basename_staged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundle = stage_bundle(
                {
                    "witness_ack.json": b"top",
                    "nested/witness_ack.json": b"nested",
                    "checkpoint_pointer.json": b"top",
                },
                bundles_dir=base / "bundles",
                generation="gen-1",
            )
            names = [name for name, _ in bundle.artifacts]
            self.assertEqual(names, ["nested/witness_ack.json"])
            self.assertTrue((bundle.directory / "nested" / "witness_ack.json").is_file())
            self.assertFalse((bundle.directory / "witness_ack.json").exists())

    def test_directory_input_excludes_only_top_level_exact_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            source = base / "input"
            files = {
                "witness_ack.json": b'{"seq":1}',
                GATE_REPORT_FILENAME: b'{"status":"PASS"}',
                "outcomes/validation.json": b'{"status":"COMPLETE"}',
                "nested/witness_ack.json": b"nested",
                f"nested/{GATE_REPORT_FILENAME}": b"nested",
            }
            for name, data in files.items():
                target = source / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)

            bundle = stage_bundle(source, bundles_dir=base / "bundles", generation="gen-1")

            self.assertEqual(
                [name for name, _ in bundle.artifacts],
                [
                    f"nested/{GATE_REPORT_FILENAME}",
                    "nested/witness_ack.json",
                    "outcomes/validation.json",
                ],
            )
            self.assertFalse((bundle.directory / "witness_ack.json").exists())
            self.assertFalse((bundle.directory / GATE_REPORT_FILENAME).exists())
            self.assertTrue((bundle.directory / "nested" / "witness_ack.json").is_file())
            self.assertTrue((bundle.directory / "nested" / GATE_REPORT_FILENAME).is_file())

    # -- P2-3: names are in the root, not just the digest multiset ------------

    def test_same_count_rename_and_swap_change_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            first = stage_bundle(
                {"a.json": b"one", "b.json": b"two"},
                bundles_dir=base / "a",
                generation="gen-1",
            )
            renamed = stage_bundle(
                {"a.json": b"two", "b.json": b"one"},
                bundles_dir=base / "b",
                generation="gen-1",
            )
            # Equal digest multiset, different names -> different root.
            self.assertEqual(
                sorted(d for _, d in first.artifacts),
                sorted(d for _, d in renamed.artifacts),
            )
            self.assertEqual(len(first.artifacts), len(renamed.artifacts))
            self.assertNotEqual(first.bundle_root, renamed.bundle_root)

    # -- P2-2: pre-ack failure cleans up only this call's staged directory ---

    def test_append_failure_discards_staged_generation_and_retry_succeeds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            adapter.fail_append = True
            with self.assertRaises(WitnessHold):
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )
            self.assertIsNone(read_generation_pointer(pointer))
            self.assertFalse((bundles / "gen-1").exists())
            adapter.fail_append = False
            record = commit_generation(
                _artifacts(),
                generation="gen-1",
                adapter=adapter,
                local_chain=ledger.read_all(),
                release="v2.3-m2",
                bundles_dir=bundles,
                pointer_path=pointer,
            )
            self.assertEqual(read_generation_pointer(pointer), record)

    def test_append_failure_never_touches_prior_generation_or_pointer(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            first = commit_generation(
                _artifacts(),
                generation="gen-1",
                adapter=adapter,
                local_chain=ledger.read_all(),
                release="v2.3-m2",
                bundles_dir=bundles,
                pointer_path=pointer,
            )
            pointer_before = pointer.read_bytes()
            prior_manifest = (bundles / "gen-1" / "bundle_manifest.json").read_bytes()
            _advance(ledger, 2)
            adapter.fail_append = True
            with self.assertRaises(WitnessHold):
                commit_generation(
                    _artifacts({"ledger/head.json": b'{"seq":2}'}),
                    generation="gen-2",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )
            self.assertEqual(pointer.read_bytes(), pointer_before)
            self.assertEqual(read_generation_pointer(pointer), first)
            self.assertTrue((bundles / "gen-1").is_dir())
            self.assertEqual(
                (bundles / "gen-1" / "bundle_manifest.json").read_bytes(), prior_manifest
            )
            self.assertFalse((bundles / "gen-2").exists())

    def test_unreadable_head_in_failure_path_keeps_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            adapter.fail_append = True

            with mock.patch.object(
                adapter, "read_head", side_effect=CheckpointUnavailable("custody is gone")
            ):
                with self.assertRaises(WitnessHold) as ctx:
                    commit_generation(
                        _artifacts(),
                        generation="gen-1",
                        adapter=adapter,
                        local_chain=ledger.read_all(),
                        release="v2.3-m2",
                        bundles_dir=bundles,
                        pointer_path=pointer,
                    )

            # The head cannot be read, so pre-ack is not provable: keep evidence.
            self.assertEqual(ctx.exception.reason, "unavailable_custody")
            self.assertTrue((bundles / "gen-1").is_dir())
            self.assertIsNone(read_generation_pointer(pointer))

    def test_corrupt_pointer_does_not_mask_the_original_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            pointer.write_text("{not-json", encoding="utf-8")
            adapter.fail_append = True

            with self.assertRaises(WitnessHold) as ctx:
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            self.assertEqual(ctx.exception.reason, "unavailable_custody")
            self.assertEqual(pointer.read_text(encoding="utf-8"), "{not-json")

    def test_discard_staged_is_identity_guarded(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            bundles = base / "bundles"
            stage_bundle(_artifacts(), bundles_dir=bundles, generation="gen-1")
            self.assertTrue(discard_staged(bundles_dir=bundles, generation="gen-1"))
            self.assertFalse((bundles / "gen-1").exists())
            self.assertFalse(discard_staged(bundles_dir=bundles, generation="gen-1"))
            with self.assertRaises(ValueError):
                discard_staged(bundles_dir=bundles, generation="../x")

    # -- P2-4: the pointer write goes through atomic_write_json once ----------

    def test_pointer_write_uses_atomic_write_json_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            calls: list[tuple[Path, dict]] = []
            real = snapshot_commit.atomic_write_json

            def spy(path, obj, **kwargs):
                calls.append((Path(path), obj))
                return real(path, obj, **kwargs)

            with mock.patch.object(snapshot_commit, "atomic_write_json", side_effect=spy):
                record = commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )

            pointer_calls = [(p, o) for p, o in calls if p == pointer]
            self.assertEqual(len(pointer_calls), 1)
            self.assertEqual(pointer_calls[0][1], record)
            self.assertEqual(json.loads(pointer.read_text(encoding="utf-8")), record)

    def test_failing_pointer_write_leaves_prior_pointer_and_no_temp_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            first = commit_generation(
                _artifacts(),
                generation="gen-1",
                adapter=adapter,
                local_chain=ledger.read_all(),
                release="v2.3-m2",
                bundles_dir=bundles,
                pointer_path=pointer,
            )
            pointer_before = pointer.read_bytes()
            _advance(ledger, 2)
            with mock.patch("os.replace", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    commit_generation(
                        _artifacts({"ledger/head.json": b'{"seq":2}'}),
                        generation="gen-2",
                        adapter=adapter,
                        local_chain=ledger.read_all(),
                        release="v2.3-m2",
                        bundles_dir=bundles,
                        pointer_path=pointer,
                    )
            self.assertEqual(pointer.read_bytes(), pointer_before)
            self.assertEqual(read_generation_pointer(pointer), first)
            self.assertEqual(list(pointer.parent.glob("*.tmp")), [])
            self.assertEqual(list(pointer.parent.glob(".*.tmp")), [])

    # -- P3-3: recovery validates the witness head via the witness helpers ----

    def test_recovery_with_malformed_witness_head_holds(self):
        for bad in ({"seq": "0"}, {"entry_hash": "not-a-hash"}):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                adapter, ledger, bundles, pointer = _ready(base)
                with self.assertRaises(RuntimeError):
                    commit_generation(
                        _artifacts(),
                        generation="gen-1",
                        adapter=adapter,
                        local_chain=ledger.read_all(),
                        release="v2.3-m2",
                        bundles_dir=bundles,
                        pointer_path=pointer,
                        after_ack_hook=_crash_after_ack,
                    )
                adapter.records[-1].update(bad)
                with self.assertRaises(WitnessHold) as ctx:
                    recover_generation(
                        generation="gen-1",
                        adapter=adapter,
                        bundles_dir=bundles,
                        pointer_path=pointer,
                    )
                self.assertEqual(ctx.exception.reason, "malformed_checkpoint")
                self.assertIsNone(read_generation_pointer(pointer))

    def test_recovery_requires_the_witness_to_name_the_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            adapter, ledger, bundles, pointer = _ready(base)
            with self.assertRaises(RuntimeError):
                commit_generation(
                    _artifacts(),
                    generation="gen-1",
                    adapter=adapter,
                    local_chain=ledger.read_all(),
                    release="v2.3-m2",
                    bundles_dir=bundles,
                    pointer_path=pointer,
                    after_ack_hook=_crash_after_ack,
                )
            adapter.records[-1].pop("generation")
            with self.assertRaises(WitnessHold) as ctx:
                recover_generation(
                    generation="gen-1",
                    adapter=adapter,
                    bundles_dir=bundles,
                    pointer_path=pointer,
                )
            self.assertEqual(ctx.exception.reason, "witness_bundle_mismatch")
            self.assertIsNone(read_generation_pointer(pointer))


if __name__ == "__main__":
    unittest.main()
