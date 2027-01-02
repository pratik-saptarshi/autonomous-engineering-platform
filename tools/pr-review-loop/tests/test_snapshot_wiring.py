"""MS-2.5b: Stage-1 snapshot-commit wiring against the fake witness interface.

The reconcile cycle runs for real (real storage classes, real tracker refresh,
fake GitHub client) with an injected ``snapshot_committer``. The witness is the
in-memory fake adapter from tests/test_snapshot_commit.py; no network,
credentials, real custody or live state is involved.

Default off: with no committer the cycle is unchanged and no snapshot state is
created. With a committer: a successful pointer move is recorded, a hold/freeze
never fails the cycle, and a freeze that lands after acknowledgement keeps the
bundle recoverable and never moves the pointer.
"""

from __future__ import annotations

import json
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

import pr_review_loop.snapshot_commit as snapshot_commit
import pr_review_loop.snapshot_wiring as snapshot_wiring
from pr_review_loop import canonical
from pr_review_loop.rollback_rehearsal import freeze_promotion
from pr_review_loop.snapshot_commit import (
    EXCLUDED_ARTIFACT_NAMES,
    PromotionFrozen,
    read_generation_pointer,
    recover_generation,
)
from pr_review_loop.snapshot_wiring import (
    SNAPSHOT_COMMIT_RESULT,
    WitnessSnapshotCommitter,
    collect_cycle_artifacts,
    commit_cycle_snapshot,
    generation_name,
    verify_committed_generation,
)
from pr_review_loop.stage1 import run_reconcile_job
from pr_review_loop.storage import Ledger, StateIndex, default_pr_record, pr_key
from pr_review_loop.witness import WitnessHold, enroll

from test_snapshot_commit import FakeCheckpointAdapter

REPO = "Cognilogical/NeuroStrata"
HOUR = "2026-12-10T08Z"
NOW = "2026-12-10T08:22:00Z"
RELEASE = canonical.RELEASE_ID


