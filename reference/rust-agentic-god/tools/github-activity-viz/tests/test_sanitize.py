from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gh_activity.exporters.account import build_account_summary  # noqa: E402
from gh_activity.exporters.repo import build_repository_summary  # noqa: E402
from gh_activity.exporters.sanitize import (  # noqa: E402
    Anonymizer,
    filter_private_activities,
    sanitize_payload,
)

FROM_DT = datetime(2026, 11, 16, tzinfo=timezone.utc)
TO_DT = datetime(2026, 11, 22, tzinfo=timezone.utc)


def _activity(**overrides):
    base = {
        "timestamp": "2026-11-20T09:00:00Z",
        "date": "2026-11-20",
        "type": "commit",
        "action": "committed",
        "repository": "octo/widget",
        "author": "alice",
        "is_bot": False,
        "is_private": False,
        "number": "",
        "sha": "abc1234",
        "state": "",
        "title": "A sensitive commit subject",
        "additions": 10,
        "deletions": 2,
        "changed_files": 1,
        "url": "https://example.test/secret/commit/abc1234",
        "details": "full_sha=abc1234deadbeef",
    }
    base.update(overrides)
    return base


def _account_activities():
    return [
        _activity(),
        _activity(
            type="commit",
            repository="octo/secret",
            is_private=True,
            timestamp="2026-11-20T10:00:00Z",
            url="https://example.test/secret/commit/priv",
            title="Private commit subject",
        ),
        _activity(
            type="pull_request",
            number=7,
            state="MERGED",
            timestamp="2026-11-20T11:00:00Z",
            url="https://example.test/secret/pull/7",
            title="Sensitive PR title",
            details="merged_at=2026-11-20T15:00:00Z",
        ),
        _activity(
            type="issue",
            author="bob",
            number=8,
            state="CLOSED",
            timestamp="2026-11-20T12:00:00Z",
            url="https://example.test/secret/issues/8",
            title="Sensitive issue title",
            details="labels=bug,ui; closed_at=2026-11-21T09:00:00Z",
        ),
        _activity(
            type="pull_request_review",
            author="bob",
            number=7,
            state="APPROVED",
            timestamp="2026-11-20T13:00:00Z",
            url="https://example.test/secret/pull/7#review",
            title="Sensitive PR title",
            details="This prose review body must not survive anonymization.",
        ),
    ]


def _contrib_collection(activities):
    repo_counts = {}
    for act in activities:
        if act["type"] == "commit":
            repo_counts[act["repository"]] = repo_counts.get(act["repository"], 0) + 1
    return {
        "totalCommitContributions": sum(repo_counts.values()),
        "totalIssueContributions": sum(1 for a in activities if a["type"] == "issue"),
        "totalPullRequestContributions": sum(
            1 for a in activities if a["type"] == "pull_request"
        ),
        "totalPullRequestReviewContributions": sum(
            1 for a in activities if a["type"] == "pull_request_review"
        ),
        "totalRepositoryContributions": 0,
        "restrictedContributionsCount": 0,
        "contributionCalendar": {
            "totalContributions": 9,
            "weeks": [
                {
                    "contributionDays": [
                        {"date": "2026-11-20", "contributionCount": 9}
                    ]
                }
            ],
        },
        "commitContributionsByRepository": [
            {
                "repository": {
                    "nameWithOwner": repo,
                    "isPrivate": repo == "octo/secret",
                },
                "contributions": {"totalCount": count},
            }
            for repo, count in sorted(repo_counts.items())
        ],
    }


def _account_payload():
    activities = _account_activities()
    summary = build_account_summary(
        activities,
        _contrib_collection(activities),
        FROM_DT,
        TO_DT,
    )
    return {
        "metadata": {
            "schema_version": "2.0",
            "scope": "account",
            "username": "octocat",
            "name": "The Octocat",
            "profile_url": "https://example.test/octocat",
            "from_utc": "2026-11-16T00:00:00Z",
            "to_utc": "2026-11-22T00:00:00Z",
        },
        "summary": summary,
        "activities": activities,
    }


