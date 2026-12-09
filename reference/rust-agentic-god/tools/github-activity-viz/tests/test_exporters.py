from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gh_activity import github_client  # noqa: E402
from gh_activity.exporters import account as account_mod  # noqa: E402
from gh_activity.exporters import repo as repo_mod  # noqa: E402
from gh_activity.exporters.common import (  # noqa: E402
    CSV_COLUMNS,
    build_daily_rows,
    dedupe_and_sort,
    detect_bot,
    write_csv,
    write_json,
)

NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)


def _activity(**overrides):
    base = {
        "timestamp": "2026-11-20T10:00:00Z",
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
        "additions": 1,
        "deletions": 1,
        "changed_files": 1,
        "url": "https://example.test/x",
        "details": "",
    }
    base.update(overrides)
    return base


def _account_overview():
    return {
        "login": "octo",
        "name": "Octo Cat",
        "url": "https://example.test/octo",
        "contributionsCollection": {
            "totalCommitContributions": 3,
            "totalIssueContributions": 1,
            "totalPullRequestContributions": 2,
            "totalPullRequestReviewContributions": 1,
            "totalRepositoryContributions": 0,
            "restrictedContributionsCount": 0,
            "contributionCalendar": {
                "totalContributions": 7,
                "weeks": [
                    {
                        "contributionDays": [
                            {"date": "2026-11-24", "contributionCount": 4},
                            {"date": "2026-11-25", "contributionCount": 3},
                        ]
                    }
                ],
            },
            "commitContributionsByRepository": [
                {
                    "repository": {
                        "nameWithOwner": "octo/repo",
                        "isPrivate": False,
                        "url": "https://example.test/octo/repo",
                    },
                    "contributions": {"totalCount": 3},
                }
            ],
        },
    }


def _repo_payload_activities():
    return [
        _activity(
            type="commit",
            author="alice",
            is_bot=False,
            additions=10,
            deletions=2,
            url="https://example.test/c1",
        ),
        _activity(
            type="pull_request",
            author="dependabot[bot]",
            is_bot=True,
            number=5,
            state="MERGED",
            additions=4,
            deletions=1,
            changed_files=2,
            timestamp="2026-11-21T09:00:00Z",
            date="2026-11-21",
            url="https://example.test/pr5",
            details="merged_at=2026-11-21T12:00:00Z",
        ),
        _activity(
            type="issue",
            author="bob",
            is_bot=False,
            number=6,
            state="CLOSED",
            timestamp="2026-11-22T09:00:00Z",
            date="2026-11-22",
            url="https://example.test/i6",
            details="labels=bug,urgent; closed_at=2026-11-22T10:00:00Z",
        ),
        _activity(
            type="pull_request_review",
            author="bob",
            is_bot=False,
            number=5,
            state="APPROVED",
            timestamp="2026-11-22T11:00:00Z",
            date="2026-11-22",
            url="https://example.test/r1",
        ),
        _activity(
            type="release",
            author="alice",
            is_bot=False,
            state="PUBLISHED",
            timestamp="2026-11-23T09:00:00Z",
            date="2026-11-23",
            url="https://example.test/rel1",
        ),
        _activity(
            type="pr_comment",
            author="coderabbitai[bot]",
            is_bot=True,
            number=5,
            timestamp="2026-11-23T10:00:00Z",
            date="2026-11-23",
            url="https://example.test/comment1",
        ),
    ]


class BotDetectionTests(unittest.TestCase):
    def test_empty_logins(self):
        self.assertEqual(detect_bot(None), ("unknown", False))
        self.assertEqual(detect_bot(""), ("unknown", False))
        self.assertEqual(detect_bot("   "), ("unknown", False))

    def test_graphql_and_rest_bot_logins_merge(self):
        graphql = detect_bot("sourcery-ai", "Bot")
        rest = detect_bot("sourcery-ai[bot]", "Bot")
        self.assertEqual(graphql, ("sourcery-ai[bot]", True))
        self.assertEqual(graphql, rest)

    def test_known_bot_logins_without_suffix(self):
        self.assertEqual(detect_bot("dependabot"), ("dependabot[bot]", True))
        self.assertEqual(detect_bot("Renovate"), ("Renovate[bot]", True))

    def test_humans_are_untouched(self):
        self.assertEqual(detect_bot("alice", "User"), ("alice", False))
        self.assertEqual(detect_bot("bob"), ("bob", False))


