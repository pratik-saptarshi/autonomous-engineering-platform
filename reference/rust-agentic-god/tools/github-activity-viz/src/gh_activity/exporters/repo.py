"""Repository-level GitHub activity exporter."""

from __future__ import annotations

import re
import statistics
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
    detect_bot,
)

REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
COMMENT_TYPE_KEYS = [
    "commit",
    "pull_request",
    "issue",
    "pull_request_review",
    "repository_created",
    "pr_comment",
    "issue_comment",
    "release",
]

REPO_META_QUERY = """
query RepoMeta($owner: String!, $name: String!) {
  repository(owner: $owner, name: $name) {
    nameWithOwner
    description
    isPrivate
    url
    defaultBranchRef { name }
    primaryLanguage { name }
    stargazerCount
    forkCount
  }
}
"""


def validate_repo(repo: str) -> tuple[str, str]:
    """Validate ``owner/name`` and return the split parts."""

    if not repo or not isinstance(repo, str):
        raise ValueError("Repository must be in 'owner/name' format")
    cleaned = repo.strip()
    if not REPO_RE.match(cleaned):
        raise ValueError(
            f"Invalid repository '{repo}': expected 'owner/name' "
            "(letters, digits, '.', '_' and '-' only)"
        )
    owner, name = cleaned.split("/", 1)
    return owner, name


def fetch_repository_meta(
    owner: str, name: str, hostname: str | None = None
) -> dict[str, Any]:
    data = run_gh_graphql(
        REPO_META_QUERY, {"owner": owner, "name": name}, hostname=hostname
    )
    repo = data.get("repository")
    if not repo:
        raise RuntimeError(f"Repository not found or inaccessible: {owner}/{name}")
    return repo


def _commit_author(node: dict[str, Any]) -> tuple[str, bool]:
    author = node.get("author") or {}
    user = author.get("user") or {}
    login = user.get("login")
    if login:
        return detect_bot(login, user.get("__typename"))
    fallback = author.get("name") or "unknown"
    return detect_bot(fallback, None)


