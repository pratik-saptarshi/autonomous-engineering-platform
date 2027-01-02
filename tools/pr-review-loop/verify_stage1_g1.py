#!/usr/bin/env python3
"""Automated G-1 exit-gate verifier for Stage 1 (Plan v2.2 §9)."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from pr_review_loop.canonical import (
    EVIDENCE_SCHEMA_VERSION,
    parse_utc_hour_slot,
    parse_utc_iso,
    population_digest,
    scope_digest,
    utc_hour_slot,
    utc_now_iso,
)
from pr_review_loop.gate_policy import (
    G1EvidenceSnapshot,
    check_g1 as gate_check_g1,
    most_recent_due_utc_hour,
)
from pr_review_loop.gate_report import (
    GATE_REPORT_FILENAME,
    build_gate_report,
    publish_gate_report,
)
from pr_review_loop.tracker import read_xlsx_sheets, read_xlsx_witness
from verify_ledger import verify_chain

GENERATION_MANIFEST_DIR = "manifests"
# Anything that could make ``generation_id`` name a path outside ``manifests/``.
_GENERATION_FORBIDDEN = ("/", "\\", "\x00")

DEFAULT_STATE_DIR = Path(__file__).resolve().parent / "state"
REQUIRED_CONSECUTIVE_HOURS = 7
RULED_REPO_LIMIT = 20
REQUIRED_TABS = ("Repos", "Open PRs", "Ledger & Coverage")
TAB_COLUMNS = {
    "Repos": ("Repository", "Open PR Count"),
    "Open PRs": ("Repo", "PR #", "Head SHA"),
}


def _is_sha256_hex(value: Any) -> bool:
    """A lowercase 64-character hex SHA-256, never None or a placeholder."""
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _is_int(value: Any) -> bool:
    """An integer that is not a bool (``True`` must never pass as 1)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _load_json_artifact(state_dir: Path, name: str, errors: list[str]) -> dict[str, Any] | None:
    """Load one required JSON object; a missing or malformed file is always an error."""
    path = state_dir / name
    if not path.is_file():
        errors.append(f"missing_artifact: {name}")
        return None
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        errors.append(f"corrupt_artifact: {name}")
        return None
    if not isinstance(doc, dict):
        errors.append(f"corrupt_artifact: {name}")
        return None
    return doc


def _check_not_future(
    label: str,
    value: Any,
    *,
    hour: bool,
    now_dt: datetime,
    current_hour_dt: datetime,
    errors: list[str],
    required: bool = True,
) -> None:
    """Reject a missing, malformed or ahead-of-clock timestamp with a named error.

    ``required=False`` only makes absence acceptable (legacy history rows, F-01); a
    present but unparseable value is always ``invalid_timestamp`` and never passes.
    """
    if value is None or value == "":
        if required:
            errors.append(f"invalid_timestamp: {label} is missing")
        return
    if not isinstance(value, str):
        errors.append(f"invalid_timestamp: {label} is not a UTC string")
        return
    if hour:
        parsed_hour = parse_utc_hour_slot(value)
        if parsed_hour is None:
            errors.append(f"invalid_timestamp: {label} {value!r} is not a UTC hour slot")
            return
        if parsed_hour > current_hour_dt:
            errors.append(f"future_timestamp: {label} {value} > {utc_hour_slot(now_dt)}")
        return
    try:
        parsed_dt = parse_utc_iso(value)
    except (TypeError, ValueError):
        errors.append(f"invalid_timestamp: {label} {value!r} is not an ISO-8601 UTC timestamp")
        return
    if parsed_dt > now_dt:
        errors.append(f"future_timestamp: {label} {value} > {now_dt.strftime('%Y-%m-%dT%H:%M:%SZ')}")


def _generation_manifest_path(
    state_dir: Path, generation: Any, errors: list[str]
) -> str | None:
    """Resolve ``manifests/<generation>.json`` only when the id cannot escape that dir."""
    if not isinstance(generation, str) or not generation.strip():
        return None
    if (
        generation != generation.strip()
        or any(token in generation for token in _GENERATION_FORBIDDEN)
        or ".." in generation
        or Path(generation).name != generation
    ):
        errors.append(
            f"invalid_generation_id: census_manifest.json {generation!r} must be a plain name"
        )
        return None
    manifests_dir = (state_dir / GENERATION_MANIFEST_DIR).resolve()
    try:
        target = (manifests_dir / f"{generation}.json").resolve()
        target.relative_to(manifests_dir)
    except (OSError, ValueError):
        errors.append(
            f"invalid_generation_id: census_manifest.json {generation!r} resolves outside {GENERATION_MANIFEST_DIR}/"
        )
        return None
    return f"{GENERATION_MANIFEST_DIR}/{generation}.json"


def _parse_hour_slot_utc(hour_slot: str) -> datetime | None:
    """Strict canonical UTC hour; legacy Chicago strings are not evidence hours."""
    return parse_utc_hour_slot(hour_slot)


def _extract_scope_repos(
    doc: dict[str, Any],
    label: str,
    errors: list[str],
    *,
    key: str = "repos",
    objects: bool = True,
) -> list[str]:
    """Strictly read a repo list: no blank, non-string or duplicate identities."""
    raw = doc.get(key)
    if not isinstance(raw, list) or not raw:
        errors.append(f"empty_scope: {label}")
        return []
    return _extract_scope_list(raw, label, errors, objects=objects)


