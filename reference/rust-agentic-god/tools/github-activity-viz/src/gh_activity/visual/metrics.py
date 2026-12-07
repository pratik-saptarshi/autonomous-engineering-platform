"""Turn export JSON payloads into render-ready metric bundles.

Supports v2 account payloads (``metadata.scope == "account"``), legacy v1
account payloads (no ``scope`` key), and v2 repository payloads
(``metadata.scope == "repository"``). Repository payloads produce two complete
bundles — ``all`` and ``humans_only`` — so the dashboard can switch instantly
without another round-trip.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Iterable

from ..exporters.repo import _parse_detail_values
from ..github_client import parse_iso

TYPE_LABELS = {
    "pr_comment": "PR comments",
    "issue": "Issues",
    "pull_request": "Pull requests",
    "commit": "Commits",
    "issue_comment": "Issue comments",
    "repository_created": "Repos created/forked",
    "pull_request_review": "PR reviews",
    "release": "Releases",
}

TYPE_COLORS = {
    "pr_comment": "var(--chart-1)",
    "pull_request": "var(--chart-2)",
    "issue": "var(--chart-3)",
    "commit": "var(--chart-4)",
    "issue_comment": "color-mix(in srgb, var(--chart-1) 60%, var(--info))",
    "repository_created": "var(--chart-5)",
    "pull_request_review": "var(--chart-6)",
    "release": "var(--info)",
}

TYPE_SERIES = {
    "pr_comment": "comments",
    "issue_comment": "comments",
    "pull_request": "pull_request",
    "issue": "issue",
    "commit": "commit",
    "repository_created": "other",
    "pull_request_review": "other",
    "release": "other",
}

DOW_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

PR_STATE_ORDER = [
    ("MERGED", "Merged", "var(--success)"),
    ("CLOSED", "Closed", "var(--muted-foreground)"),
    ("OPEN", "Open", "var(--info)"),
]
ISSUE_STATE_ORDER = [
    ("CLOSED", "Closed", "var(--success)"),
    ("OPEN", "Open", "var(--warning)"),
]
REVIEW_STATE_ORDER = [
    ("CHANGES_REQUESTED", "Changes req", "var(--warning)"),
    ("COMMENTED", "Commented", "var(--chart-1)"),
    ("APPROVED", "Approved", "var(--success)"),
    ("DISMISSED", "Dismissed", "var(--muted-foreground)"),
]
REPO_STATE_ORDER = [
    ("FORK", "Fork", "var(--chart-5)"),
    ("SOURCE", "Source", "color-mix(in srgb, var(--chart-5) 55%, var(--secondary))"),
]
LABEL_COLORS = [
    "var(--chart-1)",
    "var(--chart-2)",
    "var(--chart-3)",
    "var(--chart-4)",
    "var(--chart-5)",
    "var(--chart-6)",
]


def _as_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _pct(part: int, whole: int) -> float:
    return (part / whole * 100.0) if whole else 0.0


def _fmt_day(dt: datetime) -> str:
    return f"{dt.strftime('%b')} {dt.day}"


def _fmt_short(dt: datetime) -> str:
    return f"{dt.month:02d}/{dt.day:02d}"


def _valid_dt(value: Any) -> datetime | None:
    if not value:
        return None
    dt = parse_iso(str(value))
    if dt.year == 1970 and dt.month == 1 and dt.day == 1:
        return None
    return dt


def detect_scope(data: dict[str, Any]) -> str:
    """Return ``"account"`` or ``"repository"`` for an export payload."""

    meta = data.get("metadata") or {}
    scope = str(meta.get("scope") or "").strip().lower()
    if scope in ("account", "repository"):
        return scope
    summary = data.get("summary") or {}
    if (
        "by_contributor" in summary
        or "human_vs_bot" in summary
        or "pr_velocity" in summary
    ):
        return "repository"
    return "account"


def _window_dates(
    meta: dict[str, Any], activities: list[dict[str, Any]]
) -> tuple[datetime, datetime]:
    from_dt = _valid_dt(meta.get("from_utc"))
    to_dt = _valid_dt(meta.get("to_utc"))

    stamps = []
    for act in activities:
        dt = _valid_dt(act.get("timestamp"))
        if dt is not None:
            stamps.append(dt)

    if to_dt is None:
        to_dt = max(stamps) if stamps else datetime(1970, 1, 1)
    if from_dt is None:
        from_dt = min(stamps) if stamps else to_dt - timedelta(days=30)
    if from_dt > to_dt:
        from_dt, to_dt = to_dt, from_dt
    return from_dt, to_dt


def _activity_type(act: dict[str, Any]) -> str:
    return str(act.get("type") or "")


def _recompute_repo_rows(activities: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    counts: dict[str, Counter[str]] = {}
    private: dict[str, bool] = {}
    for act in activities:
        repo = str(act.get("repository") or "unknown")
        counter = counts.setdefault(repo, Counter())
        counter[_activity_type(act)] += 1
        counter["total"] += 1
        private[repo] = bool(act.get("is_private"))
    return [
        {
            "repository": repo,
            "is_private": private.get(repo, False),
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
        for repo, counter in sorted(
            counts.items(), key=lambda kv: (-kv[1]["total"], kv[0])
        )
    ]


def _recompute_contributors(
    activities: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    counts: dict[str, Counter[str]] = {}
    bots: dict[str, bool] = {}
    for act in activities:
        author = str(act.get("author") or "unknown")
        counter = counts.setdefault(author, Counter())
        counter[_activity_type(act)] += 1
        counter["total"] += 1
        bots[author] = bool(act.get("is_bot"))
    return [
        {
            "author": author,
            "is_bot": bots.get(author, False),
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
            counts.items(), key=lambda kv: (-kv[1]["total"], kv[0])
        )
    ]


def _median_merge_hours(activities: Iterable[dict[str, Any]]) -> float | None:
    hours: list[float] = []
    for act in activities:
        if _activity_type(act) != "pull_request":
            continue
        merged = _parse_detail_values(str(act.get("details", "")), "merged_at")
        if not merged:
            continue
        merged_dt = _valid_dt(merged[0])
        created_dt = _valid_dt(act.get("timestamp"))
        if merged_dt is None or created_dt is None:
            continue
        delta = (merged_dt - created_dt).total_seconds() / 3600.0
        if delta >= 0:
            hours.append(delta)
    if not hours:
        return None
    hours.sort()
    mid = len(hours) // 2
    if len(hours) % 2:
        return round(hours[mid], 2)
    return round((hours[mid - 1] + hours[mid]) / 2.0, 2)


def _parse_labels(details: Any) -> list[str]:
    return _parse_detail_values(str(details or ""), "labels")


def _parse_language(details: Any) -> str:
    values = _parse_detail_values(str(details or ""), "language")
    return values[0] if values else ""


def _cadence(activities: Iterable[dict[str, Any]]) -> dict[str, Any]:
    dow = [0] * 7
    hour = [0] * 24
    for act in activities:
        dt = _valid_dt(act.get("timestamp"))
        if dt is None:
            continue
        dow[dt.weekday()] += 1
        hour[dt.hour] += 1

    peak_dow = max(range(7), key=lambda i: dow[i]) if any(dow) else 0
    active_dows = [i for i, count in enumerate(dow) if count > 0]
    quiet_dow = min(active_dows, key=lambda i: dow[i]) if active_dows else 0

    peak_window_start = 0
    peak_window_total = -1
    for start in range(24):
        window = sum(hour[(start + offset) % 24] for offset in range(3))
        if window > peak_window_total:
            peak_window_start = start
            peak_window_total = window

    peak_hour = max(range(24), key=lambda i: hour[i]) if any(hour) else 0

    return {
        "dow": dow,
        "hour": hour,
        "peak_dow_idx": peak_dow,
        "quiet_dow_idx": quiet_dow,
        "peak_dow_count": dow[peak_dow],
        "quiet_dow_count": dow[quiet_dow],
        "peak_window_start": peak_window_start,
        "peak_window_end": (peak_window_start + 2) % 24,
        "peak_window_total": max(peak_window_total, 0),
        "peak_hour": peak_hour,
        "peak_hour_count": hour[peak_hour],
    }


def build_bundle(
    scope: str,
    data: dict[str, Any],
    activities: list[dict[str, Any]],
    repo_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute every metric the dashboard needs for one activity subset."""

    meta = data.get("metadata") or {}
    summary = data.get("summary") or {}
    from_dt, to_dt = _window_dates(meta, activities)
    start_date = from_dt.date()
    end_date = to_dt.date()

    per_day: dict[str, Counter[str]] = {}
    per_day_authors: dict[str, set[str]] = {}
    for act in activities:
        ds = str(act.get("date") or str(act.get("timestamp", ""))[:10])
        if not ds:
            continue
        counter = per_day.setdefault(ds, Counter())
        counter["total"] += 1
        series = TYPE_SERIES.get(_activity_type(act))
        if series:
            counter[series] += 1
        per_day_authors.setdefault(ds, set()).add(
            str(act.get("author") or "unknown")
        )

    gh_map: dict[str, int] = {}
    for row in summary.get("daily_calendar", []) or []:
        if "github_contributions" in row:
            gh_map[str(row.get("date", ""))] = _as_int(
                row.get("github_contributions")
            )

    daily: list[dict[str, Any]] = []
    cur = start_date
    while cur <= end_date:
        ds = cur.isoformat()
        counter = per_day.get(ds, Counter())
        comments = counter.get("comments", 0)
        row = {
            "date": ds,
            "label": _fmt_day(cur),
            "full": f"{cur.strftime('%b')} {cur.day:02d}, {cur.year}",
            "short": _fmt_short(cur),
            "comments": comments,
            "pull_request": counter.get("pull_request", 0),
            "issue": counter.get("issue", 0),
            "commit": counter.get("commit", 0),
            "other": counter.get("other", 0),
            "exported_total": counter.get("total", 0),
            "active_contributors": len(per_day_authors.get(ds, set())),
        }
        if scope == "account":
            row["github_contributions"] = gh_map.get(ds, 0)
        daily.append(row)
        cur += timedelta(days=1)

    active_days = sum(1 for row in daily if row["exported_total"] > 0)
    peak = max(daily, key=lambda r: r["exported_total"]) if daily else None
    if peak is not None and peak["exported_total"] == 0:
        peak = None

    counts = Counter(_activity_type(act) for act in activities)
    count_total = sum(counts.values())
    type_rows = [
        {
            "type": key,
            "label": TYPE_LABELS.get(key, key.replace("_", " ").title()),
            "count": count,
            "pct": _pct(count, count_total),
            "color": TYPE_COLORS.get(key, "var(--chart-6)"),
        }
        for key, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    repo_rows: list[dict[str, Any]] = []
    contributor_rows: list[dict[str, Any]] = []
    if scope == "account":
        source_repos = summary.get("by_repository")
        if not source_repos:
            source_repos = _recompute_repo_rows(activities)
        for repo in (source_repos or [])[:8]:
            comments = _as_int(repo.get("pr_comment")) + _as_int(
                repo.get("issue_comment")
            )
            other = (
                _as_int(repo.get("repository_created"))
                + _as_int(repo.get("pull_request_review"))
                + _as_int(repo.get("release"))
            )
            repo_rows.append(
                {
                    "name": str(repo.get("repository", "unknown")),
                    "is_private": bool(repo.get("is_private")),
                    "comments": comments,
                    "pull_request": _as_int(repo.get("pull_request")),
                    "issue": _as_int(repo.get("issue")),
                    "commit": _as_int(repo.get("commit")),
                    "other": other,
                    "total": _as_int(repo.get("total")),
                }
            )
    else:
        # Always derive contributor rows from the *current* activity subset so
        # the "humans only" bundle is genuinely filtered (not the full summary).
        source_people = _recompute_contributors(activities)
        for person in (source_people or [])[:8]:
            comments = _as_int(person.get("pr_comment")) + _as_int(
                person.get("issue_comment")
            )
            other = (
                _as_int(person.get("repository_created"))
                + _as_int(person.get("pull_request_review"))
                + _as_int(person.get("release"))
            )
            contributor_rows.append(
                {
                    "name": str(person.get("author", "unknown")),
                    "is_bot": bool(person.get("is_bot")),
                    "comments": comments,
                    "pull_request": _as_int(person.get("pull_request")),
                    "issue": _as_int(person.get("issue")),
                    "commit": _as_int(person.get("commit")),
                    "other": other,
                    "total": _as_int(person.get("total")),
                }
            )

    max_row_total = max(
        (row["total"] for row in (repo_rows or contributor_rows)), default=1
    ) or 1

    pr_acts = [a for a in activities if _activity_type(a) == "pull_request"]
    issue_acts = [a for a in activities if _activity_type(a) == "issue"]
    review_acts = [
        a for a in activities if _activity_type(a) == "pull_request_review"
    ]
    repo_acts = [
        a for a in activities if _activity_type(a) == "repository_created"
    ]
    release_acts = [a for a in activities if _activity_type(a) == "release"]
    commit_acts = [a for a in activities if _activity_type(a) == "commit"]

    pr_states = Counter(str(a.get("state", "")).upper() for a in pr_acts)
    merged = pr_states.get("MERGED", 0)
    merged += sum(
        1
        for act in pr_acts
        if pr_states.get("MERGED", 0) == 0
        and _parse_detail_values(str(act.get("details", "")), "merged_at")
    )
    if merged:
        pr_states["MERGED"] = merged
    issue_states = Counter(str(a.get("state", "")).upper() for a in issue_acts)
    review_states = Counter(str(a.get("state", "")).upper() for a in review_acts)
    repo_states = Counter(str(a.get("state", "")).upper() for a in repo_acts)

    languages: Counter[str] = Counter()
    for act in repo_acts:
        languages[_parse_language(act.get("details")) or "Unknown"] += 1

    label_counter: Counter[str] = Counter()
    for act in issue_acts:
        for label in _parse_labels(act.get("details")):
            label_counter[label] += 1
    top_labels = [
        [label, count]
        for label, count in sorted(
            label_counter.items(), key=lambda kv: (-kv[1], kv[0])
        )[:5]
    ]

    def sum_field(rows: Iterable[dict[str, Any]], key: str) -> int:
        return sum(_as_int(row.get(key)) for row in rows)

    pr_additions = sum_field(pr_acts, "additions")
    pr_deletions = sum_field(pr_acts, "deletions")
    pr_changed_files = sum_field(pr_acts, "changed_files")
    commit_additions = sum_field(commit_acts, "additions")
    commit_deletions = sum_field(commit_acts, "deletions")

    # Derived from the current subset rather than the summary so filtered
    # bundles (humans only) stay internally consistent.
    bots = {str(a.get("author")) for a in activities if a.get("is_bot")}
    humans = {str(a.get("author")) for a in activities if not a.get("is_bot")}
    human_count = sum(1 for a in activities if not a.get("is_bot"))
    human_vs_bot = {
        "human_activities": human_count,
        "bot_activities": len(activities) - human_count,
        "human_contributors": len(humans),
        "bot_contributors": len(bots),
    }

    contributor_count = len({str(a.get("author") or "unknown") for a in activities})

    gh_totals = summary.get("github_contribution_totals") or {}
    gh_total = _as_int(gh_totals.get("total_contributions"))
    gh_commits = _as_int(gh_totals.get("commits"))

    median_hours = _median_merge_hours(pr_acts)

    # Diff churn for the "Pull requests" outcome row is always PR-only: merged
    # PR commits are already represented in the PR diff stats, so adding the
    # commit totals on top would double-count them. Commit churn stays
    # available separately via ``commit_additions``/``commit_deletions``.
    additions = pr_additions
    deletions = pr_deletions

    return {
        "scope": scope,
        "window_label": f"{_fmt_day(from_dt)} \u2013 {_fmt_day(to_dt)}",
        "from_date": start_date.isoformat(),
        "to_date": end_date.isoformat(),
        "total_rows": len(activities),
        "count_total": count_total,
        "repo_count": len(
            {str(a.get("repository")) for a in activities if a.get("repository")}
        )
        or len(summary.get("by_repository", []) or []),
        "contributor_count": contributor_count,
        "active_days": active_days,
        "calendar_days": len(daily),
        "peak": peak,
        "peak_date": peak["full"] if peak else "n/a",
        "peak_value": peak["exported_total"] if peak else 0,
        "gh_total": gh_total,
        "gh_commits": gh_commits,
        "has_gh": scope == "account",
        "daily": daily,
        "type_rows": type_rows,
        "repo_rows": repo_rows,
        "contributor_rows": contributor_rows,
        "max_row_total": max_row_total,
        "pr_total": len(pr_acts),
        "commit_count": len(commit_acts),
        "pr_states": dict(pr_states),
        "pr_merged": merged,
        "merge_rate": _pct(merged, len(pr_acts)),
        "median_merge_hours": median_hours,
        "issue_total": len(issue_acts),
        "issue_states": dict(issue_states),
        "issues_closed": issue_states.get("CLOSED", 0),
        "close_rate": _pct(issue_states.get("CLOSED", 0), len(issue_acts)),
        "review_total": len(review_acts),
        "review_states": dict(review_states),
        "release_total": len(release_acts),
        "releases_count": len(release_acts),
        "repo_acts_total": len(repo_acts),
        "repo_states": dict(repo_states),
        "languages": [[name, count] for name, count in languages.most_common(5)],
        "labels": top_labels,
        "additions": additions,
        "deletions": deletions,
        "changed_files": pr_changed_files,
        "pr_additions": pr_additions,
        "pr_deletions": pr_deletions,
        "pr_changed_files": pr_changed_files,
        "commit_additions": commit_additions,
        "commit_deletions": commit_deletions,
        "human_vs_bot": human_vs_bot,
        "cadence": _cadence(activities),
        "repo_meta": repo_meta or {},
    }


def _repo_meta_from_payload(data: dict[str, Any]) -> dict[str, Any]:
    meta = data.get("metadata") or {}
    # Deliberately omit free-text descriptions/URLs: the payload is embedded in
    # a fully offline HTML file and must never introduce external links.
    return {
        "name": str(meta.get("repository") or ""),
        "language": str(meta.get("primary_language") or ""),
        "branch": str(meta.get("default_branch") or ""),
        "stars": _as_int(meta.get("stars")),
        "forks": _as_int(meta.get("forks")),
        "is_private": bool(meta.get("is_private")),
    }


def build_tab(data: dict[str, Any]) -> dict[str, Any]:
    """Build one dashboard tab (one scope) with its bundle variants."""

    scope = detect_scope(data)
    meta = data.get("metadata") or {}
    activities = list(data.get("activities") or [])
    repo_meta = _repo_meta_from_payload(data) if scope == "repository" else {}

    all_bundle = build_bundle(scope, data, activities, repo_meta)
    bundles: dict[str, Any] = {"all": all_bundle}

    if scope == "repository":
        humans = [act for act in activities if not act.get("is_bot")]
        bundles["humans_only"] = build_bundle(scope, data, humans, repo_meta)
        label = f"Repository \u00b7 {repo_meta.get('name') or meta.get('repository', 'repo')}"
        short = "Repository"
    else:
        label = f"Account \u00b7 {meta.get('username') or 'viewer'}"
        short = "Account"

    return {
        "id": scope,
        "kind": scope,
        "label": label,
        "short": short,
        "bundles": bundles,
        "repo": repo_meta,
    }


def build_payload(datasets: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the JSON payload embedded in the rendered dashboard."""

    tabs = [build_tab(data) for data in datasets]
    return {
        "tabs": tabs,
        "tab_count": len(tabs),
    }
