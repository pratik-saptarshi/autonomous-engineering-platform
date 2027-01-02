"""Offline unit tests for Stage 0 infrastructure (Plan v2.2)."""

from __future__ import annotations

import fcntl
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
from uuid import UUID, uuid4
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pr_review_loop.census import (
    enumerate_admin_repos,
    reconcile_independent_total,
    run_fleet_pr_census,
)
from pr_review_loop.gate_inventory import collect_and_save_gate_inventory
from pr_review_loop.github_client import ETagCache, GitHubClient
from pr_review_loop.github_wrapper import (
    BOT_IDENTITY,
    ForbiddenActionError,
    MergeGateViolationError,
    PublicationWrapper,
    enforce_external_oracle,
)
from pr_review_loop.stage1 import run_reconcile_job, run_validate_job
from pr_review_loop.storage import (
    GENESIS_PREV_HASH,
    Ledger,
    PostingIntents,
    PRLock,
    PRLockBusyError,
    StaleFencingTokenError,
    StateIndex,
    StateValidationError,
    default_pr_record,
    pr_key,
    reap_expired_lease,
)
from pr_review_loop.tracker import (
    generate_tracker_artifacts,
    read_xlsx_sheets,
    read_xlsx_witness,
    write_xlsx,
)
from verify_ledger import main as verify_ledger_main, verify_chain
from verify_stage0_g0 import check_g0


class LedgerTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.ledger = Ledger(self.state_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_genesis_chain_tamper_gap_and_truncation_detection(self) -> None:
        g = self.ledger.init_genesis("slot-0", payload={"stage": 0})
        self.assertEqual(g["seq"], 0)
        self.assertEqual(g["prev_hash"], GENESIS_PREV_HASH)
        # Idempotent re-init returns latest record without duplicating line 0.
        g_again = self.ledger.init_genesis("slot-0", payload={"stage": 0})
        self.assertEqual(g_again["entry_hash"], g["entry_hash"])
        self.assertEqual(len(self.ledger.read_all()), 1)

        r1 = self.ledger.append(
            slot_id="slot-1",
            job_type="census",
            event_type="CENSUS_COMPLETED",
            payload={"open": 42},
        )
        r2 = self.ledger.append(
            slot_id="slot-2",
            job_type="stage0",
            event_type="STAGE0_RECONCILIATION",
            payload={"match": True},
        )
        self.assertEqual(r1["seq"], 1)
        self.assertEqual(r2["seq"], 2)
        self.assertEqual(r2["prev_hash"], r1["entry_hash"])

        witness = self.ledger.write_witness()
        self.assertEqual(witness["seq"], 2)
        self.assertEqual(witness["entry_hash"], r2["entry_hash"])

        res = verify_chain(self.ledger.ledger_path, witness=witness)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["count"], 3)

        # Single-byte payload tamper breaks entry_hash check.
        lines = self.ledger.ledger_path.read_text(encoding="utf-8").splitlines()
        tampered = json.loads(lines[1])
        tampered["payload"]["open"] = 43
        tampered_lines = [lines[0], json.dumps(tampered, separators=(",", ":")), lines[2]]
        tampered_path = self.state_dir / "tampered.jsonl"
        tampered_path.write_text("\n".join(tampered_lines) + "\n", encoding="utf-8")
        res_tamper = verify_chain(tampered_path)
        self.assertFalse(res_tamper["ok"])
        self.assertTrue(any("entry_hash mismatch" in e for e in res_tamper["errors"]))

        # Sequence gap detection.
        gap_rec = dict(json.loads(lines[1]), seq=5)
        gap_path = self.state_dir / "gap.jsonl"
        gap_path.write_text(
            lines[0] + "\n" + json.dumps(gap_rec, separators=(",", ":")) + "\n",
            encoding="utf-8",
        )
        res_gap = verify_chain(gap_path)
        self.assertFalse(res_gap["ok"])
        self.assertTrue(any("seq=5, expected 1" in e for e in res_gap["errors"]))

        # Tail truncation detected via external witness.
        trunc_path = self.state_dir / "trunc.jsonl"
        trunc_path.write_text(lines[0] + "\n" + lines[1] + "\n", encoding="utf-8")
        res_trunc = verify_chain(trunc_path, witness=witness)
        self.assertFalse(res_trunc["ok"])
        self.assertTrue(any("tail truncation detected" in e for e in res_trunc["errors"]))

        # History rewrite (same length, different hash at witnessed seq) detected.
        alt_dir = Path(self._tmp.name) / "alt"
        alt = Ledger(alt_dir)
        alt.init_genesis("slot-0", payload={"stage": 0})
        alt.append(slot_id="slot-1", job_type="census", event_type="CENSUS_COMPLETED", payload={"open": 99})
        alt.append(slot_id="slot-2", job_type="stage0", event_type="STAGE0_RECONCILIATION", payload={"match": True})
        res_rewrite = verify_chain(alt.ledger_path, witness=witness)
        self.assertFalse(res_rewrite["ok"])
        self.assertTrue(any("witness mismatch" in e for e in res_rewrite["errors"]))

        # Permissions check: state_dir is 0o700.
        mode = stat.S_IMODE(self.state_dir.stat().st_mode)
        self.assertEqual(mode, 0o700)


class ConcurrencyAndStateTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.ledger = Ledger(self.state_dir)
        self.ledger.init_genesis("slot-init")
        self.state = StateIndex(self.state_dir)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_pr_lock_cross_process_flock_and_fencing_token(self) -> None:
        repo = "Cognilogical/NeuroStrata"
        pr_num = 539
        key = pr_key(repo, pr_num)
        self.state.upsert_pr(key, default_pr_record(repo=repo, pr_number=pr_num, head_sha="aaa111"))

        ready_file = Path(self._tmp.name) / "holder.ready"
        holder_code = (
            "import fcntl, os, sys, time; "
            "from pathlib import Path; "
            "lp = Path(sys.argv[1]); rf = Path(sys.argv[2]); "
            "lp.parent.mkdir(parents=True, exist_ok=True); "
            "fd = os.open(str(lp), os.O_CREAT | os.O_RDWR, 0o600); "
            "fcntl.flock(fd, fcntl.LOCK_EX); "
            "rf.write_text('locked', encoding='utf-8'); "
            "sys.stdin.read()"
        )
        lock = PRLock(self.state_dir, repo, pr_num)
        proc = subprocess.Popen([sys.executable, "-c", holder_code, str(lock.lock_path), str(ready_file)], stdin=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 5.0
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready_file.exists(), "child lock holder did not signal readiness")

            # Non-blocking publish lock must reject immediately while child holds LOCK_EX.
            with self.assertRaises(PRLockBusyError):
                lock.acquire(
                    job_type="publish",
                    slot_id="slot-pub",
                    fencing_token=1,
                    lease_holder="pub",
                    non_blocking=True,
                )
        finally:
            proc.stdin.close()
            proc.wait(timeout=5)

        # Kernel releases flock upon child exit -> non-blocking acquire now succeeds.
        with lock.hold(
            job_type="publish",
            slot_id="slot-pub",
            fencing_token=1,
            lease_holder="pub",
            non_blocking=True,
        ):
            self.assertIsNone(lock.read_metadata())

        # Fencing token monotonic guard rejects stale writer.
        self.state.update_pr(key, {"fencing_token": 2}, expected_fencing_token=0)
        with self.assertRaises(StaleFencingTokenError):
            self.state.update_pr(key, {"loop_state": "STALE"}, expected_fencing_token=1)

    def test_posting_intents_cross_slot_dedupe_and_recovery(self) -> None:
        intents = PostingIntents(self.state_dir)
        repo = "Cognilogical/NeuroStrata"
        intents.record(
            "intent",
            slot_id="pub-0330",
            repo=repo,
            pr_number=539,
            head_sha="deadbeef",
            finding_id="F-539-deadbeef-1",
        )
        self.assertTrue(
            intents.is_duplicate_or_in_flight(repo, 539, "deadbeef", "F-539-deadbeef-1")
        )
        self.assertEqual(len(intents.pending_intents()), 1)

        intents.record(
            "confirm",
            slot_id="pub-0330",
            repo=repo,
            pr_number=539,
            head_sha="deadbeef",
            finding_id="F-539-deadbeef-1",
            meta={"comment_id": 999},
        )
        self.assertEqual(len(intents.pending_intents()), 0)
        # Distinct slot seeing same key stays deduplicated.
        self.assertTrue(
            intents.is_duplicate_or_in_flight(repo, 539, "deadbeef", "F-539-deadbeef-1")
        )

        # Aborted intent permits later retry.
        intents.record(
            "intent",
            slot_id="pub-0330",
            repo=repo,
            pr_number=540,
            head_sha="cafebabe",
            finding_id="F-540-cafebabe-1",
        )
        intents.record(
            "aborted",
            slot_id="pub-0330",
            repo=repo,
            pr_number=540,
            head_sha="cafebabe",
            finding_id="F-540-cafebabe-1",
        )
        self.assertFalse(
            intents.is_duplicate_or_in_flight(repo, 540, "cafebabe", "F-540-cafebabe-1")
        )

    def test_state_machine_admissibility_priority_repins_and_exits(self) -> None:
        repo = "Cognilogical/NeuroStrata"
        # "DISPUTED" cannot be a loop state (§4.0 / §8).
        bad = default_pr_record(repo=repo, pr_number=1, head_sha="h1")
        bad["loop_state"] = "DISPUTED"
        with self.assertRaises(StateValidationError):
            self.state.upsert_pr(pr_key(repo, 1), bad)

        # Non-admissible states excluded; disputed_flag orthogonal and still admissible!
        for num, lstate, extra in [
            (10, "AWAITING_AUTHOR", {}),
            (11, "AWAITING_OWNER", {"attempt_count": 2}),
            (12, "QUARANTINED", {}),
            (13, "QUEUED", {"queued_at": "2026-12-01T00:00:00Z"}),
            (14, "QUEUED", {"verdict": "DO NOT MERGE", "queued_at": "2026-12-05T00:00:00Z"}),
            (15, "QUEUED", {"auto_merge_armed": True, "failing_checks": True, "queued_at": "2026-12-06T00:00:00Z"}),
            (16, "QUEUED", {"case_watch": True, "disputed_flag": True, "queued_at": "2026-12-07T00:00:00Z"}),
        ]:
            rec = default_pr_record(repo=repo, pr_number=num, head_sha=f"h{num}", **({} if "queued_at" not in extra else {}))
            rec["loop_state"] = lstate
            rec.update(extra)
            self.state.upsert_pr(pr_key(repo, num), rec)

        selected = self.state.select_admissible_queue()
        # Global cap is 2 in-flight; risk priority: case_watch (16) then armed-with-failing (15).
        self.assertEqual([r["pr_number"] for r in selected], [16, 15])

        # With higher limit, verify priority order: 16 (case_watch), 15 (auto-merge danger), 14 (DO NOT MERGE), 13 (oldest queued); 10/11/12 excluded.
        selected_all = self.state.select_admissible_queue(limit=10)
        self.assertEqual([r["pr_number"] for r in selected_all], [16, 15, 14, 13])

        # One PR moves IN REVIEW -> only 1 global slot remains free under cap=2.
        self.state.update_pr(pr_key(repo, 16), {"loop_state": "IN REVIEW"})
        self.assertEqual([r["pr_number"] for r in self.state.select_admissible_queue()], [15])

        # Case-watch promotion clears AWAITING_AUTHOR / AWAITING_OWNER and resets attempt_count=0.
        p10 = self.state.promote_case_watch(pr_key(repo, 10), self.ledger, slot_id="slot-cw")
        self.assertEqual(p10["loop_state"], "QUEUED")
        self.assertTrue(p10["case_watch"])
        self.assertEqual(p10["attempt_count"], 0)

        # Owner unpark clears AWAITING_OWNER -> QUEUED cleanly.
        p11 = self.state.owner_unpark(
            pr_key(repo, 11),
            self.ledger,
            slot_id="slot-owner",
            event_type="OWNER_UNPARK",
        )
        self.assertEqual(p11["loop_state"], "QUEUED")
        self.assertEqual(p11["attempt_count"], 0)

        # Re-pin with same patch_id & base_tree_sha preserves clean_rounds without incrementing!
        k13 = pr_key(repo, 13)
        self.state.update_pr(
            k13,
            {
                "patch_id": "pid-abc",
                "base_tree_sha": "base-xyz",
                "clean_rounds": 1,
                "last_judged_pin": {"head_sha": "h13", "patch_id": "pid-abc", "base_tree_sha": "base-xyz"},
            },
        )
        repinned = self.state.apply_head_change(
            k13,
            new_head_sha="h13-reauthored",
            new_patch_id="pid-abc",
            new_base_tree_sha="base-xyz",
        )
        self.assertEqual(repinned["head_sha"], "h13-reauthored")
        self.assertEqual(repinned["clean_rounds"], 1)
        self.assertEqual(repinned["loop_state"], "QUEUED")

        # base_tree_sha change invalidates pin -> STALE and clean_rounds=0.
        rebased = self.state.apply_head_change(
            k13,
            new_head_sha="h13-rebased",
            new_patch_id="pid-abc",
            new_base_tree_sha="base-new",
        )
        self.assertEqual(rebased["loop_state"], "STALE")
        self.assertEqual(rebased["clean_rounds"], 0)

        # Substantive head change on AWAITING_OWNER resets attempt_count=0 & moves to QUEUED (§6.4).
        k12_owner = pr_key(repo, 12)
        self.state.update_pr(
            k12_owner,
            {
                "loop_state": "AWAITING_OWNER",
                "attempt_count": 2,
                "patch_id": "p1",
                "base_tree_sha": "b1",
            },
        )
        exited = self.state.apply_head_change(
            k12_owner,
            new_head_sha="h12-new",
            new_patch_id="p2",
            new_base_tree_sha="b1",
        )
        self.assertEqual(exited["loop_state"], "QUEUED")
        self.assertEqual(exited["attempt_count"], 0)


class WrapperAndOracleTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.ledger = Ledger(self.state_dir)
        self.ledger.init_genesis("slot-0")
        self.inventory = {
            "repos": {
                "Cognilogical/NeuroStrata": {
                    "publication_policy": {
                        "default_comment_primitive": "issue_comment",
                        "inline_threads_are_merge_gates": True,
                        "approvals_are_merge_proxy": True,
                    }
                }
            }
        }
        self.wrapper = PublicationWrapper(gate_inventory=self.inventory, ledger=self.ledger)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_graphql_writes_cannot_bypass_forbidden_actions(self) -> None:
        repo = "Cognilogical/NeuroStrata"
        add = "mutation($e: PullRequestReviewEvent) { addPullRequestReview(input: {event: $e}) { clientMutationId } }"
        forbidden = (
            {"graphql_query": "mutation { addPullRequestReview(input: {event: APPROVE}) { clientMutationId } }"},
            {"graphql_query": "mutation { submitPullRequestReview(input: {event: REQUEST_CHANGES}) { clientMutationId } }"},
            {"graphql_query": add, "payload": {"variables": {"e": "APPROVE"}}},
            {"payload": {"query": add, "variables": {"input": {"event": "request_changes"}}}},
            {"payload": {"query": "mutation { mergePullRequest(input: {}) { clientMutationId } }"}},
            {"graphql_query": "mutation { updatePullRequest(input: {state: CLOSED}) { clientMutationId } }"},
            {"graphql_query": "mutation($s: PullRequestUpdateState) { updatePullRequest(input: {state: $s}) { clientMutationId } }",
             "payload": {"variables": {"s": "OPEN"}}},
        )
        for call in forbidden:
            with self.subTest(call=call):
                with self.assertRaises(ForbiddenActionError):
                    self.wrapper.validate_write(
                        action="graphql", repo=repo, pr_number=539, thread_opt_in=True, **call
                    )
        # A comment review is still allowed.
        self.wrapper.validate_write(
            action="graphql", repo=repo, pr_number=539,
            graphql_query=add, payload={"variables": {"e": "COMMENT"}},
        )

    def test_review_submissions_with_inline_comments_need_opt_in(self) -> None:
        repo = "Cognilogical/NeuroStrata"
        comment = {"path": "a.py", "line": 1, "body": "x"}
        inline = (
            {"endpoint": f"repos/{repo}/pulls/539/reviews",
             "payload": {"event": "COMMENT", "comments": [comment]}},
            {"graphql_query": "mutation { addPullRequestReviewComment(input: {}) { clientMutationId } }"},
            {"graphql_query": "mutation { addPullRequestReview(input: {event: COMMENT, threads: []}) { clientMutationId } }"},
            {"graphql_query": "mutation($i: AddPullRequestReviewInput!) { addPullRequestReview(input: $i) { clientMutationId } }",
             "payload": {"variables": {"i": {"comments": [comment]}}}},
        )
        for call in inline:
            with self.subTest(call=call):
                with self.assertRaises(MergeGateViolationError):
                    self.wrapper.validate_write(action="review", repo=repo, pr_number=539, **call)
                self.wrapper.validate_write(
                    action="review", repo=repo, pr_number=539, thread_opt_in=True, **call
                )
        # A review with a body only creates no thread.
        self.wrapper.validate_write(
            action="review", repo=repo, pr_number=539,
            endpoint=f"repos/{repo}/pulls/539/reviews",
            payload={"event": "COMMENT", "body": "x", "comments": []},
        )

    def test_fail_closed_blocks_forbidden_actions_and_ungated_threads(self) -> None:
        repo = "Cognilogical/NeuroStrata"
        for action in ("approve", "request-changes", "merge", "close", "reopen", "auto-merge"):
            with self.assertRaises(ForbiddenActionError):
                self.wrapper.validate_write(action=action, repo=repo, pr_number=539)

        with self.assertRaises(ForbiddenActionError):
            self.wrapper.validate_write(
                action="review",
                repo=repo,
                pr_number=539,
                endpoint=f"repos/{repo}/pulls/539/reviews",
                payload={"event": "APPROVE"},
            )

        with self.assertRaises(ForbiddenActionError):
            self.wrapper.validate_write(
                action="graphql",
                repo=repo,
                graphql_query="mutation { enablePullRequestAutoMerge(input: {}) { clientMutationId } }",
            )

        # Inline thread refused without opt-in when repo enforces required_review_thread_resolution.
        with self.assertRaises(MergeGateViolationError):
            self.wrapper.validate_write(
                action="inline_review_thread",
                repo=repo,
                pr_number=539,
                thread_opt_in=False,
            )

        # Opted-in inline thread allowed; default issue_comment allowed.
        self.wrapper.validate_write(
            action="inline_review_thread",
            repo=repo,
            pr_number=539,
            thread_opt_in=True,
        )
        self.wrapper.validate_write(action="issue_comment", repo=repo, pr_number=539)

        # resolveReviewThread rejected for wrong author or unlogged retraction.
        with self.assertRaises(ForbiddenActionError):
            self.wrapper.validate_write(
                action="resolveReviewThread",
                repo=repo,
                pr_number=539,
                thread_author="some-other-user",
                retraction_finding_id="F-539-deadbeef-1",
            )
        with self.assertRaises(ForbiddenActionError):
            self.wrapper.validate_write(
                action="resolveReviewThread",
                repo=repo,
                pr_number=539,
                thread_author=BOT_IDENTITY,
                retraction_finding_id="F-539-deadbeef-1",
            )

        # After logging RETRACTION in ledger, the review bot thread resolution succeeds.
        self.ledger.append(
            slot_id="pub-1",
            job_type="publish",
            event_type="RETRACTION",
            payload={"repo": repo, "pr": 539, "finding_id": "F-539-deadbeef-1"},
        )
        self.wrapper.validate_write(
            action="resolveReviewThread",
            repo=repo,
            pr_number=539,
            thread_author=BOT_IDENTITY,
            retraction_finding_id="F-539-deadbeef-1",
        )

        # Personal account actor blocked.
        bad_actor = PublicationWrapper(
            gate_inventory=self.inventory,
            ledger=self.ledger,
            bot_actor="pratik-saptarshi",
        )
        with self.assertRaises(ForbiddenActionError):
            bad_actor.validate_write(action="issue_comment", repo=repo, pr_number=539)

    def test_external_oracle_downgrade_and_pass(self) -> None:
        state, reason = enforce_external_oracle("MERGE-READY", None)
        self.assertEqual((state, reason), ("AWAITING_OWNER", "MISSING_EXTERNAL_ORACLE"))

        state2, reason2 = enforce_external_oracle(
            "DO NOT MERGE",
            {"type": "reproducible_test", "verifier_id": "pytest", "artifact_hash": "abc", "verdict": "FAIL"},
        )
        self.assertEqual((state2, reason2), ("AWAITING_OWNER", "MISSING_EXTERNAL_ORACLE"))

        ok_verdict, ok_reason = enforce_external_oracle(
            "MERGE-READY",
            {
                "type": "reproducible_test",
                "verifier_id": "unittest-stage0",
                "artifact_hash": "sha256:1234",
                "verdict": "PASS",
            },
        )
        self.assertEqual((ok_verdict, ok_reason), ("MERGE-READY", None))


