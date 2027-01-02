"""MS-4.4: rehearse rollback in a temp state dir - freeze, retain, revert, restart.

No live state is read or written, no job is started and no process is signalled.
The rehearsal uses the real storage classes (``Ledger``, ``StateIndex``,
``reap_expired_lease``), the real snapshot-commit path against an in-memory
checkpoint fake, and the real ``check_g1`` adapter. Every process-signalling
entry point is patched to a recorder that must stay empty during rollback
recovery; the recorder is exercised only by a mutation stand-in with a PID no
process can own.

The seven numbered clauses of MILESTONES.md 4.4 are walked by
``test_rollback_rehearsal_end_to_end`` and recorded in a ``RollbackChecklist``.
The full seven-cycle production qualification is MS-4.6; this rehearsal proves
only the restart mechanics.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
TESTS_DIR = ROOT / "tests"
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import pr_review_loop.rollback_rehearsal as rehearsal
import pr_review_loop.snapshot_commit as snapshot_commit
from pr_review_loop import stage1, storage
from pr_review_loop.rollback_rehearsal import (
    PromotionFrozenError,
    RollbackChecklist,
    RollbackRehearsalError,
    StaleSnapshotError,
    UnsafeSignalError,
    assert_no_unsafe_signals,
    build_state_snapshot,
    clear_freeze,
    freeze_promotion,
    promotion_frozen,
    restore_state_snapshot,
)
from pr_review_loop.snapshot_commit import (
    read_generation_pointer,
    verify_bundle_root,
)
from pr_review_loop.storage import (
    GENESIS_PREV_HASH,
    Ledger,
    StateIndex,
    default_pr_record,
    pr_key,
    reap_expired_lease,
)
from pr_review_loop.witness import (
    CheckpointConflict,
    checkpoint_hash,
    enroll,
)
from verify_ledger import verify_chain
from verify_stage1_g1 import check_g1

# Reuse the MS-2.1/2.2 fixture builders instead of restating the G-1 contract.
from test_stage1 import manifest_binding, seed_population_artifacts, write_g1_history

REPO = "Cognilogical/NeuroStrata"
RELEASE = "candidate-r1"
MONITORING_RELEASE = "monitoring-compatible"
NOW = "2026-12-10T18:35:00Z"
DUE_HOUR = "2026-12-10T18Z"
# A PID that cannot exist (macOS max is 99998): the mutation stand-in below would
# raise ProcessLookupError even if the recorder patch were broken, never signal.
IMPOSSIBLE_PID = 2**31 - 1


class FakeCheckpointAdapter:
    """In-memory append-only checkpoint remote implementing the witness protocol."""

    def __init__(self) -> None:
        self.records: list[dict] = []

    def read_head(self) -> dict | None:
        return dict(self.records[-1]) if self.records else None

    def append(self, record: dict, *, parent: str) -> dict:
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


class SignalRecorder:
    """Patch every signalling entry point with a recorder; nothing is ever sent.

    Entered only where recovery runs, so an unexpected call is recorded (and
    would fail the assertion) instead of reaching a real process.
    """

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []
        self._patches = []

    def _recorder(self, name: str):
        def record(*args, **kwargs):
            self.calls.append((name, args))
            return None

        return record

    def __enter__(self) -> "SignalRecorder":
        targets = [
            ("os.kill", "os.kill"),
            ("os.killpg", "os.killpg"),
            ("signal.raise_signal", "signal.raise_signal"),
        ]
        if hasattr(signal, "pthread_kill"):
            targets.append(("signal.pthread_kill", "signal.pthread_kill"))
        for name, target in targets:
            patcher = mock.patch(target, side_effect=self._recorder(name))
            self._patches.append(patcher)
            patcher.start()
        return self

    def __exit__(self, *exc_info) -> bool:
        for patcher in reversed(self._patches):
            patcher.stop()
        return False


def _legacy_pid_recovery(pid: int) -> None:
    """The old release's recovery shape: signal a stored PID.

    Rehearsal stand-in only, never production code; called with ``IMPOSSIBLE_PID``
    so even a broken recorder patch cannot reach a real process.
    """
    os.kill(pid, signal.SIGTERM)


def _tree_digest(root: Path) -> dict[str, str]:
    """Relative path -> sha256 for every retained file under root."""
    digests: dict[str, str] = {}
    if not root.is_dir():
        return digests
    for path in sorted(root.rglob("*")):
        if path.is_file() and not path.is_symlink():
            digests[path.relative_to(root).as_posix()] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return digests


def _init_ledger(state_dir: Path) -> Ledger:
    ledger = Ledger(state_dir)
    ledger.init_genesis("ms44-init", ts_utc="2026-12-10T10:00:00Z")
    return ledger


def _append_event(ledger: Ledger, label: str) -> dict:
    return ledger.append(
        slot_id=f"slot-{label}",
        job_type="stage1",
        event_type="REHEARSAL_EVENT",
        payload={"label": label},
        ts_utc="2026-12-10T10:00:00Z",
    )


def _artifacts(generation: str, ledger: Ledger) -> dict[str, bytes]:
    """One generation's immutable bundle inputs, bound to the current ledger head."""
    head = ledger.head()
    return {
        "manifests/census.json": json.dumps({"generation": generation}).encode(),
        "outcomes/validation.json": json.dumps(
            {"generation": generation, "status": "COMPLETE"}
        ).encode(),
        "receipts/census_receipt.json": json.dumps(
            {"generation": generation, "status": "COMPLETE"}
        ).encode(),
        "ledger/head.json": json.dumps(
            {"seq": head["seq"], "entry_hash": head["entry_hash"]}
        ).encode(),
    }


