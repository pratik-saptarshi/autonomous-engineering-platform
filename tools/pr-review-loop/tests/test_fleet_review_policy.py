"""Eval-first policy tests from the 2026-12-19 PR #819 incident.

These tests pin four learned rules as pure decisions:

1. Review trigger: an unchanged head is never re-reviewed merely because time
   elapsed (PR #819 head bd76bc50 received 10 automated posts over 41h19m).
2. Post gate: one review per (PR, head); a second lane or a later timer never
   posts again on an already-reviewed head without an owner request.
3. Merge-instant gate: merge requires formal approval on the exact head and
   every required check completed success before the merge timestamp (PR #819
   merged at 02:19:22Z with test (ubuntu) failed at 02:16:37Z, build
   (windows-latest) finishing at 02:23:09Z, and no formal approval at head).
4. Failure attribution: a main-CI test failure is attributed to the PR only
   when the PR's own patch introduced the failing shape and the file's latest
   main commit is the PR merge (AC5 test from #819), never when the failing
   shape already existed on base (Kani wrapper test inherited from main #831).

Standard library only; pure functions, fake clocks, no network or live state.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pr_review_loop.fleet_review_policy import (
    audit_merge_conditions,
    classify_failure_origin,
    decide_review_post,
    evaluate_review_trigger,
)


class ReviewTriggerTests(unittest.TestCase):
    """Elapsed time is not a change; only a head change or explicit request is."""

    def test_unchanged_head_after_five_hours_is_not_due(self):
        decision = evaluate_review_trigger(
            current_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            last_reviewed_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            last_reviewed_at="2026-12-17T14:53:08Z",
            now="2026-12-17T19:53:08Z",
        )
        self.assertEqual(decision, {"due": False, "reason": "unchanged_head"})

    def test_unchanged_head_after_days_is_not_due(self):
        decision = evaluate_review_trigger(
            current_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            last_reviewed_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            last_reviewed_at="2026-12-16T17:53:19Z",
            now="2026-12-19T06:00:00Z",
        )
        self.assertFalse(decision["due"])
        self.assertEqual(decision["reason"], "unchanged_head")

    def test_revised_head_is_due_immediately(self):
        decision = evaluate_review_trigger(
            current_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            last_reviewed_head="9f595336863bafc9771de9b80aad49b97455dd83",
            last_reviewed_at="2026-12-18T21:27:33Z",
            now="2026-12-18T21:28:33Z",
        )
        self.assertEqual(decision, {"due": True, "reason": "revised_head"})

    def test_never_reviewed_head_is_due(self):
        decision = evaluate_review_trigger(
            current_head="3a8839b48fa87a738d55b0cc8f24a102244b26de",
            last_reviewed_head=None,
        )
        self.assertEqual(decision, {"due": True, "reason": "never_reviewed"})

    def test_explicit_author_request_on_same_head_is_due(self):
        decision = evaluate_review_trigger(
            current_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            last_reviewed_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            author_requested=True,
        )
        self.assertEqual(decision, {"due": True, "reason": "author_requested"})


class ReviewPostGateTests(unittest.TestCase):
    """One review per (PR, head); repeat lanes and timers are suppressed."""

    PRIOR_819_BD76 = [
        {"head_sha": "bd76bc50a7a6d139d5012f1455c32c054c996ace", "lane": "adversarial"},
        {"head_sha": "bd76bc50a7a6d139d5012f1455c32c054c996ace", "lane": "adversarial"},
        {"head_sha": "bd76bc50a7a6d139d5012f1455c32c054c996ace", "lane": "independent"},
        {"head_sha": "419d8e62e6dbe1429434d3055faf6a8e67d96fb2", "lane": "independent"},
    ]

    def test_same_head_already_reviewed_is_suppressed_across_lanes(self):
        decision = decide_review_post(
            current_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            prior_reviews=self.PRIOR_819_BD76,
        )
        self.assertFalse(decision["allowed"])
        self.assertEqual(decision["reason"], "same_head_already_reviewed")
        self.assertEqual(decision["lanes"], ["adversarial", "independent"])

    def test_new_head_is_allowed(self):
        decision = decide_review_post(
            current_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            prior_reviews=self.PRIOR_819_BD76,
        )
        self.assertEqual(decision, {"allowed": True, "reason": "new_head", "lanes": []})

    def test_owner_requested_re_review_on_same_head_is_allowed(self):
        decision = decide_review_post(
            current_head="bd76bc50a7a6d139d5012f1455c32c054c996ace",
            prior_reviews=self.PRIOR_819_BD76,
            owner_requested_re_review=True,
        )
        self.assertTrue(decision["allowed"])
        self.assertEqual(decision["reason"], "owner_requested")


class MergeInstantAuditTests(unittest.TestCase):
    """Gate is evaluated at the merge instant with timestamps and formal state."""

    def test_pr_819_merge_is_not_honored(self):
        result = audit_merge_conditions(
            pinned_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "CHANGES_REQUESTED",
                    "commit_id": "2baadb149a240b30968daaadd1acfeb83228d8ee",
                    "submitted_at": "2026-12-18T17:43:17Z",
                }
            ],
            check_runs=[
                {
                    "name": "test (ubuntu)",
                    "required": True,
                    "head_sha": "e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
                    "status": "completed",
                    "conclusion": "failure",
                    "completed_at": "2026-12-19T02:16:37Z",
                },
                {
                    "name": "build (windows-latest)",
                    "required": True,
                    "head_sha": "e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
                    "status": "completed",
                    "conclusion": "success",
                    "completed_at": "2026-12-19T02:23:09Z",
                },
                {
                    "name": "build (macos-15)",
                    "required": True,
                    "head_sha": "e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
                    "status": "completed",
                    "conclusion": "success",
                    "completed_at": "2026-12-19T02:12:58Z",
                },
            ],
        )
        self.assertEqual(result["status"], "NOT_HONORED")
        self.assertEqual(
            result["breaches"],
            [
                "missing_formal_approval_at_head",
                "required_check_failed_before_merge:test (ubuntu)",
                "required_check_pending_at_merge:build (windows-latest)",
            ],
        )

    def test_comment_level_approval_is_not_formal_clearance(self):
        result = audit_merge_conditions(
            pinned_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[],
            check_runs=[
                {
                    "name": "test (ubuntu)",
                    "status": "completed",
                    "conclusion": "success",
                    "completed_at": "2026-12-19T02:10:00Z",
                }
            ],
        )
        self.assertIn("missing_formal_approval_at_head", result["breaches"])
        self.assertEqual(result["status"], "NOT_HONORED")

    def test_approval_on_older_head_or_after_merge_does_not_count(self):
        older = audit_merge_conditions(
            pinned_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "APPROVED",
                    "commit_id": "2baadb149a240b30968daaadd1acfeb83228d8ee",
                    "submitted_at": "2026-12-18T17:00:00Z",
                }
            ],
            check_runs=[],
        )
        self.assertIn("missing_formal_approval_at_head", older["breaches"])

        late = audit_merge_conditions(
            pinned_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "APPROVED",
                    "commit_id": "e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
                    "submitted_at": "2026-12-19T02:20:00Z",
                }
            ],
            check_runs=[],
        )
        self.assertIn("missing_formal_approval_at_head", late["breaches"])

    def test_head_mismatch_is_a_breach(self):
        result = audit_merge_conditions(
            pinned_head="9f595336863bafc9771de9b80aad49b97455dd83",
            merged_head="e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "APPROVED",
                    "commit_id": "e61fb3e3564d9bcbf6903bd0c1b91ca4b4c054c4",
                    "submitted_at": "2026-12-19T02:00:00Z",
                }
            ],
            check_runs=[],
        )
        self.assertIn("head_mismatch", result["breaches"])
        self.assertEqual(result["status"], "NOT_HONORED")

    def test_in_progress_required_check_is_pending_at_merge(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {"state": "APPROVED", "commit_id": "aaa", "submitted_at": "2026-12-19T02:00:00Z"}
            ],
            check_runs=[
                {
                    "name": "build (ubuntu-latest)",
                    "required": True,
                    "status": "in_progress",
                    "conclusion": None,
                    "completed_at": None,
                }
            ],
        )
        self.assertEqual(result["breaches"], ["required_check_pending_at_merge:build (ubuntu-latest)"])

    def test_honored_merge_has_no_breaches(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {"state": "APPROVED", "commit_id": "aaa", "submitted_at": "2026-12-19T02:00:00Z"}
            ],
            check_runs=[
                {
                    "name": "test (ubuntu)",
                    "required": True,
                    "head_sha": "aaa",
                    "status": "completed",
                    "conclusion": "success",
                    "completed_at": "2026-12-19T02:10:00Z",
                },
                {
                    "name": "optional-report",
                    "required": False,
                    "status": "completed",
                    "conclusion": "failure",
                    "completed_at": "2026-12-19T02:11:00Z",
                },
            ],
        )
        self.assertEqual(result, {"status": "HONORED", "breaches": []})


class FailureAttributionTests(unittest.TestCase):
    """Attribute a red main test to the introducing patch, never assume flake."""

    def test_ac5_main_failure_is_introduced_by_pr_819(self):
        result = classify_failure_origin(
            pr_changed_files=[
                "src/ingest_watch.rs",
                "src/retention/gate.rs",
                "src/server.rs",
            ],
            failing_file="src/retention/gate.rs",
            pr_patch_introduced_shape=True,
            main_file_last_commit_is_pr_merge=True,
            base_has_failing_shape=False,
        )
        self.assertEqual(result["origin"], "introduced_by_pr")

    def test_kani_wrapper_failure_is_inherited_from_base(self):
        result = classify_failure_origin(
            pr_changed_files=[
                "src/ingest_watch.rs",
                "src/retention/gate.rs",
                "src/server.rs",
            ],
            failing_file="tests/lean_parity_test.rs",
            pr_patch_introduced_shape=False,
            main_file_last_commit_is_pr_merge=False,
            base_has_failing_shape=True,
        )
        self.assertEqual(result["origin"], "pre_existing_on_base")

    def test_untouched_file_without_base_proof_is_unknown(self):
        result = classify_failure_origin(
            pr_changed_files=["src/ingest_watch.rs"],
            failing_file="tests/lean_parity_test.rs",
            pr_patch_introduced_shape=False,
            main_file_last_commit_is_pr_merge=False,
            base_has_failing_shape=False,
        )
        self.assertEqual(result["origin"], "unknown")

    def test_later_commit_after_pr_merge_is_not_blamed_on_pr(self):
        result = classify_failure_origin(
            pr_changed_files=["src/retention/gate.rs"],
            failing_file="src/retention/gate.rs",
            pr_patch_introduced_shape=True,
            main_file_last_commit_is_pr_merge=False,
            base_has_failing_shape=False,
        )
        self.assertEqual(result["origin"], "unknown")


class MergeEvidenceHeadTests(unittest.TestCase):
    """A required check is evidence only when it ran on the merged head (PR #306)."""

    def test_successful_check_on_other_head_is_not_honored(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "APPROVED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T02:00:00Z",
                    "user": {"login": "alice"},
                }
            ],
            check_runs=[
                {
                    "name": "test (ubuntu)",
                    "required": True,
                    "head_sha": "bbb",
                    "status": "completed",
                    "conclusion": "success",
                    "completed_at": "2026-12-19T02:10:00Z",
                }
            ],
        )
        self.assertEqual(result["status"], "NOT_HONORED")
        self.assertEqual(result["breaches"], ["required_check_head_mismatch:test (ubuntu)"])

    def test_required_check_without_head_sha_is_not_honored(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "APPROVED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T02:00:00Z",
                    "user": {"login": "alice"},
                }
            ],
            check_runs=[
                {
                    "name": "test (ubuntu)",
                    "required": True,
                    "status": "completed",
                    "conclusion": "success",
                    "completed_at": "2026-12-19T02:10:00Z",
                }
            ],
        )
        self.assertEqual(result["status"], "NOT_HONORED")
        self.assertEqual(
            result["breaches"], ["required_check_not_success_before_merge:test (ubuntu)"]
        )


