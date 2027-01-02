"""Skill contract evals for the 2026-12-19 fleet-review learnings.

These are deterministic evals over the published skill texts. Each scenario is
drawn from the PR #819 incident:

- a 5-hour timer re-reviewed an unchanged head ten times over 41h19m;
- two lanes each posted on the same head without dedup;
- the PR merged at 02:19:22Z with `test (ubuntu)` failed at 02:16:37Z,
  `build (windows-latest)` finishing at 02:23:09Z, and no formal approval at
  the merged head (only issue-comment approvals);
- the PR's rewritten AC5 test later failed on main (introduced_by_pr), while the
  Kani wrapper test failure was inherited from base #831 (pre_existing_on_base).

A scenario passes only when the owning skill states the required rule; the
first run was RED before the amendment. Standard library only.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
SKILLS = ROOT / "skills"


def _text(skill: str) -> str:
    return (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8").lower()


class _SkillEval(unittest.TestCase):
    def assert_contract(self, skill: str, requirements: dict[str, tuple[str, ...]]) -> None:
        text = _text(skill)
        for label, alternatives in requirements.items():
            with self.subTest(skill=skill, requirement=label):
                matched = any(
                    re.search(pattern, text) is not None for pattern in alternatives
                )
                self.assertTrue(
                    matched,
                    f"{skill}/SKILL.md lacks required rule {label!r}: "
                    f"expected one of {alternatives}",
                )


class PrFleetReviewEvals(_SkillEval):
    def test_same_head_timer_is_not_a_review_trigger(self):
        self.assert_contract(
            "pr-fleet-review",
            {
                "unchanged head named": (r"unchanged head",),
                "elapsed time named": (r"elapsed time", r"passage of time", r"wall-clock"),
                "time never triggers": (
                    r"never\s+(?:re-?review|trigger|due)",
                    r"not due",
                    r"is not a (?:review )?trigger",
                    r"time alone is not",
                ),
                "head change is trigger": (
                    r"head sha change",
                    r"head-sha change",
                    r"head or tree moves",
                    r"new head (?:sha|commit)",
                    r"revised head",
                ),
                "explicit request exception": (
                    r"explicit (?:owner|author) (?:re-?review )?request",
                    r"author requests? re-?review",
                    r"owner requests? re-?review",
                ),
            },
        )

    def test_one_review_per_head_and_cross_lane_dedup(self):
        self.assert_contract(
            "pr-fleet-review",
            {
                "one review per pr head": (
                    r"one review per \(pr, head\)",
                    r"at most one review per \(pr, head\)",
                ),
                "cross lane dedup": (r"any lane", r"cross-lane", r"across lanes"),
                "suppress unchanged": (r"suppress",),
                "unchanged state": (r"unchanged",),
            },
        )

    def test_merge_instant_gate(self):
        self.assert_contract(
            "pr-fleet-review",
            {
                "formal approval at exact head": (
                    r"formal approval[^\n]*(?:at|on) the exact head",
                    r"formal approval[^\n]*exact (?:merged )?head",
                ),
                "comment approval is not clearance": (
                    r"comment-level approval[^\n]*(?:not|never)",
                    r"issue-comment approval[^\n]*(?:not|never)",
                ),
                "required checks completed before merge": (
                    r"required check[^\n]*completed success[^\n]*before",
                    r"completed success[^\n]*before the merge",
                    r"completed before the merge instant",
                ),
                "failed or pending is breach": (
                    r"failing[^\n]*pending[^\n]*breach",
                    r"pending[^\n]*required check[^\n]*breach",
                    r"breach[^\n]*required check",
                ),
            },
        )

    def test_reviewed_head_is_not_a_published_verdict(self):
        self.assert_contract(
            "pr-fleet-review",
            {
                "reviewed head tracked separately from publication": (
                    r"reviewed[- ]head[^\n]*separate",
                    r"separate[^\n]*reviewed[- ]head",
                    r"separate[^\n]*published verdict",
                ),
                "only a publication receipt suppresses": (
                    r"publication receipt",
                    r"successful publication",
                ),
                "review-only run may publish later": (
                    r"review-only[^\n]*publish",
                    r"publish[^\n]*review-only",
                ),
                "failed publication does not suppress": (
                    r"failed publication",
                    r"publication failed",
                ),
            },
        )

    def test_attribution_and_post_merge_follow_up(self):
        self.assert_contract(
            "pr-fleet-review",
            {
                "inherited from base": (r"inherited",),
                "origin commit attribution": (r"origin commit", r"base commit", r"base branch"),
                "introduced by pr": (r"introduced by",),
                "main ci after merge": (r"main ci", r"base[- ]branch ci", r"after (?:the )?merge"),
                "modified test named": (
                    r"modified test",
                    r"test change",
                    r"changed test",
                    r"rewritten test",
                ),
                "follow-up finding": (r"follow-up finding",),
            },
        )


class WatchLoopTemplateEvals(_SkillEval):
    def test_wall_clock_cadence_is_not_change(self):
        self.assert_contract(
            "watch-loop-template",
            {
                "wall clock named": (r"wall-clock", r"timer firing", r"cadence"),
                "unchanged item stays silent": (
                    r"unchanged item[^\n]*never",
                    r"unchanged item[^\n]*silent",
                    r"never re-(?:review|deliver|report)[^\n]*unchanged",
                ),
                "head sha marker": (r"head sha", r"head-sha"),
            },
        )


class MergingGatedPrsEvals(_SkillEval):
    def test_formal_approval_is_a_premerge_prerequisite(self):
        self.assert_contract(
            "merging-gated-prs",
            {
                "approval is a pre-merge prerequisite": (
                    r"formal approv[^\n]*prerequisite",
                    r"prerequisite[^\n]*formal approv",
                ),
                "conditional does not waive approval": (
                    r"does not waive[^\n]*approval",
                    r"never waives[^\n]*approval",
                ),
                "missing approval is reported, not merged": (
                    r"missing[^\n]*report[^\n]*do not merge",
                    r"missing[^\n]*do not merge",
                    r"do not merge[^\n]*missing",
                ),
            },
        )

    def test_effective_reviewer_state_at_merge_instant(self):
        contract = {
            "each reviewer reduced to effective state": (r"effective state",),
            "later approval clears a change request": (
                r"later[^\n]*approved[^\n]*clear",
                r"subsequent[^\n]*approved[^\n]*clear",
                r"approval[^\n]*clears?[^\n]*changes requested",
            ),
            "later dismissal clears a change request": (
                r"dismissed[^\n]*clear",
                r"clear[^\n]*dismiss",
            ),
            "commented changes nothing": (
                r"commented[^\n]*changes nothing",
                r"commented[^\n]*neither",
            ),
            "another reviewer still blocks": (
                r"another reviewer[^\n]*blocks?",
                r"other reviewer[^\n]*outstanding",
            ),
        }
        self.assert_contract("merging-gated-prs", contract)
        self.assert_contract("post-merge-spot-check", contract)

    def test_formal_approval_and_completed_checks_at_merge_instant(self):
        self.assert_contract(
            "merging-gated-prs",
            {
                "formal approval at exact head": (
                    r"formal approval[^\n]*exact head",
                    r"formal approval[^\n]*merged head",
                ),
                "comment approval is not approval": (
                    r"comment-level approval",
                    r"issue-comment approval",
                    r"approval comment",
                ),
                "required checks completed before merge": (
                    r"completed success[^\n]*before",
                    r"completed before the merge",
                    r"merge instant",
                ),
                "pending or failed not green": (
                    r"in[- ]progress",
                    r"queued",
                    r"pending",
                ),
            },
        )


class PostMergeSpotCheckEvals(_SkillEval):
    def test_source_change_breaking_untouched_test_is_introduced(self):
        contract = {
            "untouched test named": (r"untouched test",),
            "source change is the cause": (
                r"source change",
                r"production change",
                r"non-test change",
            ),
            "reproduced on the merged tree": (r"merged tree",),
            "absent on the pre-merge base": (
                r"pre-merge base",
                r"pre-change base",
                r"base before the merge",
            ),
            "attribution follows the causing change": (
                r"causing change",
                r"not (?:because )?the failing test file[^\n]*changed",
                r"regardless of whether[^\n]*test file",
            ),
        }
        self.assert_contract("post-merge-spot-check", contract)
        self.assert_contract("pr-fleet-review", contract)

    def test_main_ci_red_attribution_and_merge_instant_audit(self):
        self.assert_contract(
            "post-merge-spot-check",
            {
                "main ci checked": (r"main ci", r"base[- ]branch ci", r"base branch[^\n]*ci"),
                "introduced attribution": (r"introduced_by_pr", r"introduced by the pr", r"introduced by this pr"),
                "inherited attribution": (r"inherited", r"pre-existing"),
                "merge instant in honour audit": (r"merge instant", r"merge timestamp"),
                "formal approval in honour audit": (r"formal approval",),
                "required checks in honour audit": (r"required check",),
                "modified test on main": (
                    r"modified test",
                    r"test change",
                    r"changed test",
                    r"rewrote[^\n]*test",
                ),
            },
        )


class MergeInstantCheckAuditEvals(_SkillEval):
    """The after-merge audit judges required checks as they stood at merged_at."""

    CORE = {
        "judged as of merged_at": (r"as it stood at `?merged_at",),
        "latest run completed by merge instant": (
            r"latest run[^\n]*completed at or before",
            r"latest run[^\n]*completed[^\n]*merge instant",
        ),
        "merge-time receipt accepted": (r"merge-time receipt",),
        "rerun cannot un-honour": (r"rerun[^\n]*neither[^\n]*overturn",),
        "rerun cannot rescue": (r"rerun[^\n]*rescue",),
        "started but unfinished is pending": (
            r"started but not completed[^\n]*pending",
        ),
    }

    def test_check_state_is_frozen_at_merge_instant(self):
        self.assert_contract("merging-gated-prs", self.CORE)
        self.assert_contract("post-merge-spot-check", self.CORE)
        self.assert_contract("pr-fleet-review", self.CORE)

    def test_pre_merge_census_still_uses_latest_run(self):
        self.assert_contract(
            "merging-gated-prs",
            {"census keeps latest run": (r"pre-merge census[^\n]*latest run",)},
        )
        self.assert_contract(
            "pr-fleet-review",
            {"census keeps latest run": (r"pre-merge census[^\n]*latest run",)},
        )


class SameHeadRequestEvals(_SkillEval):
    """One rule everywhere: a clock never makes an unchanged head due, an
    explicit owner OR author re-review request does (and escapes same-head
    dedup), and repeats without such a request stay suppressed.
    """

    REQUEST_RULE = {
        "owner and author request both named": (
            r"owner or (?:the )?author",
            r"author or (?:the )?owner",
            r"owner request or (?:an )?author request",
            r"author request or (?:an )?owner request",
        ),
        "request escapes same-head dedup": (
            r"(?:unless|except)[^\n]{0,80}(?:owner or (?:the )?author|author or (?:the )?owner)",
            r"(?:owner or (?:the )?author|author or (?:the )?owner)[^\n]{0,80}(?:not suppress|does not suppress|is due|stays due)",
            r"not suppressed[^\n]{0,80}(?:owner or (?:the )?author|author or (?:the )?owner)",
        ),
    }

    CLOCK_RULE = {
        "unchanged head or item named": (r"unchanged head", r"unchanged item"),
        "time alone never triggers": (
            r"never[^\n]*(?:elapsed time|due from|passage of time)",
            r"(?:elapsed time|wall-clock|timer)[^\n]*(?:never|not a|is not)[^\n]*(?:trigger|change|review|due)",
        ),
        "repeat without a request stays suppressed": (
            r"without such a request[^\n]*(?:suppress|silent|held)",
            r"timer[^\n]*(?:suppress|silent|never)",
            r"never queue a timer",
        ),
    }

    def test_pr_fleet_review_request_is_due_and_not_deduplicated(self):
        self.assert_contract(
            "pr-fleet-review",
            {
                **self.REQUEST_RULE,
                **self.CLOCK_RULE,
                "publication stays owner-directed": (
                    r"owner directs publication",
                    r"publication[^\n]*owner",
                    r"owner[^\n]*publication",
                ),
            },
        )

    def test_product_pr_workflow_request_is_due_and_not_deduplicated(self):
        self.assert_contract(
            "product-pr-workflow", {**self.REQUEST_RULE, **self.CLOCK_RULE}
        )

    def test_watch_loop_template_request_is_due_and_not_suppressed(self):
        self.assert_contract(
            "watch-loop-template", {**self.REQUEST_RULE, **self.CLOCK_RULE}
        )

    def test_no_named_skill_keeps_re_review_owner_only(self):
        owner_only = (
            r"unless the owner (?:explicitly )?requests? re-?review",
            r"only the owner (?:may|can) requests? re-?review",
            r"owner-only[^\n]*re-?review",
        )
        for skill in (
            "pr-fleet-review",
            "merging-gated-prs",
            "post-merge-spot-check",
            "watch-loop-template",
            "product-pr-workflow",
        ):
            text = _text(skill)
            for pattern in owner_only:
                with self.subTest(skill=skill, pattern=pattern):
                    self.assertIsNone(
                        re.search(pattern, text),
                        f"{skill}/SKILL.md keeps re-review owner-only: {pattern}",
                    )


class ProductPrWorkflowEvals(_SkillEval):
    def test_same_head_trigger_and_merge_gate_in_umbrella(self):
        self.assert_contract(
            "product-pr-workflow",
            {
                "unchanged head never timer-triggered": (
                    r"unchanged head[^\n]*(?:never|not)",
                    r"elapsed time[^\n]*(?:never|not)[^\n]*head",
                ),
                "one review per pr head": (
                    r"one review per \(pr, head\)",
                    r"at most one review per \(pr, head\)",
                ),
                "formal approval at exact head": (
                    r"formal approval[^\n]*exact head",
                    r"formal approval[^\n]*at the head",
                ),
                "required checks completed before merge": (
                    r"completed success[^\n]*before",
                    r"completed before the merge",
                ),
            },
        )


if __name__ == "__main__":
    unittest.main()