class WiringFixture(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.state_dir = self.base / "state"
        self.bundles = self.base / "bundles"
        self.pointer = self.state_dir / "generation_pointer.json"
        self.ledger = Ledger(self.state_dir)
        self.ledger.init_genesis("ms25b-init", ts_utc="2026-12-10T08:00:00Z")
        self.adapter = FakeCheckpointAdapter()
        enroll(
            self.adapter,
            local_chain=self.ledger.read_all(),
            owner_attested=True,
            release=RELEASE,
            generation="G0",
            bundle_root="0" * 64,
        )
        index = StateIndex(self.state_dir)
        index.upsert_pr(
            pr_key(REPO, 1),
            default_pr_record(
                repo=REPO, pr_number=1, head_sha="h1", coverage_tier="deep_loop"
            ),
        )

    def committer(self, *, freeze_marker: Path | None = None) -> WitnessSnapshotCommitter:
        return WitnessSnapshotCommitter(
            adapter=self.adapter,
            bundles_dir=self.bundles,
            pointer_path=self.pointer,
            freeze_marker=freeze_marker,
        )

    def reconcile(self, committer=None) -> dict:
        client = mock.Mock()
        client.rest_get_optional_json.return_value = []
        fields = {} if committer is None else {"snapshot_committer": committer}
        return run_reconcile_job(
            client, self.state_dir, slot_id="reconcile-1", hour_slot=HOUR,
            now_utc=NOW, **fields,
        )


class DefaultOffTests(WiringFixture):
    def test_no_committer_creates_no_snapshot_state(self):
        res = self.reconcile()

        self.assertTrue(res["ok"])
        self.assertNotIn(SNAPSHOT_COMMIT_RESULT, res)
        self.assertFalse(self.bundles.exists())
        self.assertFalse(self.pointer.exists())
        self.assertEqual(self.adapter.read_head()["generation"], "G0")
        # The tracker refresh still happened, exactly as before.
        self.assertTrue((self.state_dir / "tracker_snapshot.json").is_file())
        self.assertTrue((self.state_dir / "standing-pr-review-tracker.xlsx").is_file())

    def test_default_signature_is_unchanged(self):
        import inspect

        from pr_review_loop.stage1 import run_reconcile_job

        param = inspect.signature(run_reconcile_job).parameters["snapshot_committer"]
        self.assertIsNone(param.default)


class CommittedGenerationTests(WiringFixture):
    def test_success_stages_bundle_binds_checkpoint_and_moves_pointer(self):
        res = self.reconcile(self.committer())

        outcome = res[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(outcome["status"], "COMMITTED", outcome)
        head = self.adapter.read_head()
        self.assertEqual(outcome["bundle_root"], head["bundle_root"])
        self.assertEqual(outcome["checkpoint"], {"seq": head["seq"], "entry_hash": head["entry_hash"]})
        pointer = read_generation_pointer(self.pointer)
        self.assertEqual(pointer["generation"], outcome["generation"])
        self.assertEqual(pointer["bundle_root"], outcome["bundle_root"])
        # The bundle is the cycle's real artifacts, under the immutable directory.
        staged = self.bundles / outcome["generation"]
        self.assertTrue((staged / "tracker" / "tracker_snapshot.json").is_file())
        self.assertTrue((staged / "receipts" / "reconcile_receipt.json").is_file())
        self.assertTrue((staged / "ledger" / "head.json").is_file())
        self.assertEqual(
            verify_committed_generation(self.committer(), outcome["generation"]),
            outcome["bundle_root"],
        )

    def test_committer_hold_defers_without_failing_the_cycle_or_moving_pointer(self):
        self.adapter.fail_append = True

        res = self.reconcile(self.committer())

        self.assertTrue(res["ok"], "a hold must not fail the reconcile cycle")
        outcome = res[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(outcome["status"], "DEFERRED")
        self.assertEqual(outcome["reason"], "unavailable_custody")
        self.assertIsNone(read_generation_pointer(self.pointer))
        self.assertEqual(self.adapter.read_head()["generation"], "G0")
        # Tracker refresh behaviour is unchanged.
        self.assertTrue((self.state_dir / "tracker_snapshot.json").is_file())

    def test_committer_exception_is_deferred_not_raised(self):
        class Broken:
            def commit_generation(self, artifacts, *, generation, local_chain, release):
                raise OSError("pointer store is unavailable")

            def verify_bundle_root(self, generation):
                raise AssertionError("not called")

        res = self.reconcile(Broken())

        self.assertTrue(res["ok"])
        outcome = res[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(outcome["status"], "DEFERRED")
        self.assertEqual(outcome["reason"], "OSError")
        self.assertIn("pointer store", outcome["detail"])
        self.assertFalse(self.pointer.exists())

    def test_prior_pointer_intact_on_hold(self):
        first = self.reconcile(self.committer())[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(first["status"], "COMMITTED")
        pointer_before = self.pointer.read_bytes()
        self.ledger.append(
            slot_id="after", job_type="stage1", event_type="TEST", payload={},
            ts_utc="2026-12-10T08:30:00Z",
        )
        self.adapter.fail_append = True

        res = self.reconcile(self.committer())

        self.assertEqual(res[SNAPSHOT_COMMIT_RESULT]["status"], "DEFERRED")
        self.assertEqual(self.pointer.read_bytes(), pointer_before)


class FreezeMidCallTests(WiringFixture):
    def test_freeze_after_ack_keeps_bundle_and_recovers_exactly_once(self):
        marker = self.state_dir / "promotion_freeze.json"

        def freeze_after_ack(_head):
            freeze_promotion(self.state_dir, reason="mid-call freeze", frozen_at=NOW)

        committer = self.committer(freeze_marker=marker)
        with mock.patch.object(
            WitnessSnapshotCommitter,
            "commit_generation",
            autospec=True,
            side_effect=lambda self_, artifacts, **kw: snapshot_commit.commit_generation(
                artifacts,
                generation=kw["generation"],
                adapter=self_.adapter,
                local_chain=kw["local_chain"],
                release=kw["release"],
                bundles_dir=self_.bundles_dir,
                pointer_path=self_.pointer_path,
                freeze_marker=self_.freeze_marker,
                after_ack_hook=freeze_after_ack,
            ),
        ):
            res = self.reconcile(committer)

        outcome = res[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(outcome["status"], "DEFERRED")
        self.assertEqual(outcome["reason"], "promotion_frozen")
        self.assertIn("mid-call freeze", outcome["detail"])
        self.assertIsNone(read_generation_pointer(self.pointer))
        head = self.adapter.read_head()
        self.assertEqual(head["generation"], outcome["generation"])
        self.assertTrue((self.bundles / outcome["generation"]).is_dir(), "bundle retained")
        checkpoint_count = len(self.adapter.records)

        # Owner clears the freeze; recovery verifies the retained root and commits once.
        marker.unlink()
        recovered = recover_generation(
            generation=outcome["generation"],
            adapter=self.adapter,
            bundles_dir=self.bundles,
            pointer_path=self.pointer,
        )
        self.assertEqual(len(self.adapter.records), checkpoint_count, "recovery never appends")
        self.assertEqual(read_generation_pointer(self.pointer), recovered)

        again = recover_generation(
            generation=outcome["generation"],
            adapter=self.adapter,
            bundles_dir=self.bundles,
            pointer_path=self.pointer,
        )
        self.assertEqual(again, recovered)
        self.assertEqual(len(self.adapter.records), checkpoint_count)

    def test_freeze_before_staging_writes_nothing(self):
        marker = self.state_dir / "promotion_freeze.json"
        freeze_promotion(self.state_dir, reason="pre-call freeze", frozen_at=NOW)

        res = self.reconcile(self.committer(freeze_marker=marker))

        outcome = res[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(outcome["status"], "DEFERRED")
        self.assertEqual(outcome["reason"], "promotion_frozen")
        self.assertFalse(self.bundles.exists())
        self.assertIsNone(read_generation_pointer(self.pointer))
        self.assertEqual(self.adapter.read_head()["generation"], "G0")

    def _freeze_mid_call(self, marker: Path) -> dict:
        """Run one reconcile whose commit freezes right after the witness ack."""

        def freeze_after_ack(_head):
            freeze_promotion(self.state_dir, reason="mid-call freeze", frozen_at=NOW)

        committer = self.committer(freeze_marker=marker)
        with mock.patch.object(
            WitnessSnapshotCommitter,
            "commit_generation",
            autospec=True,
            side_effect=lambda self_, artifacts, **kw: snapshot_commit.commit_generation(
                artifacts,
                generation=kw["generation"],
                adapter=self_.adapter,
                local_chain=kw["local_chain"],
                release=kw["release"],
                bundles_dir=self_.bundles_dir,
                pointer_path=self_.pointer_path,
                freeze_marker=self_.freeze_marker,
                after_ack_hook=freeze_after_ack,
            ),
        ):
            return self.reconcile(committer)[SNAPSHOT_COMMIT_RESULT]

    def test_recover_honors_freeze_and_commits_once_after_clear(self):
        # P2-1: a post-ack freeze must not be bypassed by recovery either.
        marker = self.state_dir / "promotion_freeze.json"
        outcome = self._freeze_mid_call(marker)
        self.assertEqual(outcome["status"], "DEFERRED")
        self.assertEqual(outcome["reason"], "promotion_frozen")
        self.assertTrue((self.bundles / outcome["generation"]).is_dir(), "bundle retained")
        checkpoint_count = len(self.adapter.records)

        # The committer's recovery helper passes its freeze marker through.
        with self.assertRaises(PromotionFrozen):
            self.committer(freeze_marker=marker).recover_generation(
                generation=outcome["generation"]
            )
        self.assertIsNone(read_generation_pointer(self.pointer))

        # The module function refuses the same way when the marker is passed directly.
        with self.assertRaises(PromotionFrozen):
            recover_generation(
                generation=outcome["generation"],
                adapter=self.adapter,
                bundles_dir=self.bundles,
                pointer_path=self.pointer,
                freeze_marker=marker,
            )
        self.assertIsNone(read_generation_pointer(self.pointer))
        self.assertTrue((self.bundles / outcome["generation"]).is_dir())

        # Owner clears the freeze: recovery commits exactly once, appending nothing.
        marker.unlink()
        committer = self.committer(freeze_marker=marker)
        recovered = committer.recover_generation(generation=outcome["generation"])
        self.assertEqual(read_generation_pointer(self.pointer), recovered)
        self.assertEqual(len(self.adapter.records), checkpoint_count)
        pointer_bytes = self.pointer.read_bytes()

        again = committer.recover_generation(generation=outcome["generation"])
        self.assertEqual(again, recovered)
        self.assertEqual(len(self.adapter.records), checkpoint_count)
        self.assertEqual(self.pointer.read_bytes(), pointer_bytes)

    def test_commit_generation_freeze_hold_is_promotion_frozen(self):
        marker = self.state_dir / "promotion_freeze.json"
        freeze_promotion(self.state_dir, reason="direct", frozen_at=NOW)
        with self.assertRaises(PromotionFrozen) as ctx:
            self.committer(freeze_marker=marker).commit_generation(
                {"a.json": b"{}"}, generation="gen-1", local_chain=self.ledger.read_all(),
                release=RELEASE,
            )
        self.assertEqual(ctx.exception.reason, "promotion_frozen")
        self.assertIsInstance(ctx.exception, WitnessHold)


class EarlyReturnTests(WiringFixture):
    """P2-2a: a failed cycle (witness disagreement) commits no snapshot at all."""

    def test_verify_errors_early_return_commits_nothing(self):
        committer = mock.Mock(
            commit_generation=mock.Mock(side_effect=AssertionError("must not commit")),
            verify_bundle_root=mock.Mock(),
        )
        self.reconcile(self.committer())  # one committed cycle writes both witnesses
        head_before = self.adapter.read_head()
        bundles_before = sorted(p.name for p in self.bundles.iterdir())
        self.assertEqual(len(bundles_before), 1)
        self.assertTrue((self.state_dir / "witness_head.json").exists())
        self.assertTrue((self.state_dir / "standing-pr-review-tracker.xlsx").exists())
        # The tracker xlsx witness is now stale: force it to disagree with the
        # fresh witness_head.json so the cycle takes its verify-errors early return.
        with mock.patch(
            "pr_review_loop.stage1.read_xlsx_witness",
            return_value={"seq": 0, "entry_hash": "0" * 64},
        ):
            res = self.reconcile(committer)

        self.assertFalse(res["ok"])
        self.assertTrue(any("witness disagreement" in e for e in res["errors"]))
        self.assertNotIn(SNAPSHOT_COMMIT_RESULT, res)
        committer.commit_generation.assert_not_called()
        self.assertEqual(self.adapter.read_head(), head_before, "witness head unchanged")
        # The failed cycle staged nothing: the generation set is exactly as before.
        self.assertEqual(sorted(p.name for p in self.bundles.iterdir()), bundles_before)

    def test_chain_verification_error_early_return_commits_nothing(self):
        committer = mock.Mock(
            commit_generation=mock.Mock(side_effect=AssertionError("must not commit")),
            verify_bundle_root=mock.Mock(),
        )
        with mock.patch(
            "pr_review_loop.stage1.verify_chain",
            return_value={"ok": False, "count": 0, "head": None, "errors": ["tampered"]},
        ):
            res = self.reconcile(committer)

        self.assertFalse(res["ok"])
        self.assertNotIn(SNAPSHOT_COMMIT_RESULT, res)
        committer.commit_generation.assert_not_called()
        self.assertFalse(self.bundles.exists())
        self.assertFalse(self.pointer.exists())
        self.assertEqual(self.adapter.read_head()["generation"], "G0")


class GenerationNameTests(WiringFixture):
    """P2-2b: the generation name is write-once per ledger head."""

    def test_generation_name_differs_by_seq(self):
        def head(seq):
            return {"seq": seq, "entry_hash": "a" * 64, "ts_utc": NOW, "event_type": "TEST"}

        self.assertNotEqual(generation_name("slot", head(3)), generation_name("slot", head(4)))
        self.assertEqual(generation_name("slot", head(3)), "slot-h3")
        # No head (or a malformed one) is seq 0, not a crash.
        self.assertEqual(generation_name("slot", None), "slot-h0")
        self.assertEqual(generation_name("slot", {"seq": True}), "slot-h0")

    def test_second_commit_at_same_head_is_deferred_and_keeps_first_generation(self):
        (self.state_dir / "reconcile_receipt.json").write_text("{}", encoding="utf-8")
        # Advance the ledger so the witness can append a fresh checkpoint.
        self.ledger.append(
            slot_id="advance", job_type="stage1", event_type="TEST", payload={},
            ts_utc="2026-12-10T08:10:00Z",
        )
        kwargs = dict(
            state_dir=self.state_dir, ledger=self.ledger, slot_id="reconcile-1", release=RELEASE
        )
        first = commit_cycle_snapshot(self.committer(), **kwargs)
        self.assertEqual(first["status"], "COMMITTED", first)
        staged = self.bundles / first["generation"]
        manifest_before = (staged / "bundle_manifest.json").read_bytes()
        pointer_before = self.pointer.read_bytes()
        checkpoint_count = len(self.adapter.records)

        # Same ledger head -> the same generation name -> write-once collision.
        second = commit_cycle_snapshot(self.committer(), **kwargs)
        self.assertEqual(second["status"], "DEFERRED")
        self.assertEqual(second["generation"], first["generation"])
        self.assertEqual(second["reason"], "ValueError")
        self.assertIn("already staged", second["detail"])
        self.assertEqual((staged / "bundle_manifest.json").read_bytes(), manifest_before)
        self.assertEqual(self.pointer.read_bytes(), pointer_before)
        self.assertEqual(len(self.adapter.records), checkpoint_count)


class DiscoverySeamTests(WiringFixture):
    """P3-2: every seam (ledger, naming, collection, staging) is inside the try."""

    def test_stage_bundle_value_error_is_deferred_not_raised(self):
        with mock.patch.object(
            snapshot_commit, "stage_bundle", side_effect=ValueError("bad bundle input")
        ):
            res = self.reconcile(self.committer())

        self.assertTrue(res["ok"])
        outcome = res[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(outcome["status"], "DEFERRED")
        self.assertEqual(outcome["reason"], "ValueError")
        self.assertIn("bad bundle input", outcome["detail"])
        self.assertFalse(self.pointer.exists())
        self.assertEqual(self.adapter.read_head()["generation"], "G0")

    def test_ledger_discovery_error_is_deferred(self):
        broken = mock.Mock()
        broken.read_all.side_effect = OSError("ledger is gone")

        outcome = commit_cycle_snapshot(
            self.committer(),
            state_dir=self.state_dir,
            ledger=broken,
            slot_id="reconcile-1",
            release=RELEASE,
        )

        self.assertEqual(outcome["status"], "DEFERRED")
        self.assertEqual(outcome["reason"], "OSError")
        self.assertIn("ledger is gone", outcome["detail"])
        self.assertFalse(self.pointer.exists())

    def test_unreadable_artifact_is_deferred_without_partial_stage(self):
        # _put TOCTOU: a file that is gone by the time it is read must not escape.
        (self.state_dir / "reconcile_receipt.json").write_text("{}", encoding="utf-8")
        real_read = Path.read_bytes

        def racing_read(path_self):
            if path_self.name == "reconcile_receipt.json":
                raise FileNotFoundError(path_self)
            return real_read(path_self)

        with mock.patch.object(Path, "read_bytes", racing_read):
            res = self.reconcile(self.committer())

        self.assertTrue(res["ok"])
        self.assertEqual(res[SNAPSHOT_COMMIT_RESULT]["status"], "DEFERRED")
        self.assertEqual(res[SNAPSHOT_COMMIT_RESULT]["reason"], "FileNotFoundError")
        self.assertFalse(self.bundles.exists(), "no partially staged bundle leaks")
        self.assertFalse(self.pointer.exists())


class SingleLedgerReadTests(WiringFixture):
    """P3-5: generation seq and the chain come from one ledger snapshot read."""

    def test_head_and_chain_come_from_one_ledger_read(self):
        (self.state_dir / "reconcile_receipt.json").write_text("{}", encoding="utf-8")
        # Advance the ledger so the witness can append a fresh checkpoint.
        self.ledger.append(
            slot_id="advance", job_type="stage1", event_type="TEST", payload={},
            ts_utc="2026-12-10T08:10:00Z",
        )
        reads = []
        real_read_all = self.ledger.read_all

        def counting_read_all():
            reads.append(True)
            return real_read_all()

        # head() would be a second ledger read; it must not be used at all.
        with mock.patch.object(self.ledger, "head", side_effect=AssertionError("second read")), \
                mock.patch.object(self.ledger, "read_all", counting_read_all):
            outcome = commit_cycle_snapshot(
                self.committer(),
                state_dir=self.state_dir,
                ledger=self.ledger,
                slot_id="reconcile-1",
                release=RELEASE,
            )

        self.assertEqual(outcome["status"], "COMMITTED", outcome)
        self.assertEqual(len(reads), 1, "exactly one ledger read")
        self.assertEqual(outcome["generation"], f"reconcile-1-h{len(real_read_all()) - 1}")


class PromotionFrozenCheckTests(WiringFixture):
    """P3-1: the marker check is fail-closed on stat errors but not on absence."""

    def test_absent_marker_is_not_frozen(self):
        self.assertFalse(snapshot_commit.promotion_frozen(None))
        self.assertFalse(snapshot_commit.promotion_frozen(self.state_dir / "no-marker.json"))

    def test_empty_or_corrupt_marker_still_freezes(self):
        marker = self.state_dir / "promotion_freeze.json"
        for content in ("", "{not-json", '{"unexpected": true}'):
            with self.subTest(content=content):
                marker.write_text(content, encoding="utf-8")
                self.assertTrue(snapshot_commit.promotion_frozen(marker))
        marker.unlink()

    def test_stat_permission_error_is_frozen(self):
        marker = self.state_dir / "promotion_freeze.json"
        with mock.patch("os.stat", side_effect=PermissionError("denied")):
            self.assertTrue(snapshot_commit.promotion_frozen(marker))

    def test_unsearchable_parent_directory_is_frozen(self):
        private = self.state_dir / "private"
        private.mkdir()
        marker = private / "promotion_freeze.json"
        marker.write_text("{}", encoding="utf-8")
        private.chmod(0o000)
        self.addCleanup(private.chmod, 0o700)
        self.assertTrue(snapshot_commit.promotion_frozen(marker))

    def test_freeze_marker_defaults_to_pointer_parent(self):
        # MS-2.5b P3-1 carry: omitting the marker must not silently disable the freeze.
        committer = self.committer()
        self.assertEqual(
            committer.freeze_marker, self.pointer.parent / "promotion_freeze.json"
        )

    def test_default_freeze_marker_blocks_commit(self):
        committer = self.committer()
        freeze_promotion(self.pointer.parent, reason="default marker", frozen_at=NOW)

        with self.assertRaises(PromotionFrozen) as raised:
            committer.commit_generation(
                {}, generation="g-frozen", local_chain=None, release=RELEASE
            )
        self.assertIn("default marker", raised.exception.detail)
        self.assertEqual(self.adapter.read_head()["generation"], "G0")

    def test_explicit_freeze_marker_overrides_the_default(self):
        other = self.base / "elsewhere" / "freeze.json"
        self.assertEqual(self.committer(freeze_marker=other).freeze_marker, other)


class ExclusionTests(WiringFixture):
    def test_gate_report_and_ack_artifacts_never_enter_the_root(self):
        # The cycle's outputs include a derived gate report; an ack is injected too.
        (self.state_dir / "g1_gate_report.json").write_text('{"status":"PASS"}', encoding="utf-8")
        (self.state_dir / "witness_ack.json").write_text('{"seq":1}', encoding="utf-8")
        res = self.reconcile(self.committer())

        outcome = res[SNAPSHOT_COMMIT_RESULT]
        self.assertEqual(outcome["status"], "COMMITTED")
        for excluded in EXCLUDED_ARTIFACT_NAMES:
            self.assertNotIn(excluded, outcome["artifacts"])
        staged = self.bundles / outcome["generation"]
        self.assertFalse((staged / "g1_gate_report.json").exists())
        self.assertFalse((staged / "witness_ack.json").exists())

        # Non-vacuity: the excluded names are in the collectable source, and adding
        # them as inputs cannot change the root (snapshot_commit drops them).
        clean = collect_cycle_artifacts(self.state_dir)
        with_excluded = dict(clean)
        with_excluded["g1_gate_report.json"] = b"junk"
        with_excluded["witness_ack.json"] = b"junk"
        base = snapshot_commit.stage_bundle(
            clean, bundles_dir=self.base / "control", generation="gen"
        )
        noisy = snapshot_commit.stage_bundle(
            with_excluded, bundles_dir=self.base / "control-noisy", generation="gen"
        )
        self.assertEqual(noisy.bundle_root, base.bundle_root)
        self.assertNotIn("g1_gate_report.json", [name for name, _ in noisy.artifacts])


class ArtifactSetTests(WiringFixture):
    def test_artifacts_are_only_what_exists(self):
        artifacts = collect_cycle_artifacts(self.state_dir, census_generation="missing-gen")
        self.assertEqual(artifacts, {})

        (self.state_dir / "reconcile_receipt.json").write_text("{}", encoding="utf-8")
        artifacts = collect_cycle_artifacts(self.state_dir, census_generation="missing-gen")
        self.assertEqual(sorted(artifacts), ["receipts/reconcile_receipt.json"])

    def test_manifest_generation_file_is_included_when_present(self):
        (self.state_dir / "manifests").mkdir()
        (self.state_dir / "manifests" / "gen-x.json").write_text("{}", encoding="utf-8")
        artifacts = collect_cycle_artifacts(self.state_dir, census_generation="gen-x")
        self.assertEqual(sorted(artifacts), ["manifests/gen-x.json"])


if __name__ == "__main__":
    unittest.main()