class CensusTrackerAndG0Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.ledger = Ledger(self.state_dir)
        self.ledger.init_genesis("stage0-test")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    @staticmethod
    def _http_200(body: object, *, etag: str, link: str = "") -> subprocess.CompletedProcess[str]:
        headers = [
            "HTTP/2.0 200 OK",
            f"ETag: {etag}",
        ]
        if link:
            headers.append(f"Link: {link}")
        raw = "\n".join(headers) + "\n\n" + json.dumps(body)
        return subprocess.CompletedProcess(args=[], returncode=0, stdout=raw, stderr="")

    @staticmethod
    def _http_304(etag: str) -> subprocess.CompletedProcess[str]:
        # Reproduces real `gh api -i` exit=1 on 304 Not Modified.
        raw = f"HTTP/2.0 304 Not Modified\nETag: {etag}\n"
        return subprocess.CompletedProcess(args=[], returncode=1, stdout=raw, stderr="gh: HTTP 304\n")

    def test_etag_304_pagination_vanish_rule_reconciliation_and_g0(self) -> None:
        repos_page1 = [
            {
                "full_name": "Cognilogical/NeuroStrata",
                "name": "NeuroStrata",
                "owner": {"login": "Cognilogical", "type": "Organization"},
                "default_branch": "main",
                "permissions": {"admin": True},
                "allow_auto_merge": False,
            },
            {
                "full_name": "pratik-saptarshi/demo-tool",
                "name": "demo-tool",
                "owner": {"login": "pratik-saptarshi", "type": "User"},
                "default_branch": "main",
                "permissions": {"admin": True},
                "allow_auto_merge": True,
            },
            {
                "full_name": "someone/not-admin",
                "name": "not-admin",
                "owner": {"login": "someone", "type": "User"},
                "default_branch": "main",
                "permissions": {"admin": False, "push": True},
            },
        ]
        pr_up = [
            {
                "number": 539,
                "title": "Fix bug & verify <xml> 'quotes'\x00",
                "html_url": "https://github.com/Cognilogical/NeuroStrata/pull/539",
                "user": {"login": "pratik-saptarshi"},
                "head": {"sha": "sha539"},
                "base": {"ref": "main"},
                "draft": False,
                "auto_merge": None,
                "created_at": "2026-12-08T10:00:00Z",
                "updated_at": "2026-12-09T10:00:00Z",
            }
        ]
        pr_demo_p1 = [
            {
                "number": 1,
                "title": "Demo PR 1",
                "html_url": "https://github.com/pratik-saptarshi/demo-tool/pull/1",
                "user": {"login": "pratik-saptarshi"},
                "head": {"sha": "shademo1"},
                "base": {"ref": "main"},
                "draft": False,
                "auto_merge": {"merge_method": "squash"},
                "created_at": "2026-12-08T10:00:00Z",
                "updated_at": "2026-12-09T10:00:00Z",
            }
        ]
        pr_demo_p2 = [
            {
                "number": 2,
                "title": "Demo PR 2",
                "html_url": "https://github.com/pratik-saptarshi/demo-tool/pull/2",
                "user": {"login": "pratik-saptarshi"},
                "head": {"sha": "shademo2"},
                "base": {"ref": "main"},
                "draft": True,
                "auto_merge": None,
                "created_at": "2026-12-08T11:00:00Z",
                "updated_at": "2026-12-09T11:00:00Z",
            }
        ]

        mode = {"run": 1}

        def fake_runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            endpoint = cmd[-1]
            if len(cmd) > 4 and cmd[4] == "graphql":
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout=json.dumps(
                        {
                            "data": {
                                "r0": {"pullRequests": {"totalCount": 1}},
                                "r1": {"pullRequests": {"totalCount": 2}},
                            }
                        }
                    ),
                    stderr="",
                )
            if endpoint.startswith("search/issues"):
                total = 1 if "org%3ACognilogical" in endpoint or "org:Cognilogical" in endpoint else 2
                return self._http_200(
                    {"total_count": total, "incomplete_results": False, "items": []},
                    etag='W/"search"',
                )
            if "user/repos" in endpoint:
                return self._http_200(repos_page1, etag='W/"repos-p1"')
            if "Cognilogical/NeuroStrata/pulls" in endpoint:
                if mode["run"] == 2:
                    return self._http_304('W/"up-p1"')
                if mode["run"] == 3:
                    return subprocess.CompletedProcess(
                        args=cmd,
                        returncode=75,
                        stdout="",
                        stderr="ghg: core budget denied",
                    )
                if mode["run"] == 31:
                    return subprocess.CompletedProcess(
                        args=cmd,
                        returncode=1,
                        stdout="HTTP/2.0 429 Too Many Requests\nRetry-After: 60\n\n{\"message\":\"rate limit\"}",
                        stderr="gh: API rate limit exceeded (HTTP 429)",
                    )
                if mode["run"] == 32:
                    return subprocess.CompletedProcess(
                        args=cmd,
                        returncode=1,
                        stdout="HTTP/2.0 403 Forbidden\n\n{\"message\":\"secondary rate limit\"}",
                        stderr="gh: HTTP 403",
                    )
                if mode["run"] == 4:
                    # Vanished cleanly on COMPLETE census
                    return self._http_200([], etag='W/"up-empty"')
                return self._http_200(pr_up, etag='W/"up-p1"')
            if "demo-tool/pulls" in endpoint:
                import re

                if re.search(r"(?:^|[?&])page=1(?:&|$)", endpoint):
                    if mode["run"] == 2:
                        return self._http_304('W/"demo-p1"')
                    return self._http_200(
                        pr_demo_p1,
                        etag='W/"demo-p1"',
                        link='<https://api.github.com/repositories/1/pulls?state=open&per_page=100&page=2>; rel="next"',
                    )
                if mode["run"] == 2:
                    return self._http_304('W/"demo-p2"')
                return self._http_200(pr_demo_p2, etag='W/"demo-p2"')
            raise AssertionError(f"unexpected endpoint: {cmd}")

        client = GitHubClient(runner=fake_runner)
        cache = ETagCache(self.state_dir / "etag_cache.json")
        repos, scope_meta = enumerate_admin_repos(client, cache)
        self.assertEqual([r["full_name"] for r in repos], ["Cognilogical/NeuroStrata", "pratik-saptarshi/demo-tool"])
        self.assertEqual(scope_meta["excluded_non_admin"][0]["full_name"], "someone/not-admin")
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": scope_meta, "repos": repos}),
            encoding="utf-8",
        )

        # Run 1: full 200 pass -> COMPLETE with 3 open PRs.
        out1 = run_fleet_pr_census(
            client,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="slot-r1",
            ledger=self.ledger,
            etag_cache=cache,
        )
        self.assertEqual(out1["receipt"]["status"], "COMPLETE")
        self.assertEqual(out1["receipt"]["open_pr_count"], 3)
        self.assertEqual(out1["receipt"]["pages_verified"], 3)

        # Run 2: all 3 pages return HTTP 304 (with rc=1) backed by cache -> still COMPLETE!
        mode["run"] = 2
        out2 = run_fleet_pr_census(
            client,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="slot-r2",
            ledger=self.ledger,
            etag_cache=cache,
        )
        self.assertEqual(out2["receipt"]["status"], "COMPLETE")
        self.assertEqual(out2["receipt"]["cache_hits_304"], 3)
        self.assertEqual(out2["receipt"]["open_pr_count"], 3)

        # Reconcile + gate inventory + tracker + G-0 check.
        recon = reconcile_independent_total(
            client,
            repos=repos,
            rest_counts_by_repo=out2["rest_counts_by_repo"],
            owners_fully_admin=scope_meta["owners_fully_admin"],
            owner_types=scope_meta["owner_types"],
        )
        self.assertTrue(recon["exact_match"])
        self.assertEqual(recon["rest_per_repo_sum"], 3)
        self.assertEqual(recon["graphql_independent_total"], 3)
        (self.state_dir / "stage0_reconciliation.json").write_text(
            json.dumps(recon), encoding="utf-8"
        )

        # Seed gate_inventory for both DEFAULT_DEEP_LOOP_REPOS so check_g0 can verify schema end-to-end.
        gate_inv = {
            "version": 1,
            "repos": {
                "Cognilogical/NeuroStrata": {
                    "rulesets": [{"id": 16846790}],
                    "required_status_checks": ["test (ubuntu)"],
                    "doc_and_governance_gates": [".github/workflows/gate-receipt.yml"],
                    "publication_policy": {"inline_threads_are_merge_gates": True},
                },
                "pratik-saptarshi/NeuroStrata": {
                    "rulesets": [{"id": 26915693}],
                    "required_status_checks": ["release governance"],
                    "doc_and_governance_gates": [".github/workflows/gate-receipt.yml"],
                    "publication_policy": {"inline_threads_are_merge_gates": True},
                },
            },
        }
        (self.state_dir / "gate_inventory.json").write_text(
            json.dumps(gate_inv), encoding="utf-8"
        )
        witness = self.ledger.write_witness()
        prs_map = StateIndex(self.state_dir).load()["prs"]
        generate_tracker_artifacts(
            state_dir=self.state_dir,
            repos=repos,
            prs_map=prs_map,
            gate_inventory=gate_inv,
            census_receipt=out2["receipt"],
            reconciliation=recon,
            witness=witness,
        )

        # Check .xlsx roundtrip, coverage honesty label, XML escaping, and verify_ledger CLI --xlsx.
        xlsx_path = self.state_dir / "standing-pr-review-tracker.xlsx"
        sheets = read_xlsx_sheets(xlsx_path)
        self.assertEqual(
            list(sheets.keys()),
            ["Open PRs", "Repos", "Archive", "Ledger & Coverage"],
        )
        open_rows = sheets["Open PRs"]
        self.assertEqual(len(open_rows), 4)  # header + 3 PRs
        demo_rows = [row for row in open_rows[1:] if row[0] == "pratik-saptarshi/demo-tool"]
        self.assertTrue(all(row[5] == "mechanical only, unreviewed" for row in demo_rows))
        up_row = [row for row in open_rows[1:] if row[0] == "Cognilogical/NeuroStrata"][0]
        self.assertIn("<xml>", up_row[2])

        xlsx_w = read_xlsx_witness(xlsx_path)
        self.assertEqual(xlsx_w["seq"], witness["seq"])
        self.assertEqual(xlsx_w["entry_hash"], witness["entry_hash"])
        self.assertEqual(
            verify_ledger_main(
                ["--ledger", str(self.ledger.ledger_path), "--xlsx", str(xlsx_path)]
            ),
            0,
        )

        # G-0 passes cleanly on this simulated Stage 0 state!
        g0 = check_g0(self.state_dir)
        self.assertTrue(g0["ok"], g0)

        # Run 3: BudgetDenied (rc=75), 429, 403, and unbacked 304 -> PARTIAL receipt, ZERO PRs vanished!
        for fail_mode, tag in ((3, "r3-75"), (31, "r3-429"), (32, "r3-403")):
            mode["run"] = fail_mode
            out_fail = run_fleet_pr_census(
                client,
                repos=repos,
                state_dir=self.state_dir,
                slot_id=f"slot-{tag}",
                ledger=self.ledger,
                etag_cache=cache,
            )
            self.assertEqual(out_fail["receipt"]["status"], "PARTIAL")
            self.assertEqual(out_fail["receipt"]["vanished_count"], 0)
            still_open = StateIndex(self.state_dir).get_pr("Cognilogical/NeuroStrata#539")
            self.assertEqual(still_open["state"], "open")
            self.assertIsNone(still_open["vanished_at"])

        # Unbacked 304 cache miss also fails safe to PARTIAL without vanishing PRs.
        def unbacked_304_runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            return self._http_304('W/"missing"')

        client_304 = GitHubClient(runner=unbacked_304_runner)
        out_304_fail = run_fleet_pr_census(
            client_304,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="slot-r3-304-unbacked",
            ledger=self.ledger,
            etag_cache=ETagCache(),
        )
        self.assertEqual(out_304_fail["receipt"]["status"], "PARTIAL")
        self.assertEqual(out_304_fail["receipt"]["vanished_count"], 0)
        still_open = StateIndex(self.state_dir).get_pr("Cognilogical/NeuroStrata#539")
        self.assertIsNone(still_open["vanished_at"])

        # Run 4: COMPLETE receipt omitting PR #539 marks it vanished cleanly!
        mode["run"] = 4
        out4 = run_fleet_pr_census(
            client,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="slot-r4",
            ledger=self.ledger,
            etag_cache=cache,
        )
        self.assertEqual(out4["receipt"]["status"], "COMPLETE")
        self.assertEqual(out4["receipt"]["vanished_keys"], ["Cognilogical/NeuroStrata#539"])
        vanished_row = StateIndex(self.state_dir).get_pr("Cognilogical/NeuroStrata#539")
        self.assertIsNotNone(vanished_row["vanished_at"])

    def test_gate_inventory_collection_offline(self) -> None:
        import base64

        def b64(text: str) -> str:
            return base64.b64encode(text.encode("utf-8")).decode("ascii")

        def gate_runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            endpoint = cmd[-1]
            if endpoint == "repos/Cognilogical/NeuroStrata":
                return self._http_200(
                    {"default_branch": "main", "allow_auto_merge": False},
                    etag='W/"r1"',
                )
            if endpoint == "repos/Cognilogical/NeuroStrata/rulesets":
                return self._http_200([{"id": 16846790}], etag='W/"rs"')
            if endpoint == "repos/Cognilogical/NeuroStrata/rulesets/16846790":
                return self._http_200(
                    {
                        "id": 16846790,
                        "name": "secure-rule-set",
                        "enforcement": "active",
                        "target": "branch",
                        "rules": [
                            {
                                "type": "pull_request",
                                "parameters": {
                                    "required_approving_review_count": 1,
                                    "required_review_thread_resolution": True,
                                    "require_last_push_approval": True,
                                },
                            },
                            {
                                "type": "required_status_checks",
                                "parameters": {
                                    "required_status_checks": [
                                        {"context": "test (ubuntu)"},
                                        {"context": "gate-receipt"},
                                    ]
                                },
                            },
                        ],
                    },
                    etag='W/"rsd"',
                )
            if endpoint == "repos/Cognilogical/NeuroStrata/contents/.github/CODEOWNERS":
                return self._http_200(
                    {"path": ".github/CODEOWNERS", "content": b64("* @alice\n")},
                    etag='W/"co"',
                )
            if endpoint == "repos/Cognilogical/NeuroStrata/contents/.github/workflows":
                return self._http_200([{"name": "gate-receipt.yml"}], etag='W/"wfs"')
            if endpoint == "repos/Cognilogical/NeuroStrata/contents/.github/workflows/gate-receipt.yml":
                return self._http_200(
                    {"content": b64("name: gate-receipt\njobs:\n  gate-receipt:\n    name: gate-receipt\n")},
                    etag='W/"wf1"',
                )
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=1,
                stdout="HTTP/2.0 404 Not Found\n\n{\"message\":\"Not Found\"}",
                stderr="gh: HTTP 404",
            )

        client = GitHubClient(runner=gate_runner)
        inv = collect_and_save_gate_inventory(
            client,
            repos=["Cognilogical/NeuroStrata"],
            state_dir=self.state_dir,
            ledger=self.ledger,
            slot_id="slot-gates",
        )
        entry = inv["repos"]["Cognilogical/NeuroStrata"]
        self.assertTrue(entry["publication_policy"]["inline_threads_are_merge_gates"])
        self.assertTrue(entry["publication_policy"]["approvals_are_merge_proxy"])
        self.assertEqual(entry["required_status_checks"], ["gate-receipt", "test (ubuntu)"])
        self.assertEqual(entry["doc_and_governance_gates"], [".github/workflows/gate-receipt.yml"])
        self.assertEqual(entry["codeowners"]["path"], ".github/CODEOWNERS")