class SerializationTests(unittest.TestCase):
    def test_dedupe_and_sort_newest_first(self):
        items = [
            _activity(url="a", timestamp="2026-11-20T10:00:00Z"),
            _activity(url="a", timestamp="2026-11-20T10:00:00Z"),
            _activity(url="b", timestamp="2026-11-22T10:00:00Z"),
            _activity(url="c", timestamp="2026-11-21T10:00:00Z"),
        ]
        out = dedupe_and_sort(items)
        self.assertEqual([row["url"] for row in out], ["b", "c", "a"])

    def test_csv_round_trip_has_17_columns(self):
        rows = [
            _activity(),
            _activity(
                type="pull_request",
                is_bot=True,
                author="dependabot[bot]",
                number=3,
                state="OPEN",
                url="https://example.test/pr3",
            ),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = write_csv(Path(tmp) / "out.csv", rows)
            with path.open(newline="", encoding="utf-8") as handle:
                reader = csv.DictReader(handle)
                self.assertEqual(reader.fieldnames, CSV_COLUMNS)
                self.assertEqual(len(reader.fieldnames), 17)
                parsed = list(reader)
            self.assertEqual(len(parsed), 2)
            self.assertEqual(parsed[1]["author"], "dependabot[bot]")
            self.assertEqual(parsed[1]["is_bot"], "true")
            self.assertEqual(parsed[1]["type"], "pull_request")

    def test_json_writer_round_trips(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(Path(tmp) / "out.json", {"a": [1, 2], "b": "x"})
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"a": [1, 2], "b": "x"})

    def test_build_daily_rows_fills_window_and_contributors(self):
        activities = [
            _activity(date="2026-11-20", author="alice", type="commit"),
            _activity(date="2026-11-20", author="bob", type="issue"),
            _activity(date="2026-11-21", author="alice", type="pull_request"),
        ]
        from_dt = datetime(2026, 11, 19, tzinfo=timezone.utc)
        to_dt = datetime(2026, 11, 21, tzinfo=timezone.utc)
        rows = build_daily_rows(
            activities,
            from_dt,
            to_dt,
            calendar={"2026-11-20": 7},
            contributors=True,
        )
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["exported_total"], 0)
        self.assertEqual(rows[1]["github_contributions"], 7)
        self.assertEqual(rows[1]["exported_total"], 2)
        self.assertEqual(rows[1]["active_contributors"], ["alice", "bob"])
        self.assertEqual(rows[2]["pull_request"], 1)


class AccountExporterTests(unittest.TestCase):
    def test_export_orchestration_and_v2_schema(self):
        pulls = [
            _activity(
                type="pull_request",
                number=1,
                state="MERGED",
                timestamp="2026-11-24T10:00:00Z",
                date="2026-11-24",
                url="https://example.test/pr1",
                details="merged_at=2026-11-24T12:00:00Z",
            )
        ]
        issues = [
            _activity(
                type="issue",
                number=2,
                state="OPEN",
                timestamp="2026-11-25T10:00:00Z",
                date="2026-11-25",
                url="https://example.test/i2",
            )
        ]
        reviews = [
            _activity(
                type="pull_request_review",
                number=1,
                state="APPROVED",
                timestamp="2026-11-25T11:00:00Z",
                date="2026-11-25",
                url="https://example.test/r1",
            )
        ]
        repos = [
            _activity(
                type="repository_created",
                repository="octo/new",
                state="SOURCE",
                timestamp="2026-11-25T12:00:00Z",
                date="2026-11-25",
                url="https://example.test/new",
            )
        ]
        comments = [
            _activity(
                type="pr_comment",
                timestamp="2026-11-25T13:00:00Z",
                date="2026-11-25",
                url="https://example.test/c1",
            )
        ]
        commits = [
            _activity(
                type="commit",
                timestamp="2026-11-24T09:00:00Z",
                date="2026-11-24",
                url="https://example.test/c0",
            )
        ]

        with mock.patch.object(account_mod, "fetch_overview", return_value=_account_overview()), \
             mock.patch.object(account_mod, "fetch_pull_requests", return_value=pulls), \
             mock.patch.object(account_mod, "fetch_issues", return_value=issues), \
             mock.patch.object(account_mod, "fetch_pr_reviews", return_value=reviews), \
             mock.patch.object(account_mod, "fetch_repositories_created", return_value=repos), \
             mock.patch.object(account_mod, "fetch_issue_comments", return_value=comments) as comments_mock, \
             mock.patch.object(account_mod, "fetch_repo_commits", return_value=commits):
            payload = account_mod.export_account_activity(
                user="octo", days=5, include_comments=True, now=NOW
            )

        meta = payload["metadata"]
        self.assertEqual(meta["schema_version"], "2.0")
        self.assertEqual(meta["scope"], "account")
        self.assertEqual(meta["username"], "octo")
        self.assertEqual(meta["window_days"], 5)
        self.assertTrue(meta["include_comments"])
        comments_mock.assert_called_once()

        self.assertEqual(payload["summary"]["total_activities_exported"], 6)
        self.assertEqual(payload["summary"]["counts_by_type"]["commit"], 1)
        self.assertEqual(
            payload["summary"]["github_contribution_totals"]["total_contributions"], 7
        )
        # The rolling window is five days plus the current day.
        self.assertEqual(len(payload["summary"]["daily_calendar"]), 6)
        for act in payload["activities"]:
            self.assertEqual(act["author"], "octo")
            self.assertFalse(act["is_bot"])

    def test_no_comments_skips_comment_source(self):
        with mock.patch.object(account_mod, "fetch_overview", return_value=_account_overview()), \
             mock.patch.object(account_mod, "fetch_pull_requests", return_value=[]), \
             mock.patch.object(account_mod, "fetch_issues", return_value=[]), \
             mock.patch.object(account_mod, "fetch_pr_reviews", return_value=[]), \
             mock.patch.object(account_mod, "fetch_repositories_created", return_value=[]), \
             mock.patch.object(account_mod, "fetch_issue_comments") as comments_mock, \
             mock.patch.object(account_mod, "fetch_repo_commits", return_value=[]):
            payload = account_mod.export_account_activity(
                user="octo", days=3, include_comments=False, now=NOW
            )
        comments_mock.assert_not_called()
        self.assertNotIn(
            "graphql:issueComments", payload["metadata"]["sources"]
        )


