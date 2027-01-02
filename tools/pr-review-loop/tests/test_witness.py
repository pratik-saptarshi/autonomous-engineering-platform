"""MS-2.3a / F-07: offline witness client against a fake checkpoint adapter.

The fake adapter models only the D-02 protocol surface: read the protected head,
append under compare-and-set (the new record's parent must be the head just read),
and read back. No network, credentials or live custody is involved.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pr_review_loop.canonical import atomic_write_json, sha256_canonical
from pr_review_loop.storage import GENESIS_PREV_HASH, Ledger
from pr_review_loop.witness import (
    CheckpointConflict,
    CheckpointUnavailable,
    WitnessHold,
    append_checkpoint,
    check_witness,
    checkpoint_hash,
    enroll,
    verify_head,
)


class FakeCheckpointAdapter:
    """In-memory append-only checkpoint remote exercising the witness protocol."""

    def __init__(self) -> None:
        self.records: list[dict] = []
        self.unavailable = False
        self.ack_override: dict | None = None
        self.read_head_override: dict | None = None
        self.before_append = None

    def read_head(self) -> dict | None:
        if self.unavailable:
            raise CheckpointUnavailable("checkpoint backend is unreachable")
        if self.read_head_override is not None:
            return dict(self.read_head_override)
        return dict(self.records[-1]) if self.records else None

    def append(self, record: dict, *, parent: str) -> dict:
        if self.unavailable:
            raise CheckpointUnavailable("checkpoint backend is unreachable")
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
        return dict(self.ack_override) if self.ack_override is not None else dict(stored)


class DivergingReadbackAdapter(FakeCheckpointAdapter):
    """Appends normally but reports a different head on the next read-back."""

    def __init__(self) -> None:
        super().__init__()
        self.diverge_next_append = False

    def append(self, record: dict, *, parent: str) -> dict:
        ack = super().append(record, parent=parent)
        if self.diverge_next_append:
            self.diverge_next_append = False
            self.read_head_override = dict(ack, ts_utc="2026-12-12T09:30:00Z")
        return ack


def _ledger(state_dir: Path, entries: int = 0, *, slot: str = "slot-0") -> Ledger:
    ledger = Ledger(state_dir)
    ledger.init_genesis(slot, ts_utc="2026-12-12T00:00:00Z")
    for seq in range(1, entries + 1):
        ledger.append(
            slot_id=f"slot-{seq}",
            job_type="stage0",
            event_type="TEST",
            payload={"seq": seq},
            ts_utc=f"2026-12-12T0{seq}:00:00Z",
        )
    return ledger


def _fields(**over) -> dict:
    fields = {
        "release": "v2.3-m2",
        "generation": "gen-witness-1",
        "bundle_root": "b" * 64,
        "ts_utc": "2026-12-12T06:00:00Z",
    }
    fields.update(over)
    return fields


def _append_fields(**over) -> dict:
    """Fields for append_checkpoint; ts_utc is derived from the ledger head."""
    fields = _fields(**over)
    fields.pop("ts_utc")
    return fields


def _enroll(adapter: FakeCheckpointAdapter, ledger: Ledger, **over) -> dict:
    return enroll(
        adapter,
        local_chain=ledger.read_all(),
        owner_attested=True,
        **_append_fields(**over),
    )


class WitnessProtocolTests(unittest.TestCase):
    def test_happy_append_readback_equals_appended_head(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T02:00:00Z",
            )

            appended = append_checkpoint(
                adapter, local_chain=ledger.read_all(), **_append_fields()
            )

            head = ledger.head()
            self.assertEqual(appended["seq"], head["seq"])
            self.assertEqual(appended["entry_hash"], head["entry_hash"])
            self.assertEqual(adapter.read_head(), appended)
            self.assertEqual(appended["prev_hash"], checkpoint_hash(adapter.records[0]))

    def test_truncated_local_ledger_with_rewritten_mirrors_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ledger = _ledger(state, entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            for seq in (2, 3):
                ledger.append(
                    slot_id=f"slot-{seq}",
                    job_type="stage0",
                    event_type="TEST",
                    payload={"seq": seq},
                    ts_utc=f"2026-12-12T0{seq}:00:00Z",
                )
                append_checkpoint(
                    adapter, local_chain=ledger.read_all(), **_append_fields()
                )

            lines = ledger.ledger_path.read_text(encoding="utf-8").splitlines()
            ledger.ledger_path.write_text("\n".join(lines[:2]) + "\n", encoding="utf-8")
            truncated_head = ledger.read_all()[-1]
            atomic_write_json(state / "witness_head.json", truncated_head)
            atomic_write_json(state / "tracker_witness.json", truncated_head)

            with self.assertRaises(WitnessHold) as ctx:
                check_witness(adapter, truncated_head)

            self.assertEqual(ctx.exception.reason, "truncation")
            self.assertEqual(adapter.read_head()["seq"], 3)

    def test_stale_acknowledgement_holds_without_pointer_advance(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ledger = _ledger(state, entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            pointer = state / "checkpoint_pointer.json"
            enrolled_head = adapter.read_head()
            atomic_write_json(pointer, enrolled_head)
            pointer_before = pointer.read_bytes()
            adapter.ack_override = dict(enrolled_head)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T02:00:00Z",
            )

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter,
                    local_chain=ledger.read_all(),
                    pointer_path=pointer,
                    **_append_fields(),
                )

            self.assertEqual(ctx.exception.reason, "stale_acknowledgement")
            self.assertEqual(pointer.read_bytes(), pointer_before)
            self.assertEqual(adapter.read_head()["seq"], 2)

    def test_retry_after_lost_acknowledgement_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T02:00:00Z",
            )

            first = append_checkpoint(
                adapter, local_chain=ledger.read_all(), **_append_fields()
            )
            count = len(adapter.records)
            second = append_checkpoint(
                adapter, local_chain=ledger.read_all(), **_append_fields()
            )

            self.assertEqual(second, first)
            self.assertEqual(len(adapter.records), count)
            self.assertEqual(
                sum(1 for row in adapter.records if row["seq"] == first["seq"]), 1
            )

    def test_same_seq_different_entry_hash_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger_a = _ledger(Path(tmp) / "a", entries=1, slot="slot-a")
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger_a)
            remote_head = adapter.read_head()
            ledger_b = _ledger(Path(tmp) / "b", entries=1, slot="slot-b")
            self.assertNotEqual(ledger_b.head()["entry_hash"], remote_head["entry_hash"])

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter, local_chain=ledger_b.read_all(), **_append_fields()
                )

            self.assertEqual(ctx.exception.reason, "duplicate_seq_conflict")
            self.assertEqual(adapter.read_head(), remote_head)

    def test_missing_or_regressed_prior_checkpoint_cannot_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ledger = _ledger(state, entries=3)

            with self.subTest("missing prior checkpoint"):
                adapter = FakeCheckpointAdapter()
                with self.assertRaises(WitnessHold) as ctx:
                    append_checkpoint(
                        adapter, local_chain=ledger.read_all(), **_append_fields()
                    )
                self.assertEqual(ctx.exception.reason, "missing_prior_checkpoint")

            with self.subTest("regressed prior checkpoint"):
                adapter = FakeCheckpointAdapter()
                _enroll(adapter, _ledger(state / "old", entries=0, slot="slot-old"))
                with self.assertRaises(WitnessHold) as ctx:
                    append_checkpoint(
                        adapter, local_chain=ledger.read_all(), **_append_fields()
                    )
                self.assertEqual(ctx.exception.reason, "regression")

            with self.subTest("enrollment refuses an existing checkpoint"):
                adapter = FakeCheckpointAdapter()
                _enroll(adapter, _ledger(state / "prefix", entries=2, slot="slot-prefix"))
                with self.assertRaises(WitnessHold) as ctx:
                    _enroll(adapter, ledger)
                self.assertEqual(ctx.exception.reason, "already_enrolled")

            with self.subTest("prefix containment is not exact head equality"):
                adapter = FakeCheckpointAdapter()
                _enroll(adapter, _ledger(state / "exact", entries=2, slot="slot-exact"))
                with self.assertRaises(WitnessHold) as ctx:
                    verify_head(ledger.head(), adapter.read_head())
                self.assertEqual(ctx.exception.reason, "regression")

    def test_unavailable_custody_holds_without_local_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ledger = _ledger(state, entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            atomic_write_json(state / "witness_head.json", ledger.head())
            pointer = state / "checkpoint_pointer.json"
            adapter.unavailable = True

            with self.assertRaises(WitnessHold) as ctx:
                check_witness(adapter, ledger.head())
            self.assertEqual(ctx.exception.reason, "unavailable_custody")

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter,
                    local_chain=ledger.read_all(),
                    pointer_path=pointer,
                    **_append_fields(),
                )
            self.assertEqual(ctx.exception.reason, "unavailable_custody")
            self.assertFalse(pointer.exists())

    def test_raced_append_is_rejected_without_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ledger = _ledger(state, entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T02:00:00Z",
            )
            pointer = state / "checkpoint_pointer.json"

            def _race(remote: FakeCheckpointAdapter) -> None:
                head = remote.read_head()
                parent = checkpoint_hash(head)
                remote.append(
                    {
                        "seq": head["seq"] + 1,
                        "entry_hash": "c" * 64,
                        "ts_utc": "2026-12-12T07:00:00Z",
                        "release": "v2.3-m2",
                        "generation": "racing-writer",
                        "bundle_root": "d" * 64,
                        "prev_hash": parent,
                    },
                    parent=parent,
                )

            adapter.before_append = _race
            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter,
                    local_chain=ledger.read_all(),
                    pointer_path=pointer,
                    **_append_fields(),
                )

            self.assertEqual(ctx.exception.reason, "cas_conflict")
            self.assertEqual(adapter.read_head()["generation"], "racing-writer")
            self.assertFalse(pointer.exists())

    # --- MS-2.3a review findings: negative tests and chain validation ---

    def test_readback_divergence_holds_without_pointer_advance(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ledger = _ledger(state, entries=1)
            adapter = DivergingReadbackAdapter()
            _enroll(adapter, ledger)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T02:00:00Z",
            )
            pointer = state / "checkpoint_pointer.json"
            adapter.diverge_next_append = True

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter,
                    local_chain=ledger.read_all(),
                    pointer_path=pointer,
                    **_append_fields(),
                )

            self.assertEqual(ctx.exception.reason, "readback_mismatch")
            self.assertFalse(pointer.exists())
            self.assertEqual(adapter.read_head()["seq"], 2)

    def test_witness_at_parent_with_different_local_hash_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ledger_a = _ledger(base / "a", entries=1, slot="slot-a")
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger_a)
            remote_head = adapter.read_head()
            ledger_b = _ledger(base / "b", entries=2, slot="slot-b")
            self.assertNotEqual(
                ledger_b.read_all()[1]["entry_hash"], remote_head["entry_hash"]
            )

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter, local_chain=ledger_b.read_all(), **_append_fields()
                )

            self.assertEqual(ctx.exception.reason, "prior_checkpoint_mismatch")
            self.assertEqual(adapter.read_head(), remote_head)

    def test_check_witness_same_seq_different_hash_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ledger_a = _ledger(base / "a", entries=1, slot="slot-a")
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger_a)
            ledger_b = _ledger(base / "b", entries=1, slot="slot-b")
            self.assertNotEqual(
                ledger_b.head()["entry_hash"], adapter.read_head()["entry_hash"]
            )

            with self.assertRaises(WitnessHold) as ctx:
                check_witness(adapter, ledger_b.head())

            self.assertEqual(ctx.exception.reason, "duplicate_seq_conflict")

    def test_retry_with_changed_metadata_holds_without_second_checkpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            ledger = _ledger(state, entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T02:00:00Z",
            )
            first = append_checkpoint(
                adapter, local_chain=ledger.read_all(), **_append_fields()
            )
            count = len(adapter.records)
            pointer = state / "checkpoint_pointer.json"

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter,
                    local_chain=ledger.read_all(),
                    pointer_path=pointer,
                    **_append_fields(release="v9.9-other", bundle_root="e" * 64),
                )

            self.assertEqual(ctx.exception.reason, "checkpoint_conflict")
            self.assertEqual(len(adapter.records), count)
            self.assertEqual(
                sum(1 for row in adapter.records if row["seq"] == first["seq"]), 1
            )
            self.assertFalse(pointer.exists())

    def test_tampered_local_chain_is_not_attested(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=2)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            original = ledger.read_all()

            with self.subTest("payload edited without recomputing the hash"):
                tampered = [dict(row) for row in original]
                tampered[-1]["payload"] = {"seq": "tampered"}
                before = len(adapter.records)
                with self.assertRaises(WitnessHold) as ctx:
                    append_checkpoint(
                        adapter, local_chain=tampered, **_append_fields()
                    )
                self.assertEqual(ctx.exception.reason, "malformed_chain")
                self.assertEqual(len(adapter.records), before)

            with self.subTest("prev_hash relinked without a matching parent"):
                relinked = [dict(row) for row in original]
                relinked[-1]["prev_hash"] = "f" * 64
                relinked[-1]["entry_hash"] = sha256_canonical(
                    {k: v for k, v in relinked[-1].items() if k != "entry_hash"}
                )
                with self.assertRaises(WitnessHold) as ctx:
                    append_checkpoint(
                        adapter, local_chain=relinked, **_append_fields()
                    )
                self.assertEqual(ctx.exception.reason, "malformed_chain")

            with self.subTest("seq gap"):
                with self.assertRaises(WitnessHold) as ctx:
                    append_checkpoint(
                        adapter,
                        local_chain=[original[0], original[2]],
                        **_append_fields(),
                    )
                self.assertEqual(ctx.exception.reason, "malformed_chain")

            with self.subTest("renumbered entry with a recomputed hash"):
                renumbered = [dict(row) for row in original]
                renumbered[-1]["seq"] = 5
                renumbered[-1]["entry_hash"] = sha256_canonical(
                    {k: v for k, v in renumbered[-1].items() if k != "entry_hash"}
                )
                with self.assertRaises(WitnessHold) as ctx:
                    append_checkpoint(
                        adapter, local_chain=renumbered, **_append_fields()
                    )
                self.assertEqual(ctx.exception.reason, "malformed_chain")

            with self.subTest("enrollment attests only a valid chain"):
                with self.assertRaises(WitnessHold) as ctx:
                    enroll(
                        adapter,
                        local_chain=tampered,
                        owner_attested=True,
                        **_append_fields(),
                    )
                self.assertEqual(ctx.exception.reason, "malformed_chain")

    def test_empty_or_gapped_chain_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            adapter = FakeCheckpointAdapter()
            for label, chain in (("empty", []), ("absent", None)):
                with self.subTest(label):
                    with self.assertRaises(WitnessHold) as ctx:
                        append_checkpoint(
                            adapter, local_chain=chain, **_append_fields()
                        )
                    self.assertEqual(ctx.exception.reason, "missing_prior_checkpoint")

            entries = _ledger(Path(tmp), entries=2).read_all()
            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter, local_chain=[entries[0], entries[2]], **_append_fields()
                )
            self.assertEqual(ctx.exception.reason, "malformed_chain")

    def test_append_checkpoint_uses_ledger_head_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T05:06:07Z",
            )
            head = ledger.head()

            appended = append_checkpoint(
                adapter, local_chain=ledger.read_all(), **_append_fields()
            )

            self.assertEqual(appended["ts_utc"], head["ts_utc"])
            self.assertEqual(adapter.read_head()["ts_utc"], head["ts_utc"])

    def test_append_checkpoint_rejects_timestamp_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=1)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, ledger)
            ledger.append(
                slot_id="slot-2",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": 2},
                ts_utc="2026-12-12T05:06:07Z",
            )
            records_before = list(adapter.records)

            with self.assertRaises(TypeError):
                append_checkpoint(
                    adapter,
                    local_chain=ledger.read_all(),
                    ts_utc="2026-12-12T09:00:00Z",
                    **_append_fields(),
                )

            self.assertEqual(adapter.records, records_before)

    # --- MS-2.3a Round-2 review: enroll timestamp and survivor-killing tests ---

    def test_enroll_attests_head_timestamp(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=1)
            adapter = FakeCheckpointAdapter()

            attested = _enroll(adapter, ledger)

            self.assertEqual(attested["ts_utc"], ledger.head()["ts_utc"])
            self.assertEqual(adapter.read_head()["ts_utc"], ledger.head()["ts_utc"])

    def test_enroll_malformed_head_timestamp_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=0)
            ledger.append(
                slot_id="slot-bad-ts",
                job_type="stage0",
                event_type="TEST",
                payload={},
                ts_utc="not-a-timestamp",
            )
            adapter = FakeCheckpointAdapter()

            with self.assertRaises(WitnessHold) as ctx:
                enroll(
                    adapter,
                    local_chain=ledger.read_all(),
                    owner_attested=True,
                    **_append_fields(),
                )

            self.assertEqual(ctx.exception.reason, "malformed_chain")
            self.assertEqual(adapter.records, [])

    def test_enroll_rejects_timestamp_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=1)
            adapter = FakeCheckpointAdapter()

            with self.assertRaises(TypeError):
                enroll(
                    adapter,
                    local_chain=ledger.read_all(),
                    owner_attested=True,
                    ts_utc="2030-01-01T00:00:00Z",
                    **_append_fields(),
                )

            self.assertEqual(adapter.records, [])

    def test_append_witness_ahead_of_local_is_truncation(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            adapter = FakeCheckpointAdapter()
            _enroll(adapter, _ledger(state / "long", entries=2, slot="slot-long"))
            ledger_short = _ledger(state / "short", entries=1, slot="slot-short")

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter, local_chain=ledger_short.read_all(), **_append_fields()
                )

            self.assertEqual(ctx.exception.reason, "truncation")

    def test_genesis_prev_hash_tamper_is_malformed_chain(self):
        # entries=0 isolates the genesis record itself; entries=1 also
        # exercises the successor-link check. Both must hold.
        for entries, label in ((0, "genesis only"), (1, "with successor")):
            with self.subTest(case=label), tempfile.TemporaryDirectory() as tmp:
                tampered = _ledger(Path(tmp), entries=entries).read_all()
                tampered[0]["prev_hash"] = "f" * 64
                tampered[0]["entry_hash"] = sha256_canonical(
                    {k: v for k, v in tampered[0].items() if k != "entry_hash"}
                )
                adapter = FakeCheckpointAdapter()

                with self.assertRaises(WitnessHold) as ctx:
                    append_checkpoint(
                        adapter, local_chain=tampered, **_append_fields()
                    )

                self.assertEqual(ctx.exception.reason, "malformed_chain")
                self.assertEqual(adapter.records, [])

    def test_append_malformed_head_timestamp_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger = _ledger(Path(tmp), entries=0)
            ledger.append(
                slot_id="slot-bad-ts",
                job_type="stage0",
                event_type="TEST",
                payload={},
                ts_utc="not-a-timestamp",
            )
            adapter = FakeCheckpointAdapter()

            with self.assertRaises(WitnessHold) as ctx:
                append_checkpoint(
                    adapter, local_chain=ledger.read_all(), **_append_fields()
                )

            self.assertEqual(ctx.exception.reason, "malformed_chain")
            self.assertEqual(adapter.records, [])

    def test_enroll_none_chain_is_missing_prior_checkpoint(self):
        adapter = FakeCheckpointAdapter()

        with self.assertRaises(WitnessHold) as ctx:
            enroll(
                adapter,
                local_chain=None,
                owner_attested=True,
                **_append_fields(),
            )

        self.assertEqual(ctx.exception.reason, "missing_prior_checkpoint")
        self.assertEqual(adapter.records, [])


if __name__ == "__main__":
    unittest.main()
