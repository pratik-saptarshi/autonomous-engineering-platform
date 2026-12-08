from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gh_activity.exporters.repo import build_repository_summary  # noqa: E402
from gh_activity.visual.metrics import (  # noqa: E402
    build_payload,
    build_tab,
    detect_scope,
)


def _activity(**overrides):
    base = {
        "timestamp": "2026-11-20T09:00:00Z",
        "date": "2026-11-20",
        "type": "commit",
        "action": "committed",
        "repository": "octo/repo",
        "author": "alice",
        "is_bot": False,
        "is_private": False,
        "number": "",
        "sha": "abc1234",
        "state": "",
        "title": "subject",
        "additions": 10,
        "deletions": 2,
        "changed_files": 1,
        "url": "https://example.test/c1",
        "details": "",
    }
    base.update(overrides)
    return base


def _legacy_account_payload():
    """A 100% synthetic legacy v1 account export.

    v1 payloads have no ``schema_version``/``scope`` and no per-activity
    ``author``/``is_bot``; the dashboard must still render them.
    """

    legacy_activities = [
        {
            key: value
            for key, value in _activity(type="commit").items()
            if key not in ("author", "is_bot")
        },
        {
            key: value
            for key, value in _activity(
                type="issue",
                timestamp="2026-11-20T11:00:00Z",
                url="https://example.test/i",
                details="labels=bug",
            ).items()
            if key not in ("author", "is_bot")
        },
    ]
    return {
        "metadata": {
            "username": "octocat",
            "from_utc": "2026-11-19T00:00:00Z",
            "to_utc": "2026-11-21T00:00:00Z",
        },
        "summary": {
            "total_activities_exported": 2,
            "counts_by_type": {"commit": 1, "issue": 1},
            "github_contribution_totals": {
                "total_contributions": 5,
                "commits": 3,
                "pull_requests": 1,
                "issues": 1,
                "pull_request_reviews": 0,
                "repositories_created": 0,
                "restricted_contributions": 0,
            },
            "by_repository": [
                {
                    "repository": "octo/repo",
                    "is_private": False,
                    "total": 2,
                    "commit": 1,
                    "pull_request": 0,
                    "issue": 1,
                    "pull_request_review": 0,
                    "repository_created": 0,
                    "pr_comment": 0,
                    "issue_comment": 0,
                    "release": 0,
                }
            ],
            "daily_calendar": [
                {"date": "2026-11-19", "github_contributions": 0},
                {"date": "2026-11-20", "github_contributions": 3},
                {"date": "2026-11-21", "github_contributions": 2},
            ],
        },
        "activities": legacy_activities,
    }


def _repo_payload(activities, from_iso="2026-11-17T00:00:00Z", to_iso="2026-11-23T00:00:00Z"):
    from_dt = datetime(2026, 11, 17, tzinfo=timezone.utc)
    to_dt = datetime(2026, 11, 23, tzinfo=timezone.utc)
    summary = build_repository_summary(activities, from_dt, to_dt)
    return {
        "metadata": {
            "schema_version": "2.0",
            "scope": "repository",
            "repository": "octo/repo",
            "description": "test repo",
            "is_private": False,
            "url": "https://example.test/octo/repo",
            "default_branch": "main",
            "primary_language": "Python",
            "stars": 10,
            "forks": 2,
            "generated_at": to_iso,
            "window_days": 7,
            "from_utc": from_iso,
            "to_utc": to_iso,
            "include_comments": True,
            "sources": [],
        },
        "summary": summary,
        "activities": activities,
    }


