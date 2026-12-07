"""Account-level GitHub activity exporter.

Uses the authenticated user's ``contributionsCollection`` (or a named user's),
paginated issue comments, and REST commit listings so exports are not truncated
by the REST ``/events`` 300-event cap.
"""

from __future__ import annotations

import concurrent.futures
import sys
from collections import Counter, defaultdict
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from ..github_client import iso_window, parse_iso, run_gh_graphql, run_gh_rest
from .common import (
    CSV_SCHEMA_VERSION,
    build_daily_rows,
    clean_single_line,
    dedupe_and_sort,
)

SOURCE_GRAPHQL = "graphql:contributionsCollection"
SOURCE_COMMENTS = "graphql:issueComments"
SOURCE_COMMITS = "rest:repos/{owner}/{repo}/commits"


def fetch_overview(
    username: str | None,
    from_iso: str,
    to_iso: str,
    hostname: str | None = None,
) -> dict[str, Any]:
    fields = """
        login
        name
        url
        contributionsCollection(from: $from, to: $to) {
          totalCommitContributions
          totalIssueContributions
          totalPullRequestContributions
          totalPullRequestReviewContributions
          totalRepositoryContributions
          restrictedContributionsCount
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays { date contributionCount }
            }
          }
          commitContributionsByRepository(maxRepositories: 100) {
            repository { nameWithOwner isPrivate url }
            contributions { totalCount }
          }
        }
    """
    if username:
        query = f"""
        query AccountOverview($login: String!, $from: DateTime!, $to: DateTime!) {{
          account: user(login: $login) {{ {fields} }}
        }}
        """
        data = run_gh_graphql(
            query,
            {"login": username, "from": from_iso, "to": to_iso},
            hostname=hostname,
        )
    else:
        query = f"""
        query AccountOverviewViewer($from: DateTime!, $to: DateTime!) {{
          account: viewer {{ {fields} }}
        }}
        """
        data = run_gh_graphql(
            query, {"from": from_iso, "to": to_iso}, hostname=hostname
        )
    if not data.get("account"):
        label = username or "authenticated viewer"
        raise RuntimeError(f"GitHub user not found or inaccessible: {label}")
    return data["account"]


def fetch_pull_requests(
    login: str,
    from_iso: str,
    to_iso: str,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query AccountPullRequests($login: String!, $from: DateTime!, $to: DateTime!, $cursor: String) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          pullRequestContributions(first: 100, after: $cursor) {
            pageInfo { hasNextPage endCursor }
            nodes {
              occurredAt
              pullRequest {
                number title state merged mergedAt createdAt url
                additions deletions changedFiles
                repository { nameWithOwner isPrivate }
              }
            }
          }
        }
      }
    }
    """
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        data = run_gh_graphql(
            query,
            {"login": login, "from": from_iso, "to": to_iso, "cursor": cursor},
            hostname=hostname,
        )
        conn = data["user"]["contributionsCollection"]["pullRequestContributions"]
        for node in conn.get("nodes", []) or []:
            pr = node.get("pullRequest")
            if not pr:
                continue
            ts = node.get("occurredAt") or pr.get("createdAt") or ""
            details = ""
            if pr.get("merged") and pr.get("mergedAt"):
                details = f"merged_at={pr['mergedAt']}"
            items.append(
                {
                    "timestamp": ts,
                    "date": ts[:10],
                    "type": "pull_request",
                    "action": "opened",
                    "repository": (pr.get("repository") or {}).get(
                        "nameWithOwner", ""
                    ),
                    "is_private": bool((pr.get("repository") or {}).get("isPrivate")),
                    "number": pr.get("number", ""),
                    "sha": "",
                    "state": pr.get("state", ""),
                    "title": clean_single_line(pr.get("title"), 300),
                    "additions": pr.get("additions", ""),
                    "deletions": pr.get("deletions", ""),
                    "changed_files": pr.get("changedFiles", ""),
                    "url": pr.get("url", ""),
                    "details": details,
                }
            )
        if not conn.get("pageInfo", {}).get("hasNextPage"):
            break
        cursor = conn["pageInfo"]["endCursor"]
    return items


def fetch_issues(
    login: str,
    from_iso: str,
    to_iso: str,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query AccountIssues($login: String!, $from: DateTime!, $to: DateTime!, $cursor: String) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          issueContributions(first: 100, after: $cursor) {
            pageInfo { hasNextPage endCursor }
            nodes {
              occurredAt
              issue {
                number title state createdAt closedAt url
                repository { nameWithOwner isPrivate }
              }
            }
          }
        }
      }
    }
    """
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        data = run_gh_graphql(
            query,
            {"login": login, "from": from_iso, "to": to_iso, "cursor": cursor},
            hostname=hostname,
        )
        conn = data["user"]["contributionsCollection"]["issueContributions"]
        for node in conn.get("nodes", []) or []:
            issue = node.get("issue")
            if not issue:
                continue
            ts = node.get("occurredAt") or issue.get("createdAt") or ""
            details = f"closed_at={issue['closedAt']}" if issue.get("closedAt") else ""
            items.append(
                {
                    "timestamp": ts,
                    "date": ts[:10],
                    "type": "issue",
                    "action": "opened",
                    "repository": (issue.get("repository") or {}).get(
                        "nameWithOwner", ""
                    ),
                    "is_private": bool(
                        (issue.get("repository") or {}).get("isPrivate")
                    ),
                    "number": issue.get("number", ""),
                    "sha": "",
                    "state": issue.get("state", ""),
                    "title": clean_single_line(issue.get("title"), 300),
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": issue.get("url", ""),
                    "details": details,
                }
            )
        if not conn.get("pageInfo", {}).get("hasNextPage"):
            break
        cursor = conn["pageInfo"]["endCursor"]
    return items