def _extract_scope_list(
    raw: list[Any], label: str, errors: list[str], *, objects: bool = False
) -> list[str]:
    """Strictly read a repo identity list.

    ``pruned_repos.json``/``repos_scope.json`` entries are objects carrying a clean
    ``full_name`` (``objects=True``), while the census manifest's ``scope`` is a list
    of names. Neither shape tolerates blanks, surrounding whitespace or duplicates.
    """
    names: list[str] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        if objects:
            name = item.get("full_name") if isinstance(item, dict) else None
        elif isinstance(item, str):
            name = item
        else:
            name = None
        if not isinstance(name, str) or not name or name != name.strip():
            errors.append(f"blank_key: {label}[{idx}]")
            continue
        if name in seen:
            errors.append(f"duplicate_row: {label}:{name}")
            continue
        seen.add(name)
        names.append(name)
    return names


def _extract_tab_tuples(
    rows: list[list[Any]],
    *,
    source: str,
    header_index: dict[str, int],
    scope_set: set[str],
    errors: list[str],
) -> list[tuple[str, int, str]]:
    """Read every Open PRs row without collapsing duplicates or skipping blanks."""
    repo_at = header_index["Repo"]
    pr_at = header_index["PR #"]
    head_at = header_index["Head SHA"]
    out: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int]] = set()
    for offset, row in enumerate(rows[1:]):
        position = offset + 2
        cells = {
            "repo": row[repo_at] if repo_at < len(row) else "",
            "pr_number": row[pr_at] if pr_at < len(row) else "",
            "head_sha": row[head_at] if head_at < len(row) else "",
        }
        blank = not any(isinstance(value, str) and value.strip() for value in cells.values())
        if blank:
            errors.append(f"blank_key: {source}[{position}]")
            continue
        repo = cells["repo"]
        if not isinstance(repo, str) or not repo.strip():
            errors.append(f"blank_key: {source}[{position}].repo")
            continue
        repo = repo.strip()
        pr_number = cells["pr_number"]
        if not _is_int(pr_number) or pr_number <= 0:
            label = "blank_key" if pr_number in ("", None) else "invalid_pr_number"
            errors.append(f"{label}: {source}[{position}].pr_number")
            continue
        head = cells["head_sha"]
        if not isinstance(head, str) or not head.strip():
            errors.append(f"blank_key: {source}[{position}].head_sha")
            continue
        if repo not in scope_set:
            errors.append(f"out_of_scope_pr: {source}:{repo}")
            continue
        if (repo, pr_number) in seen:
            errors.append(f"duplicate_row: {source}:{repo}#{pr_number}")
            continue
        seen.add((repo, pr_number))
        out.append((repo, pr_number, head.strip()))
    return out


def _extract_tuple_list(
    entries: Any,
    *,
    source: str,
    scope_set: set[str],
    errors: list[str],
) -> list[tuple[str, int, str]]:
    """Strictly read a [[repo, pr, head], ...] population list."""
    if not isinstance(entries, list):
        errors.append(f"corrupt_artifact: {source}")
        return []
    out: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int]] = set()
    for idx, entry in enumerate(entries):
        if not isinstance(entry, (list, tuple)) or len(entry) != 3:
            errors.append(f"blank_key: {source}[{idx}]")
            continue
        repo, pr_number, head = entry
        if not isinstance(repo, str) or not repo.strip():
            errors.append(f"blank_key: {source}[{idx}].repo")
            continue
        repo = repo.strip()
        if not _is_int(pr_number) or pr_number <= 0:
            label = "blank_key" if pr_number in ("", None) else "invalid_pr_number"
            errors.append(f"{label}: {source}[{idx}].pr_number")
            continue
        if not isinstance(head, str) or not head.strip():
            errors.append(f"blank_key: {source}[{idx}].head_sha")
            continue
        if repo not in scope_set:
            errors.append(f"out_of_scope_pr: {source}:{repo}")
            continue
        if (repo, pr_number) in seen:
            errors.append(f"duplicate_row: {source}:{repo}#{pr_number}")
            continue
        seen.add((repo, pr_number))
        out.append((repo, pr_number, head.strip()))
    return out


def _extract_index_tuples(
    index: dict[str, Any], *, scope_set: set[str], errors: list[str]
) -> list[tuple[str, int, str]]:
    """Read the open, non-vanished PRs from state_index.json §8 rows."""
    prs = index.get("prs")
    if prs is None:
        return []
    if not isinstance(prs, dict):
        errors.append("corrupt_artifact: state_index.json.prs")
        return []
    out: list[tuple[str, int, str]] = []
    seen: set[tuple[str, int]] = set()
    for key, row in prs.items():
        if not isinstance(row, dict):
            errors.append(f"blank_key: state_index[{key}]")
            continue
        if row.get("state", "open") != "open" or row.get("vanished_at") is not None:
            continue
        repo = row.get("repo")
        pr_number = row.get("pr_number")
        if not isinstance(repo, str) or not repo.strip():
            errors.append(f"blank_key: state_index[{key}].repo")
            continue
        repo = repo.strip()
        if not _is_int(pr_number) or pr_number <= 0:
            errors.append(f"invalid_pr_number: state_index[{key}]")
            continue
        head = row.get("head_sha")
        if not isinstance(head, str) or not head.strip():
            errors.append(f"blank_key: state_index[{key}].head_sha")
            continue
        if row.get("key", f"{repo}#{pr_number}") != f"{repo}#{pr_number}":
            errors.append(f"malformed_index_key: {key}")
            continue
        if repo not in scope_set:
            errors.append(f"out_of_scope_pr: state_index:{repo}")
            continue
        if (repo, pr_number) in seen:
            errors.append(f"duplicate_row: state_index:{repo}#{pr_number}")
            continue
        seen.add((repo, pr_number))
        out.append((repo, pr_number, head.strip()))
    return out


