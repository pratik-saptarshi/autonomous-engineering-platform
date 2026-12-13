#!/usr/bin/env python3
"""Automated G-0 exit-gate verifier for Stage 0 (Plan v2.2 §9)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pr_review_loop.canonical import atomic_write_json, utc_now_iso
from pr_review_loop.gate_inventory import DEFAULT_DEEP_LOOP_REPOS
from pr_review_loop.tracker import read_xlsx_sheets, read_xlsx_witness
from verify_ledger import verify_chain

DEFAULT_STATE_DIR = Path(__file__).resolve().parent / "state"


def check_g0(state_dir: Path) -> dict[str, Any]:
    """Validate all four G-0 clauses from disk artifacts."""
    errors: list[str] = []
    checks: dict[str, Any] = {}

    xlsx_path = state_dir / "standing-pr-review-tracker.xlsx"
    repos_scope_path = state_dir / "repos_scope.json"
    receipt_path = state_dir / "census_receipt.json"
    recon_path = state_dir / "stage0_reconciliation.json"
    ledger_path = state_dir / "ledger.jsonl"
    witness_path = state_dir / "witness_head.json"
    gate_inv_path = state_dir / "gate_inventory.json"

    for required in (
        xlsx_path,
        repos_scope_path,
        receipt_path,
        recon_path,
        ledger_path,
        witness_path,
        gate_inv_path,
    ):
        if not required.exists():
            errors.append(f"missing Stage 0 artifact: {required}")
    if errors:
        return {"ok": False, "checked_at": utc_now_iso(), "checks": checks, "errors": errors}

    sheets = read_xlsx_sheets(xlsx_path)
    repos_scope = json.loads(repos_scope_path.read_text(encoding="utf-8"))
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    recon = json.loads(recon_path.read_text(encoding="utf-8"))
    witness_file = json.loads(witness_path.read_text(encoding="utf-8"))
    gate_inv = json.loads(gate_inv_path.read_text(encoding="utf-8"))

    # 1. Repos tab exists and matches repos_scope (and pruned_repos.json when present) 1:1.
    repos_rows = sheets.get("Repos")
    expected_repos = sorted(r["full_name"] for r in repos_scope["repos"])
    pruned_path = state_dir / "pruned_repos.json"
    pruned_expected = None
    if pruned_path.exists():
        pruned_doc = json.loads(pruned_path.read_text(encoding="utf-8"))
        pruned_expected = sorted(r["full_name"] for r in (pruned_doc.get("repos") or []))
    if not repos_rows or len(repos_rows) < 2:
        errors.append("Repos tab missing or empty")
        checks["repos_tab_match"] = False
    else:
        tab_repo_names = sorted(str(row[0]) for row in repos_rows[1:] if row and row[0])
        if tab_repo_names != expected_repos:
            missing = set(expected_repos) - set(tab_repo_names)
            extra = set(tab_repo_names) - set(expected_repos)
            errors.append(f"Repos tab mismatch: missing={sorted(missing)} extra={sorted(extra)}")
            checks["repos_tab_match"] = False
        elif pruned_expected is not None and tab_repo_names != pruned_expected:
            missing = set(pruned_expected) - set(tab_repo_names)
            extra = set(tab_repo_names) - set(pruned_expected)
            errors.append(f"Repos tab vs pruned_repos.json mismatch: missing={sorted(missing)} extra={sorted(extra)}")
            checks["repos_tab_match"] = False
        else:
            checks["repos_tab_match"] = True
            checks["repos_count"] = len(tab_repo_names)
            checks["pruned_scope_active"] = pruned_expected is not None

    # 2. Per-repo counts sum == Open PRs row count == independently obtained total + COMPLETE receipt.
    open_rows = sheets.get("Open PRs") or []
    open_tab_count = max(0, len(open_rows) - 1)
    per_repo_sum = sum(int(row[8]) for row in (repos_rows or [])[1:] if len(row) > 8)
    gql_total = recon.get("graphql_independent_total")
    receipt_status = receipt.get("status")

    counts_ok = (
        receipt_status == "COMPLETE"
        and recon.get("exact_match") is True
        and per_repo_sum == open_tab_count == gql_total == receipt.get("open_pr_count")
    )
    checks["reconciliation"] = {
        "census_status": receipt_status,
        "repos_tab_sum": per_repo_sum,
        "open_prs_tab_count": open_tab_count,
        "receipt_open_pr_count": receipt.get("open_pr_count"),
        "graphql_independent_total": gql_total,
        "search_independent_total": recon.get("search_independent_total"),
        "ok": counts_ok,
    }
    if not counts_ok:
        errors.append(f"count reconciliation check failed: {checks['reconciliation']}")

    # 3. verify_ledger.py passes on ledger.jsonl against both witness_head.json and .xlsx Ledger Head.
    xlsx_witness = read_xlsx_witness(xlsx_path)
    if xlsx_witness["seq"] != witness_file["seq"] or xlsx_witness["entry_hash"] != witness_file["entry_hash"]:
        errors.append(
            f"witness mismatch: xlsx={xlsx_witness} vs witness_head.json={witness_file}"
        )
        checks["ledger_verified"] = False
    else:
        chain_res = verify_chain(ledger_path, witness=xlsx_witness)
        checks["ledger_verified"] = chain_res["ok"]
        checks["ledger_head"] = chain_res["head"]
        if not chain_res["ok"]:
            errors.extend(chain_res["errors"])

    # 4. Per-repository gate inventory (C-10) for every repo in posting scope.
    inv_repos = gate_inv.get("repos") or {}
    gate_ok = True
    gate_summary: dict[str, Any] = {}
    for target in DEFAULT_DEEP_LOOP_REPOS:
        entry = inv_repos.get(target)
        if not isinstance(entry, dict):
            errors.append(f"missing gate inventory entry for {target}")
            gate_ok = False
            continue
        has_rulesets_or_prot = bool(entry.get("rulesets")) or bool(entry.get("classic_branch_protection"))
        has_checks = isinstance(entry.get("required_status_checks"), list) and len(entry["required_status_checks"]) > 0
        has_docs = isinstance(entry.get("doc_and_governance_gates"), list) and len(entry["doc_and_governance_gates"]) > 0
        if not (has_rulesets_or_prot and has_checks and has_docs):
            errors.append(f"incomplete gate inventory for {target}")
            gate_ok = False
        gate_summary[target] = {
            "rulesets": [r.get("id") for r in entry.get("rulesets", [])],
            "required_status_checks": entry.get("required_status_checks", []),
            "doc_and_governance_gates": entry.get("doc_and_governance_gates", []),
            "inline_threads_are_merge_gates": (entry.get("publication_policy") or {}).get(
                "inline_threads_are_merge_gates"
            ),
        }
    checks["gate_inventory"] = {"ok": gate_ok, "repos": gate_summary}

    return {
        "ok": len(errors) == 0,
        "checked_at": utc_now_iso(),
        "checks": checks,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Stage 0 G-0 exit gate.")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    args = parser.parse_args(argv)

    report = check_g0(args.state_dir)
    atomic_write_json(args.state_dir / "g0_gate_report.json", report)
    if report["ok"]:
        print("G-0: PASS")
        print(json.dumps(report["checks"], indent=2))
        return 0
    print("G-0: FAIL", file=sys.stderr)
    for err in report["errors"]:
        print(f"  - {err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