class WorkerLeaseTests(unittest.TestCase):
    repo = "example/review"
    key = "example/review#7"
    now = "2026-12-10T02:00:00Z"
    pin = {"head_sha": "abc", "patch_id": "patch", "base_tree_sha": "base"}

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = StateIndex(self.root)
        self.ledger = Ledger(self.root)
        self.ledger.init_genesis("init")
        self.lock = PRLock(self.root, self.repo, 7)
        self.row = default_pr_record(repo=self.repo, pr_number=7, head_sha="abc")
        self.row.update(self.pin)
        self.state.upsert_pr(self.key, self.row)
        self.intents = PostingIntents(self.root)
        self.intent = dict(slot_id="post", repo=self.repo, pr_number=7,
                           head_sha="abc", finding_id="F7")
        guard = patch("os.kill", side_effect=AssertionError("PID probe or signal"))
        guard.start()
        self.addCleanup(guard.stop)

    def inject(self, row):
        # Deliberately model legacy/malformed records outside the production writer.
        data = self.state.load()
        data["prs"][self.key] = row
        self.state.path.write_text(json.dumps(data))
        return row

    def seed(self, heartbeat="2026-12-10T01:00:00Z", expiry="2026-12-10T01:30:00Z"):
        lease = dict(repo=self.repo, pr_number=7, pin=self.pin, fencing_token=1,
                     lease_id=str(uuid4()), lease_holder="worker", granted_at="2026-12-10T01:00:00Z",
                     heartbeat_at=heartbeat, lease_expires_at=expiry)
        return self.inject(dict(self.row, worker_lease=lease, fencing_token=1,
            loop_state="IN REVIEW", lease_holder="worker", lease_expires_at=expiry))

    def reap(self):
        return reap_expired_lease(self.state, self.ledger, self.repo, 7,
                                  slot_id="rec", now_utc=self.now)

    def grant(self, token=0, **changes):
        grant = getattr(self.state, "grant_lease", None)
        self.assertTrue(callable(grant), "missing worker grant")
        args = dict(pin=self.pin, expected_fencing_token=token, lease_holder="worker",
                    now_utc="2026-12-10T01:00:00Z")
        return grant(self.key, **{**args, **changes})

    def test_incomplete_pin_or_invalid_token_cannot_grant(self):
        self.state.update_pr(self.key, {"base_tree_sha": None})
        with self.assertRaises(StateValidationError):
            self.grant(pin={**self.pin, "base_tree_sha": None})
        self.inject(dict(self.row, fencing_token=False))
        with self.assertRaises(StateValidationError):
            self.grant()

    def test_matching_worker_only(self):
        for changes in [dict(pin={**self.pin, "base_tree_sha": "wrong"}),
                        dict(expected_fencing_token=9), dict(lease_holder="")]:
            with self.assertRaises(StateValidationError):
                self.grant(**changes)
        lease = self.grant()
        self.assertEqual(UUID(lease["lease_id"]).version, 4)
        with self.assertRaises(StateValidationError):
            self.grant(1)
        for changes in [dict(lease_id=str(uuid4())), dict(lease_holder="other"),
                        dict(pr_number=8), dict(fencing_token=2), dict(pin={})]:
            for action in [self.state.heartbeat_lease, self.state.release_lease]:
                with self.assertRaises(StateValidationError):
                    action(self.key, {**lease, **changes}, now_utc="2026-12-10T01:05:00Z")
        renewed = self.state.heartbeat_lease(self.key, lease, now_utc="2026-12-10T01:10:00Z")
        self.assertEqual(renewed["lease_expires_at"], "2026-12-10T01:40:00Z")
        self.state.release_lease(self.key, renewed, now_utc="2026-12-10T01:11:00Z")
        self.assertIsNone(self.state.get_pr(self.key)["worker_lease"])

    def test_legacy_pid_evidence_survives_mutex_and_recovery(self):
        raw = b'{"lease_holder_pid":12345678,"heartbeat_at":"2026-12-10T01:00:00Z"}'
        self.lock.meta_path.write_bytes(raw)
        with self.lock.hold(job_type="publish", slot_id="p", fencing_token=0, lease_holder="p"):
            self.assertEqual(self.lock.meta_path.read_bytes(), raw)
        self.assertEqual(self.lock.meta_path.read_bytes(), raw)
        self.assertTrue(self.reap()["deferred"])
        self.assertEqual(self.lock.meta_path.read_bytes(), raw)

    def test_incomplete_lease_alerts_without_aborting_next_recovery(self):
        damaged = self.seed()
        del damaged["lease_holder_pid"]
        other = "example/review#8"
        self.state.upsert_pr(other, dict(self.row, pr_number=8))
        self.state.grant_lease(other, pin=self.pin, lease_holder="next",
                               expected_fencing_token=0, now_utc="2026-12-10T01:00:00Z")
        data = self.state.load()
        data["prs"][self.key] = damaged
        self.state.path.write_text(json.dumps(data))
        try:
            result = run_reconcile_job(None, self.root, now_utc=self.now)
        except StateValidationError as exc:
            self.fail(f"incomplete row aborted reconciliation: {exc}")
        self.assertEqual(self.state.get_pr(self.key), damaged)
        self.assertEqual([(r["key"], r["owner_alert"]) for r in result["deferred"]],
                         [(self.key, True)])
        self.assertEqual(self.state.get_pr(other)["attempt_count"], 1)
        self.assertEqual([r["key"] for r in result["reaped_leases"]], [other])

    def test_ambiguous_owner_and_malformed_pin_are_untouched(self):
        # A well-formed pin-only difference is superseded, not ambiguous
        # (SupersededLeaseTests); a missing head stays ambiguous and terminal.
        for changes in [dict(worker_lease=None), dict(lease_holder_pid=12345678),
                        dict(head_sha=None), dict(lease_holder="someone")]:
            self.seed()
            row = self.inject({**self.state.get_pr(self.key), **changes})
            result = self.reap()
            self.assertFalse(result["reaped"])
            self.assertTrue(result.get("deferred"))
            self.assertEqual(self.state.get_pr(self.key), row)
            self.assertEqual(self.ledger.read_all()[-1]["event_type"], "LEASE_DEFERRED")

    def test_renewal_or_takeover_before_lock_aborts_expiry(self):
        acquire = PRLock.acquire
        for changes in [dict(heartbeat_at="2026-12-10T01:15:00Z",
                             lease_expires_at="2026-12-10T01:45:00Z"),
                        dict(lease_id=str(uuid4())), dict(granted_at="2026-12-10T00:50:00Z")]:
            row = self.seed()
            lease = {**row["worker_lease"], **changes}

            def race(lock, **kwargs):
                self.inject(dict(row, worker_lease=lease,
                    lease_expires_at=lease["lease_expires_at"]))
                return acquire(lock, **kwargs)

            with patch.object(PRLock, "acquire", race):
                self.assertFalse(self.reap()["reaped"])
            self.assertEqual(self.state.get_pr(self.key)["worker_lease"], lease)
            self.assertEqual(self.state.get_pr(self.key)["attempt_count"], 0)

    def test_max_runtime_beats_recent_heartbeat(self):
        self.seed("2026-12-10T04:59:00Z", "2026-12-10T05:29:00Z")
        self.now = "2026-12-10T05:00:01Z"
        self.assertTrue(self.reap()["reaped"])

    def test_expired_generations_fence_once_each(self):
        first = self.grant()
        with self.assertRaises(StateValidationError):
            self.state.heartbeat_lease(self.key, first, now_utc=self.now)
        result = self.reap()["pr"]
        self.assertEqual((result["attempt_count"], result["loop_state"], result["fencing_token"]),
                         (1, "QUEUED", 2))
        self.assertFalse(self.reap()["reaped"])
        with self.assertRaises(StaleFencingTokenError):
            self.state.update_pr(self.key, {"verdict": "MERGE-READY"}, expected_fencing_token=1)
        second = self.grant(2)
        self.assertNotEqual(first["lease_id"], second["lease_id"])
        result = self.reap()["pr"]
        self.assertEqual((result["attempt_count"], result["loop_state"], result["fencing_token"]),
                         (2, "AWAITING_OWNER", 4))
        self.assertEqual(result["awaiting_owner_reason"], "POISON_ATTEMPT_CAP")
        self.assertEqual([e["event_type"] for e in self.ledger.read_all()].count("LEASE_EXPIRED"), 2)
        self.state.update_pr(self.key, {"head_sha": "new", "loop_state": "STALE"})
        self.grant(4, pin={**self.pin, "head_sha": "new"})
        self.assertEqual(self.reap()["pr"]["attempt_count"], 1)

    def test_worker_crash_chain_holds_lease_until_reconcile(self):
        lease = self.grant()
        self.intents.record("intent", **self.intent)
        tracked = ("worker_lease", "lease_holder", "lease_expires_at",
                   "fencing_token", "loop_state", "attempt_count")

        def evidence():
            row = self.state.get_pr(self.key)
            return {field: row.get(field) for field in tracked}

        crashed = evidence()
        for action in (self.state.heartbeat_lease, self.state.release_lease):
            with self.assertRaises(StateValidationError):
                action(self.key, lease, now_utc=self.now)
        self.assertEqual(evidence(), crashed)

        class Census:
            def rest_paginated_etag(self, *args, **kwargs):
                return SimpleNamespace(
                    items=[dict(number=7, head={"sha": "abc"}, base={"ref": "main"},
                                title="census", user={"login": "u"},
                                html_url="https://example/7", draft=False,
                                created_at="2026-12-10T00:00:00Z",
                                updated_at="2026-12-10T00:00:00Z", auto_merge=None)],
                    complete=True, error=None, budget_denied=False,
                    pages_verified=1, cache_hits_304=0, cache_misses_200=1)

        census = run_fleet_pr_census(
            Census(), repos=[dict(full_name=self.repo, coverage_status="deep_loop")],
            state_dir=self.root, slot_id="census", hour_slot="2026-12-10T02Z",
            now_utc=self.now, ledger=self.ledger)
        self.assertEqual(census["receipt"]["status"], "COMPLETE")
        self.assertEqual(evidence(), crashed)

        class Validation:
            def graphql(self, query):
                node = dict(
                    headRefOid="abc", mergeable="MERGEABLE", mergeStateStatus="CLEAN",
                    isDraft=False, createdAt="2026-12-10T00:00:00Z",
                    updatedAt="2026-12-10T00:00:00Z", autoMergeRequest=None,
                    reviewThreads=dict(totalCount=0, nodes=[],
                                       pageInfo=dict(hasNextPage=False, endCursor=None)),
                    commits={"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]})
                return {"data": {"p0": {"pullRequest": node}}}

        validation = run_validate_job(Validation(), self.root, hour_slot="2026-12-10T02Z",
                                      now_utc=self.now)
        self.assertEqual(validation["status"], "COMPLETE")
        self.assertEqual(evidence(), crashed)

        # Reconcile is the authorized recovery: fence once, then reconcile the intent.
        client = SimpleNamespace(rest_get_optional_json=lambda path: [])
        result = run_reconcile_job(client, self.root, now_utc=self.now)
        row = self.state.get_pr(self.key)
        self.assertEqual((row["attempt_count"], row["fencing_token"], row["loop_state"]),
                         (1, 2, "QUEUED"))
        self.assertIsNone(row["worker_lease"])
        self.assertEqual([r["key"] for r in result["reaped_leases"]], [self.key])
        self.assertEqual([d["finding_id"] for d in result["discrepancies"]], ["F7"])

        replay = run_reconcile_job(client, self.root, now_utc=self.now)
        self.assertEqual(replay["reaped_leases"], [])
        self.assertEqual(
            [e["event_type"] for e in self.ledger.read_all()].count("LEASE_EXPIRED"), 1)
        for action in (self.state.heartbeat_lease, self.state.release_lease):
            with self.assertRaises(StateValidationError):
                action(self.key, lease, now_utc=self.now)

    def test_busy_mutex_defers_intent_and_recovery(self):
        row = self.seed()
        self.intents.record("intent", **self.intent)
        acquire = PRLock.acquire

        def bounded(lock, **kwargs):
            self.assertTrue(kwargs.get("non_blocking"), "reconcile would hang")
            return acquire(lock, **kwargs)

        with self.lock.hold(job_type="publish", slot_id="p", fencing_token=1, lease_holder="p"):
            with patch.object(PRLock, "acquire", bounded):
                result = run_reconcile_job(None, self.root, now_utc=self.now)
        self.assertTrue(result["deferred"])
        self.assertEqual(self.state.get_pr(self.key), row)
        self.assertIn("LEASE_DEFERRED", [e["event_type"] for e in self.ledger.read_all()])

    def test_intent_read_unlocks_and_skips_changed_version(self):
        row = self.seed("2026-12-10T01:50:00Z", "2026-12-10T02:20:00Z")
        self.intents.record("intent", **self.intent)
        self.intents.record("confirm", **{**self.intent, "finding_id": "stable"})
        test = self

        class Client:
            def rest_get_optional_json(self, path):
                for lock in [test.lock.lock_path, test.intents.lock_path]:
                    with lock.open("a") as fd:
                        try:
                            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            test.fail("network under lock")
                if "/issues/" in path:
                    test.intents.record("aborted", **test.intent)
                return []

        result = run_reconcile_job(Client(), self.root, now_utc=self.now)
        self.assertEqual([d["finding_id"] for d in result["discrepancies"]], ["stable"])
        self.assertEqual(self.state.get_pr(self.key), row)


class SupersededLeaseTests(unittest.TestCase):
    """A census head change supersedes a grant; expiry recovers the slot once.

    The grant stays authoritative for the old worker (no heartbeat, release or
    write), and the global slot is held until its normal expiry or max runtime.
    """

    repo = "example/review"
    key = "example/review#7"
    other = "example/review#8"
    pin = {"head_sha": "abc", "patch_id": "patch", "base_tree_sha": "base"}
    grant_at = "2026-12-10T01:00:00Z"
    before_expiry = "2026-12-10T01:20:00Z"
    after_expiry = "2026-12-10T02:00:00Z"

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.state = StateIndex(self.root)
        self.ledger = Ledger(self.root)
        self.ledger.init_genesis("init")
        self.row = default_pr_record(repo=self.repo, pr_number=7, head_sha="abc")
        self.row.update(self.pin)
        self.state.upsert_pr(self.key, self.row)

    def inject(self, row, key=None):
        # Deliberately model tampering/legacy records outside the production writer.
        key = key or self.key
        data = self.state.load()
        data["prs"][key] = row
        self.state.path.write_text(json.dumps(data))
        return row

    def grant(self, key=None, token=0):
        key = key or self.key
        row = self.state.get_pr(key)
        pin = {k: row[k] for k in ("head_sha", "patch_id", "base_tree_sha")}
        return self.state.grant_lease(key, pin=pin, expected_fencing_token=token,
                                      lease_holder="worker", now_utc=self.grant_at)

    def grant_fresh(self):
        """Grant at the real current time so the row is pre-expiry ``superseded``."""
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        row = self.state.get_pr(self.key)
        pin = {k: row[k] for k in ("head_sha", "patch_id", "base_tree_sha")}
        return self.state.grant_lease(self.key, pin=pin, expected_fencing_token=0,
                                      lease_holder="worker", now_utc=stamp)

    def supersede(self, *, fresh=True):
        lease = self.grant_fresh() if fresh else self.grant()
        self.push({7: "def"})
        return lease

    def push(self, heads):
        class Census:
            def rest_paginated_etag(inner, *args, **kwargs):
                return SimpleNamespace(
                    items=[dict(number=n, head={"sha": h}, base={"ref": "main"},
                                title="census", user={"login": "u"},
                                html_url=f"https://example/{n}", draft=False,
                                created_at="2026-12-10T00:00:00Z",
                                updated_at="2026-12-10T00:00:00Z", auto_merge=None)
                           for n, h in heads.items()],
                    complete=True, error=None, budget_denied=False,
                    pages_verified=1, cache_hits_304=0, cache_misses_200=1)

        # 01Z is deliberate: one UTC hour before the 02Z validation below. It is a UTC
        # key, not the old Chicago "02" label, so do not "fix" it back.
        receipt = run_fleet_pr_census(
            Census(), repos=[dict(full_name=self.repo, coverage_status="deep_loop")],
            state_dir=self.root, slot_id="census", hour_slot="2026-12-10T01Z",
            now_utc="2026-12-10T01:30:00Z", ledger=self.ledger)["receipt"]
        self.assertEqual(receipt["status"], "COMPLETE")
        return receipt

    def reap(self, now=after_expiry, key=None):
        key = key or self.key
        repo, number = key.split("#")
        return reap_expired_lease(self.state, self.ledger, repo, int(number),
                                  slot_id="rec", now_utc=now)

    def events(self):
        return [e["event_type"] for e in self.ledger.read_all()]

    def test_superseded_grant_holds_slot_quietly_before_expiry(self):
        lease = self.grant()
        self.push({7: "def"})
        row = self.state.get_pr(self.key)
        self.assertEqual(row["worker_lease"], lease)
        self.assertNotEqual(row["head_sha"], lease["pin"]["head_sha"])

        result = self.reap(now=self.before_expiry)
        self.assertFalse(result["reaped"])
        self.assertFalse(result.get("deferred"))
        self.assertEqual(self.state.get_pr(self.key), row)
        self.assertNotIn("LEASE_EXPIRED", self.events())
        self.assertNotIn("LEASE_DEFERRED", self.events())

    def test_superseded_grant_requeues_at_new_pin_after_expiry(self):
        lease = self.grant()
        self.push({7: "def"})
        pushed = self.state.get_pr(self.key)

        result = self.reap()
        self.assertTrue(result["reaped"])
        row = self.state.get_pr(self.key)
        self.assertIsNone(row["worker_lease"])
        self.assertIsNone(row["lease_holder"])
        self.assertIsNone(row["lease_expires_at"])
        self.assertEqual(row["loop_state"], "QUEUED")
        self.assertEqual(row["fencing_token"], pushed["fencing_token"] + 1)
        self.assertEqual(row["attempt_count"], 0)
        self.assertEqual(row["attempt_pin"],
                         {k: row[k] for k in ("head_sha", "patch_id", "base_tree_sha")})
        self.assertIsNone(row["verdict"])
        self.assertEqual(row["clean_rounds"], 0)
        self.assertEqual(self.events().count("LEASE_EXPIRED"), 1)

        # The old worker stays unable to heartbeat, release or write.
        for action in (self.state.heartbeat_lease, self.state.release_lease):
            with self.assertRaises(StateValidationError):
                action(self.key, lease, now_utc=self.after_expiry)
        with self.assertRaises(StaleFencingTokenError):
            self.state.update_pr(self.key, {"verdict": "MERGE-READY"},
                                 expected_fencing_token=pushed["fencing_token"])

        # Replay is inert: no second fence and no state change.
        before = self.state.get_pr(self.key)
        self.assertFalse(self.reap()["reaped"])
        self.assertEqual(self.state.get_pr(self.key), before)
        self.assertEqual(self.events().count("LEASE_EXPIRED"), 1)

    def test_two_superseded_grants_release_both_slots(self):
        self.state.upsert_pr(self.other, dict(self.row, pr_number=8))
        self.grant()
        self.grant(key=self.other)
        self.assertEqual(self.state.in_flight_count(), 2)
        self.push({7: "def", 8: "ghi"})
        self.assertEqual(self.state.in_flight_count(), 2)
        for key in (self.key, self.other):
            self.assertTrue(self.reap(key=key)["reaped"])
        self.assertEqual(self.state.in_flight_count(), 0)
        for key in (self.key, self.other):
            self.assertEqual(self.state.get_pr(key)["loop_state"], "QUEUED")

    def test_grant_rechecks_global_in_flight_cap_under_the_lock(self):
        # Park PR 7 so the interleaving below is about PRs 8, 9 and 10 only.
        self.state.update_pr(self.key, {"loop_state": "AWAITING_OWNER"})
        keys = {}
        for number in (8, 9, 10):
            key = pr_key(self.repo, number)
            row = default_pr_record(repo=self.repo, pr_number=number, head_sha=f"h{number}")
            row.update(head_sha=f"h{number}", patch_id=f"p{number}", base_tree_sha=f"b{number}",
                       queued_at=f"2026-12-10T00:00:{number:02d}Z")
            self.state.upsert_pr(key, row)
            keys[number] = key
        pins = {
            number: {field: self.state.get_pr(key)[field]
                     for field in ("head_sha", "patch_id", "base_tree_sha")}
            for number, key in keys.items()
        }

        # Admission snapshot S1 (nothing in review yet) selects PR 8 and PR 9.
        self.assertEqual([r["pr_number"] for r in self.state.select_admissible_queue()], [8, 9])
        lease8 = self.state.grant_lease(keys[8], pin=pins[8], lease_holder="worker-8",
                                       expected_fencing_token=0, now_utc=self.grant_at)

        # PR 10 is promoted case-watch and granted from a second, fresher snapshot.
        self.state.update_pr(keys[10], {"case_watch": True})
        self.assertEqual([r["pr_number"] for r in self.state.select_admissible_queue()], [10])
        self.state.grant_lease(keys[10], pin=pins[10], lease_holder="worker-10",
                               expected_fencing_token=0, now_utc=self.grant_at)

        # PR 9 came from the stale S1 snapshot: the cap is rechecked under the lock.
        with self.assertRaises(StateValidationError):
            self.state.grant_lease(keys[9], pin=pins[9], lease_holder="worker-9",
                                   expected_fencing_token=0, now_utc=self.grant_at)
        self.assertEqual(self.state.in_flight_count(), 2)
        # E3b guard: renewing a held lease is not a new admission and still works.
        renewed = self.state.heartbeat_lease(keys[8], lease8,
                                            now_utc="2026-12-10T01:10:00Z")
        self.assertEqual(renewed["lease_expires_at"], "2026-12-10T01:40:00Z")

    def test_superseded_max_runtime_beats_recent_heartbeat(self):
        self.grant()
        row = self.state.get_pr(self.key)
        # A live worker keeps heartbeating; model its latest renewal on disk.
        renewed = dict(row["worker_lease"], heartbeat_at="2026-12-10T04:59:00Z",
                       lease_expires_at="2026-12-10T05:29:00Z")
        self.inject(dict(row, worker_lease=renewed, lease_expires_at=renewed["lease_expires_at"]))
        self.push({7: "def"})
        self.assertFalse(self.reap(now="2026-12-10T04:59:30Z")["reaped"])
        self.assertTrue(self.reap(now="2026-12-10T05:00:01Z")["reaped"])

    def test_superseded_generic_judgment_writes_are_rejected(self):
        """P3-a: an obsolete worker cannot re-create judgment at a head it never reviewed."""
        self.supersede()
        row = self.state.get_pr(self.key)
        raw = self.state.path.read_bytes()
        new_pin = {"head_sha": "def", "patch_id": "patch2", "base_tree_sha": "base2"}
        for field, value in (("verdict", "MERGE-READY"), ("clean_rounds", 2),
                             ("last_judged_pin", new_pin), ("last_clean_round_pin", new_pin)):
            for token in (None, row["fencing_token"]):
                with self.subTest(field=field, token=token):
                    self.state.path.write_bytes(raw)
                    with self.assertRaises(StateValidationError):
                        self.state.update_pr(self.key, {field: value},
                                             expected_fencing_token=token)
                    self.assertEqual(self.state.path.read_bytes(), raw)

    def test_clearing_judgment_fields_on_superseded_row_still_works(self):
        self.grant_fresh()
        self.state.update_pr(self.key, {"verdict": "MERGE-READY", "clean_rounds": 2,
                                        "last_judged_pin": self.pin,
                                        "last_clean_round_pin": self.pin})
        self.push({7: "def"})
        row = self.state.get_pr(self.key)
        self.assertEqual((row["verdict"], row["clean_rounds"]), (None, 0))
        self.assertEqual(row["last_judged_pin"], self.pin)

        updated = self.state.update_pr(self.key, {
            "verdict": None, "clean_rounds": 0,
            "last_judged_pin": None, "last_clean_round_pin": None,
        })
        self.assertIsNone(updated["verdict"])
        self.assertEqual(updated["clean_rounds"], 0)
        self.assertIsNone(updated["last_judged_pin"])
        self.assertIsNone(updated["last_clean_round_pin"])
        self.assertEqual(updated["worker_lease"], row["worker_lease"])

    def test_census_still_patches_a_superseded_row(self):
        self.supersede()
        lease = self.state.get_pr(self.key)["worker_lease"]
        receipt = self.push({7: "ghi"})
        self.assertEqual(receipt["status"], "COMPLETE")
        row = self.state.get_pr(self.key)
        self.assertEqual(row["head_sha"], "ghi")
        self.assertEqual(row["worker_lease"], lease)

    def test_validation_still_writes_tripwire_on_superseded_row(self):
        self.supersede()
        armed = dict(mergeMethod="SQUASH", enabledAt=self.grant_at,
                     enabledBy={"login": "owner"})

        def graphql(query):
            node = dict(headRefOid="def", autoMergeRequest=armed, mergeable="MERGEABLE",
                        mergeStateStatus="CLEAN", commits={"nodes": [{"commit": {
                            "statusCheckRollup": {"state": "SUCCESS"}}}]},
                        reviewThreads=dict(totalCount=1,
                                           nodes=[dict(id="T1", isResolved=False)],
                                           pageInfo=dict(hasNextPage=False, endCursor=None)))
            return {"data": {"p0": {"pullRequest": node}}}

        def rest_get_optional_json(path):
            return {"auto_merge": dict(merge_method="squash", enabled_at=self.grant_at,
                                       enabled_by={"login": "owner"})}

        result = run_validate_job(
            SimpleNamespace(graphql=graphql, rest_get_optional_json=rest_get_optional_json),
            self.root, hour_slot="2026-12-10T01Z", now_utc=self.after_expiry)
        self.assertEqual(result["status"], "COMPLETE")
        row = self.state.get_pr(self.key)
        self.assertTrue(row["tripwire_flagged"])
        self.assertEqual(row["unresolved_threads"], 1)

    def test_active_lease_judgment_write_is_unaffected(self):
        self.grant_fresh()
        row = self.state.get_pr(self.key)
        updated = self.state.update_pr(self.key, {"verdict": "MERGE-READY",
                                                  "clean_rounds": 1},
                                       expected_fencing_token=row["fencing_token"])
        self.assertEqual((updated["verdict"], updated["clean_rounds"]),
                         ("MERGE-READY", 1))

    def test_apply_head_change_is_unaffected(self):
        self.state.update_pr(self.key, {"verdict": "MERGE-READY"})
        changed = self.state.apply_head_change(self.key, new_head_sha="new",
                                               new_patch_id="patch2",
                                               new_base_tree_sha="base2")
        self.assertEqual(changed["head_sha"], "new")
        self.assertIsNone(changed["verdict"])
        self.assertEqual(changed["clean_rounds"], 0)

    def test_tampered_grant_stays_ambiguous(self):
        self.grant()
        self.push({7: "def"})
        base = self.state.get_pr(self.key)
        self.assertNotEqual(base["worker_lease"]["pin"],
                            {k: base[k] for k in ("head_sha", "patch_id", "base_tree_sha")})

        def changed(**updates):
            row = json.loads(json.dumps(base))
            row["worker_lease"].update(updates)
            return row

        cases = {
            "bad_uuid": changed(lease_id="not-a-uuid"),
            "repo": changed(repo="example/other"),
            "number": changed(pr_number=8),
            "fencing_token": changed(fencing_token=base["fencing_token"] + 1),
            "holder": changed(lease_holder="other"),
            "lease_pin_missing": changed(pin={"head_sha": "def"}),
            "lease_pin_incomplete": changed(
                pin={"head_sha": "def", "patch_id": None, "base_tree_sha": None}),
            "heartbeat_before_grant": changed(heartbeat_at="2026-12-09T23:00:00Z"),
            "heartbeat_future": changed(heartbeat_at="2026-12-10T03:00:00Z"),
            "heartbeat_not_z": changed(heartbeat_at="2026-12-10T01:00:00+00:00"),
            "expiry_not_from_heartbeat": changed(lease_expires_at="2026-12-10T01:45:00Z"),
            "grant_after_heartbeat": changed(granted_at="2026-12-10T01:05:00Z"),
            "holder_pid": {**base, "lease_holder_pid": 12345678},
            "row_pin_missing": {**base, "head_sha": None},
        }
        for name, row in cases.items():
            with self.subTest(case=name):
                self.inject(row)
                result = self.reap()
                self.assertFalse(result["reaped"])
                self.assertTrue(result.get("deferred"))
                self.assertEqual(self.state.get_pr(self.key), row)
                self.assertEqual(self.ledger.read_all()[-1]["event_type"], "LEASE_DEFERRED")

        # A legacy sidecar is still a second authority: ambiguous and terminal.
        self.inject(base)
        lock = PRLock(self.root, self.repo, 7)
        lock.meta_path.write_bytes(b'{"lease_holder_pid":12345678}')
        result = self.reap()
        self.assertFalse(result["reaped"])
        self.assertTrue(result.get("deferred"))
        self.assertEqual(self.ledger.read_all()[-1]["event_type"], "LEASE_DEFERRED")

    def test_same_pin_expiry_behaviour_unchanged(self):
        self.grant()
        self.assertTrue(self.reap()["reaped"])
        row = self.state.get_pr(self.key)
        self.assertEqual((row["fencing_token"], row["attempt_count"], row["loop_state"]),
                         (2, 1, "QUEUED"))
        self.assertIsNone(row["worker_lease"])


if __name__ == "__main__":
    unittest.main()
