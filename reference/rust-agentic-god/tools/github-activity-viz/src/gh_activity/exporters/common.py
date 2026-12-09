"""Shared exporter helpers: schema, bot normalisation, CSV/JSON writers."""

from __future__ import annotations

import csv
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

CSV_COLUMNS = [
    "timestamp",
    "date",
    "type",
    "action",
    "repository",
    "author",
    "is_bot",
    "is_private",
    "number",
    "sha",
    "state",
    "title",
    "additions",
    "deletions",
    "changed_files",
    "url",
    "details",
]

CSV_SCHEMA_VERSION = "2.0"

# Logins reported by GraphQL without the ``[bot]`` suffix. REST reports them
# with the suffix, so canonicalising both to ``<login>[bot]`` keeps one
# contributor row instead of two.
KNOWN_BOT_LOGINS = {
    "sourcery-ai",
    "coderabbitai",
    "chatgpt-codex-connector",
    "copilot-pull-request-reviewer",
    "dependabot",
    "github-actions",
    "renovate",
}

# Per-type day counters carried by every daily row.
DAILY_TYPE_KEYS = [
    "commit",
    "pull_request",
    "issue",
    "pull_request_review",
    "repository_created",
    "pr_comment",
    "issue_comment",
    "release",
]


def detect_bot(login: str | None, user_type: str | None = None) -> tuple[str, bool]:
    """Return a canonical ``(login, is_bot)`` pair.

    GraphQL reports some bots as ``sourcery-ai`` while REST reports
    ``sourcery-ai[bot]``. Canonicalising the non-suffixed form merges the two
    spellings into a single contributor.
    """

    if not login or not str(login).strip():
        return ("unknown", False)

    raw = str(login).strip()
    is_bot = (
        user_type == "Bot"
        or raw.endswith("[bot]")
        or raw.lower() in KNOWN_BOT_LOGINS
    )
    if is_bot and not raw.endswith("[bot]"):
        return (f"{raw}[bot]", True)
    return (raw, is_bot)


def clean_single_line(text: str | None, max_len: int = 240) -> str:
    """Collapse whitespace and truncate to ``max_len`` with an ellipsis."""

    if not text:
        return ""
    cleaned = " ".join(str(text).split())
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "\u2026"
    return cleaned


def dedupe_and_sort(activities: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deduplicate on ``(type, url, timestamp)`` and sort newest first."""

    seen: set[tuple[str, str, str]] = set()
    out: list[dict[str, Any]] = []
    for item in activities:
        key = (
            str(item.get("type", "")),
            str(item.get("url", "")),
            str(item.get("timestamp", "")),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    out.sort(
        key=lambda a: (
            str(a.get("timestamp", "")),
            str(a.get("type", "")),
            str(a.get("url", "")),
        ),
        reverse=True,
    )
    return out


def write_json(path: str | Path, payload: dict[str, Any]) -> Path:
    """Write an export payload as pretty, UTF-8 JSON."""

    import json

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return out


def write_csv(path: str | Path, activities: Iterable[dict[str, Any]]) -> Path:
    """Write activities to RFC 4180 CSV with the canonical 17-column schema."""

    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=CSV_COLUMNS, extrasaction="ignore", lineterminator="\r\n"
        )
        writer.writeheader()
        for row in activities:
            writer.writerow({col: _csv_value(row.get(col, "")) for col in CSV_COLUMNS})
    return out


def _csv_value(value: Any) -> Any:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def build_daily_rows(
    activities: Iterable[dict[str, Any]],
    from_dt: datetime,
    to_dt: datetime,
    *,
    calendar: dict[str, int] | None = None,
    contributors: bool = False,
) -> list[dict[str, Any]]:
    """Build one row per calendar day in ``[from_dt.date(), to_dt.date()]``.

    ``calendar`` maps ISO dates to GitHub contribution counts (account scope
    only). When ``contributors`` is true each row also carries a sorted
    ``active_contributors`` list.
    """

    daily_types: dict[str, Counter[str]] = {}
    daily_authors: dict[str, set[str]] = {}

    for act in activities:
        ds = str(act.get("date") or str(act.get("timestamp", ""))[:10])
        if not ds:
            continue
        counter = daily_types.setdefault(ds, Counter())
        counter[str(act.get("type", ""))] += 1
        counter["total"] += 1
        if contributors:
            author = str(act.get("author") or "unknown")
            daily_authors.setdefault(ds, set()).add(author)

    rows: list[dict[str, Any]] = []
    cur = from_dt.date()
    end = to_dt.date()
    while cur <= end:
        ds = cur.isoformat()
        counter = daily_types.get(ds, Counter())
        row: dict[str, Any] = {
            "date": ds,
            "exported_total": counter.get("total", 0),
        }
        for key in DAILY_TYPE_KEYS:
            row[key] = counter.get(key, 0)
        if calendar is not None:
            row["github_contributions"] = int(calendar.get(ds, 0) or 0)
        if contributors:
            row["active_contributors"] = sorted(daily_authors.get(ds, set()))
        rows.append(row)
        cur += timedelta(days=1)
    return rows