def _commit(
    state_dir: Path,
    adapter: FakeCheckpointAdapter,
    ledger: Ledger,
    bundles: Path,
    pointer: Path,
    generation: str,
    *,
    checked: bool = True,
    release: str = RELEASE,
) -> dict:
    fields = dict(
        generation=generation,
        adapter=adapter,
        local_chain=ledger.read_all(),
        release=release,
        bundles_dir=bundles,
        pointer_path=pointer,
    )
    artifacts = _artifacts(generation, ledger)
    if checked:
        return rehearsal.commit_generation_checked(artifacts, state_dir=state_dir, **fields)
    return snapshot_commit.commit_generation(artifacts, **fields)


def _enroll(adapter: FakeCheckpointAdapter, ledger: Ledger) -> dict:
    return enroll(
        adapter,
        local_chain=ledger.read_all(),
        owner_attested=True,
        release=RELEASE,
        generation="G0",
        bundle_root="0" * 64,
    )


def _add_row(index: StateIndex, generation: str, number: int, **fields) -> str:
    key = pr_key(REPO, number)
    record = default_pr_record(
        repo=REPO,
        pr_number=number,
        head_sha=f"head-{generation}",
        coverage_tier="deep_loop",
    )
    record.update(fields)
    index.upsert_pr(key, record)
    return key


def _inject_row(index: StateIndex, key: str, record: dict) -> None:
    """Write a legacy record outside the production writer (as CUTOVER.md describes).

    Row-level lease fields cannot be created through ``upsert_pr``: the writer
    protects the grant. A legacy row is modelled by writing the index directly,
    exactly like the pre-existing ``WorkerLeaseTests.inject`` helper.
    """
    data = index.load()
    data["prs"][key] = record
    index.path.write_text(json.dumps(data), encoding="utf-8")


class RollbackRehearsalTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.state_dir = self.base / "state"
        self.bundles = self.base / "bundles"
        self.pointer = self.state_dir / "generation_pointer.json"
        self.ledger = _init_ledger(self.state_dir)
        self.adapter = FakeCheckpointAdapter()
        _enroll(self.adapter, self.ledger)
        self.index = StateIndex(self.state_dir)

    # ---- fixture builders ---------------------------------------------------

    def _write_three_generations(self) -> dict[str, str]:
        roots: dict[str, str] = {}
        for order, generation in enumerate(("G1", "G2", "G3"), start=1):
            _add_row(self.index, generation, 100 + order)
            _append_event(self.ledger, generation)
            record = _commit(
                self.state_dir,
                self.adapter,
                self.ledger,
                self.bundles,
                self.pointer,
                generation,
            )
            roots[generation] = record["bundle_root"]
        return roots

    def _run_qualification(self) -> dict:
        """Seed a COMPLETE population and run the real G-1 check on seven hours."""
        repos = [
            {
                "full_name": REPO,
                "owner": "Cognilogical",
                "name": "NeuroStrata",
                "scope_tier": "deep_loop",
                "coverage_status": "deep_loop",
            }
        ]
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": {}, "repos": repos}), encoding="utf-8"
        )
        open_prs = sorted(
            [row["repo"], int(row["pr_number"]), row["head_sha"]]
            for row in self.index.load()["prs"].values()
            if row.get("state", "open") == "open" and row.get("vanished_at") is None
        )
        seed_population_artifacts(
            self.state_dir,
            repos=repos,
            open_prs=open_prs,
            hour=DUE_HOUR,
            generation="ms44-restart",
            ledger=self.ledger,
        )
        window = [f"2026-12-10T{hour:02d}Z" for hour in range(12, 19)]
        write_g1_history(self.state_dir, window, **manifest_binding(self.state_dir))
        return check_g1(self.state_dir, now_utc=NOW)

    # ---- scenario 1..7 ------------------------------------------------------

    def test_legacy_sidecar_lease_defers_without_signalling_or_unlinking(self) -> None:
        """A legacy lock sidecar is ambiguous evidence: defer, never signal or delete."""
        _add_row(self.index, "G1", 101)
        sidecar = (
            self.state_dir / "pr_lock" / f"{REPO.replace('/', '__')}#101.meta.json"
        )
        sidecar.write_text(json.dumps({"pid": IMPOSSIBLE_PID}), encoding="utf-8")

        with SignalRecorder() as signals:
            recovered = reap_expired_lease(
                self.index,
                self.ledger,
                REPO,
                101,
                slot_id="reconcile-sidecar",
                now_utc=NOW,
            )

        self.assertEqual(signals.calls, [])
        assert_no_unsafe_signals(signals.calls)
        self.assertTrue(recovered["deferred"])
        self.assertEqual(recovered["reason"], "ambiguous")
        self.assertTrue(recovered["owner_alert"])
        self.assertEqual(self.ledger.head()["event_type"], "LEASE_DEFERRED")
        self.assertTrue(sidecar.exists(), "worker evidence is never unlinked by recovery")

    def test_rollback_rehearsal_end_to_end(self) -> None:
        checklist = RollbackChecklist()

        # 1. The candidate writer appends generations G1..G3: ledger events,
        #    index rows, snapshot bundles and the generation pointer.
        roots = self._write_three_generations()
        self.assertEqual(self.adapter.read_head()["generation"], "G3")
        self.assertEqual(read_generation_pointer(self.pointer)["generation"], "G3")
        retained_before_freeze = _tree_digest(self.bundles)
        checkpoints_before_freeze = [dict(r) for r in self.adapter.records]
        ledger_before_freeze = self.ledger.ledger_path.read_bytes()
        old_snapshot = build_state_snapshot(
            index=self.index.load(), ledger_head=self.ledger.head()
        )
        checklist.record(
            "1-candidate-generations",
            generations=sorted(roots),
            ledger_head_seq=self.ledger.head()["seq"],
            bundle_roots=dict(roots),
        )

        # 2. Freeze promotion: the commit path refuses, the pointer and the
        #    generations stay byte-identical.
        freeze_promotion(self.state_dir, reason="rollback rehearsal", frozen_at=NOW)
        self.assertTrue(promotion_frozen(self.state_dir))
        pointer_before = self.pointer.read_bytes()
        head_before = self.adapter.read_head()
        with self.assertRaises(PromotionFrozenError):
            _commit(
                self.state_dir,
                self.adapter,
                self.ledger,
                self.bundles,
                self.pointer,
                "G4",
            )
        self.assertEqual(self.pointer.read_bytes(), pointer_before)
        self.assertEqual(self.adapter.read_head(), head_before)
        self.assertEqual(
            read_generation_pointer(self.pointer)["generation"],
            "G3",
            "the pointer must still name the last committed generation",
        )
        self.assertFalse((self.bundles / "G4").exists())
        self.assertEqual(_tree_digest(self.bundles), retained_before_freeze)
        checklist.record(
            "2-freeze-blocks-promotion",
            frozen=True,
            pointer_generation=read_generation_pointer(self.pointer)["generation"],
            retained_generations=sorted(roots),
        )

        # 3. Rollback to the compatible monitoring release: unsafe signalling is
        #    disabled and legacy PID-based recovery defers an ambiguous lease.
        lease_key = pr_key(REPO, 104)
        legacy = default_pr_record(
            repo=REPO, pr_number=104, head_sha="head-lease", coverage_tier="deep_loop"
        )
        legacy.update(
            loop_state="IN REVIEW",
            lease_holder="legacy-worker",
            lease_holder_pid=IMPOSSIBLE_PID,
        )
        _inject_row(self.index, lease_key, legacy)
        row_before_recovery = self.index.get_pr(lease_key)
        with SignalRecorder() as signals:
            recovered = reap_expired_lease(
                self.index,
                self.ledger,
                REPO,
                104,
                slot_id="reconcile-rollback",
                now_utc=NOW,
            )
        self.assertEqual(signals.calls, [], "rollback recovery must never signal")
        assert_no_unsafe_signals(signals.calls)
        self.assertTrue(recovered["deferred"])
        self.assertEqual(recovered["reason"], "ambiguous")
        self.assertTrue(recovered["owner_alert"])
        self.assertEqual(self.ledger.head()["event_type"], "LEASE_DEFERRED")
        self.assertEqual(self.index.get_pr(lease_key), row_before_recovery)
        # The recovery surfaces carry no PID-signalling code at all.
        self.assertNotIn("os.kill", inspect.getsource(storage.reap_expired_lease))
        self.assertNotIn("os.kill", inspect.getsource(stage1.run_reconcile_job))
        self.assertNotIn("SIGTERM", inspect.getsource(storage))
        self.assertNotIn("SIGTERM", inspect.getsource(stage1))
        checklist.record(
            "3-rollback-no-signalling",
            rollback_release=MONITORING_RELEASE,
            recorded_signal_calls=len(signals.calls),
            lease_outcome=f"deferred:{recovered['reason']}",
            owner_alert=True,
        )

        # 4. Stale-state guard: an old index snapshot is refused over the newer
        #    ledger, and the ledger stays byte-identical.
        ledger_before_refusal = self.ledger.ledger_path.read_bytes()
        index_before_refusal = self.index.path.read_bytes()
        with self.assertRaises(StaleSnapshotError):
            restore_state_snapshot(old_snapshot, self.ledger.head())
        self.assertEqual(self.ledger.ledger_path.read_bytes(), ledger_before_refusal)
        self.assertEqual(self.index.path.read_bytes(), index_before_refusal)
        checklist.record(
            "4-stale-snapshot-refused",
            snapshot_seq=old_snapshot["ledger_head"]["seq"],
            ledger_seq=self.ledger.head()["seq"],
        )

        # 5. Writer restart on the RETAINED ledger: no truncation, G4 appended,
        #    the chain verifies and every prior generation still verifies.
        self.assertTrue(clear_freeze(self.state_dir))
        self.assertFalse(promotion_frozen(self.state_dir))
        ledger_before_restart = self.ledger.ledger_path.read_bytes()
        restart = _commit(
            self.state_dir, self.adapter, self.ledger, self.bundles, self.pointer, "G4"
        )
        ledger_after_restart = self.ledger.ledger_path.read_bytes()
        self.assertTrue(
            ledger_after_restart.startswith(ledger_before_restart),
            "restart must append to the retained ledger, never truncate it",
        )
        self.assertEqual(read_generation_pointer(self.pointer), restart)
        self.assertTrue(verify_chain(self.ledger.ledger_path)["ok"])
        self.assertTrue(
            verify_chain(self.ledger.ledger_path, witness=self.adapter.read_head())["ok"]
        )
        for generation, root in roots.items():
            # The pointer can only name the current generation, so historical
            # roots are re-derived from their retained bytes.
            self.assertEqual(
                snapshot_commit._recompute_root(self.bundles / generation),
                root,
                generation,
            )
        self.assertEqual(
            verify_bundle_root(
                "G4",
                bundles_dir=self.bundles,
                pointer_path=self.pointer,
                adapter=self.adapter,
            ),
            restart["bundle_root"],
        )
        checklist.record(
            "5-writer-restart",
            generation="G4",
            ledger_records=len(ledger_after_restart.splitlines()),
            truncated=False,
            prior_generations_verified=sorted(roots),
        )

        # 6. Restart qualification: the real G-1 adapter passes again. The full
        #    seven-cycle production qualification belongs to MS-4.6.
        qualification = self._run_qualification()
        self.assertTrue(qualification["ok"], qualification)
        self.assertEqual(qualification["status"], "PASS")
        self.assertEqual(qualification["checks"]["consecutive_complete_hours"], 7)
        checklist.record(
            "6-restart-qualification",
            g1_status=qualification["status"],
            consecutive_complete_hours=qualification["checks"][
                "consecutive_complete_hours"
            ],
            full_seven_cycle_qualification="MS-4.6",
        )

        # 7. Evidence retention: pre-freeze generations, bundles, checkpoints
        #    and the ledger prefix survive rollback, restart and qualification.
        retained_after = _tree_digest(self.bundles)
        for name, digest in retained_before_freeze.items():
            self.assertEqual(retained_after.get(name), digest, name)
        self.assertEqual(
            self.adapter.records[: len(checkpoints_before_freeze)],
            checkpoints_before_freeze,
        )
        self.assertTrue(
            self.ledger.ledger_path.read_bytes().startswith(ledger_before_freeze)
        )
        for generation in roots:
            self.assertTrue((self.bundles / generation / "bundle_manifest.json").is_file())
        checklist.record(
            "7-evidence-retained",
            generations=sorted(roots),
            bundle_files=len(retained_before_freeze),
            checkpoint_records=len(checkpoints_before_freeze),
        )

        checklist.require(
            "1-candidate-generations",
            "2-freeze-blocks-promotion",
            "3-rollback-no-signalling",
            "4-stale-snapshot-refused",
            "5-writer-restart",
            "6-restart-qualification",
            "7-evidence-retained",
        )
        self.assertEqual(len(checklist.items()), 7)


