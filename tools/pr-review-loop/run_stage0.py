#!/usr/bin/env python3
"""Stage 0 bootstrap runner: GENESIS ledger, C-10 gate inventory, R-04 census, reconciliation, tracker."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from pr_review_loop.canonical import atomic_write_json, ensure_state_dir
from pr_review_loop.census import (
    enumerate_admin_repos,
    reconcile_independent_total,
    run_fleet_pr_census,
)
from pr_review_loop.gate_inventory import (
    DEFAULT_DEEP_LOOP_REPOS,
    collect_and_save_gate_inventory,
)
from pr_review_loop.github_client import ETagCache, GitHubClient
from pr_review_loop.prune_scope import load_pruned_repo_names
from pr_review_loop.storage import Ledger, StateIndex
from pr_review_loop.tracker import generate_tracker_artifacts

DEFAULT_STATE_DIR = Path(__file__).resolve().parent / "state"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Execute Stage 0 read-only GitHub bootstrap.")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument(
        "--slot-id",
        default=datetime.now(timezone.utc).strftime("stage0-%Y%m%dT%H%M%SZ"),
    )
    args = parser.parse_args(argv)

    state_dir = ensure_state_dir(args.state_dir)
    ledger = Ledger(state_dir)
    ledger.init_genesis(
        args.slot_id,
        payload={
            "plan_version": "2.2",
            "stage": 0,
            "c03_tripwire_owner": "tier1_validate",
            "posting_scope": list(DEFAULT_DEEP_LOOP_REPOS),
        },
    )

    client = GitHubClient(actor="pr-review-loop-stage0")

    print("[1/5] Collecting C-10 gate inventory for deep-loop repositories...")
    gate_inventory = collect_and_save_gate_inventory(
        client,
        repos=DEFAULT_DEEP_LOOP_REPOS,
        state_dir=state_dir,
        ledger=ledger,
        slot_id=args.slot_id,
    )

    etag_cache = ETagCache(state_dir / "etag_cache.json")
    print("[2/5] Enumerating R-04 owner + admin repositories...")
    all_repos, scope_meta = enumerate_admin_repos(client, etag_cache)
    pruned_names = load_pruned_repo_names(state_dir)
    pruned_active = pruned_names is not None
    if pruned_names is not None:
        repos = [r for r in all_repos if r["full_name"] in pruned_names]
        scope_meta["pruned"] = True
        scope_meta["pruned_count"] = len(repos)
    else:
        repos = all_repos
    atomic_write_json(
        state_dir / "repos_scope.json",
        {"version": 1, "meta": scope_meta, "repos": repos},
    )
    ledger.append(
        slot_id=args.slot_id,
        job_type="stage0",
        event_type="REPO_SCOPE_ENUMERATED",
        payload={
            "admin_count": scope_meta["admin_count"],
            "active_scope_count": len(repos),
            "pruned_active": pruned_active,
            "total_visible": scope_meta["total_visible"],
            "excluded_non_admin": [x["full_name"] for x in scope_meta["excluded_non_admin"]],
        },
    )

    print(f"[3/5] Running ETag-aware REST open-PR census across {len(repos)} repos...")
    census_out = run_fleet_pr_census(
        client,
        repos=repos,
        state_dir=state_dir,
        slot_id=args.slot_id,
        ledger=ledger,
        etag_cache=etag_cache,
    )
    # Persist updated open_pr_count per repo cleanly.
    atomic_write_json(
        state_dir / "repos_scope.json",
        {"version": 1, "meta": scope_meta, "repos": repos},
    )

    print("[4/5] Running independent total reconciliation (GraphQL + Search API)...")
    reconciliation = reconcile_independent_total(
        client,
        repos=repos,
        rest_counts_by_repo=census_out["rest_counts_by_repo"],
        owners_fully_admin=scope_meta["owners_fully_admin"],
        owner_types=scope_meta["owner_types"],
        pruned_scope_active=pruned_active,
    )
    atomic_write_json(state_dir / "stage0_reconciliation.json", reconciliation)
    ledger.append(
        slot_id=args.slot_id,
        job_type="stage0",
        event_type="STAGE0_RECONCILIATION",
        payload=reconciliation,
    )

    print("[5/5] Writing witness_head.json and tracker workbook (.xlsx, JSON, CSV)...")
    witness = ledger.write_witness(state_dir / "witness_head.json")
    prs_map = StateIndex(state_dir).load().get("prs") or {}
    generate_tracker_artifacts(
        state_dir=state_dir,
        repos=repos,
        prs_map=prs_map,
        gate_inventory=gate_inventory,
        census_receipt=census_out["receipt"],
        reconciliation=reconciliation,
        witness=witness,
    )
    print(
        f"Stage 0 bootstrap complete: repos={len(repos)}, "
        f"open_prs={census_out['receipt']['open_pr_count']}, "
        f"reconcile_match={reconciliation['exact_match']}, "
        f"ledger_seq={witness['seq']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