def _synthetic_activities():
    return [
        _activity(type="commit", author="alice", is_bot=False),
        _activity(
            type="commit",
            author="alice",
            is_bot=False,
            timestamp="2026-11-21T09:00:00Z",
            date="2026-11-21",
            url="https://example.test/c2",
        ),
        _activity(
            type="pull_request",
            author="alice",
            is_bot=False,
            number=4,
            state="MERGED",
            additions=20,
            deletions=5,
            changed_files=3,
            timestamp="2026-11-20T10:00:00Z",
            url="https://example.test/pr4",
            details="merged_at=2026-11-20T15:00:00Z",
        ),
        _activity(
            type="pull_request",
            author="dependabot[bot]",
            is_bot=True,
            number=5,
            state="OPEN",
            additions=2,
            deletions=1,
            changed_files=1,
            timestamp="2026-11-21T10:00:00Z",
            date="2026-11-21",
            url="https://example.test/pr5",
            details="",
        ),
        _activity(
            type="issue",
            author="bob",
            is_bot=False,
            number=6,
            state="CLOSED",
            timestamp="2026-11-22T10:00:00Z",
            date="2026-11-22",
            url="https://example.test/i6",
            details="labels=bug,help wanted; closed_at=2026-11-22T11:00:00Z",
        ),
        _activity(
            type="issue",
            author="carol",
            is_bot=False,
            number=7,
            state="OPEN",
            timestamp="2026-11-22T12:00:00Z",
            date="2026-11-22",
            url="https://example.test/i7",
            details="labels=bug",
        ),
        _activity(
            type="pull_request_review",
            author="bob",
            is_bot=False,
            number=4,
            state="APPROVED",
            timestamp="2026-11-22T13:00:00Z",
            date="2026-11-22",
            url="https://example.test/r1",
        ),
        _activity(
            type="release",
            author="alice",
            is_bot=False,
            state="PUBLISHED",
            timestamp="2026-11-23T00:00:00Z",
            date="2026-11-23",
            url="https://example.test/rel1",
        ),
    ]


class ScopeTests(unittest.TestCase):
    def test_legacy_v1_account_detected_without_scope(self):
        data = {"metadata": {"username": "x"}, "summary": {}, "activities": []}
        self.assertEqual(detect_scope(data), "account")

    def test_v2_scopes_are_explicit(self):
        self.assertEqual(
            detect_scope({"metadata": {"scope": "account"}}), "account"
        )
        self.assertEqual(
            detect_scope({"metadata": {"scope": "repository"}}), "repository"
        )

    def test_repository_detected_from_summary_shape(self):
        data = {"metadata": {}, "summary": {"by_contributor": []}, "activities": []}
        self.assertEqual(detect_scope(data), "repository")


class LegacyAccountMetricsTests(unittest.TestCase):
    def test_legacy_payload_builds_account_tab(self):
        data = _legacy_account_payload()

        tab = build_tab(data)
        self.assertEqual(tab["kind"], "account")
        self.assertEqual(tab["id"], "account")
        self.assertEqual(set(tab["bundles"]), {"all"})

        bundle = tab["bundles"]["all"]
        summary = data["summary"]
        self.assertEqual(
            bundle["total_rows"], summary["total_activities_exported"]
        )
        self.assertEqual(
            bundle["gh_total"],
            summary["github_contribution_totals"]["total_contributions"],
        )
        self.assertEqual(
            len(bundle["daily"]), len(summary["daily_calendar"])
        )
        self.assertEqual(
            bundle["count_total"], summary["total_activities_exported"]
        )
        self.assertLessEqual(len(bundle["repo_rows"]), 8)
        self.assertTrue(bundle["has_gh"])
        # Legacy rows carry GitHub contribution counts in the daily calendar.
        self.assertTrue(
            any(row["github_contributions"] > 0 for row in bundle["daily"])
        )

    def test_synthetic_account_payload(self):
        data = {
            "metadata": {
                "scope": "account",
                "username": "alice",
                "from_utc": "2026-11-19T00:00:00Z",
                "to_utc": "2026-11-21T00:00:00Z",
            },
            "summary": {
                "total_activities_exported": 2,
                "counts_by_type": {"commit": 1, "issue": 1},
                "github_contribution_totals": {
                    "total_contributions": 3,
                    "commits": 1,
                },
                "by_repository": [
                    {
                        "repository": "octo/repo",
                        "is_private": False,
                        "total": 2,
                        "commit": 1,
                        "issue": 1,
                        "pull_request": 0,
                        "pull_request_review": 0,
                        "repository_created": 0,
                        "pr_comment": 0,
                        "issue_comment": 0,
                    }
                ],
                "daily_calendar": [
                    {"date": "2026-11-20", "github_contributions": 3}
                ],
            },
            "activities": [
                _activity(type="commit", date="2026-11-20"),
                _activity(
                    type="issue",
                    date="2026-11-20",
                    timestamp="2026-11-20T11:00:00Z",
                    url="https://example.test/i",
                ),
            ],
        }
        tab = build_tab(data)
        bundle = tab["bundles"]["all"]
        self.assertEqual(bundle["total_rows"], 2)
        self.assertEqual(bundle["gh_total"], 3)
        self.assertEqual(bundle["repo_rows"][0]["name"], "octo/repo")
        self.assertEqual(bundle["daily"][1]["github_contributions"], 3)