def _repo_payload():
    activities = [
        _activity(type="commit", author="alice"),
        _activity(
            type="commit",
            author="bob",
            timestamp="2026-11-20T10:00:00Z",
            url="https://example.test/secret/c2",
        ),
        _activity(
            type="pull_request",
            author="carol",
            number=9,
            state="MERGED",
            timestamp="2026-11-20T11:00:00Z",
            url="https://example.test/secret/pr9",
            title="Secret PR",
            details="merged_at=2026-11-20T16:00:00Z",
        ),
        _activity(
            type="issue",
            author="dependabot[bot]",
            is_bot=True,
            number=10,
            state="OPEN",
            timestamp="2026-11-20T12:00:00Z",
            url="https://example.test/secret/i10",
            title="Secret issue",
            details="labels=dependencies",
        ),
        _activity(
            type="pull_request_review",
            author="bob",
            number=9,
            state="COMMENTED",
            timestamp="2026-11-20T13:00:00Z",
            url="https://example.test/secret/r9",
            title="Secret PR",
            details="A private review comment with prose.",
        ),
        _activity(
            type="release",
            author="carol",
            state="PUBLISHED",
            timestamp="2026-11-20T14:00:00Z",
            url="https://example.test/secret/rel",
            title="v2.0.0",
            details="tag=v2.0.0",
        ),
    ]
    return {
        "metadata": {
            "schema_version": "2.0",
            "scope": "repository",
            "repository": "octo/widget",
            "description": "Private repository description",
            "is_private": False,
            "url": "https://example.test/secret/octo/widget",
            "default_branch": "main",
            "primary_language": "Python",
            "from_utc": "2026-11-16T00:00:00Z",
            "to_utc": "2026-11-22T00:00:00Z",
        },
        "summary": build_repository_summary(activities, FROM_DT, TO_DT),
        "activities": activities,
    }


class ExcludePrivateTests(unittest.TestCase):
    def test_account_private_activity_and_repos_removed(self):
        payload = _account_payload()
        filtered = filter_private_activities(payload)

        self.assertEqual(
            [act["repository"] for act in filtered["activities"]],
            ["octo/widget", "octo/widget", "octo/widget", "octo/widget"],
        )
        repos = {row["repository"] for row in filtered["summary"]["by_repository"]}
        self.assertEqual(repos, {"octo/widget"})
        graphql_repos = {
            row["repository"]
            for row in filtered["summary"]["commits_by_repository_graphql"]
        }
        self.assertEqual(graphql_repos, {"octo/widget"})
        self.assertEqual(filtered["summary"]["total_activities_exported"], 4)
        # GitHub contribution totals include private work and are preserved.
        self.assertEqual(
            filtered["summary"]["github_contribution_totals"],
            payload["summary"]["github_contribution_totals"],
        )
        # The caller's payload is never mutated.
        self.assertEqual(len(payload["activities"]), 5)

    def test_repository_private_metadata_yields_empty_summary(self):
        payload = _repo_payload()
        payload["metadata"]["is_private"] = True
        filtered = sanitize_payload(payload, exclude_private=True)
        self.assertEqual(filtered["activities"], [])
        self.assertEqual(filtered["summary"]["total_activities_exported"], 0)