def fetch_pr_reviews(
    login: str,
    from_iso: str,
    to_iso: str,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query AccountReviews($login: String!, $from: DateTime!, $to: DateTime!, $cursor: String) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          pullRequestReviewContributions(first: 100, after: $cursor) {
            pageInfo { hasNextPage endCursor }
            nodes {
              occurredAt
              pullRequestReview { state url bodyText submittedAt }
              pullRequest {
                number title state url
                repository { nameWithOwner isPrivate }
              }
            }
          }
        }
      }
    }
    """
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        data = run_gh_graphql(
            query,
            {"login": login, "from": from_iso, "to": to_iso, "cursor": cursor},
            hostname=hostname,
        )
        conn = data["user"]["contributionsCollection"][
            "pullRequestReviewContributions"
        ]
        for node in conn.get("nodes", []) or []:
            pr = node.get("pullRequest")
            rev = node.get("pullRequestReview")
            if not pr or not rev:
                continue
            ts = node.get("occurredAt") or rev.get("submittedAt") or ""
            state = rev.get("state") or ""
            items.append(
                {
                    "timestamp": ts,
                    "date": ts[:10],
                    "type": "pull_request_review",
                    "action": f"reviewed_{state.lower()}" if state else "reviewed",
                    "repository": (pr.get("repository") or {}).get(
                        "nameWithOwner", ""
                    ),
                    "is_private": bool((pr.get("repository") or {}).get("isPrivate")),
                    "number": pr.get("number", ""),
                    "sha": "",
                    "state": state,
                    "title": clean_single_line(pr.get("title"), 300),
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": rev.get("url") or pr.get("url", ""),
                    "details": clean_single_line(rev.get("bodyText"), 200),
                }
            )
        if not conn.get("pageInfo", {}).get("hasNextPage"):
            break
        cursor = conn["pageInfo"]["endCursor"]
    return items


def fetch_repositories_created(
    login: str,
    from_iso: str,
    to_iso: str,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query AccountRepositories($login: String!, $from: DateTime!, $to: DateTime!, $cursor: String) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          repositoryContributions(first: 100, after: $cursor) {
            pageInfo { hasNextPage endCursor }
            nodes {
              occurredAt
              repository {
                nameWithOwner isPrivate isFork description url
                primaryLanguage { name }
              }
            }
          }
        }
      }
    }
    """
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        data = run_gh_graphql(
            query,
            {"login": login, "from": from_iso, "to": to_iso, "cursor": cursor},
            hostname=hostname,
        )
        conn = data["user"]["contributionsCollection"]["repositoryContributions"]
        for node in conn.get("nodes", []) or []:
            repo = node.get("repository")
            if not repo:
                continue
            ts = node.get("occurredAt") or ""
            lang = (repo.get("primaryLanguage") or {}).get("name")
            details = []
            if lang:
                details.append(f"language={lang}")
            if repo.get("isFork"):
                details.append("fork=true")
            items.append(
                {
                    "timestamp": ts,
                    "date": ts[:10],
                    "type": "repository_created",
                    "action": "forked_repo" if repo.get("isFork") else "created_repo",
                    "repository": repo.get("nameWithOwner", ""),
                    "is_private": bool(repo.get("isPrivate")),
                    "number": "",
                    "sha": "",
                    "state": "FORK" if repo.get("isFork") else "SOURCE",
                    "title": clean_single_line(
                        repo.get("description") or repo.get("nameWithOwner"), 300
                    ),
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": repo.get("url", ""),
                    "details": "; ".join(details),
                }
            )
        if not conn.get("pageInfo", {}).get("hasNextPage"):
            break
        cursor = conn["pageInfo"]["endCursor"]
    return items