class RepositoryExporterTests(unittest.TestCase):
    def _meta(self):
        return {
            "nameWithOwner": "octo/repo",
            "description": "A repo",
            "isPrivate": False,
            "url": "https://example.test/octo/repo",
            "defaultBranchRef": {"name": "main"},
            "primaryLanguage": {"name": "Python"},
            "stargazerCount": 12,
            "forkCount": 3,
        }

    def test_rejects_malformed_repository(self):
        for value in ("repo", "owner/", "/name", "a/b/c", "bad name/x"):
            with self.assertRaises(ValueError):
                repo_mod.export_repository_activity(value, days=7)

    def test_export_orchestration_summary_and_filters(self):
        acts = _repo_payload_activities()
        with mock.patch.object(repo_mod, "fetch_repository_meta", return_value=self._meta()), \
             mock.patch.object(repo_mod, "fetch_repository_commits", return_value=[acts[0]]), \
             mock.patch.object(repo_mod, "fetch_repository_pull_requests", return_value=[acts[1]]), \
             mock.patch.object(repo_mod, "fetch_repository_issues", return_value=[acts[2]]), \
             mock.patch.object(repo_mod, "fetch_repository_releases", return_value=[acts[4]]), \
             mock.patch.object(repo_mod, "fetch_repository_comments", return_value=[acts[5]]):
            payload = repo_mod.export_repository_activity(
                "octo/repo", days=7, include_comments=True
            )

        meta = payload["metadata"]
        self.assertEqual(meta["schema_version"], "2.0")
        self.assertEqual(meta["scope"], "repository")
        self.assertEqual(meta["repository"], "octo/repo")
        self.assertEqual(meta["primary_language"], "Python")
        self.assertEqual(meta["default_branch"], "main")

        summary = payload["summary"]
        self.assertEqual(summary["total_activities_exported"], 5)
        self.assertEqual(summary["counts_by_type"]["pull_request"], 1)
        self.assertEqual(summary["counts_by_type"]["release"], 1)
        self.assertEqual(summary["pr_velocity"]["median_merge_hours"], 3.0)
        self.assertEqual(summary["pr_velocity"]["merged_count"], 1)
        self.assertEqual(summary["releases_count"], 1)
        self.assertEqual(
            summary["top_labels"],
            [{"label": "bug", "count": 1}, {"label": "urgent", "count": 1}],
        )
        self.assertEqual(summary["human_vs_bot"]["human_activities"], 3)
        self.assertEqual(summary["human_vs_bot"]["bot_activities"], 2)
        self.assertEqual(summary["human_vs_bot"]["human_contributors"], 2)
        self.assertEqual(summary["human_vs_bot"]["bot_contributors"], 2)
        self.assertTrue(summary["daily_calendar"])

        human_authors = {
            item["author"] for item in summary["by_contributor"] if not item["is_bot"]
        }
        self.assertEqual(human_authors, {"alice", "bob"})

        with mock.patch.object(repo_mod, "fetch_repository_meta", return_value=self._meta()), \
             mock.patch.object(repo_mod, "fetch_repository_commits", return_value=[acts[0]]), \
             mock.patch.object(repo_mod, "fetch_repository_pull_requests", return_value=[acts[1]]), \
             mock.patch.object(repo_mod, "fetch_repository_issues", return_value=[acts[2]]), \
             mock.patch.object(repo_mod, "fetch_repository_releases", return_value=[acts[4]]), \
             mock.patch.object(repo_mod, "fetch_repository_comments", return_value=[acts[5]]):
            filtered = repo_mod.export_repository_activity(
                "octo/repo", days=7, author="ALICE", exclude_bots=True
            )
        self.assertEqual(filtered["summary"]["total_activities_exported"], 2)
        self.assertTrue(
            all(not a["is_bot"] for a in filtered["activities"])
        )
        self.assertTrue(
            all(a["author"].lower() == "alice" for a in filtered["activities"])
        )

    def test_graphql_and_rest_bot_logins_canonicalize(self):
        commits_page = {
            "repository": {
                "defaultBranchRef": {
                    "target": {
                        "history": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [
                                {
                                    "oid": "abcdef123",
                                    "committedDate": "2026-11-20T10:00:00Z",
                                    "messageHeadline": "bot commit",
                                    "additions": 1,
                                    "deletions": 1,
                                    "changedFilesIfAvailable": 1,
                                    "url": "https://example.test/c",
                                    "author": {
                                        "user": {
                                            "login": "sourcery-ai",
                                            "__typename": "Bot",
                                        },
                                        "name": "Sourcery",
                                    },
                                }
                            ],
                        }
                    }
                }
            }
        }
        with mock.patch.object(
            repo_mod, "run_gh_graphql", return_value=commits_page
        ):
            commits = repo_mod.fetch_repository_commits(
                "octo",
                "repo",
                "octo/repo",
                False,
                "2026-11-19T00:00:00Z",
                "2026-11-21T00:00:00Z",
            )
        self.assertEqual(commits[0]["author"], "sourcery-ai[bot]")
        self.assertTrue(commits[0]["is_bot"])

        comments_page = [
            {
                "created_at": "2026-11-20T12:00:00Z",
                "html_url": "https://example.test/octo/repo/pull/5#issuecomment-1",
                "body": "looks good",
                "user": {"login": "sourcery-ai[bot]", "type": "Bot"},
            }
        ]
        with mock.patch.object(repo_mod, "run_gh_rest", return_value=comments_page):
            comments = repo_mod.fetch_repository_comments(
                "octo",
                "repo",
                "octo/repo",
                False,
                datetime(2026, 11, 19, tzinfo=timezone.utc),
                datetime(2026, 11, 21, tzinfo=timezone.utc),
                "2026-11-19T00:00:00Z",
            )
        self.assertEqual(comments[0]["author"], "sourcery-ai[bot]")
        self.assertTrue(comments[0]["is_bot"])
        self.assertEqual(comments[0]["type"], "pr_comment")

    def test_pr_pagination_stops_once_window_is_passed(self):
        from_dt = datetime(2026, 11, 24, tzinfo=timezone.utc)
        to_dt = datetime(2026, 11, 29, tzinfo=timezone.utc)
        page = {
            "repository": {
                "pullRequests": {
                    "pageInfo": {"hasNextPage": True, "endCursor": "c1"},
                    "nodes": [
                        {
                            "number": 1,
                            "title": "recent",
                            "state": "OPEN",
                            "createdAt": "2026-11-25T10:00:00Z",
                            "updatedAt": "2026-11-25T10:00:00Z",
                            "mergedAt": None,
                            "url": "https://example.test/pr1",
                            "additions": 1,
                            "deletions": 1,
                            "changedFiles": 1,
                            "author": {"login": "alice", "__typename": "User"},
                            "reviews": {"nodes": []},
                        },
                        {
                            "number": 2,
                            "title": "old",
                            "state": "OPEN",
                            "createdAt": "2026-10-01T10:00:00Z",
                            "updatedAt": "2026-10-01T10:00:00Z",
                            "mergedAt": None,
                            "url": "https://example.test/pr2",
                            "additions": 1,
                            "deletions": 1,
                            "changedFiles": 1,
                            "author": {"login": "alice", "__typename": "User"},
                            "reviews": {"nodes": []},
                        },
                    ],
                }
            }
        }
        with mock.patch.object(repo_mod, "run_gh_graphql", return_value=page) as mocked:
            items = repo_mod.fetch_repository_pull_requests(
                "octo", "repo", "octo/repo", False, from_dt, to_dt
            )
        self.assertEqual(mocked.call_count, 1)
        self.assertEqual([item["number"] for item in items], [1])

    def test_commit_history_query_uses_git_timestamp_variables(self):
        empty_page = {
            "repository": {
                "defaultBranchRef": {
                    "target": {
                        "history": {
                            "pageInfo": {"hasNextPage": False, "endCursor": None},
                            "nodes": [],
                        }
                    }
                }
            }
        }
        with mock.patch.object(
            repo_mod, "run_gh_graphql", return_value=empty_page
        ) as mocked:
            repo_mod.fetch_repository_commits(
                "octo",
                "repo",
                "octo/repo",
                False,
                "2026-11-19T00:00:00Z",
                "2026-11-21T00:00:00Z",
            )
        query = mocked.call_args.args[0]
        # Commit.history expects GitTimestamp, not DateTime.
        self.assertIn("$from: GitTimestamp!", query)
        self.assertIn("$to: GitTimestamp!", query)
        self.assertNotIn("DateTime!", query)
        # Contributor emails are never requested or exported.
        self.assertNotIn("email", query)

    def test_pull_request_reviews_paginate_beyond_inline_page(self):
        from_dt = datetime(2026, 11, 24, tzinfo=timezone.utc)
        to_dt = datetime(2026, 11, 29, tzinfo=timezone.utc)
        pr = {
            "number": 7,
            "title": "paginated reviews",
            "state": "OPEN",
            "createdAt": "2026-11-25T10:00:00Z",
            "updatedAt": "2026-11-25T10:00:00Z",
            "mergedAt": None,
            "url": "https://example.test/pr7",
            "additions": 1,
            "deletions": 1,
            "changedFiles": 1,
            "author": {"login": "alice", "__typename": "User"},
            "reviews": {
                "pageInfo": {"hasNextPage": True, "endCursor": "r1"},
                "nodes": [],
            },
        }
        first_page = {
            "repository": {
                "pullRequests": {
                    "pageInfo": {"hasNextPage": False, "endCursor": None},
                    "nodes": [pr],
                }
            }
        }
        review_page = {
            "repository": {
                "pullRequest": {
                    "reviews": {
                        "pageInfo": {"hasNextPage": False, "endCursor": None},
                        "nodes": [
                            {
                                "state": "APPROVED",
                                "submittedAt": "2026-11-26T09:00:00Z",
                                "url": "https://example.test/review1",
                                "bodyText": "lgtm",
                                "author": {
                                    "login": "bob",
                                    "__typename": "User",
                                },
                            }
                        ],
                    }
                }
            }
        }
        with mock.patch.object(
            repo_mod, "run_gh_graphql", side_effect=[first_page, review_page]
        ) as mocked:
            items = repo_mod.fetch_repository_pull_requests(
                "octo", "repo", "octo/repo", False, from_dt, to_dt
            )
        self.assertEqual(mocked.call_count, 2)
        reviews = [i for i in items if i["type"] == "pull_request_review"]
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["author"], "bob")
        self.assertEqual(reviews[0]["action"], "reviewed_approved")


