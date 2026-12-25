#!/usr/bin/env python3
"""Apply R-04 one-time repo scope prune to top-N most recently active admin repos."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from pr_review_loop.canonical import atomic_write_json, ensure_state_dir
from pr_review_loop.census import prune_state_index_to_scope
from pr_review_loop.gate_inventory import DEFAULT_DEEP_LOOP_REPOS
from pr_review_loop.github_client import GitHubClient
from pr_review_loop.prune_scope import (
    collect_local_git_commit_timestamps,
    extract_raw_items_from_etag_cache,
    fetch_human_event_timestamps,
    save_pruned_scope,
    select_top_recent_repos,
)
from pr_review_loop.storage import Ledger

DEFAULT_STATE_DIR = Path(__file__).resolve().parent / "state"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prune R-04 repo scope to top recent repos.")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument(
        "--slot-id",
        default=datetime.now(timezone.utc).strftime("prune-%Y%m%dT%H%M%SZ"),
    )
    args = parser.parse_args(argv)

    state_dir = ensure_state_dir(args.state_dir)
    ledger = Ledger(state_dir)
    ledger.init_genesis(args.slot_id)

    all_scope_path = state_dir / "repos_scope.json"
    if not all_scope_path.exists():
        raise SystemExit(f"missing {all_scope_path}; run run_stage0.py first")
    scope_doc = json.loads(all_scope_path.read_text(encoding="utf-8"))
    all_admin_repos = scope_doc.get("repos") or []

    # Preserve pre-prune full admin repo inventory once before narrowing repos_scope.json.
    full_backup_path = state_dir / "repos_scope_all.json"
    if not full_backup_path.exists():
        atomic_write_json(full_backup_path, scope_doc)
    else:
        # Use existing full list if already pruned once previously
        full_doc = json.loads(full_backup_path.read_text(encoding="utf-8"))
        if len(full_doc.get("repos") or []) > len(all_admin_repos):
            all_admin_repos = full_doc["repos"]
            scope_doc = full_doc

    raw_by_name = extract_raw_items_from_etag_cache(state_dir)
    fork_map = {r["full_name"]: bool(r.get("fork", False)) for r in all_admin_repos}
    admin_names = set(fork_map)

    client = GitHubClient(actor="pr-review-loop-stage0")
    human_events = fetch_human_event_timestamps(client, fork_map=fork_map)
    local_commits = collect_local_git_commit_timestamps(allowed_repos=admin_names)

    selected_repos, meta = select_top_recent_repos(
        all_admin_repos,
        raw_by_name,
        days=args.days,
        limit=args.limit,
        human_event_ts=human_events,
        local_commit_ts=local_commits,
        required_repos=DEFAULT_DEEP_LOOP_REPOS,
    )

    save_pruned_scope(
        state_dir,
        selected_repos=selected_repos,
        metadata=meta,
        ledger=ledger,
        slot_id=args.slot_id,
    )

    allowed_set = {r["full_name"] for r in selected_repos}
    removed_pr_keys = prune_state_index_to_scope(state_dir, allowed_set)
    updated_meta = dict(scope_doc.get("meta") or {})
    updated_meta["pruned"] = True
    updated_meta["pruned_meta"] = meta
    atomic_write_json(
        state_dir / "repos_scope.json",
        {"version": 1, "meta": updated_meta, "repos": selected_repos},
    )

    print(
        f"Pruned scope: before={meta['total_before']} kept={meta['kept_count']} "
        f"dropped={meta['dropped_count']} removed_pr_rows={len(removed_pr_keys)}"
    )
    for idx, r in enumerate(selected_repos, 1):
        print(
            f"  {idx:2d}. {r['full_name']} ({r.get('scope_tier')}) "
            f"last={r.get('last_activity_at')} src={r.get('activity_source')}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
