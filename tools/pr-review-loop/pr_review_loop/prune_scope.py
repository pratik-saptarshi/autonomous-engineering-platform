"""R-04 scope pruning: select top-N most recently active admin repositories (excluding fork-sync noise)."""

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .canonical import atomic_write_json, parse_utc_iso, utc_now_iso
from .gate_inventory import DEFAULT_DEEP_LOOP_REPOS
from .github_client import GitHubClient
from .storage import Ledger


def fetch_human_event_timestamps(
    client: GitHubClient,
    *,
    owner: str = "pratik-saptarshi",
    fork_map: dict[str, bool] | None = None,
    max_pages: int = 3,
) -> dict[str, str]:
    """Return latest human/interactive event timestamp per repo, skipping automated fork-sync pushes."""
    latest: dict[str, str] = {}
    for page in range(1, max_pages + 1):
        items = client.rest_get_optional_json(
            f"users/{owner}/events?per_page=100&page={page}"
        )
        if not isinstance(items, list) or not items:
            break
        for ev in items:
            repo = (ev.get("repo") or {}).get("name")
            ev_type = ev.get("type", "")
            ts = ev.get("created_at", "")
            if not repo or not ts:
                continue
            if fork_map and fork_map.get(repo) and ev_type == "PushEvent":
                continue
            if ts > latest.get(repo, ""):
                latest[repo] = ts
    return latest