class RollbackGuardTests(unittest.TestCase):
    """The guard core itself: exact-head restore, fail-closed freeze, signal refusal."""

    HEAD = {"seq": 7, "entry_hash": "a" * 64}

    def _snapshot(self, *, seq: int = 7, entry_hash: str = "a" * 64) -> dict:
        return {
            "version": 1,
            "ledger_head": {"seq": seq, "entry_hash": entry_hash},
            "index": {"version": 1, "prs": {"r/r#1": {"fencing_token": 0}}},
        }

    def test_restore_refuses_snapshot_behind_the_ledger(self) -> None:
        with self.assertRaises(StaleSnapshotError):
            restore_state_snapshot(self._snapshot(seq=6), self.HEAD)

    def test_restore_refuses_snapshot_ahead_of_the_ledger(self) -> None:
        with self.assertRaises(StaleSnapshotError):
            restore_state_snapshot(self._snapshot(seq=8), self.HEAD)

    def test_restore_refuses_forked_hash_at_the_same_seq(self) -> None:
        with self.assertRaises(StaleSnapshotError):
            restore_state_snapshot(self._snapshot(entry_hash="b" * 64), self.HEAD)

    def test_restore_accepts_only_the_exact_current_head(self) -> None:
        payload = restore_state_snapshot(self._snapshot(), self.HEAD)
        self.assertEqual(payload["prs"], {"r/r#1": {"fencing_token": 0}})

    def test_restore_refuses_malformed_heads(self) -> None:
        cases = (
            {"seq": True, "entry_hash": "a" * 64},
            {"seq": -1, "entry_hash": "a" * 64},
            {"seq": 7, "entry_hash": "not-a-digest"},
            {"seq": 7},
        )
        for bad in cases:
            with self.subTest(bad=bad):
                with self.assertRaises(StaleSnapshotError):
                    restore_state_snapshot(
                        {"ledger_head": bad, "index": {"prs": {}}}, self.HEAD
                    )
        with self.assertRaises(StaleSnapshotError):
            restore_state_snapshot("not-a-snapshot", self.HEAD)

    def test_freeze_marker_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp)
            self.assertFalse(promotion_frozen(state_dir))
            freeze_promotion(state_dir, reason="rehearsal", frozen_at=NOW)
            self.assertTrue(promotion_frozen(state_dir))
            # An empty or corrupt marker still freezes: only an explicit clear repairs.
            (state_dir / rehearsal.FREEZE_MARKER_NAME).write_text("{not-json", encoding="utf-8")
            self.assertTrue(promotion_frozen(state_dir))
            self.assertTrue(clear_freeze(state_dir))
            self.assertFalse(promotion_frozen(state_dir))
            self.assertFalse(clear_freeze(state_dir))

    def test_assert_no_unsafe_signals_refuses_any_recorded_call(self) -> None:
        assert_no_unsafe_signals([])
        for call in (("os.kill", (123, 15)), ("signal.raise_signal", (15,))):
            with self.subTest(call=call):
                with self.assertRaises(UnsafeSignalError):
                    assert_no_unsafe_signals([call])

    def test_checklist_records_once_and_requires_every_step(self) -> None:
        checklist = RollbackChecklist()
        checklist.record("freeze", frozen=True)
        with self.assertRaises(RollbackRehearsalError):
            checklist.record("freeze")
        checklist.require("freeze")
        with self.assertRaises(RollbackRehearsalError):
            checklist.require("missing")