class GitHubClientRetryTests(unittest.TestCase):
    def _proc(self, returncode, stderr="", stdout=""):
        return mock.Mock(returncode=returncode, stderr=stderr, stdout=stdout)

    def test_retries_transient_502_then_succeeds(self):
        failed = self._proc(1, stderr="gh: HTTP 502")
        ok = self._proc(0, stdout='{"data": {"viewer": {"login": "octo"}}}')
        with mock.patch.object(
            github_client.subprocess, "run", side_effect=[failed, ok]
        ) as run_mock, mock.patch.object(github_client.time, "sleep") as sleep_mock:
            data = github_client.run_gh_graphql("query { viewer { login } }")
        self.assertEqual(run_mock.call_count, 2)
        sleep_mock.assert_called_once()
        self.assertEqual(data["viewer"]["login"], "octo")

    def test_does_not_retry_non_transient_errors(self):
        failed = self._proc(1, stderr="gh: Type mismatch on variable $from")
        with mock.patch.object(
            github_client.subprocess, "run", return_value=failed
        ) as run_mock, mock.patch.object(github_client.time, "sleep") as sleep_mock:
            with self.assertRaises(RuntimeError):
                github_client.run_gh_graphql("query { viewer { login } }")
        self.assertEqual(run_mock.call_count, 1)
        sleep_mock.assert_not_called()