def collect_local_git_commit_timestamps(
    *,
    search_dirs: tuple[Path, ...] = (Path.home() / "Git-SCM", Path.home() / "Build"),
    allowed_repos: set[str] | None = None,
) -> dict[str, str]:
    """Collect latest local commit timestamps mapped to GitHub owner/repo slugs."""
    latest: dict[str, str] = {}
    for base in search_dirs:
        if not base.is_dir():
            continue
        for child in sorted(base.iterdir()):
            if not child.is_dir() or not (child / ".git").exists():
                continue
            rem_proc = subprocess.run(
                ["git", "-C", str(child), "remote", "get-url", "origin"],
                capture_output=True,
                text=True,
            )
            rem = rem_proc.stdout.strip()
            if rem_proc.returncode != 0 or "github.com" not in rem:
                continue
            slug = rem.split("github.com")[-1].lstrip(":/")
            if slug.endswith(".git"):
                slug = slug[:-4]
            if allowed_repos is not None and slug not in allowed_repos:
                continue
            ts_proc = subprocess.run(
                ["git", "-C", str(child), "log", "-1", "--format=%cI"],
                capture_output=True,
                text=True,
            )
            raw_ts = ts_proc.stdout.strip()
            if ts_proc.returncode != 0 or not raw_ts:
                continue
            try:
                iso_utc = parse_utc_iso(raw_ts).strftime("%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                continue
            if iso_utc > latest.get(slug, ""):
                latest[slug] = iso_utc
    return latest


def extract_raw_items_from_etag_cache(state_dir: Path) -> dict[str, dict[str, Any]]:
    """Extract raw user/repos items cached during census to avoid extra API calls."""
    cache_path = state_dir / "etag_cache.json"
    if not cache_path.exists():
        return {}
    raw = json.loads(cache_path.read_text(encoding="utf-8"))
    by_name: dict[str, dict[str, Any]] = {}
    for key, page_obj in (raw.get("pages") or {}).items():
        if not key.startswith("user:repos::"):
            continue
        for item in page_obj.get("items") or []:
            fname = item.get("full_name")
            if isinstance(fname, str):
                by_name[fname] = item
    return by_name


def select_top_recent_repos(
    all_admin_repos: list[dict[str, Any]],
    raw_by_name: dict[str, dict[str, Any]],
    *,
    days: int = 30,
    limit: int = 20,
    human_event_ts: dict[str, str] | None = None,
    local_commit_ts: dict[str, str] | None = None,
    required_repos: tuple[str, ...] | frozenset[str] = DEFAULT_DEEP_LOOP_REPOS,
    now_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select up to `limit` admin repos with strongest non-fork-sync activity in last `days`."""
    ref_now = now_utc or datetime.now(timezone.utc)
    cutoff_iso = (ref_now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    human_ts_map = human_event_ts or {}
    local_ts_map = local_commit_ts or {}
    required_set = set(required_repos)

    ranked_candidates: list[tuple[str, str, dict[str, Any]]] = []
    out_of_window = 0

    for repo_info in all_admin_repos:
        fn = repo_info["full_name"]
        raw = raw_by_name.get(fn) or {}
        is_fork = bool(raw.get("fork", repo_info.get("fork", False)))
        signals: list[tuple[str, str]] = []

        pushed_at = raw.get("pushed_at") or ""
        updated_at = raw.get("updated_at") or ""
        if not is_fork and pushed_at:
            signals.append((pushed_at, "non_fork_push"))
        if fn in human_ts_map and human_ts_map[fn]:
            signals.append((human_ts_map[fn], "github_human_event"))
        if fn in local_ts_map and local_ts_map[fn]:
            signals.append((local_ts_map[fn], "local_git_commit"))
        if is_fork and updated_at:
            signals.append((updated_at, "fork_updated_at"))

        best_ts, best_src = max(signals) if signals else ("", "none")
        if best_ts >= cutoff_iso or fn in required_set:
            if best_ts < cutoff_iso:
                out_of_window += 1
            enriched = dict(repo_info)
            enriched["last_activity_at"] = best_ts
            enriched["activity_source"] = best_src
            ranked_candidates.append((best_ts, fn.lower(), enriched))
        else:
            out_of_window += 1

    # Descending by timestamp, ascending by lower-case full_name on exact ties.
    ranked_candidates.sort(key=lambda item: item[1])
    ranked_candidates.sort(key=lambda item: item[0], reverse=True)

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()

    # Reserve required deep-loop repos first, then fill remaining slots up to limit.
    required_items = [item for item in ranked_candidates if item[2]["full_name"] in required_set]
    other_items = [item for item in ranked_candidates if item[2]["full_name"] not in required_set]

    for _ts, _name, entry in required_items:
        selected.append(entry)
        seen.add(entry["full_name"])

    for _ts, _name, entry in other_items:
        if len(selected) >= limit:
            break
        if entry["full_name"] not in seen:
            selected.append(entry)
            seen.add(entry["full_name"])

    # Present in final activity ranking order (descending by last_activity_at, then name).
    selected.sort(key=lambda r: r["full_name"].lower())
    selected.sort(key=lambda r: r.get("last_activity_at", ""), reverse=True)

    meta = {
        "rule": "top_recent_non_fork_sync_activity",
        "window_days": days,
        "limit": limit,
        "cutoff_utc": cutoff_iso,
        "total_before": len(all_admin_repos),
        "candidates_in_window": len(ranked_candidates),
        "kept_count": len(selected),
        "dropped_count": len(all_admin_repos) - len(selected),
        "out_of_window_count": out_of_window,
        "required_repos_preserved": sorted(required_set & seen),
    }
    return selected, meta


def save_pruned_scope(
    state_dir: Path,
    *,
    selected_repos: list[dict[str, Any]],
    metadata: dict[str, Any],
    ledger: Ledger,
    slot_id: str,
) -> dict[str, Any]:
    """Persist pruned_repos.json atomically and record SCOPE_PRUNED in ledger.jsonl."""
    doc = {
        "version": 1,
        "pruned_at": utc_now_iso(),
        "metadata": metadata,
        "repos": selected_repos,
    }
    atomic_write_json(state_dir / "pruned_repos.json", doc)
    ledger.append(
        slot_id=slot_id,
        job_type="stage0",
        event_type="SCOPE_PRUNED",
        payload={
            "total_before": metadata["total_before"],
            "kept_count": metadata["kept_count"],
            "dropped_count": metadata["dropped_count"],
            "window_days": metadata["window_days"],
            "limit": metadata["limit"],
            "kept_repos": [r["full_name"] for r in selected_repos],
        },
    )
    return doc


def load_pruned_repo_names(state_dir: Path) -> set[str] | None:
    """Return active pruned repo set if pruned_repos.json exists, else None."""
    path = state_dir / "pruned_repos.json"
    if not path.exists():
        return None
    doc = json.loads(path.read_text(encoding="utf-8"))
    return {
        r["full_name"]
        for r in (doc.get("repos") or [])
        if isinstance(r, dict) and isinstance(r.get("full_name"), str)
    }