def fetch_repository_commits(
    owner: str,
    name: str,
    repo_name: str,
    is_private: bool,
    from_iso: str,
    to_iso: str,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query RepoCommits($owner: String!, $name: String!, $from: GitTimestamp!, $to: GitTimestamp!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        defaultBranchRef {
          target {
            ... on Commit {
              history(since: $from, until: $to, first: 100, after: $cursor) {
                pageInfo { hasNextPage endCursor }
                nodes {
                  oid
                  committedDate
                  messageHeadline
                  additions
                  deletions
                  changedFilesIfAvailable
                  url
                  author {
                    user { login __typename }
                    name
                  }
                }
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
            {
                "owner": owner,
                "name": name,
                "from": from_iso,
                "to": to_iso,
                "cursor": cursor,
            },
            hostname=hostname,
        )
        repo = data.get("repository") or {}
        target = ((repo.get("defaultBranchRef") or {}).get("target")) or {}
        history = target.get("history") or {}
        nodes = history.get("nodes") or []
        for node in nodes:
            ts = node.get("committedDate") or ""
            if not ts:
                continue
            author, is_bot = _commit_author(node)
            sha = node.get("oid") or ""
            changed = node.get("changedFilesIfAvailable")
            items.append(
                {
                    "timestamp": ts,
                    "date": ts[:10],
                    "type": "commit",
                    "action": "committed",
                    "repository": repo_name,
                    "author": author,
                    "is_bot": is_bot,
                    "is_private": is_private,
                    "number": "",
                    "sha": sha[:7],
                    "state": "",
                    "title": clean_single_line(node.get("messageHeadline"), 300),
                    "additions": node.get("additions", ""),
                    "deletions": node.get("deletions", ""),
                    "changed_files": "" if changed is None else changed,
                    "url": node.get("url", ""),
                    "details": f"full_sha={sha}" if sha else "",
                }
            )
        page_info = history.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
    return items


PR_REVIEWS_QUERY = """
query RepoPullRequestReviews($owner: String!, $name: String!, $number: Int!, $cursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviews(first: 100, after: $cursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          state
          submittedAt
          url
          bodyText
          author { login __typename }
        }
      }
    }
  }
}
"""


def _review_activity(
    pr: dict[str, Any],
    review: dict[str, Any],
    repo_name: str,
    is_private: bool,
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any] | None:
    submitted = review.get("submittedAt") or ""
    if not submitted:
        return None
    submitted_dt = parse_iso(submitted)
    if not (from_dt <= submitted_dt <= to_dt):
        return None
    state = review.get("state") or ""
    author, is_bot = detect_bot(
        (review.get("author") or {}).get("login"),
        (review.get("author") or {}).get("__typename"),
    )
    return {
        "timestamp": submitted,
        "date": submitted[:10],
        "type": "pull_request_review",
        "action": f"reviewed_{state.lower()}" if state else "reviewed",
        "repository": repo_name,
        "author": author,
        "is_bot": is_bot,
        "is_private": is_private,
        "number": pr.get("number", ""),
        "sha": "",
        "state": state,
        "title": clean_single_line(pr.get("title"), 300),
        "additions": "",
        "deletions": "",
        "changed_files": "",
        "url": review.get("url") or pr.get("url", ""),
        "details": clean_single_line(review.get("bodyText"), 200),
    }


def fetch_repository_pull_requests(
    owner: str,
    name: str,
    repo_name: str,
    is_private: bool,
    from_dt: datetime,
    to_dt: datetime,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    # Page size 50 with 50 inline reviews keeps each response well below
    # GitHub's gateway timeout; reviews beyond the inline page are fetched
    # separately (see PR_REVIEWS_QUERY) so no review is silently dropped.
    query = """
    query RepoPullRequests($owner: String!, $name: String!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        pullRequests(first: 50, orderBy: {field: UPDATED_AT, direction: DESC}, after: $cursor) {
          pageInfo { hasNextPage endCursor }
          nodes {
            number
            title
            state
            mergedAt
            createdAt
            updatedAt
            url
            additions
            deletions
            changedFiles
            author { login __typename }
            reviews(first: 50) {
              pageInfo { hasNextPage endCursor }
              nodes {
                state
                submittedAt
                url
                bodyText
                author { login __typename }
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
            {"owner": owner, "name": name, "cursor": cursor},
            hostname=hostname,
        )
        repo = data.get("repository") or {}
        conn = repo.get("pullRequests") or {}
        nodes = conn.get("nodes") or []
        if not nodes:
            break
        stop_after_page = False
        for pr in nodes:
            updated_at = pr.get("updatedAt") or ""
            if updated_at and parse_iso(updated_at) < from_dt:
                stop_after_page = True

            created = pr.get("createdAt") or ""
            created_dt = parse_iso(created) if created else None
            if created_dt is not None and from_dt <= created_dt <= to_dt:
                author, is_bot = detect_bot(
                    (pr.get("author") or {}).get("login"),
                    (pr.get("author") or {}).get("__typename"),
                )
                details = (
                    f"merged_at={pr['mergedAt']}" if pr.get("mergedAt") else ""
                )
                items.append(
                    {
                        "timestamp": created,
                        "date": created[:10],
                        "type": "pull_request",
                        "action": "opened",
                        "repository": repo_name,
                        "author": author,
                        "is_bot": is_bot,
                        "is_private": is_private,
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

            reviews_conn = pr.get("reviews") or {}
            for review in reviews_conn.get("nodes", []) or []:
                activity = _review_activity(
                    pr, review, repo_name, is_private, from_dt, to_dt
                )
                if activity:
                    items.append(activity)

            reviews_page = reviews_conn.get("pageInfo") or {}
            review_cursor = reviews_page.get("endCursor")
            while reviews_page.get("hasNextPage"):
                review_data = run_gh_graphql(
                    PR_REVIEWS_QUERY,
                    {
                        "owner": owner,
                        "name": name,
                        "number": pr.get("number"),
                        "cursor": review_cursor,
                    },
                    hostname=hostname,
                )
                reviews_conn = (
                    (
                        (review_data.get("repository") or {}).get("pullRequest")
                        or {}
                    ).get("reviews")
                    or {}
                )
                for review in reviews_conn.get("nodes", []) or []:
                    activity = _review_activity(
                        pr, review, repo_name, is_private, from_dt, to_dt
                    )
                    if activity:
                        items.append(activity)
                reviews_page = reviews_conn.get("pageInfo") or {}
                review_cursor = reviews_page.get("endCursor")

        if stop_after_page:
            break
        page_info = conn.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
    return items


def fetch_repository_issues(
    owner: str,
    name: str,
    repo_name: str,
    is_private: bool,
    from_dt: datetime,
    to_dt: datetime,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query RepoIssues($owner: String!, $name: String!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        issues(first: 100, orderBy: {field: UPDATED_AT, direction: DESC}, after: $cursor) {
          pageInfo { hasNextPage endCursor }
          nodes {
            number
            title
            state
            createdAt
            updatedAt
            closedAt
            url
            labels(first: 20) { nodes { name } }
            author { login __typename }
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
            {"owner": owner, "name": name, "cursor": cursor},
            hostname=hostname,
        )
        repo = data.get("repository") or {}
        conn = repo.get("issues") or {}
        nodes = conn.get("nodes") or []
        if not nodes:
            break
        stop_after_page = False
        for issue in nodes:
            updated_at = issue.get("updatedAt") or ""
            if updated_at and parse_iso(updated_at) < from_dt:
                stop_after_page = True

            created = issue.get("createdAt") or ""
            created_dt = parse_iso(created) if created else None
            if created_dt is None or not (from_dt <= created_dt <= to_dt):
                continue
            labels = [
                str(node.get("name", ""))
                for node in (issue.get("labels") or {}).get("nodes", []) or []
                if node.get("name")
            ]
            details_parts = []
            if labels:
                details_parts.append("labels=" + ",".join(labels))
            if issue.get("closedAt"):
                details_parts.append(f"closed_at={issue['closedAt']}")
            author, is_bot = detect_bot(
                (issue.get("author") or {}).get("login"),
                (issue.get("author") or {}).get("__typename"),
            )
            items.append(
                {
                    "timestamp": created,
                    "date": created[:10],
                    "type": "issue",
                    "action": "opened",
                    "repository": repo_name,
                    "author": author,
                    "is_bot": is_bot,
                    "is_private": is_private,
                    "number": issue.get("number", ""),
                    "sha": "",
                    "state": issue.get("state", ""),
                    "title": clean_single_line(issue.get("title"), 300),
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": issue.get("url", ""),
                    "details": "; ".join(details_parts),
                }
            )

        if stop_after_page:
            break
        page_info = conn.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
    return items


def fetch_repository_releases(
    owner: str,
    name: str,
    repo_name: str,
    is_private: bool,
    from_dt: datetime,
    to_dt: datetime,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    query = """
    query RepoReleases($owner: String!, $name: String!, $cursor: String) {
      repository(owner: $owner, name: $name) {
        releases(first: 100, orderBy: {field: CREATED_AT, direction: DESC}, after: $cursor) {
          pageInfo { hasNextPage endCursor }
          nodes {
            name
            tagName
            createdAt
            publishedAt
            isDraft
            isPrerelease
            url
            author { login __typename }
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
            {"owner": owner, "name": name, "cursor": cursor},
            hostname=hostname,
        )
        repo = data.get("repository") or {}
        conn = repo.get("releases") or {}
        nodes = conn.get("nodes") or []
        if not nodes:
            break
        stop_after_page = False
        for release in nodes:
            created = release.get("createdAt") or ""
            if created and parse_iso(created) < from_dt:
                stop_after_page = True

            published = release.get("publishedAt") or ""
            marker = published or created
            marker_dt = parse_iso(marker) if marker else None
            if marker_dt is None or not (from_dt <= marker_dt <= to_dt):
                continue
            if release.get("isDraft"):
                state = "DRAFT"
            elif release.get("isPrerelease"):
                state = "PRERELEASE"
            else:
                state = "PUBLISHED"
            author, is_bot = detect_bot(
                (release.get("author") or {}).get("login"),
                (release.get("author") or {}).get("__typename"),
            )
            title = release.get("name") or release.get("tagName") or ""
            details = (
                f"tag={release['tagName']}" if release.get("tagName") else ""
            )
            items.append(
                {
                    "timestamp": marker,
                    "date": marker[:10],
                    "type": "release",
                    "action": "published",
                    "repository": repo_name,
                    "author": author,
                    "is_bot": is_bot,
                    "is_private": is_private,
                    "number": "",
                    "sha": "",
                    "state": state,
                    "title": clean_single_line(title, 300),
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": release.get("url", ""),
                    "details": details,
                }
            )

        if stop_after_page:
            break
        page_info = conn.get("pageInfo") or {}
        if not page_info.get("hasNextPage"):
            break
        cursor = page_info.get("endCursor")
    return items


_COMMENT_NUMBER_RE = re.compile(r"/(?:pull|issues)/(\d+)")


def fetch_repository_comments(
    owner: str,
    name: str,
    repo_name: str,
    is_private: bool,
    from_dt: datetime,
    to_dt: datetime,
    from_iso: str,
    hostname: str | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    page = 1
    while page <= 30:
        params = urlencode(
            {
                "since": from_iso,
                "sort": "created",
                "direction": "desc",
                "per_page": 100,
                "page": page,
            }
        )
        try:
            comments = run_gh_rest(
                f"repos/{repo_name}/issues/comments?{params}",
                hostname=hostname,
            )
        except RuntimeError:
            break
        if not isinstance(comments, list) or not comments:
            break
        reached_before_window = False
        for comment in comments:
            created = comment.get("created_at") or ""
            created_dt = parse_iso(created) if created else None
            if created_dt is None:
                continue
            if created_dt < from_dt:
                reached_before_window = True
                continue
            if created_dt > to_dt:
                continue
            html_url = comment.get("html_url") or ""
            user = comment.get("user") or {}
            author, is_bot = detect_bot(user.get("login"), user.get("type"))
            match = _COMMENT_NUMBER_RE.search(html_url)
            number = match.group(1) if match else ""
            kind = "pr_comment" if "/pull/" in html_url else "issue_comment"
            items.append(
                {
                    "timestamp": created,
                    "date": created[:10],
                    "type": kind,
                    "action": "commented",
                    "repository": repo_name,
                    "author": author,
                    "is_bot": is_bot,
                    "is_private": is_private,
                    "number": number,
                    "sha": "",
                    "state": "",
                    "title": f"comment on #{number}" if number else "comment",
                    "additions": "",
                    "deletions": "",
                    "changed_files": "",
                    "url": html_url,
                    "details": clean_single_line(comment.get("body"), 200),
                }
            )
        if reached_before_window or len(comments) < 100:
            break
        page += 1
    return items


def _parse_detail_values(details: str, key: str) -> list[str]:
    """Extract ``key=value1,value2`` from a semicolon-delimited details string."""

    for chunk in str(details or "").split(";"):
        chunk = chunk.strip()
        if chunk.lower().startswith(f"{key.lower()}="):
            raw = chunk.split("=", 1)[1].strip()
            if not raw:
                return []
            return [part.strip() for part in raw.split(",") if part.strip()]
    return []


def _median_merge_hours(activities: list[dict[str, Any]]) -> float | None:
    hours: list[float] = []
    for act in activities:
        if act.get("type") != "pull_request":
            continue
        merged = _parse_detail_values(str(act.get("details", "")), "merged_at")
        if not merged:
            continue
        merged_dt = parse_iso(merged[0])
        created_dt = parse_iso(str(act.get("timestamp", "")))
        if merged_dt.year == 1970 or created_dt.year == 1970:
            continue
        delta = (merged_dt - created_dt).total_seconds() / 3600.0
        if delta >= 0:
            hours.append(delta)
    if not hours:
        return None
    return round(float(statistics.median(hours)), 2)


def build_repository_summary(
    activities: list[dict[str, Any]],
    from_dt: datetime,
    to_dt: datetime,
) -> dict[str, Any]:
    counts_by_type = dict(sorted(Counter(a["type"] for a in activities).items()))

    contributor_types: dict[str, Counter[str]] = defaultdict(Counter)
    contributor_bot: dict[str, bool] = {}
    for act in activities:
        author = str(act.get("author") or "unknown")
        counter = contributor_types[author]
        counter[str(act.get("type", ""))] += 1
        counter["total"] += 1
        contributor_bot[author] = bool(act.get("is_bot"))

    by_contributor = [
        {
            "author": author,
            "is_bot": contributor_bot.get(author, False),
            "total": counter["total"],
            "commit": counter.get("commit", 0),
            "pull_request": counter.get("pull_request", 0),
            "issue": counter.get("issue", 0),
            "pull_request_review": counter.get("pull_request_review", 0),
            "repository_created": counter.get("repository_created", 0),
            "pr_comment": counter.get("pr_comment", 0),
            "issue_comment": counter.get("issue_comment", 0),
            "release": counter.get("release", 0),
        }
        for author, counter in sorted(
            contributor_types.items(), key=lambda kv: (-kv[1]["total"], kv[0])
        )
    ]

    bot_authors = {item["author"] for item in by_contributor if item["is_bot"]}
    human_authors = {
        item["author"] for item in by_contributor if not item["is_bot"]
    }
    human_activities = sum(
        1 for act in activities if not act.get("is_bot")
    )
    summary_human = {
        "human_activities": human_activities,
        "bot_activities": len(activities) - human_activities,
        "human_contributors": len(human_authors),
        "bot_contributors": len(bot_authors),
    }

    merged_count = 0
    for act in activities:
        if act.get("type") != "pull_request":
            continue
        if _parse_detail_values(str(act.get("details", "")), "merged_at"):
            merged_count += 1

    commit_acts = [a for a in activities if a.get("type") == "commit"]
    pr_acts = [a for a in activities if a.get("type") == "pull_request"]

    def _total(rows: list[dict[str, Any]], key: str) -> int:
        total = 0
        for row in rows:
            try:
                total += int(row.get(key) or 0)
            except (TypeError, ValueError):
                continue
        return total

    pr_velocity = {
        "median_merge_hours": _median_merge_hours(pr_acts),
        "merged_count": merged_count,
        "commit_additions": _total(commit_acts, "additions"),
        "commit_deletions": _total(commit_acts, "deletions"),
        "pr_additions": _total(pr_acts, "additions"),
        "pr_deletions": _total(pr_acts, "deletions"),
        "pr_changed_files": _total(pr_acts, "changed_files"),
    }

    label_counter: Counter[str] = Counter()
    for act in activities:
        if act.get("type") != "issue":
            continue
        for label in _parse_detail_values(str(act.get("details", "")), "labels"):
            label_counter[label] += 1
    top_labels = [
        {"label": label, "count": count}
        for label, count in sorted(
            label_counter.items(), key=lambda kv: (-kv[1], kv[0])
        )[:10]
    ]

    releases_count = sum(1 for a in activities if a.get("type") == "release")
    daily_calendar = build_daily_rows(
        activities, from_dt, to_dt, contributors=True
    )

    return {
        "total_activities_exported": len(activities),
        "counts_by_type": counts_by_type,
        "by_contributor": by_contributor,
        "human_vs_bot": summary_human,
        "pr_velocity": pr_velocity,
        "top_labels": top_labels,
        "releases_count": releases_count,
        "daily_calendar": daily_calendar,
    }


def export_repository_activity(
    repo: str,
    days: int = 30,
    author: str | None = None,
    exclude_bots: bool = False,
    include_comments: bool = True,
    hostname: str | None = None,
) -> dict[str, Any]:
    """Export repository-level activity as the v2 payload dictionary."""

    if days < 1:
        raise ValueError("days must be >= 1")
    owner, name = validate_repo(repo)

    from_dt, to_dt, from_iso, to_iso = iso_window(days)

    repo_meta = fetch_repository_meta(owner, name, hostname=hostname)
    repo_name = repo_meta.get("nameWithOwner") or f"{owner}/{name}"
    is_private = bool(repo_meta.get("isPrivate"))
    default_branch = ((repo_meta.get("defaultBranchRef") or {}).get("name")) or ""
    primary_language = ((repo_meta.get("primaryLanguage") or {}).get("name")) or ""

    activities: list[dict[str, Any]] = []
    if default_branch:
        activities.extend(
            fetch_repository_commits(
                owner,
                name,
                repo_name,
                is_private,
                from_iso,
                to_iso,
                hostname,
            )
        )
    activities.extend(
        fetch_repository_pull_requests(
            owner, name, repo_name, is_private, from_dt, to_dt, hostname
        )
    )
    activities.extend(
        fetch_repository_issues(
            owner, name, repo_name, is_private, from_dt, to_dt, hostname
        )
    )
    activities.extend(
        fetch_repository_releases(
            owner, name, repo_name, is_private, from_dt, to_dt, hostname
        )
    )
    if include_comments:
        activities.extend(
            fetch_repository_comments(
                owner,
                name,
                repo_name,
                is_private,
                from_dt,
                to_dt,
                from_iso,
                hostname,
            )
        )

    if author:
        wanted = author.lower()
        activities = [
            act for act in activities if str(act.get("author", "")).lower() == wanted
        ]
    if exclude_bots:
        activities = [act for act in activities if not act.get("is_bot")]

    deduped = dedupe_and_sort(activities)
    summary = build_repository_summary(deduped, from_dt, to_dt)

    sources = ["graphql:repository.commits", "graphql:repository.pullRequests", "graphql:repository.issues", "graphql:repository.releases"]
    if include_comments:
        sources.append("rest:repos/{owner}/{repo}/issues/comments")

    return {
        "metadata": {
            "schema_version": CSV_SCHEMA_VERSION,
            "scope": "repository",
            "repository": repo_name,
            "description": repo_meta.get("description"),
            "is_private": is_private,
            "url": repo_meta.get("url"),
            "default_branch": default_branch,
            "primary_language": primary_language,
            "stars": int(repo_meta.get("stargazerCount", 0) or 0),
            "forks": int(repo_meta.get("forkCount", 0) or 0),
            "generated_at": to_iso,
            "window_days": days,
            "from_utc": from_iso,
            "to_utc": to_iso,
            "author_filter": author,
            "exclude_bots": bool(exclude_bots),
            "include_comments": include_comments,
            "sources": sources,
        },
        "summary": summary,
        "activities": deduped,
    }