def _compare_tuples(
    left: str,
    left_map: dict[tuple[str, int], str],
    right: str,
    right_map: dict[tuple[str, int], str],
    errors: list[str],
) -> None:
    """Bidirectional comparison of one pair of population views."""
    pair = f"{left}_vs_{right}"
    for key in sorted(set(left_map) - set(right_map)):
        errors.append(f"missing_pr_in_{right}: {key[0]}#{key[1]}")
    for key in sorted(set(right_map) - set(left_map)):
        errors.append(f"extra_pr_in_{right}: {key[0]}#{key[1]}")
    for key in sorted(set(left_map) & set(right_map)):
        if left_map[key] != right_map[key]:
            errors.append(
                f"head_sha_mismatch: {pair}:{key[0]}#{key[1]} "
                f"({left_map[key]} != {right_map[key]})"
            )


def _count_by_repo(tuples: list[tuple[str, int, str]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for repo, _number, _head in tuples:
        counts[repo] = counts.get(repo, 0) + 1
    return counts


def _verify_population(
    state_dir: Path,
    *,
    now_dt: datetime,
    current_hour_dt: datetime,
    checks: dict[str, Any],
) -> list[str]:
    """F-02: prove unique repo identities and one bidirectional PR population.

    Every required artifact is inspected; a missing or malformed file is itself an
    error, never a reason to skip a check.
    """
    errors: list[str] = []

    # 2.2 Fail-closed required artifacts.
    manifest = _load_json_artifact(state_dir, "census_manifest.json", errors)
    receipt = _load_json_artifact(state_dir, "census_receipt.json", errors)
    validate = _load_json_artifact(state_dir, "validate_receipt.json", errors)
    index = _load_json_artifact(state_dir, "state_index.json", errors)
    scope_doc = _load_json_artifact(state_dir, "repos_scope.json", errors)
    pruned_doc = _load_json_artifact(state_dir, "pruned_repos.json", errors)

    generation = manifest.get("generation_id") if manifest else None
    gen_name = _generation_manifest_path(state_dir, generation, errors) if manifest else None
    gen_manifest = (
        _load_json_artifact(state_dir, gen_name, errors) if gen_name else None
    )
    if gen_manifest is None and gen_name is None and not any(
        error.startswith("invalid_generation_id:") for error in errors
    ):
        errors.append("generation_manifest_mismatch: census_manifest.json has no generation_id")

    sheets: dict[str, list[list[Any]]] = {}
    xlsx_path = state_dir / "standing-pr-review-tracker.xlsx"
    if not xlsx_path.is_file():
        errors.append("missing_artifact: standing-pr-review-tracker.xlsx")
    else:
        try:
            sheets = read_xlsx_sheets(xlsx_path)
        except Exception:  # noqa: BLE001 - a corrupt workbook of any kind must fail closed
            errors.append("corrupt_artifact: standing-pr-review-tracker.xlsx")
            sheets = {}

    # 2.3 Required tabs and exact column headers.
    header_index: dict[str, dict[str, int]] = {}
    for tab in REQUIRED_TABS:
        rows = sheets.get(tab)
        if not rows or not rows[0]:
            errors.append(f"missing_tab: {tab}")
            continue
        header = [str(cell).strip() if cell != "" else "" for cell in rows[0]]
        required = TAB_COLUMNS.get(tab, ())
        for column in required:
            if column not in header:
                errors.append(f"missing_column: {tab}:{column}")
            elif header.count(column) > 1:
                # Two identically named columns are ambiguous: fail closed, first-wins is not evidence.
                errors.append(f"duplicate_column: {tab}:{column}")
        if required and all(column in header for column in required):
            header_index[tab] = {name: header.index(name) for name in required}

    # 2.4 Unique repository identities across ruled 20, scope, manifest and Repos tab.
    scope_list = manifest.get("scope") if manifest else None
    if manifest is not None and (
        not isinstance(scope_list, list) or not scope_list
    ):
        errors.append("empty_scope: census_manifest.json")
        manifest_scope: list[str] = []
    else:
        manifest_scope = _extract_scope_list(
            scope_list or [], "census_manifest.json.scope", errors, objects=False
        )

    pruned_names = (
        _extract_scope_repos(pruned_doc, "pruned_repos.json", errors, objects=True)
        if pruned_doc
        else []
    )
    if pruned_doc:
        metadata = pruned_doc.get("metadata")
        if metadata is not None and not isinstance(metadata, dict):
            # Fail closed with a named error instead of crashing on .get().
            errors.append("corrupt_artifact: pruned_repos.json metadata must be an object")
            metadata = None
        limit = (metadata or {}).get("limit")
        ceiling = RULED_REPO_LIMIT
        if _is_int(limit):
            ceiling = min(ceiling, limit)
        if len(pruned_names) > ceiling:
            errors.append(
                f"ruled_scope_exceeds_limit: pruned_repos.json has {len(pruned_names)} > {ceiling}"
            )
    scope_names = (
        _extract_scope_repos(scope_doc, "repos_scope.json", errors, objects=True)
        if scope_doc
        else []
    )

    repos_tab_counts: dict[str, int] = {}
    repos_tab = sheets.get("Repos") or []
    if len(repos_tab) == 1:
        errors.append("header_only_repos_tab")
    elif not repos_tab:
        # The missing_tab branch already fired; never let an absent workbook pass as empty.
        errors.append("missing_repos_tab_data")
    elif "Repos" in header_index:
        name_at = header_index["Repos"]["Repository"]
        count_at = header_index["Repos"]["Open PR Count"]
        for offset, row in enumerate(repos_tab[1:]):
            position = offset + 2
            raw_name = row[name_at] if name_at < len(row) else ""
            if (
                not isinstance(raw_name, str)
                or not raw_name
                or raw_name != raw_name.strip()
            ):
                errors.append(f"blank_key: Repos[{position}]")
                continue
            name = raw_name
            if name in repos_tab_counts:
                errors.append(f"duplicate_row: Repos:{name}")
                continue
            raw_count = row[count_at] if count_at < len(row) else None
            if not _is_int(raw_count) or raw_count < 0:
                errors.append(f"invalid_repo_count: Repos:{name}")
                continue
            repos_tab_counts[name] = raw_count

    identity_sets = {
        "pruned_repos.json": set(pruned_names),
        "repos_scope.json": set(scope_names),
        "census_manifest.json.scope": set(manifest_scope),
        "Repos": set(repos_tab_counts),
    }
    repo_identities_ok = all(
        names == identity_sets["census_manifest.json.scope"] and bool(names)
        for names in identity_sets.values()
    )
    if not repo_identities_ok:
        reference = identity_sets["census_manifest.json.scope"]
        for label, names in identity_sets.items():
            if names == reference:
                continue
            missing = sorted(reference - names)
            extra = sorted(names - reference)
            errors.append(f"repo_identity_mismatch: {label} (missing={missing}, extra={extra})")
    scope_set = set(repos_tab_counts) | set(manifest_scope)

    if manifest and not _is_sha256_hex(manifest.get("scope_sha256")):
        errors.append("scope_digest_mismatch: census_manifest.json scope_sha256 is not a SHA-256")
    elif manifest and scope_digest(manifest_scope) != manifest.get("scope_sha256"):
        errors.append("scope_digest_mismatch: census_manifest.json scope_sha256")

    # 2.5 Completeness proof and generation/hash binding.
    per_repo_counts = manifest.get("per_repo_counts") if manifest else None
    if manifest and (
        not isinstance(per_repo_counts, dict)
        or set(per_repo_counts) != set(manifest_scope)
        or not per_repo_counts
        or any(not _is_int(count) or count < 0 for count in per_repo_counts.values())
    ):
        errors.append("incomplete_per_repo_counts")

    if manifest:
        if isinstance(manifest.get("schema_version"), bool) or (
            manifest.get("schema_version") != EVIDENCE_SCHEMA_VERSION
        ):
            errors.append("census_manifest_not_current_schema")
        if manifest.get("status") != "COMPLETE":
            errors.append(f"census_manifest_not_complete: {manifest.get('status')!r}")
        if not isinstance(generation, str) or not generation.strip():
            errors.append("census_manifest_not_complete: missing generation_id")
        for field in ("scope_sha256", "population_sha256"):
            if not _is_sha256_hex(manifest.get(field)):
                errors.append(f"census_manifest_invalid_digest: {field}")
        hour_value = manifest.get("hour_slot_utc")
        if parse_utc_hour_slot(hour_value) is None:
            errors.append(f"census_manifest_invalid_hour_slot: {hour_value!r}")
        _check_not_future(
            "census_manifest.json.hour_slot_utc", hour_value, hour=True,
            now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )
        _check_not_future(
            "census_manifest.json.completed_at", manifest.get("completed_at"), hour=False,
            now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )

    if gen_manifest is not None and manifest is not None:
        # §2.1/P3-5: the immutable generation manifest is future-checked on its own,
        # so a future timestamp there is named even when the census manifest agrees.
        _check_not_future(
            f"{gen_name}.hour_slot_utc", gen_manifest.get("hour_slot_utc"), hour=True,
            now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )
        _check_not_future(
            f"{gen_name}.completed_at", gen_manifest.get("completed_at"), hour=False,
            now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )
        for field in (
            "schema_version", "status", "generation_id", "hour_slot_utc", "scope",
            "scope_sha256", "open_prs", "per_repo_counts", "population_sha256",
        ):
            if gen_manifest.get(field) != manifest.get(field):
                errors.append(
                    f"generation_manifest_mismatch: {gen_name} differs on {field}"
                )

    if receipt is not None:
        if receipt.get("status") != "COMPLETE":
            errors.append(f"census_receipt_not_complete: {receipt.get('status')!r}")
        if isinstance(receipt.get("schema_version"), bool) or (
            receipt.get("schema_version") != EVIDENCE_SCHEMA_VERSION
        ):
            errors.append("census_receipt_invalid_schema")
        for field in ("scope_sha256", "population_sha256"):
            if not _is_sha256_hex(receipt.get(field)):
                errors.append(f"census_receipt_invalid_digest: {field}")
        _check_not_future(
            "census_receipt.json.hour_slot_utc",
            receipt.get("hour_slot_utc") or receipt.get("hour_slot"),
            hour=True, now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )
        _check_not_future(
            "census_receipt.json.completed_at", receipt.get("completed_at"), hour=False,
            now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )
        if manifest is not None:
            for field in ("generation_id", "hour_slot_utc", "scope_sha256", "population_sha256"):
                if receipt.get(field) != manifest.get(field):
                    errors.append(f"census_receipt_mismatch: {field}")
            if receipt.get("census_generation") not in (None, generation):
                errors.append("census_receipt_mismatch: census_generation")
            expected_total = len(manifest_scope)
            if (
                not _is_int(receipt.get("repos_verified"))
                or not _is_int(receipt.get("repos_total"))
                or receipt.get("repos_verified") != receipt.get("repos_total")
                or receipt.get("repos_total") != expected_total
                or receipt.get("open_pr_count") != len(manifest.get("open_prs") or [])
            ):
                errors.append("census_receipt_mismatch: counts")

    if validate is not None:
        if validate.get("status") != "COMPLETE":
            errors.append(f"validate_not_complete: {validate.get('status')!r}")
        if validate.get("evidence_eligible") is not True:
            errors.append("validate_not_evidence_eligible")
        if isinstance(validate.get("schema_version"), bool) or (
            validate.get("schema_version") != EVIDENCE_SCHEMA_VERSION
        ):
            errors.append("validate_invalid_schema")
        if manifest is not None:
            if (
                validate.get("generation_id") != generation
                or (
                    "census_generation" in validate
                    and validate.get("census_generation") != generation
                )
            ):
                # §2.5.5: generation identity is mandatory, never an optional extra.
                errors.append("validate_generation_mismatch")
            if validate.get("hour_slot_utc") != manifest.get("hour_slot_utc"):
                errors.append("validate_generation_mismatch: hour_slot_utc")
            expected = {
                "scope_sha256": manifest.get("scope_sha256"),
                "population_sha256": manifest.get("population_sha256"),
                "checked_population_sha256": manifest.get("population_sha256"),
            }
            for field, want in expected.items():
                if validate.get(field) != want:
                    errors.append(f"validate_digest_mismatch: {field}")
            if validate.get("open_prs_checked") != len(validate.get("checked_prs") or []):
                errors.append("validate_open_pr_count_mismatch")
        _check_not_future(
            "validate_receipt.json.hour_slot_utc",
            validate.get("hour_slot_utc") or validate.get("hour_slot"),
            hour=True, now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )
        _check_not_future(
            "validate_receipt.json.checked_at", validate.get("checked_at"), hour=False,
            now_dt=now_dt, current_hour_dt=current_hour_dt, errors=errors,
        )

    if index is not None and manifest is not None:
        if index.get("generation_id") != generation or index.get("census_generation") not in (
            None, generation
        ):
            errors.append("state_index_generation_mismatch")
        if (
            index.get("scope_sha256") != manifest.get("scope_sha256")
            or index.get("population_sha256") != manifest.get("population_sha256")
        ):
            errors.append("state_index_digest_mismatch")

    # 2.6 Strict tuple extraction and per-source digests.
    manifest_tuples = (
        _extract_tuple_list(
            manifest.get("open_prs"), source="census_manifest.json.open_prs",
            scope_set=scope_set, errors=errors,
        )
        if manifest is not None
        else []
    )
    checked_tuples = (
        _extract_tuple_list(
            validate.get("checked_prs"), source="validate_receipt.json.checked_prs",
            scope_set=scope_set, errors=errors,
        )
        if validate is not None
        else []
    )
    index_tuples = _extract_index_tuples(index, scope_set=scope_set, errors=errors) if index else []
    workbook_tuples: list[tuple[str, int, str]] = []
    open_tab = sheets.get("Open PRs") or []
    if open_tab and "Open PRs" in header_index:
        workbook_tuples = _extract_tab_tuples(
            open_tab, source="Open PRs", header_index=header_index["Open PRs"],
            scope_set=scope_set, errors=errors,
        )

    if manifest is not None:
        if population_digest(manifest_tuples) != manifest.get("population_sha256"):
            errors.append("manifest_population_digest_mismatch")
    if validate is not None:
        if population_digest(checked_tuples) != validate.get("checked_population_sha256"):
            errors.append("validate_population_digest_mismatch")

    # 2.7 Bidirectional comparisons, totals and per-repo counts.
    manifest_map = {(repo, pr): head for repo, pr, head in manifest_tuples}
    checked_map = {(repo, pr): head for repo, pr, head in checked_tuples}
    index_map = {(repo, pr): head for repo, pr, head in index_tuples}
    workbook_map = {(repo, pr): head for repo, pr, head in workbook_tuples}
    _compare_tuples("workbook", workbook_map, "manifest", manifest_map, errors)
    _compare_tuples("index", index_map, "manifest", manifest_map, errors)
    _compare_tuples("checked_prs", checked_map, "manifest", manifest_map, errors)
    _compare_tuples("workbook", workbook_map, "index", index_map, errors)

    count_views = {
        "manifest": len(manifest_map),
        "checked_prs": len(checked_map),
        "index": len(index_map),
        "workbook": len(workbook_map),
        "manifest_per_repo_sum": (
            sum(int(v) for v in per_repo_counts.values())
            if isinstance(per_repo_counts, dict)
            and all(_is_int(v) for v in per_repo_counts.values())
            else -1
        ),
        "repos_tab_sum": sum(repos_tab_counts.values()),
    }
    if len(set(count_views.values())) != 1:
        errors.append(f"total_count_mismatch: {count_views}")

    per_view = {
        "manifest": {
            repo: int(per_repo_counts.get(repo, -1))
            for repo in sorted(scope_set)
        } if isinstance(per_repo_counts, dict) else {},
        "workbook": _count_by_repo(workbook_tuples),
        "index": _count_by_repo(index_tuples),
        "checked_prs": _count_by_repo(checked_tuples),
        "repos_tab": repos_tab_counts,
    }
    for repo in sorted(scope_set):
        observed = {view: counts.get(repo, 0) for view, counts in per_view.items()}
        if len(set(observed.values())) != 1:
            errors.append(f"per_repo_count_mismatch:{repo}: {observed}")

    # 2.8 Header-only Open PRs tab passes only on a proven empty population.
    if open_tab and len(open_tab) == 1:
        empty_proof = (
            len(errors) == 0
            and manifest is not None
            and manifest.get("open_prs") == []
            and isinstance(per_repo_counts, dict)
            and per_repo_counts == {repo: 0 for repo in scope_set}
            and repos_tab_counts == {repo: 0 for repo in scope_set}
            and receipt is not None
            and receipt.get("status") == "COMPLETE"
            and receipt.get("repos_verified") == receipt.get("repos_total") == len(scope_set)
            and receipt.get("open_pr_count") == 0
            and validate is not None
            and validate.get("status") == "COMPLETE"
            and validate.get("evidence_eligible") is True
            and validate.get("checked_prs") == []
            and len(index_map) == 0
        )
        if not empty_proof:
            errors.append("header_only_open_prs_without_empty_proof")

    checks["repo_identities_verified"] = repo_identities_ok
    checks["open_pr_counts"] = count_views
    return errors


def _load_history(state_dir: Path, name: str, errors: list[str]) -> list[dict[str, Any]]:
    """Read one JSONL history; a malformed line is a named error, never a crash."""
    path = state_dir / name
    rows: list[dict[str, Any]] = []
    if not path.is_file():
        return rows
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        errors.append(f"corrupt_artifact: {name}")
        return rows
    for idx, line in enumerate(text.splitlines()):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            errors.append(f"corrupt_history: {name} line {idx + 1}: {exc}")
            continue
        if not isinstance(row, dict):
            errors.append(f"corrupt_history: {name} line {idx + 1}: not an object")
            continue
        rows.append(row)
    return rows


def _verify_witness(
    state_dir: Path, ledger_path: Path
) -> tuple[bool, tuple[str, ...], bool, tuple[str, ...], dict[str, Any] | None]:
    """Match witness_head.json to the workbook witness, then verify the chain.

    Also returns the chain's own ledger head (``None`` when there is no readable
    head). The head is returned even when verification failed: it is what the
    ledger actually says, and publication injects it unconditionally.
    """
    witness_errors: list[str] = []
    witness_head = _load_json_artifact(state_dir, "witness_head.json", witness_errors)
    xlsx_path = state_dir / "standing-pr-review-tracker.xlsx"
    xlsx_witness: dict[str, Any] | None = None
    if xlsx_path.is_file():
        try:
            xlsx_witness = read_xlsx_witness(xlsx_path)
        except Exception:  # noqa: BLE001 - any workbook defect is a named failure
            witness_errors.append("corrupt_artifact: standing-pr-review-tracker.xlsx witness")
    else:
        witness_errors.append("missing_artifact: standing-pr-review-tracker.xlsx witness")

    witness_matched = False
    if witness_head is not None and xlsx_witness is not None:
        if (witness_head.get("seq"), witness_head.get("entry_hash")) == (
            xlsx_witness.get("seq"),
            xlsx_witness.get("entry_hash"),
        ):
            witness_matched = True
        else:
            witness_errors.append("witness_disagreement: witness_head.json != xlsx")

    chain = verify_chain(ledger_path, witness=xlsx_witness)
    return (
        chain["ok"],
        tuple(chain["errors"]),
        witness_matched,
        tuple(witness_errors),
        chain["head"],
    )


def _verify_tracker_commit(
    state_dir: Path, *, due_hour_utc: str
) -> tuple[bool, tuple[str, ...]]:
    """Require the final tracker commit to agree with the manifest, witness and due slot."""
    errors: list[str] = []
    manifest: dict[str, Any] | None = None
    manifest_path = state_dir / "census_manifest.json"
    if manifest_path.is_file():
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            loaded = None
        manifest = loaded if isinstance(loaded, dict) else None
    if manifest is None:
        errors.append("tracker_commit_unverified: census_manifest.json")

    snapshot = _load_json_artifact(state_dir, "tracker_snapshot.json", errors)

    witness_head: dict[str, Any] | None = None
    witness_path = state_dir / "witness_head.json"
    if witness_path.is_file():
        try:
            loaded_witness = json.loads(witness_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            loaded_witness = None
        witness_head = loaded_witness if isinstance(loaded_witness, dict) else None
    if witness_head is None:
        errors.append("tracker_commit_unverified: witness_head.json")

    sheets: dict[str, list[list[Any]]] = {}
    xlsx_path = state_dir / "standing-pr-review-tracker.xlsx"
    if xlsx_path.is_file():
        try:
            sheets = read_xlsx_sheets(xlsx_path)
        except Exception:  # noqa: BLE001 - any workbook defect is a named failure
            errors.append("tracker_commit_unverified: standing-pr-review-tracker.xlsx")
    else:
        errors.append("tracker_commit_unverified: standing-pr-review-tracker.xlsx")

    if snapshot is not None and manifest is not None:
        for name in (
            "schema_version",
            "generation_id",
            "census_generation",
            "hour_slot_utc",
            "scope_sha256",
            "population_sha256",
        ):
            if snapshot.get(name) != manifest.get(name):
                errors.append(f"tracker_commit_mismatch: snapshot.{name}")
    if manifest is not None and manifest.get("hour_slot_utc") != due_hour_utc:
        errors.append(
            "tracker_commit_mismatch: census_manifest.json.hour_slot_utc "
            f"({manifest.get('hour_slot_utc')!r} != due:{due_hour_utc})"
        )
    if snapshot is not None and snapshot.get("hour_slot_utc") != due_hour_utc:
        errors.append(
            "tracker_commit_mismatch: tracker_snapshot.json.hour_slot_utc "
            f"({snapshot.get('hour_slot_utc')!r} != due:{due_hour_utc})"
        )
    if snapshot is not None and witness_head is not None:
        recorded = snapshot.get("witness_head") or {}
        if (
            not isinstance(recorded, dict)
            or recorded.get("seq") != witness_head.get("seq")
            or recorded.get("entry_hash") != witness_head.get("entry_hash")
        ):
            errors.append("tracker_commit_mismatch: snapshot.witness_head")
    if snapshot is not None:
        evidence = snapshot.get("evidence") or {}
        if not isinstance(evidence, dict) or evidence.get("validate_status") != "COMPLETE":
            errors.append("tracker_commit_mismatch: snapshot.validate_status")

    meta_rows = sheets.get("Ledger & Coverage")
    if not meta_rows:
        errors.append("tracker_commit_mismatch: missing Ledger & Coverage tab")
    else:
        values: dict[str, Any] = {}
        for row in meta_rows[1:]:
            if len(row) >= 2 and row[0]:
                values[str(row[0]).strip()] = row[1]
        expected_cells = {
            "Generation ID": manifest.get("generation_id") if manifest else None,
            "Census Hour Slot (UTC)": manifest.get("hour_slot_utc") if manifest else None,
            "Scope SHA-256": manifest.get("scope_sha256") if manifest else None,
            "Population SHA-256": manifest.get("population_sha256") if manifest else None,
            "Ledger Head Seq": witness_head.get("seq") if witness_head else None,
            "Ledger Head Hash": witness_head.get("entry_hash") if witness_head else None,
            "Validate Status": "COMPLETE",
            "Reconcile Status": "PASS",
        }
        for label, want in expected_cells.items():
            got = values.get(label)
            if want is None or str(got).strip() != str(want):
                errors.append(
                    f"tracker_commit_mismatch: workbook.{label} ({got!r} != {want!r})"
                )
        workbook_hour = values.get("Census Hour Slot (UTC)")
        if str(workbook_hour).strip() != due_hour_utc:
            errors.append(
                "tracker_commit_mismatch: workbook.Census Hour Slot (UTC) "
                f"({workbook_hour!r} != due:{due_hour_utc})"
            )
    return not errors, tuple(errors)


def check_g1_with_snapshot(
    state_dir: Path,
    *,
    required_hours: int = REQUIRED_CONSECUTIVE_HOURS,
    now_utc: str | None = None,
) -> tuple[dict[str, Any], G1EvidenceSnapshot, str, dict[str, Any] | None]:
    """Gather the G-1 evidence once and return ``(verdict, snapshot, clock, head)``.

    The verdict is the pure policy decision over the snapshot. ``clock`` is the
    exact UTC string used, and ``head`` is the ledger head reported by the
    snapshot adapter (``None`` only when the ledger has no readable head). The
    CLI reuses this same snapshot and head to publish the report, so the
    published projection can never disagree with the verdict it records.
    """
    state_dir = Path(state_dir)
    now_str = now_utc or utc_now_iso()
    now_dt = parse_utc_iso(now_str)
    current_hour_dt = parse_utc_hour_slot(utc_hour_slot(now_dt))
    due_hour_str = utc_hour_slot(most_recent_due_utc_hour(now_dt))

    population_checks: dict[str, Any] = {}
    population_errors = _verify_population(
        state_dir, now_dt=now_dt, current_hour_dt=current_hour_dt, checks=population_checks
    )

    corrupt_history_errors: list[str] = []
    census_history = _load_history(state_dir, "census_history.jsonl", corrupt_history_errors)
    validate_history = _load_history(state_dir, "validate_history.jsonl", corrupt_history_errors)
    reconcile_history = _load_history(state_dir, "reconcile_history.jsonl", corrupt_history_errors)

    (
        ledger_verified,
        ledger_errors,
        witness_matched,
        witness_errors,
        ledger_head,
    ) = _verify_witness(state_dir, state_dir / "ledger.jsonl")
    tracker_commit_verified, tracker_commit_errors = _verify_tracker_commit(
        state_dir, due_hour_utc=due_hour_str
    )

    committed_generation: dict[str, Any] | None = None
    manifest_path = state_dir / "census_manifest.json"
    if manifest_path.is_file():
        try:
            loaded_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            loaded_manifest = None
        if isinstance(loaded_manifest, dict):
            committed_generation = {
                key: loaded_manifest.get(key)
                for key in ("hour_slot_utc", "generation_id", "scope_sha256", "population_sha256")
            }

    stored_gate_report: dict[str, Any] | None = None
    report_path = state_dir / "g1_gate_report.json"
    if report_path.is_file():
        try:
            loaded_report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            loaded_report = None
        stored_gate_report = loaded_report if isinstance(loaded_report, dict) else None

    open_pr_counts = population_checks.get("open_pr_counts") or {}
    snapshot = G1EvidenceSnapshot.from_raw(
        census_history=census_history,
        validate_history=validate_history,
        reconcile_history=reconcile_history,
        ledger_verified=ledger_verified,
        ledger_errors=ledger_errors,
        witness_matched=witness_matched,
        witness_errors=witness_errors,
        population_verified=not population_errors,
        population_errors=tuple(population_errors),
        proven_empty_population=(
            not population_errors and open_pr_counts.get("manifest", -1) == 0
        ),
        repo_identities_verified=bool(population_checks.get("repo_identities_verified", False)),
        open_pr_counts=open_pr_counts,
        tracker_commit_verified=tracker_commit_verified,
        tracker_commit_errors=tracker_commit_errors,
        committed_generation=committed_generation,
        corrupt_history_errors=tuple(corrupt_history_errors),
        stored_gate_report=stored_gate_report,
    )
    verdict = gate_check_g1(snapshot, now_str, required_hours=required_hours)
    return verdict, snapshot, now_str, ledger_head


def check_g1(
    state_dir: Path,
    *,
    required_hours: int = REQUIRED_CONSECUTIVE_HOURS,
    now_utc: str | None = None,
) -> dict[str, Any]:
    """Thin adapter: gather frozen evidence from disk, then delegate to the pure policy."""
    verdict, _snapshot, _clock, _head = check_g1_with_snapshot(
        state_dir, required_hours=required_hours, now_utc=now_utc
    )
    return verdict


def _publish_gate_report(
    snapshot: G1EvidenceSnapshot,
    clock: str,
    head: dict[str, Any] | None,
    report_dir: Path,
) -> None:
    """Publish the projected report; a failure is loud but never changes the gate.

    The ledger head is injected unconditionally (MS-2.6a P3-8), even when the
    ledger or witness did not verify: omitting it would let a stored report read
    as current. Any failure is reported on stderr as exactly one line,
    ``publish_failed: g1_gate_report.json: <ExceptionType>: <message>``; the
    caller's verdict and exit code are untouched, and atomic publication leaves
    no partial file behind.
    """
    try:
        report = build_gate_report(snapshot, clock, head=head)
        publish_gate_report(report, directory=Path(report_dir))
    except Exception as exc:  # noqa: BLE001 - publication must never change the gate result
        print(
            f"publish_failed: {GATE_REPORT_FILENAME}: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Stage 1 G-1 soak gate.")
    parser.add_argument("--state-dir", type=Path, default=DEFAULT_STATE_DIR)
    parser.add_argument("--required-hours", type=int, default=REQUIRED_CONSECUTIVE_HOURS)
    parser.add_argument("--status-only", action="store_true", help="Exit 0 when IN_PROGRESS without invariant failures")
    parser.add_argument(
        "--publish-report",
        action="store_true",
        help="Publish the projected G-1 gate report (default off)",
    )
    parser.add_argument(
        "--report-dir",
        type=Path,
        default=None,
        help="Directory for the published gate report (default: the state dir)",
    )
    parser.add_argument(
        "--now-utc",
        default=None,
        help="Fixed verification clock (ISO-8601 UTC Z); defaults to the wall clock",
    )
    args = parser.parse_args(argv)

    try:
        # A bad flag is a usage error, never a traceback (§2.1/P3-4).
        if args.now_utc is not None:
            parse_utc_iso(args.now_utc)
    except (TypeError, ValueError):
        print(
            f"invalid_now_utc: {args.now_utc!r} is not an ISO-8601 UTC timestamp",
            file=sys.stderr,
        )
        return 1

    report, snapshot, clock, head = check_g1_with_snapshot(
        args.state_dir,
        required_hours=args.required_hours,
        now_utc=args.now_utc or utc_now_iso(),
    )

    streak = report["checks"]["consecutive_complete_hours"]
    req = report["checks"]["required_hours"]
    print(f"G-1: {report['status']} ({streak}/{req} consecutive hourly COMPLETE censuses)")
    print(json.dumps(report["checks"], indent=2))
    if report["errors"]:
        for err in report["errors"]:
            print(f"  - {err}", file=sys.stderr)
        code = 1
    elif report["ok"]:
        code = 0
    else:
        code = 0 if args.status_only else 2

    # Publication is a side channel: it never alters the verdict or exit code,
    # and status-only is read-only even when the flag is set.
    if args.publish_report and not args.status_only:
        _publish_gate_report(snapshot, clock, head, args.report_dir or args.state_dir)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
