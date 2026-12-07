"""Privacy filters for export payloads.

Two independent, composable transforms are provided:

``filter_private_activities``
    Drop activities that belong to private repositories and recompute the
    account/repository summary from the remaining public activity.

``sanitize_payload``
    Optionally drop private activity and/or pseudonymize the payload so it can
    be shared safely. Human logins become ``user-N``, bots ``bot-N[bot]`` and
    repositories ``org-N/repo-M``. Free-text titles, URLs, commit SHAs, prose
    comments and metadata descriptions are redacted while every structured
    ``details`` token used for analytics (``merged_at``, ``closed_at``,
    ``labels``, ``language``, ``fork``, ``tag``) is preserved, so charts,
    merge velocity, label/language mixes and cadence stay accurate.

Both functions return a fresh payload and never mutate the caller's dict.
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from typing import Any

from ..github_client import parse_iso
from .account import build_account_summary
from .repo import build_repository_summary

# Free-text details are dropped; only these structured analytics tokens survive.
_PRESERVED_DETAIL_KEYS = frozenset(
    {"merged_at", "closed_at", "labels", "language", "fork", "tag"}
)


def detect_payload_scope(payload: dict[str, Any]) -> str:
    """Return ``"account"`` or ``"repository"`` for an export payload."""

    meta = payload.get("metadata") or {}
    scope = str(meta.get("scope") or "").strip().lower()
    if scope in ("account", "repository"):
        return scope
    summary = payload.get("summary") or {}
    if (
        "by_contributor" in summary
        or "human_vs_bot" in summary
        or "pr_velocity" in summary
    ):
        return "repository"
    return "account"


def _valid_dt(value: Any) -> datetime | None:
    if not value:
        return None
    dt = parse_iso(str(value))
    if dt.year == 1970 and dt.month == 1 and dt.day == 1:
        return None
    return dt


def _window(
    meta: dict[str, Any], activities: list[dict[str, Any]]
) -> tuple[datetime, datetime]:
    from_dt = _valid_dt(meta.get("from_utc"))
    to_dt = _valid_dt(meta.get("to_utc"))
    stamps = [
        dt
        for dt in (_valid_dt(act.get("timestamp")) for act in activities)
        if dt is not None
    ]
    if to_dt is None:
        to_dt = max(stamps) if stamps else datetime.now(timezone.utc)
    if from_dt is None:
        from_dt = min(stamps) if stamps else to_dt - timedelta(days=30)
    if from_dt > to_dt:
        from_dt, to_dt = to_dt, from_dt
    return from_dt, to_dt


def _contrib_collection(
    summary: dict[str, Any], *, drop_private: bool
) -> dict[str, Any]:
    """Reconstruct the GraphQL contribution shape used by ``build_account_summary``."""

    totals = summary.get("github_contribution_totals") or {}
    days = [
        {
            "date": row.get("date"),
            "contributionCount": int(row.get("github_contributions", 0) or 0),
        }
        for row in summary.get("daily_calendar") or []
        if row.get("date")
    ]
    commits_by_repo = []
    for entry in summary.get("commits_by_repository_graphql") or []:
        if drop_private and entry.get("is_private"):
            continue
        commits_by_repo.append(
            {
                "repository": {
                    "nameWithOwner": entry.get("repository", ""),
                    "isPrivate": bool(entry.get("is_private")),
                },
                "contributions": {
                    "totalCount": int(
                        entry.get("graphql_commit_contributions", 0) or 0
                    )
                },
            }
        )
    return {
        "totalCommitContributions": totals.get("commits", 0),
        "totalIssueContributions": totals.get("issues", 0),
        "totalPullRequestContributions": totals.get("pull_requests", 0),
        "totalPullRequestReviewContributions": totals.get(
            "pull_request_reviews", 0
        ),
        "totalRepositoryContributions": totals.get(
            "repositories_created", 0
        ),
        "restrictedContributionsCount": totals.get(
            "restricted_contributions", 0
        ),
        "contributionCalendar": {
            "totalContributions": totals.get("total_contributions", 0),
            "weeks": [{"contributionDays": days}],
        },
        "commitContributionsByRepository": commits_by_repo,
    }


def _rebuild_account_summary(
    payload: dict[str, Any],
    activities: list[dict[str, Any]],
    source_summary: dict[str, Any],
    *,
    drop_private: bool,
) -> dict[str, Any]:
    meta = payload.get("metadata") or {}
    from_dt, to_dt = _window(meta, activities)
    summary = build_account_summary(
        activities,
        _contrib_collection(source_summary, drop_private=drop_private),
        from_dt,
        to_dt,
    )
    totals = source_summary.get("github_contribution_totals")
    if totals is not None:
        summary["github_contribution_totals"] = copy.deepcopy(totals)
    if drop_private:
        summary["commits_by_repository_graphql"] = [
            entry
            for entry in summary.get("commits_by_repository_graphql") or []
            if not entry.get("is_private")
        ]
    return summary


def _drop_private(payload: dict[str, Any], scope: str) -> None:
    activities = list(payload.get("activities") or [])
    kept = [act for act in activities if not act.get("is_private")]
    payload["activities"] = kept
    source_summary = payload.get("summary") or {}

    if scope == "repository":
        meta = payload.setdefault("metadata", {})
        if meta.get("is_private"):
            # Privacy-safe fallback: a private repository contributes no rows.
            payload["activities"] = []
            from_dt, to_dt = _window(meta, [])
            payload["summary"] = build_repository_summary([], from_dt, to_dt)
            return
        from_dt, to_dt = _window(meta, kept)
        payload["summary"] = build_repository_summary(kept, from_dt, to_dt)
        return

    payload["summary"] = _rebuild_account_summary(
        payload, kept, source_summary, drop_private=True
    )


class Anonymizer:
    """Deterministic, order-of-appearance pseudonym mapper.

    Pass one instance to several ``sanitize_payload`` calls (for example the
    account and repository datasets of a combined report) to keep the same
    person or repository mapped to the same pseudonym everywhere.
    """

    def __init__(self) -> None:
        self._people: dict[tuple[str, bool], str] = {}
        self._people_by_login: dict[str, str] = {}
        self._human_count = 0
        self._bot_count = 0
        self._orgs: dict[str, str] = {}
        self._org_count = 0
        self._repo_counts: dict[str, int] = {}
        self._repos: dict[str, str] = {}

    def person(self, login: Any, is_bot: bool = False) -> str:
        raw = str(login or "unknown").strip() or "unknown"
        key = (raw, bool(is_bot))
        if key in self._people:
            return self._people[key]
        if raw in self._people_by_login:
            mapped = self._people_by_login[raw]
            self._people[key] = mapped
            return mapped
        if is_bot:
            self._bot_count += 1
            mapped = f"bot-{self._bot_count}[bot]"
        else:
            self._human_count += 1
            mapped = f"user-{self._human_count}"
        self._people[key] = mapped
        self._people_by_login[raw] = mapped
        return mapped

    def repository(self, name: Any) -> str:
        raw = str(name or "").strip()
        if not raw:
            return ""
        if raw in self._repos:
            return self._repos[raw]
        owner = raw.split("/", 1)[0]
        if owner not in self._orgs:
            self._org_count += 1
            self._orgs[owner] = f"org-{self._org_count}"
        org = self._orgs[owner]
        count = self._repo_counts.get(org, 0) + 1
        self._repo_counts[org] = count
        mapped = f"{org}/repo-{count}"
        self._repos[raw] = mapped
        return mapped


def _redact_details(details: Any) -> str:
    """Keep structured analytics tokens; drop prose and free-text values."""

    kept: list[str] = []
    for chunk in str(details or "").split(";"):
        chunk = chunk.strip()
        if not chunk or "=" not in chunk:
            continue
        key, value = chunk.split("=", 1)
        key = key.strip()
        if key.lower() in _PRESERVED_DETAIL_KEYS:
            kept.append(f"{key}={value.strip()}")
    return "; ".join(kept)


def _redact_title(activity: dict[str, Any]) -> str:
    number = activity.get("number")
    if number in (None, ""):
        return "[redacted]"
    kind = str(activity.get("type") or "activity")
    return f"{kind} #{number}"


def _anonymize_activities(
    activities: list[dict[str, Any]], mapper: Anonymizer
) -> None:
    for act in activities:
        login = act.get("author")
        is_bot = bool(act.get("is_bot")) or str(login or "").endswith("[bot]")
        if login not in (None, ""):
            act["author"] = mapper.person(login, is_bot)
        act["is_bot"] = is_bot
        if act.get("repository"):
            act["repository"] = mapper.repository(act.get("repository"))
        act["title"] = _redact_title(act)
        act["url"] = ""
        act["sha"] = ""
        act["details"] = _redact_details(act.get("details"))


def _anonymize(
    payload: dict[str, Any], scope: str, mapper: Anonymizer
) -> None:
    activities = list(payload.get("activities") or [])
    _anonymize_activities(activities, mapper)
    payload["activities"] = activities

    meta = payload.setdefault("metadata", {})
    if scope == "repository":
        if meta.get("repository"):
            meta["repository"] = mapper.repository(meta.get("repository"))
        meta["description"] = ""
        meta["url"] = ""
    else:
        if meta.get("username"):
            meta["username"] = mapper.person(meta.get("username"), False)
        meta["name"] = None
        meta["profile_url"] = ""

    source_summary = payload.get("summary") or {}
    if scope == "repository":
        from_dt, to_dt = _window(meta, activities)
        payload["summary"] = build_repository_summary(activities, from_dt, to_dt)
        return
    remapped = copy.deepcopy(source_summary)
    for entry in remapped.get("commits_by_repository_graphql") or []:
        entry["repository"] = mapper.repository(entry.get("repository"))
    payload["summary"] = _rebuild_account_summary(
        payload, activities, remapped, drop_private=False
    )


def filter_private_activities(payload: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of ``payload`` with private activity and repos removed."""

    out = copy.deepcopy(payload)
    _drop_private(out, detect_payload_scope(out))
    return out


def sanitize_payload(
    payload: dict[str, Any],
    *,
    anonymize: bool = False,
    exclude_private: bool = False,
    anonymizer: Anonymizer | None = None,
) -> dict[str, Any]:
    """Return a privacy-safe copy of an account or repository payload."""

    out = copy.deepcopy(payload)
    scope = detect_payload_scope(out)
    if exclude_private:
        _drop_private(out, scope)
    if anonymize:
        _anonymize(out, scope, anonymizer or Anonymizer())
    return out