class AnonymizeAccountTests(unittest.TestCase):
    def setUp(self):
        self.filtered = sanitize_payload(
            _account_payload(), anonymize=True, exclude_private=True
        )
        self.dump = json.dumps(self.filtered)

    def test_people_and_repositories_are_pseudonymized(self):
        authors = {act["author"] for act in self.filtered["activities"]}
        self.assertEqual(authors, {"user-1", "user-2"})
        self.assertNotIn("alice", self.dump)
        self.assertNotIn("bob", self.dump)
        self.assertNotIn("octocat", self.dump)
        self.assertNotIn("octo/", self.dump)
        repos = {row["repository"] for row in self.filtered["summary"]["by_repository"]}
        self.assertTrue(all(repo.startswith("org-") for repo in repos))
        self.assertTrue(
            self.filtered["metadata"]["username"].startswith("user-")
        )
        self.assertIsNone(self.filtered["metadata"]["name"])
        self.assertEqual(self.filtered["metadata"]["profile_url"], "")

    def test_free_text_redacted_and_structured_details_preserved(self):
        by_type = {act["type"]: act for act in self.filtered["activities"]}
        self.assertEqual(by_type["commit"]["title"], "[redacted]")
        self.assertEqual(by_type["pull_request"]["title"], "pull_request #7")
        for act in self.filtered["activities"]:
            self.assertEqual(act["url"], "")
            self.assertNotIn("secret", act["title"].lower())
        self.assertEqual(
            by_type["pull_request"]["details"],
            "merged_at=2026-11-20T15:00:00Z",
        )
        self.assertEqual(
            by_type["issue"]["details"],
            "labels=bug,ui; closed_at=2026-11-21T09:00:00Z",
        )
        # Prose review bodies are dropped, not just truncated.
        self.assertEqual(by_type["pull_request_review"]["details"], "")

    def test_summary_recomputed_with_pseudonyms(self):
        summary = self.filtered["summary"]
        self.assertEqual(summary["total_activities_exported"], 4)
        self.assertEqual(
            set(summary["counts_by_type"]),
            {"commit", "issue", "pull_request", "pull_request_review"},
        )
        for row in summary["commits_by_repository_graphql"]:
            self.assertTrue(row["repository"].startswith("org-"))


class AnonymizeRepositoryTests(unittest.TestCase):
    def setUp(self):
        self.original = _repo_payload()
        self.safe = sanitize_payload(self.original, anonymize=True)

    def test_contributors_are_pseudonymized_and_bots_suffixed(self):
        rows = {row["author"]: row for row in self.safe["summary"]["by_contributor"]}
        self.assertEqual(
            set(rows), {"user-1", "user-2", "user-3", "bot-1[bot]"}
        )
        self.assertTrue(rows["bot-1[bot]"]["is_bot"])
        self.assertFalse(rows["user-1"]["is_bot"])

    def test_metadata_is_cleared(self):
        meta = self.safe["metadata"]
        self.assertEqual(meta["repository"], "org-1/repo-1")
        self.assertEqual(meta["description"], "")
        self.assertEqual(meta["url"], "")
        self.assertEqual(self.safe["activities"][0]["repository"], "org-1/repo-1")

    def test_details_survive_and_prose_is_dropped(self):
        by_type = {act["type"]: act for act in self.safe["activities"]}
        self.assertEqual(by_type["release"]["details"], "tag=v2.0.0")
        self.assertEqual(by_type["issue"]["details"], "labels=dependencies")
        self.assertEqual(by_type["pull_request"]["details"], "merged_at=2026-11-20T16:00:00Z")
        self.assertEqual(by_type["pull_request_review"]["details"], "")

    def test_daily_contributors_are_pseudonymized(self):
        for row in self.safe["summary"]["daily_calendar"]:
            for name in row["active_contributors"]:
                self.assertTrue(
                    name.startswith("user-") or name.startswith("bot-"),
                    name,
                )

    def test_original_payload_not_mutated(self):
        self.assertEqual(self.original["metadata"]["repository"], "octo/widget")
        self.assertEqual(self.original["activities"][0]["author"], "alice")


class SharedAnonymizerTests(unittest.TestCase):
    def test_same_person_maps_consistently_across_payloads(self):
        account = _account_payload()
        account["metadata"]["username"] = "alice"
        repo = _repo_payload()
        mapper = Anonymizer()
        safe_account = sanitize_payload(
            account, anonymize=True, anonymizer=mapper
        )
        safe_repo = sanitize_payload(repo, anonymize=True, anonymizer=mapper)
        account_alice = next(
            act["author"]
            for act in safe_account["activities"]
            if act["type"] == "commit"
        )
        repo_alice = next(
            act["author"]
            for act in safe_repo["activities"]
            if act["type"] == "commit"
        )
        self.assertEqual(account_alice, repo_alice)
        self.assertEqual(safe_account["metadata"]["username"], account_alice)


if __name__ == "__main__":
    unittest.main()