class GitHubClientErrorTests(unittest.TestCase):
    def _proc(self, returncode, stderr="", stdout=""):
        return mock.Mock(returncode=returncode, stderr=stderr, stdout=stdout)

    def test_missing_gh_binary_has_install_hint(self):
        with mock.patch.object(
            github_client.subprocess, "run", side_effect=FileNotFoundError("gh")
        ):
            with self.assertRaises(RuntimeError) as ctx:
                github_client.run_gh_graphql("query { viewer { login } }")
        message = str(ctx.exception)
        self.assertIn("not installed", message)
        self.assertIn("cli.github.com", message)
        self.assertIn("gh auth login", message)

    def test_auth_failure_appends_login_hint(self):
        failed = self._proc(1, stderr="You are not logged into any GitHub hosts.")
        with mock.patch.object(
            github_client.subprocess, "run", return_value=failed
        ):
            with self.assertRaises(RuntimeError) as ctx:
                github_client.run_gh_graphql("query { viewer { login } }")
        self.assertIn("Run 'gh auth login' or set GH_TOKEN.", str(ctx.exception))

    def test_non_auth_failure_has_no_login_hint(self):
        failed = self._proc(1, stderr="gh: Type mismatch on variable")
        with mock.patch.object(
            github_client.subprocess, "run", return_value=failed
        ):
            with self.assertRaises(RuntimeError) as ctx:
                github_client.run_gh_graphql("query { viewer { login } }")
        self.assertNotIn("GH_TOKEN", str(ctx.exception))

    def test_hostname_routes_rest_and_graphql_to_ghes(self):
        ok = self._proc(0, stdout='{"data": {}}')
        with mock.patch.object(
            github_client.subprocess, "run", return_value=ok
        ) as run_mock:
            github_client.run_gh_rest("repos/octo/repo", hostname="ghe.example.com")
            rest_cmd = run_mock.call_args.args[0]
            github_client.run_gh_graphql(
                "query { viewer { login } }", hostname="ghe.example.com"
            )
            graphql_cmd = run_mock.call_args.args[0]
        self.assertEqual(
            rest_cmd[:5],
            ["gh", "api", "--hostname", "ghe.example.com", "repos/octo/repo"],
        )
        self.assertEqual(
            graphql_cmd[:5],
            ["gh", "api", "--hostname", "ghe.example.com", "graphql"],
        )
        # github.com (the default) must not add a --hostname flag.
        with mock.patch.object(
            github_client.subprocess, "run", return_value=ok
        ) as run_mock:
            github_client.run_gh_rest("repos/octo/repo", hostname="github.com")
        self.assertNotIn("--hostname", run_mock.call_args.args[0])


