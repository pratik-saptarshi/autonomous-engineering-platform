"""Stage 1 runtime: scheduled census, validate (with Tier 1 tripwire), and reconcile."""

from __future__ import annotations

import fcntl
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .canonical import (
    CHICAGO_TZ,
    EVIDENCE_SCHEMA_VERSION,
    RELEASE_ID,
    atomic_write_json,
    canonical_json,
    chicago_hour_slot,
    ensure_state_dir,
    is_utc_hour_slot,
    parse_utc_hour_slot,
    parse_utc_iso,
    population_digest,
    resolve_utc_hour_slot,
    utc_now_iso,
)
from .census import _checked_hour_slot, _run_census_locked
from .github_client import BudgetDenied, GitHubAPIError, GitHubClient, _with_page_params
from .prune_scope import load_pruned_repo_names
from .snapshot_wiring import (
    SNAPSHOT_COMMIT_RESULT,
    SnapshotCommitter,
    commit_cycle_snapshot,
)
from .storage import (
    JobLockBusyError,
    JobSingleFlightLock,
    Ledger,
    PostingIntents,
    PRLock,
    PRLockBusyError,
    StateIndex,
    StateValidationError,
    StaleFencingTokenError,
    is_job_running,
    pr_key,
    reap_expired_lease,
)
from .tracker import generate_tracker_artifacts, read_xlsx_witness
from verify_ledger import verify_chain


def _load_optional_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _is_sha256_hex(value: Any) -> bool:
    """A lowercase 64-character hex SHA-256, never None or a placeholder."""
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(ch in "0123456789abcdef" for ch in value)
    )