def fetch_issue_comments(
    login: str,
    from_dt: datetime,
    to_dt: datetime,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query AccountComments($login: String!, $cursor: String) {
      user(login: $login) {
        issueComments(last: 100, before: $cursor) {
          pageInfo { hasPreviousPage startCursor }
          nodes {
            id createdAt url bodyText
            issue {
              number title state url
              repository { nameWithOwner isPrivate }
            }
          }
        }
      }
    }
    """
    items: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        data = run_gh_graphql(
            query, {"login": login, "cursor": cursor}, hostname=hostname
        )
        conn = data["user"]["issueComments"]
        nodes = conn.get("nodes", []) or []
        if not nodes:
            break
        reached_before_window = False
        for node in reversed(nodes):
            ts = node.get("createdAt") or ""
            dt = parse_iso(ts)
            if dt > to_dt:
                continue
            if dt < from_dt:
                reached_before_window = True
                break
            issue = node.get("issue")
            if not issue:
                continue
            is_pr = "/pull/" in (issue.get("url") or "")
            items.append(
                {
                    "timestamp": ts,
                    "date": ts[:10],
                    "type": "pr_comment" if is_pr else "issue_comment",
                    "action": "commented",
                    "repository": (issue.get("repository") or {}).get(
                        "nameWithOwner", ""
                    ),
                    "is_private": bool(
                        (issue.get("repository") or {}).get("isPrivate")
                    ),
                    "number": issue.get("number", ""),
                    "sha": "",
                    "state": issue.get("state") or "",
                    "title": clean_single_line(issue.get("title"), 300),
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": node.get("url", ""),
                    "details": clean_single_line(node.get("bodyText"), 200),
                }
            )
        if reached_before_window or not conn.get("pageInfo", {}).get(
            "hasPreviousPage"
        ):
            break
        cursor = conn["pageInfo"]["startCursor"]
    return items


def fetch_repo_commits(
    repo_name: str,
    is_private: bool,
    login: str,
    from_iso: str,
    to_iso: str,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page = 1
    while True:
        params = urlencode(
            {
                "author": login,
                "since": from_iso,
                "until": to_iso,
                "per_page": 100,
                "page": page,
            }
        )
        try:
            commits = run_gh_rest(
                f"repos/{repo_name}/commits?{params}", hostname=hostname
            )
        except RuntimeError as exc:
            print(
                f"Warning: could not fetch commits for {repo_name}: {exc}",
                file=sys.stderr,
            )
            break
        if not isinstance(commits, list) or not commits:
            break
        for commit in commits:
            commit_obj = commit.get("commit") or {}
            author_obj = commit_obj.get("author") or commit_obj.get("committer") or {}
            ts = author_obj.get("date") or ""
            if not ts:
                continue
            raw_msg = commit_obj.get("message") or ""
            subject = raw_msg.splitlines()[0] if raw_msg else ""
            sha = commit.get("sha") or ""
            items.append(
                {
                    "timestamp": ts,
                    "date": ts[:10],
                    "type": "commit",
                    "action": "committed",
                    "repository": repo_name,
                    "is_private": is_private,
                    "number": "",
                    "sha": sha[:7],
                    "state": "",
                    "title": clean_single_line(subject, 300),
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": commit.get("html_url")
                    or (
                        f"https://{hostname or 'github.com'}/"
                        f"{repo_name}/commit/{sha}"
                    ),
                    "details": f"full_sha={sha}" if sha else "",
                }
            )
        if len(commits) < 100:
            break
        page += 1
    return items


def build_account_summary(
    activities: list[dict[str, Any]],
    contrib_collection: dict[str, Any],
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any]:
    counts_by_type = dict(
        sorted(Counter(a["type"] for a in activities).items())
    )

    repo_counts: dict[str, Counter[str]] = defaultdict(Counter)
    repo_private: dict[str, bool] = {}
    for act in activities:
        repo = str(act.get("repository") or "unknown")
        repo_counts[repo][act["type"]] += 1
        repo_counts[repo]["total"] += 1
        repo_private[repo] = bool(act.get("is_private"))

    by_repository = [
        {
            "repository": repo,
            "is_private": repo_private.get(repo, False),
            "total": counts["total"],
            "commit": counts.get("commit", 0),
            "pull_request": counts.get("pull_request", 0),
            "issue": counts.get("issue", 0),
            "pull_request_review": counts.get("pull_request_review", 0),
            "repository_created": counts.get("repository_created", 0),
            "pr_comment": counts.get("pr_comment", 0),
            "issue_comment": counts.get("issue_comment", 0),
            "release": counts.get("release", 0),
        }
        for repo, counts in sorted(
            repo_counts.items(), key=lambda kv: (-kv[1]["total"], kv[0])
        )
    ]

    calendar = contrib_collection.get("contributionCalendar") or {}
    calendar_counts: dict[str, int] = {}
    for week in calendar.get("weeks", []) or []:
        for day in week.get("contributionDays", []) or []:
            calendar_counts[str(day.get("date", ""))] = int(
                day.get("contributionCount", 0) or 0
            )

    daily_calendar = build_daily_rows(
        activities, from_dt, to_dt, calendar=calendar_counts
    )

    commits_by_repo_graphql = [
        {
            "repository": (entry.get("repository") or {}).get(
                "nameWithOwner", ""
            ),
            "is_private": bool((entry.get("repository") or {}).get("isPrivate")),
            "graphql_commit_contributions": int(
                (entry.get("contributions") or {}).get("totalCount", 0) or 0
            ),
        }
        for entry in contrib_collection.get("commitContributionsByRepository", [])
        or []
    ]

    return {
        "total_activities_exported": len(activities),
        "counts_by_type": counts_by_type,
        "github_contribution_totals": {
            "total_contributions": int(
                calendar.get("totalContributions", 0) or 0
            ),
            "commits": int(contrib_collection.get("totalCommitContributions", 0) or 0),
            "pull_requests": int(
                contrib_collection.get("totalPullRequestContributions", 0) or 0
            ),
            "issues": int(
                contrib_collection.get("totalIssueContributions", 0) or 0
            ),
            "pull_request_reviews": int(
                contrib_collection.get("totalPullRequestReviewContributions", 0) or 0
            ),
            "repositories_created": int(
                contrib_collection.get("totalRepositoryContributions", 0) or 0
            ),
            "restricted_contributions": int(
                contrib_collection.get("restrictedContributionsCount", 0) or 0
            ),
        },
        "commits_by_repository_graphql": commits_by_repo_graphql,
        "by_repository": by_repository,
        "daily_calendar": daily_calendar,
    }


def export_account_activity(
    user: str | None = None,
    days: int = 30,
    include_comments: bool = True,
    now: datetime | None = None,
    hostname: str | None = None,
) -> dict[str, Any]:
    """Export account-level activity as the v2 payload dictionary."""

    if days < 1:
        raise ValueError("days must be >= 1")

    from_dt, to_dt, from_iso, to_iso = iso_window(days, now)

    account = fetch_overview(user, from_iso, to_iso, hostname=hostname)
    login = account.get("login") or user or "unknown"
    contrib_collection = account.get("contributionsCollection") or {}
    commit_repos = [
        (
            (entry.get("repository") or {}).get("nameWithOwner", ""),
            bool((entry.get("repository") or {}).get("isPrivate")),
        )
        for entry in contrib_collection.get("commitContributionsByRepository", [])
        or []
        if (entry.get("repository") or {}).get("nameWithOwner")
    ]

    activities: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = [
            pool.submit(
                fetch_pull_requests, login, from_iso, to_iso, hostname
            ),
            pool.submit(fetch_issues, login, from_iso, to_iso, hostname),
            pool.submit(fetch_pr_reviews, login, from_iso, to_iso, hostname),
            pool.submit(
                fetch_repositories_created, login, from_iso, to_iso, hostname
            ),
        ]
        if include_comments:
            futures.append(
                pool.submit(
                    fetch_issue_comments, login, from_dt, to_dt, hostname
                )
            )
        for repo_name, is_private in commit_repos:
            futures.append(
                pool.submit(
                    fetch_repo_commits,
                    repo_name,
                    is_private,
                    login,
                    from_iso,
                    to_iso,
                    hostname,
                )
            )
        for future in futures:
            activities.extend(future.result())

    for act in activities:
        act["author"] = login
        act["is_bot"] = False

    deduped = dedupe_and_sort(activities)
    summary = build_account_summary(deduped, contrib_collection, from_dt, to_dt)

    sources = [SOURCE_GRAPHQL]
    if include_comments:
        sources.append(SOURCE_COMMENTS)
    sources.append(SOURCE_COMMITS)

    return {
        "metadata": {
            "schema_version": CSV_SCHEMA_VERSION,
            "scope": "account",
            "username": login,
            "name": account.get("name"),
            "profile_url": account.get("url"),
            "generated_at": to_iso,
            "window_days": days,
            "from_utc": from_iso,
            "to_utc": to_iso,
            "include_comments": include_comments,
            "sources": sources,
        },
        "summary": summary,
        "activities": deduped,
    }
