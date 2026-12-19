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