def _append_jsonl_locked(state_dir: Path, hist_name: str, lock_name: str, entry: dict[str, Any]) -> None:
    lock_path = state_dir / lock_name
    hist_path = state_dir / hist_name
    line = canonical_json(entry) + "\n"
    lock_fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        fd = os.open(str(hist_path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", closefd=False) as handle:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
        finally:
            os.close(fd)
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


def _active_repos(state_dir: Path, explicit_repos: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    if explicit_repos is not None:
        return [dict(r) for r in explicit_repos]
    scope_doc = _load_optional_json(state_dir / "repos_scope.json")
    repos = list(scope_doc.get("repos") or [])
    pruned = load_pruned_repo_names(state_dir)
    if pruned is not None:
        repos = [r for r in repos if r.get("full_name") in pruned]
    return repos


def _refresh_tracker(
    state_dir: Path,
    ledger: Ledger,
    repos: list[dict[str, Any]],
    *,
    validate_receipt: dict[str, Any] | None = None,
    reconcile_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    witness = ledger.write_witness(state_dir / "witness_head.json")
    gate_inv = _load_optional_json(state_dir / "gate_inventory.json")
    census_receipt = _load_optional_json(state_dir / "census_receipt.json")
    recon = _load_optional_json(state_dir / "stage0_reconciliation.json")
    val_rec = validate_receipt if validate_receipt is not None else _load_optional_json(state_dir / "validate_receipt.json")
    rec_rec = reconcile_receipt if reconcile_receipt is not None else _load_optional_json(state_dir / "reconcile_receipt.json")
    prs_map = StateIndex(state_dir).load().get("prs") or {}
    return generate_tracker_artifacts(
        state_dir=state_dir,
        repos=repos,
        prs_map=prs_map,
        gate_inventory=gate_inv,
        census_receipt=census_receipt,
        reconciliation=recon,
        witness=witness,
        validate_receipt=val_rec or None,
        reconcile_receipt=rec_rec or None,
    )


def run_census_job(
    client: GitHubClient,
    state_dir: Path,
    *,
    slot_id: str | None = None,
    hour_slot: str | None = None,
    repos: list[dict[str, Any]] | None = None,
    now_utc: str | None = None,
) -> dict[str, Any]:
    """Scheduled census job (7 * * * * America/Chicago) under single-flight lock."""
    state_dir = ensure_state_dir(Path(state_dir))
    resolved_hour = _checked_hour_slot(hour_slot, now_utc)
    resolved_slot = slot_id or f"census-{resolved_hour}"
    ledger = Ledger(state_dir)
    ledger.init_genesis(resolved_slot)

    lock = JobSingleFlightLock(state_dir, "census")
    try:
        with lock.hold(slot_id=resolved_slot):
            active = _active_repos(state_dir, repos)
            out = _run_census_locked(
                client,
                repos=active,
                state_dir=state_dir,
                slot_id=resolved_slot,
                ledger=ledger,
                hour_slot=resolved_hour,
                now_utc=now_utc,
            )
            if repos is None and (state_dir / "repos_scope.json").exists():
                scope_doc = _load_optional_json(state_dir / "repos_scope.json")
                counts = out["rest_counts_by_repo"]
                updated_repos = []
                for r in scope_doc.get("repos") or []:
                    fn = r.get("full_name")
                    nr = dict(r)
                    if fn in counts and counts[fn] >= 0:
                        nr["open_pr_count"] = counts[fn]
                    updated_repos.append(nr)
                atomic_write_json(
                    state_dir / "repos_scope.json",
                    {"version": 1, "meta": scope_doc.get("meta") or {}, "repos": updated_repos},
                )
                active = _active_repos(state_dir)
            _refresh_tracker(state_dir, ledger, active)
            return {"skipped": False, **out}
    except JobLockBusyError:
        ledger.append(
            slot_id=resolved_slot,
            job_type="census",
            event_type="JOB_OVERLAP_SKIPPED",
            payload={"job": "census", "hour_slot": resolved_hour},
        )
        return {"skipped": True, "reason": "single_flight_busy", "slot_id": resolved_slot}


MAX_THREAD_PAGES = 100
ERRORED = "_from_errored_response"  # node marker: sightings count, absences do not


def _thread_selection(after: str | None = None) -> str:
    cursor = "" if after is None else f", after: {json.dumps(after)}"
    return (f"reviewThreads(first: 100{cursor}) {{ totalCount "
            "pageInfo { hasNextPage endCursor } nodes { id isResolved } }")


def _graphql_data(client: GitHubClient, query: str) -> dict[str, Any]:
    """Response data, or nothing when the query fails; absence is never evidence.

    A gateway budget denial is not a failed read: it propagates so the job stops
    instead of spending more of an exhausted budget.
    """
    errored = False
    try:
        data = client.graphql(query).get("data")
    except GitHubAPIError as exc:
        data, errored = exc.partial_data, True
    if not isinstance(data, dict):
        return {}
    if errored:
        for repo_node in data.values():
            pr_node = repo_node.get("pullRequest") if isinstance(repo_node, dict) else None
            if isinstance(pr_node, dict):
                pr_node[ERRORED] = True
    return data


def _graphql_thread_page(client: GitHubClient, row: dict[str, Any], cursor: str) -> Any:
    owner, name = row["repo"].split("/", 1)
    query = (
        f"query {{\n  p0: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{\n"
        f"    pullRequest(number: {int(row['pr_number'])}) {{\n"
        f"      headRefOid\n      {_thread_selection(cursor)}\n    }}\n  }}\n}}"
    )
    repo_node = _graphql_data(client, query).get("p0")
    return repo_node.get("pullRequest") if isinstance(repo_node, dict) else None


def _collect_review_threads(client: GitHubClient, row: dict[str, Any], node: Any) -> tuple[int, bool]:
    """Walk every thread page. Returns (unresolved seen, whether the population is proven).

    The count is a lower bound when not proven: an unresolved thread stays evidence
    even when its page or a later one is defective.
    """
    ids: set[str] = set()
    cursors: set[str] = set()
    unresolved: set[Any] = set()
    total = None
    errored = False
    for page in range(MAX_THREAD_PAGES):
        conn = node.get("reviewThreads") if isinstance(node, dict) else None
        nodes = conn.get("nodes") if isinstance(conn, dict) else None
        if not isinstance(nodes, list):
            break
        valid = node.get("headRefOid") == row.get("head_sha")
        errored = errored or ERRORED in node
        for position, thread in enumerate(nodes):
            thread = thread if isinstance(thread, dict) else {}
            thread_id = thread.get("id")
            usable_id = isinstance(thread_id, str) and bool(thread_id)
            if thread.get("isResolved") is False:
                unresolved.add(thread_id if usable_id else (page, position))
            if not usable_id or thread_id in ids or type(thread.get("isResolved")) is not bool:
                valid = False
                continue
            ids.add(thread_id)
        count, info = conn.get("totalCount"), conn.get("pageInfo")
        if not (valid and type(count) is int and total in (None, count)
                and isinstance(info, dict) and type(info.get("hasNextPage")) is bool):
            break
        total = count
        if not info["hasNextPage"]:
            return len(unresolved), len(ids) == total and not errored
        cursor = info.get("endCursor")
        # Bounded progress: each further page needs new IDs, a new cursor and room in the total.
        if not (nodes and isinstance(cursor, str) and cursor
                and cursor not in cursors and len(ids) < total):
            break
        cursors.add(cursor)
        node = _graphql_thread_page(client, row, cursor)
    return len(unresolved), False


def _graphql_pr_validation_batch(
    client: GitHubClient,
    prs_batch: list[dict[str, Any]],
) -> dict[str, dict[str, Any] | None]:
    """Batch-fetch GraphQL autoMergeRequest, reviewThreads, CI rollup, and mergeable state."""
    if not prs_batch:
        return {}
    selections: list[str] = []
    alias_to_key: dict[str, str] = {}
    for idx, row in enumerate(prs_batch):
        alias = f"p{idx}"
        repo = row["repo"]
        owner, name = repo.split("/", 1)
        num = int(row["pr_number"])
        key = pr_key(repo, num)
        alias_to_key[alias] = key
        selections.append(
            f"  {alias}: repository(owner: {json.dumps(owner)}, name: {json.dumps(name)}) {{\n"
            f"    pullRequest(number: {num}) {{\n"
            f"      headRefOid\n"
            f"      mergeable\n"
            f"      mergeStateStatus\n"
            f"      isDraft\n"
            f"      createdAt\n"
            f"      updatedAt\n"
            f"      autoMergeRequest {{ mergeMethod enabledAt enabledBy {{ login }} }}\n"
            f"      {_thread_selection()}\n"
            f"      commits(last: 1) {{ nodes {{ commit {{ statusCheckRollup {{ state }} }} }} }}\n"
            f"    }}\n"
            f"  }}"
        )
    query = "query {\n" + "\n".join(selections) + "\n}"
    data = _graphql_data(client, query)
    results: dict[str, dict[str, Any] | None] = {}
    for alias, key in alias_to_key.items():
        repo_node = data.get(alias)
        pr_node = repo_node.get("pullRequest") if isinstance(repo_node, dict) else None
        results[key] = pr_node if isinstance(pr_node, dict) else None
    return results


_UNREAD = object()  # distinct from a verified null


def _gql_auto_merge(node: Any, head_sha: str) -> Any:
    if not isinstance(node, dict) or "autoMergeRequest" not in node:
        return _UNREAD
    request = node["autoMergeRequest"]
    if isinstance(request, dict):
        return request
    verified = node.get("headRefOid") == head_sha and ERRORED not in node
    return None if request is None and verified else _UNREAD


def _rest_auto_merge(client: GitHubClient, repo: str, pr_number: int) -> Any:
    try:
        rest_pr = client.rest_get_optional_json(f"repos/{repo}/pulls/{pr_number}")
    except GitHubAPIError:
        return _UNREAD
    if not isinstance(rest_pr, dict) or "auto_merge" not in rest_pr:
        return _UNREAD
    request = rest_pr["auto_merge"]
    return request if request is None or isinstance(request, dict) else _UNREAD


def _armed_state(request: Any) -> bool | None:
    return None if request is _UNREAD else request is not None


def _cross_check_auto_merge(
    client: GitHubClient,
    *,
    repo: str,
    pr_number: int,
    initial_row: dict[str, Any],
    gql_node: dict[str, Any] | None,
) -> dict[str, Any]:
    """Cross-read REST + GraphQL auto-merge state per auto-merge-tripwire Step 1.

    `known` is false unless the sources were read and agree; `armed` then reports
    only whether any read positively showed an armed request.
    """
    head = initial_row.get("head_sha")
    gql = [_gql_auto_merge(gql_node, head)]
    rest: list[Any] = []
    cached_rest_armed = bool(initial_row.get("auto_merge_armed", False))

    if not (gql[0] is None and not cached_rest_armed):
        rest.append(_rest_auto_merge(client, repo, pr_number))
        states = (_armed_state(gql[0]), _armed_state(rest[0]))
        if None not in states and states[0] != states[1]:
            # Step 1 of auto-merge-tripwire: resolve disagreement by re-reading both sources once.
            retry = _graphql_pr_validation_batch(client, [initial_row]).get(pr_key(repo, pr_number))
            gql.append(_gql_auto_merge(retry, head))
            rest.append(_rest_auto_merge(client, repo, pr_number))

    final_gql = _armed_state(gql[-1])
    final_rest = _armed_state(rest[-1]) if rest else False  # census REST said off
    known = final_gql is not None and final_gql == final_rest
    # A resolved re-read supersedes earlier reads; otherwise keep every positive sighting.
    gql_reqs = [r for r in (gql[-1:] if known else gql) if isinstance(r, dict)]
    rest_ams = [r for r in (rest[-1:] if known else rest) if isinstance(r, dict)]
    gql_req = gql_reqs[-1] if gql_reqs else {}
    rest_am = rest_ams[-1] if rest_ams else {}
    return {
        "known": known,
        "armed": bool(gql_reqs or rest_ams),
        "method": gql_req.get("mergeMethod") or rest_am.get("merge_method"),
        "enabled_at": gql_req.get("enabledAt"),
        "enabled_by": ((gql_req.get("enabledBy") or {}).get("login")
                       or (rest_am.get("enabled_by") or {}).get("login")),
        "disagreement": len(gql) > 1 and not known,
        "rest_armed": final_rest,
        "gql_armed": final_gql,
    }


def _ci_rollup(node: dict[str, Any]) -> tuple[bool, str | None]:
    """(proven, state). A null rollup means no checks; a missing field means unknown."""
    try:
        rollup = node["commits"]["nodes"][0]["commit"]["statusCheckRollup"]
    except (KeyError, IndexError, TypeError):
        return False, None
    if rollup is None:
        return True, None
    state = rollup.get("state") if isinstance(rollup, dict) else None
    return (True, state) if isinstance(state, str) and state else (False, None)


def _reason_count(reason: str) -> int | None:
    try:
        return int(reason.split(":", 1)[1].split(" ", 1)[0])
    except (IndexError, ValueError):
        return None


_RETAINED_SUFFIX = " (retained from earlier observation)"
_REASON_EVIDENCE = {"unresolved_threads": "review_threads", "failing_checks": "ci"}


def _merge_retained_reasons(
    prior: list[str], proven: list[str], proven_evidence: set[str]
) -> list[str]:
    """Union by hazard category; an unproven thread count is only a lower bound.

    A prior reason whose evidence is complete this run but which no longer appears
    in the current dangers is kept only with an explicit retained marker.
    """
    merged = {reason.split(":", 1)[0]: reason.split(_RETAINED_SUFFIX)[0] for reason in prior}
    current = {reason.split(":", 1)[0] for reason in proven}
    for category, prior_reason in list(merged.items()):
        if category in current:
            continue
        if _REASON_EVIDENCE.get(category) in proven_evidence:
            merged[category] = prior_reason + _RETAINED_SUFFIX
    for reason in proven:
        category, value = reason.split(":", 1)
        if category == "unresolved_threads" and "review_threads" not in proven_evidence and category in merged:
            prior_count = _reason_count(merged[category])
            if prior_count is None or prior_count >= int(value):
                # Unreadable legacy evidence never shrinks an alarm.
                continue
        merged[category] = reason
    return sorted(merged.values())


def _current_warning_count(index: StateIndex) -> int:
    return sum(bool(r.get("tripwire_flagged")) for r in index.load()["prs"].values())


def _commit_validation(index, snapshot, receipt, patches):
    """Accept only the exact census and open rows read before validation."""
    if is_job_running(index.state_dir, "census"):
        raise StateValidationError("census in flight")
    with index._locked_index(patches) as data:
        generation = data.get("census_generation")
        if (generation != snapshot.get("census_generation")
                or generation != receipt.get("census_generation")
                or receipt != _load_optional_json(index.state_dir / "census_receipt.json")):
            raise StateValidationError("census changed")
        current_open = {k for k, r in data["prs"].items()
                        if r.get("state", "open") == "open" and r.get("vanished_at") is None}
        if current_open != patches.keys():
            raise StateValidationError("open population changed")
        for key, patch in patches.items():
            live = data["prs"][key]
            if canonical_json(live) != canonical_json(snapshot["prs"][key]):
                raise StateValidationError(f"{key}: validation snapshot changed")
            index._put_locked(data, key, {**live, **patch})
        index._save_locked(data)


def _receipt_hour_dt(value: Any) -> datetime | None:
    """Resolve a receipt hour to UTC, reading legacy Chicago strings without crashing."""
    if is_utc_hour_slot(value):
        return parse_utc_hour_slot(value)
    if isinstance(value, str):
        try:
            return (
                datetime.strptime(value, "%Y-%m-%dT%H")
                .replace(tzinfo=CHICAGO_TZ)
                .astimezone(timezone.utc)
            )
        except ValueError:
            return None
    return None


def _census_manifest(state_dir: Path, generation: str) -> dict[str, Any] | None:
    """The generation's manifest, preferring its immutable file over the current pointer."""
    path = state_dir / "manifests" / f"{generation}.json"
    if path.exists():
        return _load_optional_json(path)
    current_path = state_dir / "census_manifest.json"
    if current_path.exists():
        current = _load_optional_json(current_path)
        if generation in (current.get("generation_id"), current.get("census_generation")):
            return current
    return None


def run_validate_job(
    client: GitHubClient,
    state_dir: Path,
    *,
    slot_id: str | None = None,
    hour_slot: str | None = None,
    require_current_hour: bool = True,
    now_utc: str | None = None,
) -> dict[str, Any]:
    """Scheduled validate job (12 * * * * America/Chicago) owning Tier 1 C-03 tripwire."""
    state_dir = ensure_state_dir(Path(state_dir))
    now_str = now_utc or utc_now_iso()
    now_dt = parse_utc_iso(now_str)
    resolved_hour, slot_dt, current_hour_dt = resolve_utc_hour_slot(hour_slot, now_str)
    resolved_slot = slot_id or f"validate-{resolved_hour}"
    ledger = Ledger(state_dir)
    ledger.init_genesis(resolved_slot)

    lock = JobSingleFlightLock(state_dir, "validate")
    try:
        with lock.hold(slot_id=resolved_slot):
            # Census barrier (§3): skip destructive updates if census in-flight, missing, PARTIAL, or wrong hour.
            census_running = is_job_running(state_dir, "census")
            receipt_path = state_dir / "census_receipt.json"
            receipt = _load_optional_json(receipt_path)
            legacy_marker = state_dir / "legacy_census_receipt_consumed.json"
            generation = receipt.get("census_generation")
            receipt_hour_raw = receipt.get("hour_slot_utc") or receipt.get("hour_slot")
            receipt_hour_dt = _receipt_hour_dt(receipt_hour_raw)
            completed_at_dt = None
            if receipt.get("completed_at"):
                try:
                    completed_at_dt = parse_utc_iso(str(receipt["completed_at"]))
                except ValueError:
                    completed_at_dt = None
            future_receipt = bool(
                any(
                    candidate is not None
                    and (candidate > slot_dt or candidate > current_hour_dt)
                    for candidate in (
                        _receipt_hour_dt(receipt.get("hour_slot_utc")),
                        _receipt_hour_dt(receipt.get("hour_slot")),
                    )
                )
                or (completed_at_dt is not None and completed_at_dt > now_dt)
            )
            v2_reason = None
            if receipt.get("status") == "COMPLETE" and generation is not None:
                manifest = _census_manifest(state_dir, str(generation))
                if receipt.get("schema_version") != EVIDENCE_SCHEMA_VERSION:
                    v2_reason = "manifest_mismatch"
                elif manifest is None:
                    v2_reason = "missing_census_manifest"
                elif not (isinstance(generation, str) and generation.strip()):
                    v2_reason = "manifest_mismatch"
                elif (
                    manifest.get("status") != "COMPLETE"
                    or manifest.get("generation_id") != generation
                    or receipt.get("generation_id") not in (None, generation)
                    or manifest.get("hour_slot_utc") != receipt_hour_raw
                    or receipt.get("hour_slot") not in (None, receipt_hour_raw)
                    or not _is_sha256_hex(receipt.get("scope_sha256"))
                    or not _is_sha256_hex(receipt.get("population_sha256"))
                    or not _is_sha256_hex(manifest.get("scope_sha256"))
                    or not _is_sha256_hex(manifest.get("population_sha256"))
                    or manifest.get("scope_sha256") != receipt.get("scope_sha256")
                    or manifest.get("population_sha256") != receipt.get("population_sha256")
                ):
                    v2_reason = "manifest_mismatch"

            barrier_reason = None
            if census_running:
                barrier_reason = "census_in_flight"
            elif not receipt_path.exists():
                barrier_reason = "missing_census_receipt"
            elif receipt.get("status") != "COMPLETE":
                barrier_reason = f"census_status_{receipt.get('status')}"
            elif slot_dt > current_hour_dt:
                barrier_reason = "future_hour_slot"
            elif future_receipt:
                barrier_reason = "future_census_receipt"
            elif generation is None:
                # D-01: the old release's receipt is a one-hour cutover grace, never a stale replay.
                expected_legacy_chicago = chicago_hour_slot(slot_dt)
                if receipt.get("hour_slot") != expected_legacy_chicago:
                    barrier_reason = (
                        f"legacy_receipt_hour_slot:{receipt.get('hour_slot')}"
                        f"!={expected_legacy_chicago}"
                    )
                elif legacy_marker.exists():
                    barrier_reason = "legacy_receipt_already_consumed"
            elif require_current_hour and receipt_hour_raw != resolved_hour:
                barrier_reason = (
                    f"stale_census_hour_slot:{receipt_hour_raw}!={resolved_hour}"
                )
            elif not require_current_hour and not (
                is_utc_hour_slot(receipt_hour_raw) and receipt_hour_dt <= slot_dt
            ):
                barrier_reason = (
                    f"stale_census_hour_slot:{receipt_hour_raw}!={resolved_hour}"
                )
            elif v2_reason is not None:
                barrier_reason = v2_reason

            state_index = StateIndex(state_dir)
            if barrier_reason is not None:
                waiting_rec = {
                    "slot_id": resolved_slot,
                    "hour_slot": resolved_hour,
                    "hour_slot_utc": resolved_hour,
                    "hour_slot_chicago": chicago_hour_slot(slot_dt),
                    "checked_at": now_str,
                    "status": "WAITING_ON_CENSUS",
                    "reason": barrier_reason,
                    "tripwire_flagged_count": _current_warning_count(state_index),
                }
                atomic_write_json(state_dir / "validate_receipt.json", waiting_rec)
                _append_jsonl_locked(
                    state_dir,
                    "validate_history.jsonl",
                    "validate_history.lock",
                    waiting_rec,
                )
                ledger.append(
                    slot_id=resolved_slot,
                    job_type="validate",
                    event_type="WAITING_ON_CENSUS",
                    payload={"hour_slot": resolved_hour, "reason": barrier_reason},
                )
                return {"skipped": False, **waiting_rec}

            index_data = state_index.load()
            prs_map: dict[str, dict[str, Any]] = dict(index_data.get("prs") or {})
            open_keys = sorted(
                k
                for k, row in prs_map.items()
                if row.get("state", "open") == "open" and row.get("vanished_at") is None
            )
            release_id = receipt.get("release_id") or RELEASE_ID
            hour_slot_chicago = chicago_hour_slot(slot_dt)
            binding: dict[str, Any] = {
                "schema_version": EVIDENCE_SCHEMA_VERSION,
                "release_id": release_id,
                "generation_id": generation,
                "census_generation": generation,
                "hour_slot": resolved_hour,
                "hour_slot_utc": resolved_hour,
                "hour_slot_chicago": hour_slot_chicago,
            }
            checked_prs = sorted(
                [prs_map[k]["repo"], int(prs_map[k]["pr_number"]), prs_map[k]["head_sha"]]
                for k in open_keys
            )
            checked_population_sha256 = population_digest(checked_prs)
            if generation is not None:
                binding.update(
                    {
                        "census_hour_slot_utc": receipt_hour_raw,
                        "scope_sha256": receipt.get("scope_sha256"),
                        "population_sha256": receipt.get("population_sha256"),
                        "checked_prs": checked_prs,
                        "checked_population_sha256": checked_population_sha256,
                    }
                )

            gql_by_key: dict[str, dict[str, Any] | None] = {}
            open_rows = [prs_map[k] for k in open_keys]
            for start in range(0, len(open_rows), 25):
                gql_by_key.update(_graphql_pr_validation_batch(client, open_rows[start : start + 25]))

            tripwire_state_path = state_dir / "tripwire_state.json"
            tripwire_state = _load_optional_json(tripwire_state_path)
            tw_entries: dict[str, dict[str, Any]] = dict(tripwire_state.get("prs") or {})

            newly_flagged: list[dict[str, Any]] = []
            cleared_flags: list[str] = []
            disagreements: list[dict[str, Any]] = []
            conflicts_count = 0
            failing_ci_count = 0
            active_tripwire_count = 0

            evidence: dict[str, dict[str, Any]] = {}
            unknown: dict[str, list[str]] = {}
            for key in open_keys:
                row = prs_map[key]
                node = gql_by_key.get(key)
                threads, threads_proven = _collect_review_threads(client, row, node)
                am_check = _cross_check_auto_merge(
                    client,
                    repo=row["repo"],
                    pr_number=int(row["pr_number"]),
                    initial_row=row,
                    gql_node=node,
                )
                node = node or {}
                current = node.get("headRefOid") == row.get("head_sha")
                ci_proven, rollup = _ci_rollup(node)
                mergeable = node.get("mergeable")
                merge_state = node.get("mergeStateStatus")
                current = current and ERRORED not in node
                proven = {
                    "review_threads": threads_proven,
                    "auto_merge": am_check["known"] and ERRORED not in node,
                    "ci": current and ci_proven,
                    "mergeability": (current and mergeable in ("MERGEABLE", "CONFLICTING")
                                     and isinstance(merge_state, str) and merge_state != "UNKNOWN"),
                }
                missing = [name for name, ok in proven.items() if not ok]
                if missing:
                    unknown[key] = missing
                evidence[key] = {
                    "threads": threads, "auto_merge": am_check, "rollup": rollup,
                    "mergeable": mergeable, "merge_state": merge_state, "missing": missing,
                }

            patches = {}
            events = []

            def stage_event(**event):
                events.append(event)

            for key in open_keys:
                row = dict(prs_map[key])
                repo = row["repo"]
                pr_num = int(row["pr_number"])
                gql_node = gql_by_key.get(key)

                tw_prev = dict(tw_entries.get(key) or {})
                was_armed = bool(tw_prev.get("was_armed", False))
                arming_count = int(tw_prev.get("arming_count", row.get("tripwire_arming_count") or 0))
                found = evidence[key]
                missing = found["missing"]

                am_check = found["auto_merge"]
                if am_check["disagreement"]:
                    disagreements.append(
                        {
                            "repo": repo,
                            "pr": pr_num,
                            "rest_armed": am_check.get("rest_armed"),
                            "gql_armed": am_check.get("gql_armed"),
                        }
                    )
                    stage_event(
                        slot_id=resolved_slot,
                        job_type="validate",
                        event_type="TRIPWIRE_SOURCE_DISAGREEMENT",
                        payload={
                            "repo": repo,
                            "pr": pr_num,
                            "rest_armed": am_check.get("rest_armed"),
                            "gql_armed": am_check.get("gql_armed"),
                        },
                    )

                now_armed = am_check["armed"]
                if not am_check["known"]:
                    now_armed = now_armed or was_armed or bool(row.get("auto_merge_armed"))
                if now_armed and not was_armed:
                    arming_count += 1

                mergeable = found["mergeable"]
                has_conflict = mergeable == "CONFLICTING"
                if has_conflict:
                    conflicts_count += 1

                unresolved_threads = found["threads"]
                rollup = found["rollup"]
                failing_checks = rollup in ("FAILURE", "ERROR")
                if failing_checks:
                    failing_ci_count += 1

                created_str = (gql_node or {}).get("createdAt") or row.get("created_at") or ""
                updated_str = (gql_node or {}).get("updatedAt") or row.get("updated_at") or ""
                pr_age_days = None
                stale_hours = None
                if created_str:
                    pr_age_days = round(max(0.0, (now_dt - parse_utc_iso(created_str)).total_seconds() / 86400.0), 2)
                if updated_str:
                    stale_hours = round(max(0.0, (now_dt - parse_utc_iso(updated_str)).total_seconds() / 3600.0), 2)

                armed_unknown = not am_check["known"]
                danger_reasons: list[str] = []
                if now_armed or armed_unknown:
                    # A budget denial or missing source never proves auto-merge unarmed.
                    if unresolved_threads > 0:
                        danger_reasons.append(f"unresolved_threads:{unresolved_threads}")
                    if failing_checks:
                        danger_reasons.append(f"failing_checks:{rollup}")
                    if row.get("open_finding_ids"):
                        danger_reasons.append(f"open_findings:{len(row['open_finding_ids'])}")
                    if row.get("verdict") == "DO NOT MERGE":
                        danger_reasons.append("verdict:DO NOT MERGE")

                prior_active = bool(tw_prev.get("active_flag") or row.get("tripwire_flagged"))
                prior_sig = (tw_prev.get("active_signature") if tw_prev.get("active_flag") else None) or {}
                # Only a fully evidenced run may clear an alarm (ledger ruling 2/3).
                retained = bool(unknown and prior_active)
                reasons = danger_reasons
                if retained:
                    prior_reasons = prior_sig.get("reasons") or [
                        r for r in (row.get("tripwire_reason") or "").split("; ") if ":" in r
                    ]
                    reasons = _merge_retained_reasons(
                        prior_reasons,
                        danger_reasons,
                        {"review_threads", "auto_merge", "ci", "mergeability"} - set(missing),
                    )
                is_flagged = retained or bool(reasons)
                reason_str = "; ".join(reasons) if reasons else row.get("tripwire_reason") if retained else None
                if is_flagged:
                    active_tripwire_count += 1
                    enabled_at = am_check["enabled_at"] or prior_sig.get("enabled_at")
                    curr_sig = {"armed": True, "enabled_at": enabled_at, "reasons": sorted(reasons)}
                    # A time first learned on a later read is not a new arming.
                    newly_proven = bool(reasons) and (
                        not prior_sig
                        or prior_sig.get("reasons") != curr_sig["reasons"]
                        or prior_sig.get("enabled_at") not in (None, enabled_at)
                    )
                    if newly_proven:
                        flag_payload = {
                            "repo": repo,
                            "pr": pr_num,
                            "method": am_check["method"] or row.get("auto_merge_method"),
                            "enabled_at": enabled_at,
                            "enabled_by": am_check["enabled_by"] or row.get("auto_merge_enabled_by"),
                            "reasons": sorted(reasons),
                            "arming_count": arming_count,
                        }
                        newly_flagged.append(flag_payload)
                        stage_event(
                            slot_id=resolved_slot,
                            job_type="validate",
                            event_type="TRIPWIRE_FLAGGED",
                            payload=flag_payload,
                        )
                    tw_entries[key] = {
                        "was_armed": now_armed,
                        "arming_count": arming_count,
                        "active_flag": True,
                        "active_signature": curr_sig,
                    }
                else:
                    if tw_prev.get("active_flag"):
                        cleared_flags.append(key)
                        stage_event(
                            slot_id=resolved_slot,
                            job_type="validate",
                            event_type="TRIPWIRE_CLEARED",
                            payload={"repo": repo, "pr": pr_num, "now_armed": now_armed},
                        )
                    tw_entries[key] = {
                        "was_armed": now_armed,
                        "arming_count": arming_count,
                        "active_flag": False,
                        "active_signature": None,
                    }

                patch = {
                    "evidence_unknown": missing,
                    "auto_merge_armed": now_armed,
                    "auto_merge_method": am_check["method"],
                    "auto_merge_enabled_at": am_check["enabled_at"],
                    "auto_merge_enabled_by": am_check["enabled_by"],
                    "mergeable": mergeable,
                    "merge_state_status": found["merge_state"],
                    "has_conflict": has_conflict,
                    "unresolved_threads": unresolved_threads,
                    "ci_rollup_state": rollup,
                    "failing_checks": failing_checks,
                    "tripwire_flagged": is_flagged,
                    "tripwire_reason": reason_str,
                    "tripwire_arming_count": arming_count,
                    "pr_age_days": pr_age_days,
                    "stale_hours": stale_hours,
                }
                # Unknown evidence never overwrites what was known; positive sightings still do.
                armed_fields = ("auto_merge_armed", "auto_merge_method",
                                "auto_merge_enabled_at", "auto_merge_enabled_by")
                if not am_check["armed"] and (retained or "auto_merge" in missing):
                    for field in armed_fields:
                        del patch[field]
                elif "auto_merge" in missing:
                    for field in armed_fields[1:]:
                        if patch[field] is None:
                            del patch[field]
                if "review_threads" in missing:
                    patch["unresolved_threads"] = max(
                        unresolved_threads, int(row.get("unresolved_threads") or 0)
                    )
                if "ci" in missing and not failing_checks:
                    del patch["ci_rollup_state"], patch["failing_checks"]
                if "mergeability" in missing:
                    del patch["mergeable"], patch["merge_state_status"]
                    if not has_conflict:
                        del patch["has_conflict"]
                patches[key] = patch

            conflict = None
            if (
                generation is not None
                and checked_population_sha256 != receipt.get("population_sha256")
            ):
                # The rows validate read do not reproduce the census population: never
                # commit them or touch tripwire state, but still record the receipt.
                conflict = "checked_population_mismatch"
                newly_flagged = []
                cleared_flags = []
                active_tripwire_count = _current_warning_count(state_index)
            else:
                try:
                    _commit_validation(state_index, index_data, receipt, patches)
                except (PRLockBusyError, BlockingIOError, StateValidationError, StaleFencingTokenError) as exc:
                    conflict = f"state_conflict: {exc}"
                    newly_flagged = []
                    cleared_flags = []
                    active_tripwire_count = _current_warning_count(state_index)
                else:
                    atomic_write_json(
                        tripwire_state_path,
                        {"version": 1, "updated_at": now_str, "prs": tw_entries},
                    )
                    for event in events:
                        ledger.append(**event)

            incomplete = conflict or ("incomplete_evidence" if unknown else None)
            # P3-Note-8: a receipt for another hour is recorded but never eligible
            # evidence for this hour, even on the --allow-stale-hour path.
            same_hour_census = (generation is None) or (receipt_hour_raw == resolved_hour)
            evidence_eligible = (
                generation is not None and not incomplete and same_hour_census
            )
            val_rec = {
                "slot_id": resolved_slot,
                **binding,
                "checked_at": now_str,
                "status": "PARTIAL" if incomplete else "COMPLETE",
                "reason": incomplete,
                "evidence_eligible": evidence_eligible,
                "unknown_evidence": unknown,
                "open_prs_checked": len(open_keys),
                "conflicts_count": conflicts_count,
                "failing_ci_count": failing_ci_count,
                "tripwire_flagged_count": active_tripwire_count,
                "newly_flagged": newly_flagged,
                "cleared_flags": cleared_flags,
                "disagreements": disagreements,
            }
            atomic_write_json(state_dir / "validate_receipt.json", val_rec)
            if generation is None:
                # D-01 grace is single-use: only a durable validation receipt consumes it.
                atomic_write_json(legacy_marker, {
                    "consumed_at": now_str,
                    "hour_slot": resolved_hour,
                    "slot_id": resolved_slot,
                })
            _append_jsonl_locked(
                state_dir,
                "validate_history.jsonl",
                "validate_history.lock",
                val_rec,
            )
            ledger.append(
                slot_id=resolved_slot,
                job_type="validate",
                event_type="VALIDATE_PARTIAL" if incomplete else "VALIDATE_COMPLETED",
                payload={
                    **binding,
                    "evidence_eligible": evidence_eligible,
                    "open_prs_checked": len(open_keys),
                    "conflicts_count": conflicts_count,
                    "failing_ci_count": failing_ci_count,
                    "tripwire_flagged_count": active_tripwire_count,
                    "newly_flagged_count": len(newly_flagged),
                    "cleared_flags_count": len(cleared_flags),
                },
            )
            _refresh_tracker(state_dir, ledger, _active_repos(state_dir), validate_receipt=val_rec)
            return {"skipped": False, **val_rec}
    except JobLockBusyError:
        ledger.append(
            slot_id=resolved_slot,
            job_type="validate",
            event_type="JOB_OVERLAP_SKIPPED",
            payload={"job": "validate", "hour_slot": resolved_hour},
        )
        return {"skipped": True, "reason": "single_flight_busy", "slot_id": resolved_slot}
    except BudgetDenied as exc:
        # The gateway refused further work: stop reading GitHub, keep the
        # tripwire warnings already on disk, and record why the run is partial.
        budget_rec = {
            "slot_id": resolved_slot,
            **binding,
            "checked_at": now_str,
            "status": "PARTIAL",
            "reason": "budget_exhausted",
            "budget_denied": str(exc),
            "evidence_eligible": False,
            "unknown_evidence": {},
            "open_prs_checked": len(open_keys),
            "conflicts_count": 0,
            "failing_ci_count": 0,
            "tripwire_flagged_count": _current_warning_count(state_index),
            "newly_flagged": [],
            "cleared_flags": [],
            "disagreements": [],
        }
        atomic_write_json(state_dir / "validate_receipt.json", budget_rec)
        _append_jsonl_locked(
            state_dir,
            "validate_history.jsonl",
            "validate_history.lock",
            budget_rec,
        )
        ledger.append(
            slot_id=resolved_slot,
            job_type="validate",
            event_type="VALIDATE_PARTIAL",
            payload={
                **binding,
                "reason": "budget_exhausted",
                "open_prs_checked": len(open_keys),
                "tripwire_flagged_count": budget_rec["tripwire_flagged_count"],
            },
        )
        _refresh_tracker(state_dir, ledger, _active_repos(state_dir), validate_receipt=budget_rec)
        return {"skipped": False, **budget_rec}


MAX_COMMENT_PAGES = 100
COMMENT_PAGE_SIZE = 100

def _finding_id_pattern(finding_id: str) -> re.Pattern[str]:
    """Match one exact finding id on complete id boundaries, whatever its format.

    The id may not be part of a longer id: the neighbouring character may be
    neither a letter, digit or underscore, nor a hyphen/dot that is itself
    followed (or, before the id, preceded) by a letter, digit or underscore.
    Punctuation such as ``.``, ``,``, ``)``, ``]``, quotes, whitespace, ``-->``
    and string ends all terminate the id.
    """
    ident = r"[A-Za-z0-9_]"
    return re.compile(
        rf"(?<!{ident})(?<![-.]{ident})"
        rf"{re.escape(finding_id)}"
        rf"(?!{ident})(?![-.]{ident})"
    )


def _finding_id_in_text(finding_id: str, text: str) -> bool:
    """Whether ``finding_id`` occurs verbatim in ``text`` on complete boundaries."""
    return _finding_id_pattern(finding_id).search(text) is not None


def _live_finding_markers_for_pr(
    client: GitHubClient, repo: str, pr_number: int
) -> tuple[str, bool]:
    """Concatenate live issue + review comment bodies on repo#pr for marker checks.

    Every page is read. The second value is False when any page could not be read:
    an incomplete read never proves that a finding is absent. A gateway budget
    denial is not a failed read: it propagates so the job stops spending.
    """
    bodies: list[str] = []
    complete = True
    for endpoint in (
        f"repos/{repo}/issues/{pr_number}/comments",
        f"repos/{repo}/pulls/{pr_number}/comments",
    ):
        for page in range(1, MAX_COMMENT_PAGES + 1):
            try:
                items = client.rest_get_optional_json(
                    _with_page_params(endpoint, page, COMMENT_PAGE_SIZE)
                )
            except GitHubAPIError:
                complete = False
                break
            if not isinstance(items, list):
                complete = False
                break
            for item in items:
                if isinstance(item, dict) and isinstance(item.get("body"), str):
                    bodies.append(item["body"])
            if len(items) < COMMENT_PAGE_SIZE:
                break
        else:
            complete = False
    return "\n".join(bodies), complete


def run_reconcile_job(
    client: GitHubClient,
    state_dir: Path,
    *,
    slot_id: str | None = None,
    hour_slot: str | None = None,
    now_utc: str | None = None,
    snapshot_committer: SnapshotCommitter | None = None,
) -> dict[str, Any]:
    """Scheduled reconcile job (22 * * * * America/Chicago) under single-flight & pr_lock.

    ``snapshot_committer`` is the MS-2.5b injection seam: ``None`` (the default)
    keeps the pre-existing behaviour byte-identical and writes no snapshot state.
    When supplied, the hourly bundle is committed after the tracker refresh and
    the outcome is recorded under ``snapshot_commit`` in the result; a hold never
    fails the cycle (see :mod:`pr_review_loop.snapshot_wiring`).
    """
    state_dir = ensure_state_dir(Path(state_dir))
    now_str = now_utc or utc_now_iso()
    resolved_hour, slot_dt, current_hour_dt = resolve_utc_hour_slot(hour_slot, now_str)
    resolved_slot = slot_id or f"reconcile-{resolved_hour}"

    census_receipt = _load_optional_json(state_dir / "census_receipt.json")
    census_hour = census_receipt.get("hour_slot_utc") or census_receipt.get("hour_slot")
    census_generation = (
        census_receipt.get("generation_id") or census_receipt.get("census_generation")
    )
    binding: dict[str, Any] = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "release_id": RELEASE_ID,
        "generation_id": None,
        "census_generation": None,
        "hour_slot": resolved_hour,
        "hour_slot_utc": resolved_hour,
        "hour_slot_chicago": chicago_hour_slot(slot_dt),
    }
    manifest = (
        _census_manifest(state_dir, census_generation)
        if isinstance(census_generation, str) and census_generation.strip()
        else None
    )
    if (
        census_receipt.get("status") == "COMPLETE"
        and census_hour == resolved_hour
        and isinstance(census_generation, str)
        and census_generation.strip()
        and census_receipt.get("schema_version") == EVIDENCE_SCHEMA_VERSION
        and _is_sha256_hex(census_receipt.get("scope_sha256"))
        and _is_sha256_hex(census_receipt.get("population_sha256"))
        and manifest is not None
        and manifest.get("status") == "COMPLETE"
        and manifest.get("generation_id") == census_generation
        and manifest.get("hour_slot_utc") == resolved_hour
        and manifest.get("scope_sha256") == census_receipt.get("scope_sha256")
        and manifest.get("population_sha256") == census_receipt.get("population_sha256")
    ):
        binding.update(
            {
                "release_id": census_receipt.get("release_id") or RELEASE_ID,
                "generation_id": census_generation,
                "census_generation": census_generation,
                "scope_sha256": census_receipt.get("scope_sha256"),
                "population_sha256": census_receipt.get("population_sha256"),
            }
        )
    elif census_receipt:
        binding["census_status"] = census_receipt.get("status")
        # Attribute the status to the census hour it came from (P3-Note-8).
        binding["census_hour_slot_utc"] = census_hour

    if slot_dt > current_hour_dt:
        future_rec = {
            "slot_id": resolved_slot,
            **binding,
            "checked_at": now_str,
            "ok": False,
            "errors": [f"future_hour_slot: {resolved_hour}"],
        }
        atomic_write_json(state_dir / "reconcile_receipt.json", future_rec)
        _append_jsonl_locked(
            state_dir,
            "reconcile_history.jsonl",
            "reconcile_history.lock",
            future_rec,
        )
        return {"skipped": False, **future_rec}

    ledger = Ledger(state_dir)

    lock = JobSingleFlightLock(state_dir, "reconcile")
    try:
        with lock.hold(slot_id=resolved_slot):
            xlsx_path = state_dir / "standing-pr-review-tracker.xlsx"
            witness_path = state_dir / "witness_head.json"
            witness_file = _load_optional_json(witness_path) if witness_path.exists() else None
            xlsx_witness = read_xlsx_witness(xlsx_path) if xlsx_path.exists() else None

            verify_errors: list[str] = []
            if witness_file and xlsx_witness and (
                witness_file.get("seq") != xlsx_witness.get("seq")
                or witness_file.get("entry_hash") != xlsx_witness.get("entry_hash")
            ):
                verify_errors.append(
                    f"witness disagreement: witness_head.json={witness_file} vs xlsx={xlsx_witness}"
                )

            effective_witness = xlsx_witness or witness_file
            chain_res = verify_chain(ledger.ledger_path, witness=effective_witness)
            if not chain_res["ok"]:
                verify_errors.extend(chain_res["errors"])

            if verify_errors:
                fail_rec = {
                    "slot_id": resolved_slot,
                    **binding,
                    "checked_at": now_str,
                    "ok": False,
                    "errors": verify_errors,
                }
                atomic_write_json(state_dir / "reconcile_receipt.json", fail_rec)
                _append_jsonl_locked(
                    state_dir,
                    "reconcile_history.jsonl",
                    "reconcile_history.lock",
                    fail_rec,
                )
                return {"skipped": False, **fail_rec}

            # Recovery precedes any API work or contention on the intent log.
            state_index = StateIndex(state_dir)
            reaped_leases = []
            deferred = []
            for key, row in sorted(state_index.load()["prs"].items()):
                repo, number = key.split("#")
                pr_num = int(number)
                if (row.get("loop_state") != "IN REVIEW"
                        and all(row.get(k) is None for k in (
                            "worker_lease", "lease_holder", "lease_holder_pid", "lease_expires_at"))
                        and not PRLock(state_dir, repo, pr_num).meta_path.exists()):
                    continue
                result = reap_expired_lease(state_index, ledger, repo, pr_num,
                                            slot_id=resolved_slot, now_utc=now_utc)
                if result.get("deferred"):
                    deferred.append(result)
                elif result["reaped"]:
                    reaped_leases.append({"key": key, "next_state": result["pr"]["loop_state"]})

            intents = PostingIntents(state_dir)
            discrepancies = []
            try:
                with intents.versions(non_blocking=True) as latest:
                    pairs = {key[:2] for key, (_, entry) in latest.items()
                             if entry["record_type"] in ("intent", "confirm")}
            except BlockingIOError:
                pairs = set()
                deferred.append({"reason": "intent_log_busy", "owner_alert": True})

            for repo, pr_num in sorted(pairs):
                mutex = PRLock(state_dir, repo, pr_num)
                try:
                    with mutex.hold(non_blocking=True), intents.versions(non_blocking=True) as latest:
                        snapshot = {key: version for key, version in latest.items()
                                    if key[:2] == (repo, pr_num)
                                    and version[1]["record_type"] in ("intent", "confirm")}
                    if not snapshot:
                        continue
                    live, live_complete = _live_finding_markers_for_pr(client, repo, pr_num)
                    with mutex.hold(non_blocking=True), intents.versions(non_blocking=True) as latest:
                        for key, version in snapshot.items():
                            if latest.get(key) != version:
                                continue
                            _, entry = version
                            fid = entry["finding_id"]
                            if entry["record_type"] == "confirm":
                                if _finding_id_in_text(fid, live):
                                    continue
                                if not live_complete:
                                    deferred.append({"key": pr_key(repo, pr_num),
                                                     "reason": "comment_read_incomplete",
                                                     "finding_id": fid, "owner_alert": False})
                                    continue
                                kind = "confirmed_missing_on_github"
                            else:
                                if _finding_id_in_text(fid, live):
                                    kind = "pending_intent_already_live"
                                elif not live_complete:
                                    deferred.append({"key": pr_key(repo, pr_num),
                                                     "reason": "comment_read_incomplete",
                                                     "finding_id": fid, "owner_alert": False})
                                    continue
                                else:
                                    kind = "pending_intent_not_posted"
                            disc = {"kind": kind, "repo": repo, "pr": pr_num,
                                    "finding_id": fid, "head_sha": entry["head_sha"]}
                            discrepancies.append(disc)
                            ledger.append(slot_id=resolved_slot, job_type="reconcile",
                                          event_type="RECONCILE_DISCREPANCY", payload=disc)
                except (PRLockBusyError, BlockingIOError):
                    deferred.append({"key": pr_key(repo, pr_num), "reason": "intent_busy",
                                     "owner_alert": True})

            ledger.append(
                slot_id=resolved_slot,
                job_type="reconcile",
                event_type="RECONCILE_COMPLETED",
                payload={
                    **binding,
                    "ledger_count": chain_res["count"],
                    "discrepancies_count": len(discrepancies),
                    "reaped_leases_count": len(reaped_leases),
                },
            )

            rec_ok = {
                "slot_id": resolved_slot,
                **binding,
                "checked_at": now_str,
                "ok": True,
                "ledger_count_before": chain_res["count"],
                "discrepancies": discrepancies,
                "reaped_leases": reaped_leases,
                "deferred": deferred,
            }
            atomic_write_json(state_dir / "reconcile_receipt.json", rec_ok)
            _append_jsonl_locked(
                state_dir,
                "reconcile_history.jsonl",
                "reconcile_history.lock",
                rec_ok,
            )
            _refresh_tracker(state_dir, ledger, _active_repos(state_dir), reconcile_receipt=rec_ok)
            result = {"skipped": False, **rec_ok}
            if snapshot_committer is not None:
                # The tracker refresh stays provisional until the generation is
                # committed: the pointer moves only after the witness read-back.
                result[SNAPSHOT_COMMIT_RESULT] = commit_cycle_snapshot(
                    snapshot_committer,
                    state_dir=state_dir,
                    ledger=ledger,
                    slot_id=resolved_slot,
                    release=RELEASE_ID,
                    census_generation=(
                        census_generation if isinstance(census_generation, str) else None
                    ),
                )
            return result
    except JobLockBusyError:
        ledger.append(
            slot_id=resolved_slot,
            job_type="reconcile",
            event_type="JOB_OVERLAP_SKIPPED",
            payload={"job": "reconcile", "hour_slot": resolved_hour},
        )
        return {"skipped": True, "reason": "single_flight_busy", "slot_id": resolved_slot}