class RepositoryMetricsTests(unittest.TestCase):
    def setUp(self):
        self.activities = _synthetic_activities()
        self.data = _repo_payload(self.activities)
        self.tab = build_tab(self.data)
        self.all_bundle = self.tab["bundles"]["all"]
        self.human_bundle = self.tab["bundles"]["humans_only"]

    def test_two_complete_bundles(self):
        self.assertEqual(self.tab["kind"], "repository")
        self.assertEqual(set(self.tab["bundles"]), {"all", "humans_only"})
        self.assertEqual(self.all_bundle["total_rows"], 8)
        self.assertEqual(self.human_bundle["total_rows"], 7)
        self.assertLess(
            self.human_bundle["count_total"], self.all_bundle["count_total"]
        )
        self.assertEqual(self.human_bundle["pr_total"], 1)
        self.assertEqual(self.all_bundle["pr_total"], 2)
        self.assertEqual(
            self.tab["repo"]["name"], "octo/repo"
        )
        self.assertEqual(self.tab["repo"]["language"], "Python")

    def test_median_merge_hours_from_details(self):
        # PR #4 was opened 10:00 and merged 15:00 on the same day.
        self.assertEqual(self.all_bundle["median_merge_hours"], 5.0)
        self.assertEqual(self.human_bundle["median_merge_hours"], 5.0)
        self.assertEqual(self.all_bundle["pr_merged"], 1)

    def test_labels_parsed_from_details(self):
        self.assertEqual(
            self.all_bundle["labels"],
            [["bug", 2], ["help wanted", 1]],
        )
        self.assertEqual(self.human_bundle["releases_count"], 1)

    def test_top_contributors_and_bot_flags(self):
        rows = self.all_bundle["contributor_rows"]
        self.assertEqual(rows[0]["name"], "alice")
        self.assertEqual(rows[0]["total"], 4)
        dependabot = [row for row in rows if row["name"] == "dependabot[bot]"]
        self.assertEqual(len(dependabot), 1)
        self.assertTrue(dependabot[0]["is_bot"])
        self.assertEqual(
            len(self.human_bundle["contributor_rows"]), 3
        )

    def test_activity_type_counts_and_scaling(self):
        type_rows = {row["type"]: row for row in self.all_bundle["type_rows"]}
        self.assertEqual(type_rows["commit"]["count"], 2)
        self.assertEqual(type_rows["issue"]["count"], 2)
        self.assertAlmostEqual(type_rows["commit"]["pct"], 25.0)
        self.assertEqual(self.all_bundle["count_total"], 8)

    def test_cadence_utc_totals(self):
        cadence = self.all_bundle["cadence"]
        self.assertEqual(sum(cadence["dow"]), 8)
        self.assertEqual(sum(cadence["hour"]), 8)
        # All synthetic timestamps are within a narrow UTC range.
        self.assertGreaterEqual(cadence["peak_hour"], 9)
        self.assertLessEqual(cadence["peak_hour"], 15)
        self.assertIn("peak_window_start", cadence)
        self.assertIn("peak_window_end", cadence)

    def test_daily_rows_include_active_contributors(self):
        daily = self.all_bundle["daily"]
        self.assertEqual(len(daily), 7)
        self.assertTrue(all("active_contributors" in row for row in daily))
        self.assertNotIn("github_contributions", daily[0])

    def test_outcomes(self):
        self.assertEqual(self.all_bundle["issue_total"], 2)
        self.assertEqual(self.all_bundle["issues_closed"], 1)
        self.assertEqual(self.all_bundle["review_total"], 1)
        self.assertEqual(self.all_bundle["release_total"], 1)
        # The Pull Requests diff summary is PR-only; commit churn is kept in
        # separate fields so merged PR commits are never double-counted.
        self.assertEqual(self.all_bundle["pr_additions"], 22)
        self.assertEqual(self.all_bundle["pr_deletions"], 6)
        self.assertEqual(self.all_bundle["pr_changed_files"], 4)
        self.assertEqual(self.all_bundle["additions"], 22)
        self.assertEqual(self.all_bundle["deletions"], 6)
        self.assertEqual(self.all_bundle["changed_files"], 4)
        self.assertEqual(self.all_bundle["commit_additions"], 20)
        self.assertEqual(self.all_bundle["commit_deletions"], 4)
        self.assertEqual(self.all_bundle["commit_count"], 2)
        # Humans-only PR #4 alone is 20/5 across 3 files.
        self.assertEqual(self.human_bundle["additions"], 20)
        self.assertEqual(self.human_bundle["deletions"], 5)
        self.assertEqual(self.human_bundle["changed_files"], 3)
        self.assertEqual(self.human_bundle["commit_count"], 2)