class MergeReviewStateTests(unittest.TestCase):
    """At the merge instant each reviewer's latest state-changing review wins."""

    def test_later_approval_supersedes_same_reviewer_changes_requested(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "CHANGES_REQUESTED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:00:00Z",
                    "user": {"login": "alice"},
                },
                {
                    "state": "APPROVED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:30:00Z",
                    "user": {"login": "alice"},
                },
            ],
            check_runs=[],
        )
        self.assertEqual(result, {"status": "HONORED", "breaches": []})

    def test_other_reviewer_changes_requested_still_blocks(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "CHANGES_REQUESTED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:00:00Z",
                    "user": {"login": "alice"},
                },
                {
                    "state": "APPROVED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:30:00Z",
                    "user": {"login": "bob"},
                },
            ],
            check_runs=[],
        )
        self.assertEqual(result["status"], "NOT_HONORED")
        self.assertEqual(result["breaches"], ["formal_changes_requested_at_head"])

    def test_later_changes_requested_wins_and_commented_does_not_clear_it(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:19:22Z",
            formal_reviews=[
                {
                    "state": "APPROVED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:00:00Z",
                    "user": {"login": "alice"},
                },
                {
                    "state": "CHANGES_REQUESTED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:30:00Z",
                    "user": {"login": "alice"},
                },
                {
                    "state": "COMMENTED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:40:00Z",
                    "user": {"login": "alice"},
                },
            ],
            check_runs=[],
        )
        self.assertEqual(result["status"], "NOT_HONORED")
        self.assertEqual(
            result["breaches"],
            ["missing_formal_approval_at_head", "formal_changes_requested_at_head"],
        )

    def test_approval_after_merge_does_not_clear_changes_requested(self):
        result = audit_merge_conditions(
            pinned_head="aaa",
            merged_head="aaa",
            merged_at="2026-12-19T02:00:00Z",
            formal_reviews=[
                {
                    "state": "CHANGES_REQUESTED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T01:00:00Z",
                    "user": {"login": "alice"},
                },
                {
                    "state": "APPROVED",
                    "commit_id": "aaa",
                    "submitted_at": "2026-12-19T02:30:00Z",
                    "user": {"login": "alice"},
                },
            ],
            check_runs=[],
        )
        self.assertEqual(result["status"], "NOT_HONORED")
        self.assertIn("formal_changes_requested_at_head", result["breaches"])


if __name__ == "__main__":
    unittest.main()