class RollbackMutationTests(unittest.TestCase):
    """Non-vacuity: each guard's removal is observable, so the guard tests catch it."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.state_dir = self.base / "state"
        self.bundles = self.base / "bundles"
        self.pointer = self.state_dir / "generation_pointer.json"
        self.ledger = _init_ledger(self.state_dir)
        self.adapter = FakeCheckpointAdapter()
        _enroll(self.adapter, self.ledger)
        self.index = StateIndex(self.state_dir)
        _add_row(self.index, "G1", 101)
        _append_event(self.ledger, "G1")
        _commit(
            self.state_dir, self.adapter, self.ledger, self.bundles, self.pointer, "G1"
        )

    def test_mutation_freeze_ignored_commits_the_next_generation(self) -> None:
        _append_event(self.ledger, "G2-pending")
        freeze_promotion(self.state_dir, reason="mutation check", frozen_at=NOW)
        with self.assertRaises(PromotionFrozenError):
            _commit(
                self.state_dir, self.adapter, self.ledger, self.bundles, self.pointer, "G2"
            )
        # Mutation: bypass only the wrapper's pre-check. The production promotion
        # path re-checks the marker itself, so the same call still refuses and the
        # pointer is untouched (MS-2.5b moved the freeze inside commit_generation).
        pointer_before = self.pointer.read_bytes()
        with mock.patch.object(rehearsal, "promotion_frozen", return_value=False):
            with self.assertRaises(snapshot_commit.PromotionFrozen):
                _commit(
                    self.state_dir, self.adapter, self.ledger, self.bundles, self.pointer, "G2"
                )
        self.assertEqual(self.pointer.read_bytes(), pointer_before)
        # Mutation: bypass the production check too. The same call now commits, so
        # the refusals above are caused by the freeze guard and nothing else.
        with (
            mock.patch.object(rehearsal, "promotion_frozen", return_value=False),
            mock.patch.object(snapshot_commit, "_check_freeze"),
        ):
            record = _commit(
                self.state_dir, self.adapter, self.ledger, self.bundles, self.pointer, "G2"
            )
        self.assertEqual(read_generation_pointer(self.pointer), record)
        self.assertEqual(record["generation"], "G2")

    def test_mutation_stale_guard_removed_restores_the_old_index(self) -> None:
        old_snapshot = build_state_snapshot(
            index=self.index.load(), ledger_head=self.ledger.head()
        )
        _append_event(self.ledger, "G2-pending")
        with self.assertRaises(StaleSnapshotError):
            restore_state_snapshot(old_snapshot, self.ledger.head())
        # Mutation: neutralize the head comparison. The stale payload is now
        # returned, which is exactly what the refusal above prevents.
        with mock.patch.object(rehearsal, "_head_relation", return_value="current"):
            payload = restore_state_snapshot(old_snapshot, self.ledger.head())
        self.assertEqual(payload, old_snapshot["index"])

    def test_mutation_enabled_signalling_is_recorded_and_caught(self) -> None:
        with SignalRecorder() as signals:
            _legacy_pid_recovery(IMPOSSIBLE_PID)
        self.assertEqual(
            signals.calls,
            [("os.kill", (IMPOSSIBLE_PID, signal.SIGTERM))],
            "the recorder must catch a signalling path if one is re-enabled",
        )
        with self.assertRaises(UnsafeSignalError):
            assert_no_unsafe_signals(signals.calls)


if __name__ == "__main__":
    unittest.main()
