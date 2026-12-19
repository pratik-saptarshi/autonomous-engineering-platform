"""Per-repository gate inventory collector (Plan v2.2 C-10)."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from typing import Any

from .canonical import atomic_write_json, utc_now_iso
from .github_client import GitHubClient
from .storage import Ledger

DEFAULT_DEEP_LOOP_REPOS = (
    "Cognilogical/NeuroStrata",
    "pratik-saptarshi/NeuroStrata",
)

CODEOWNERS_PATHS = ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS")
JOB_LINE_RE = re.compile(r"^(?:  ([A-Za-z0-9_-]+):\s*|    name:\s*(.+))$", re.MULTILINE)
WORKFLOW_NAME_RE = re.compile(r"^name:\s*(.+)$", re.MULTILINE)


def _decode_github_content(obj: dict[str, Any] | None) -> str | None:
    if not isinstance(obj, dict):
        return None
    raw = obj.get("content")
    if not isinstance(raw, str):
        return None
    try:
        return base64.b64decode(raw.encode("ascii")).decode("utf-8", errors="replace")
    except Exception:
        return None


def _summarize_workflow(filename: str, text: str) -> dict[str, Any]:
    name_m = WORKFLOW_NAME_RE.search(text)
    wf_name = name_m.group(1).strip().strip("'\"") if name_m else filename
    jobs: list[str] = []
    for line in text.splitlines():
        if line.startswith("    name:"):
            jobs.append(line.split(":", 1)[1].strip().strip("'\""))
    has_doc_or_gov_gate = any(
        kw in filename.lower() or kw in text.lower()
        for kw in (
            "gate-receipt",
            "release governance",
            "release-governance",
            "release references",
            "staged-quality",
            "markdownlint",
            "dependency-review",
            "policy-delta",
        )
    )
    return {
        "file": filename,
        "name": wf_name,
        "job_names": jobs,
        "governance_or_doc_gate": has_doc_or_gov_gate,
    }


def _extract_ruleset_gates(detail: dict[str, Any]) -> dict[str, Any]:
    rules = detail.get("rules") or []
    pull_request_params: dict[str, Any] = {}
    required_checks: list[str] = []
    other_rule_types: list[str] = []

    for rule in rules:
        rtype = rule.get("type")
        params = rule.get("parameters") or {}
        if rtype == "pull_request":
            pull_request_params = {
                "required_approving_review_count": params.get("required_approving_review_count", 0),
                "required_review_thread_resolution": bool(
                    params.get("required_review_thread_resolution", False)
                ),
                "require_last_push_approval": bool(
                    params.get("require_last_push_approval", False)
                ),
                "dismiss_stale_reviews_on_push": bool(
                    params.get("dismiss_stale_reviews_on_push", False)
                ),
                "require_code_owner_review": bool(
                    params.get("require_code_owner_review", False)
                ),
                "require_extra_approval_for_unattributed_changes": bool(
                    params.get("require_extra_approval_for_unattributed_changes", False)
                ),
                "allowed_merge_methods": params.get("allowed_merge_methods", []),
            }
        elif rtype == "required_status_checks":
            for chk in params.get("required_status_checks") or []:
                ctx = chk.get("context")
                if ctx:
                    required_checks.append(ctx)
        elif rtype:
            other_rule_types.append(rtype)

    return {
        "id": detail.get("id"),
        "name": detail.get("name"),
        "enforcement": detail.get("enforcement"),
        "target": detail.get("target"),
        "ref_include": ((detail.get("conditions") or {}).get("ref_name") or {}).get("include", []),
        "ref_exclude": ((detail.get("conditions") or {}).get("ref_name") or {}).get("exclude", []),
        "pull_request": pull_request_params,
        "required_status_checks": required_checks,
        "other_rules": other_rule_types,
    }


def collect_repo_gates(client: GitHubClient, repo: str) -> dict[str, Any]:
    """Collect C-10 rulesets, classic protections, required checks, CODEOWNERS, and doc/workflow gates."""
    repo_meta = client.rest_get_json(f"repos/{repo}")
    default_branch = repo_meta.get("default_branch", "main")

    rulesets_summary = client.rest_get_json(f"repos/{repo}/rulesets")
    rulesets: list[dict[str, Any]] = []
    if isinstance(rulesets_summary, list):
        for rs in rulesets_summary:
            rs_id = rs.get("id")
            if rs_id is None:
                continue
            detail = client.rest_get_json(f"repos/{repo}/rulesets/{rs_id}")
            rulesets.append(_extract_ruleset_gates(detail))

    classic_protection = client.rest_get_optional_json(
        f"repos/{repo}/branches/{default_branch}/protection"
    )

    codeowners: dict[str, Any] | None = None
    for candidate in CODEOWNERS_PATHS:
        obj = client.rest_get_optional_json(f"repos/{repo}/contents/{candidate}")
        if isinstance(obj, dict) and obj.get("path"):
            codeowners = {
                "path": obj["path"],
                "content": (_decode_github_content(obj) or "").strip(),
            }
            break

    workflows_dir = client.rest_get_optional_json(f"repos/{repo}/contents/.github/workflows")
    workflows: list[dict[str, Any]] = []
    doc_gates: list[str] = []
    if isinstance(workflows_dir, list):
        for entry in sorted(workflows_dir, key=lambda item: item.get("name", "")):
            wname = entry.get("name", "")
            if not wname.endswith((".yml", ".yaml")):
                continue
            wobj = client.rest_get_optional_json(
                f"repos/{repo}/contents/.github/workflows/{wname}"
            )
            wtext = _decode_github_content(wobj) or ""
            summary = _summarize_workflow(wname, wtext)
            workflows.append(summary)
            if summary["governance_or_doc_gate"]:
                doc_gates.append(f".github/workflows/{wname}")

    active_rulesets = [r for r in rulesets if r.get("enforcement") == "active"]
    inline_threads_are_merge_gates = any(
        r.get("pull_request", {}).get("required_review_thread_resolution", False)
        for r in active_rulesets
    ) or bool(
        isinstance(classic_protection, dict)
        and (classic_protection.get("required_conversation_resolution") or {}).get("enabled")
    )

    approvals_required = max(
        [0]
        + [
            int(r.get("pull_request", {}).get("required_approving_review_count", 0))
            for r in active_rulesets
        ]
        + (
            [
                int(
                    (classic_protection.get("required_pull_request_reviews") or {}).get(
                        "required_approving_review_count", 0
                    )
                )
            ]
            if isinstance(classic_protection, dict)
            else []
        )
    )

    all_required_checks = sorted(
        {
            chk
            for r in active_rulesets
            for chk in r.get("required_status_checks", [])
        }
        | set(
            (classic_protection.get("required_status_checks") or {}).get("contexts", [])
            if isinstance(classic_protection, dict)
            else []
        )
    )

    return {
        "repo": repo,
        "captured_at": utc_now_iso(),
        "default_branch": default_branch,
        "allow_auto_merge": bool(repo_meta.get("allow_auto_merge", False)),
        "rulesets": rulesets,
        "classic_branch_protection": classic_protection,
        "required_status_checks": all_required_checks,
        "codeowners": codeowners,
        "workflows": workflows,
        "doc_and_governance_gates": sorted(doc_gates),
        "publication_policy": {
            "default_comment_primitive": "issue_comment",
            "inline_threads_are_merge_gates": inline_threads_are_merge_gates,
            "required_approving_review_count": approvals_required,
            "approvals_are_merge_proxy": approvals_required > 0,
            "approve_forbidden": True,
            "request_changes_forbidden": True,
        },
    }


def collect_and_save_gate_inventory(
    client: GitHubClient,
    *,
    repos: tuple[str, ...] | list[str] = DEFAULT_DEEP_LOOP_REPOS,
    state_dir: Path,
    ledger: Ledger,
    slot_id: str,
) -> dict[str, Any]:
    """Collect gate inventory for all posting-scope repos, save atomically, and log to ledger."""
    by_repo = {repo: collect_repo_gates(client, repo) for repo in repos}
    inventory = {
        "version": 1,
        "generated_at": utc_now_iso(),
        "repos": by_repo,
    }
    atomic_write_json(Path(state_dir) / "gate_inventory.json", inventory)
    ledger.append(
        slot_id=slot_id,
        job_type="stage0",
        event_type="GATE_INVENTORY_CAPTURED",
        payload={
            repo: {
                "default_branch": info["default_branch"],
                "ruleset_ids": [r["id"] for r in info["rulesets"]],
                "required_status_checks": info["required_status_checks"],
                "doc_and_governance_gates": info["doc_and_governance_gates"],
                "inline_threads_are_merge_gates": info["publication_policy"][
                    "inline_threads_are_merge_gates"
                ],
                "has_codeowners": info["codeowners"] is not None,
            }
            for repo, info in by_repo.items()
        },
    )
    return inventory