class AccountLookupTests(unittest.TestCase):
    def test_missing_account_raises_clear_error(self):
        with mock.patch.object(
            account_mod, "run_gh_graphql", return_value={"account": None}
        ):
            with self.assertRaises(RuntimeError) as ctx:
                account_mod.fetch_overview(
                    "octocat", "2026-11-01T00:00:00Z", "2026-11-02T00:00:00Z"
                )
        self.assertIn("GitHub user not found or inaccessible: octocat", str(ctx.exception))

    def test_fetch_overview_forwards_hostname(self):
        with mock.patch.object(
            account_mod, "run_gh_graphql", return_value={"account": {"login": "octocat"}}
        ) as mocked:
            account_mod.fetch_overview(
                "octocat",
                "2026-11-01T00:00:00Z",
                "2026-11-02T00:00:00Z",
                hostname="ghe.example.com",
            )
        self.assertEqual(mocked.call_args.kwargs["hostname"], "ghe.example.com")


class CommitAuthorPrivacyTests(unittest.TestCase):
    def test_commit_author_never_falls_back_to_email(self):
        # A private email must not leak into the author field.
        self.assertEqual(
            repo_mod._commit_author({"author": {"name": "", "email": "hidden-address"}}),
            ("unknown", False),
        )
        self.assertEqual(
            repo_mod._commit_author({"author": {"name": "Ada", "email": "hidden-address"}}),
            ("Ada", False),
        )


if __name__ == "__main__":
    unittest.main()