class AccountDiffTests(unittest.TestCase):
    def test_account_diff_summary_is_pr_only(self):
        data = {
            "metadata": {
                "scope": "account",
                "username": "alice",
                "from_utc": "2026-11-19T00:00:00Z",
                "to_utc": "2026-11-21T00:00:00Z",
            },
            "summary": {},
            "activities": [
                _activity(type="commit", additions=10, deletions=2, changed_files=1),
                _activity(
                    type="pull_request",
                    number=9,
                    state="MERGED",
                    additions=7,
                    deletions=3,
                    changed_files=2,
                    details="merged_at=2026-11-20T12:00:00Z",
                ),
            ],
        }
        bundle = build_tab(data)["bundles"]["all"]
        self.assertEqual(bundle["pr_additions"], 7)
        self.assertEqual(bundle["pr_deletions"], 3)
        self.assertEqual(bundle["pr_changed_files"], 2)
        self.assertEqual(bundle["additions"], 7)
        self.assertEqual(bundle["deletions"], 3)
        self.assertEqual(bundle["changed_files"], 2)
        self.assertEqual(bundle["commit_additions"], 10)
        self.assertEqual(bundle["commit_deletions"], 2)
        self.assertEqual(bundle["commit_count"], 1)


class PayloadTests(unittest.TestCase):
    def test_combined_payload_has_two_tabs(self):
        account = {
            "metadata": {
                "scope": "account",
                "username": "alice",
                "from_utc": "2026-11-19T00:00:00Z",
                "to_utc": "2026-11-21T00:00:00Z",
            },
            "summary": {},
            "activities": [],
        }
        payload = build_payload([account, _repo_payload([])])
        self.assertEqual(payload["tab_count"], 2)
        self.assertEqual(payload["tabs"][0]["label"], "Account \u00b7 alice")
        self.assertEqual(
            payload["tabs"][1]["label"], "Repository \u00b7 octo/repo"
        )


if __name__ == "__main__":
    unittest.main()
