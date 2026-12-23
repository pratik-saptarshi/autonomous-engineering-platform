"""Stage 0 fleet-wide repo & open-PR census, ETag caching, and independent total reconciliation."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from .canonical import (
    EVIDENCE_SCHEMA_VERSION,
    RELEASE_ID,
    atomic_write_json,
    canonical_json,
    chicago_hour_slot,
    parse_utc_hour_slot,
    parse_utc_iso,
    population_digest,
    resolve_utc_hour_slot,
    scope_digest,
    utc_hour_slot,
    utc_now_iso,
)
from .github_client import ETagCache, GitHubClient
from .storage import (
    NON_ADMISSIBLE_STATES,
    JobSingleFlightLock,
    Ledger,
    PRLockBusyError,
    StateIndex,
    StateValidationError,
    StaleFencingTokenError,
    default_pr_record,
    pr_key,
)

DEEP_LOOP_REPOS = frozenset(
    {
        "Cognilogical/NeuroStrata",
        "pratik-saptarshi/NeuroStrata",
    }
)


def enumerate_admin_repos(
    client: GitHubClient,
    etag_cache: ETagCache,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Enumerate owned and admin-not-owned repositories (R-04) via ghg paginated REST."""
    res = client.rest_paginated_etag(
        etag_cache,
        cache_scope="user:repos",
        endpoint_base="user/repos?affiliation=owner,collaborator,organization_member",
        per_page=100,
    )
    if not res.complete:
        raise RuntimeError(f"failed to enumerate repositories: {res.error}")

    admin_repos: list[dict[str, Any]] = []
    excluded_non_admin: list[dict[str, Any]] = []
    visible_by_owner: dict[str, list[bool]] = {}
    owner_types: dict[str, str] = {}

    for raw in res.items:
        full_name = raw["full_name"]
        owner_obj = raw.get("owner") or {}
        owner_login = owner_obj.get("login") or full_name.split("/", 1)[0]
        owner_type = owner_obj.get("type") or "User"
        owner_types[owner_login] = owner_type
        perms = raw.get("permissions") or {}
        is_admin = bool(perms.get("admin"))
        visible_by_owner.setdefault(owner_login, []).append(is_admin)

        if not is_admin:
            excluded_non_admin.append(
                {"full_name": full_name, "permissions": perms}
            )
            continue

        in_deep_loop = full_name in DEEP_LOOP_REPOS
        admin_repos.append(
            {
                "full_name": full_name,
                "owner": owner_login,
                "owner_type": owner_type,
                "name": raw.get("name") or full_name.split("/", 1)[1],
                "default_branch": raw.get("default_branch") or "main",
                "private": bool(raw.get("private", False)),
                "archived": bool(raw.get("archived", False)),
                "fork": bool(raw.get("fork", False)),
                "allow_auto_merge": bool(raw.get("allow_auto_merge", False)),
                "html_url": raw.get("html_url") or f"https://github.com/{full_name}",
                "scope_tier": "deep_loop" if in_deep_loop else "tracker_only",
                "coverage_status": (
                    "deep_loop" if in_deep_loop else "mechanical only, unreviewed"
                ),
                "open_pr_count": 0,
            }
        )

    admin_repos.sort(key=lambda r: r["full_name"].lower())
    owners_fully_admin = sorted(
        owner for owner, flags in visible_by_owner.items() if all(flags)
    )
    meta = {
        "total_visible": len(res.items),
        "admin_count": len(admin_repos),
        "excluded_non_admin": excluded_non_admin,
        "owners_fully_admin": owners_fully_admin,
        "owner_types": owner_types,
        "pages_verified": res.pages_verified,
        "cache_hits_304": res.cache_hits_304,
        "cache_misses_200": res.cache_misses_200,
    }
    return admin_repos, meta


def _has_head_sha(pr_obj: dict[str, Any]) -> bool:
    """A REST item carries a usable head only when head.sha is a non-empty string."""
    head = pr_obj.get("head")
    sha = head.get("sha") if isinstance(head, dict) else None
    return isinstance(sha, str) and bool(sha.strip())


def _pr_record_from_api(
    repo_info: dict[str, Any],
    pr_obj: dict[str, Any],
    existing: dict[str, Any] | None,
) -> dict[str, Any]:
    repo = repo_info["full_name"]
    pr_num = int(pr_obj["number"])
    head_sha = (pr_obj.get("head") or {}).get("sha") or ""
    base_ref = (pr_obj.get("base") or {}).get("ref") or repo_info.get("default_branch", "main")
    auto_merge_obj = pr_obj.get("auto_merge")
    auto_merge_armed = auto_merge_obj is not None
    auto_merge_method = (
        auto_merge_obj.get("merge_method") if isinstance(auto_merge_obj, dict) else None
    )
    author = (pr_obj.get("user") or {}).get("login") or ""
    coverage_tier = repo_info["coverage_status"]

    if existing is None:
        return default_pr_record(
            repo=repo,
            pr_number=pr_num,
            head_sha=head_sha,
            title=pr_obj.get("title") or "",
            url=pr_obj.get("html_url") or "",
            author=author,
            base_ref=base_ref,
            draft=bool(pr_obj.get("draft", False)),
            created_at=pr_obj.get("created_at") or "",
            updated_at=pr_obj.get("updated_at") or "",
            coverage_tier=coverage_tier,
            auto_merge_armed=auto_merge_armed,
            auto_merge_method=auto_merge_method,
        )

    rec = dict(existing)
    old_head = rec.get("head_sha")
    old_base_ref = rec.get("base_ref")
    rec.update(
        {
            "repo": repo,
            "pr_number": pr_num,
            "title": pr_obj.get("title") or rec.get("title", ""),
            "url": pr_obj.get("html_url") or rec.get("url", ""),
            "author": author or rec.get("author", ""),
            "state": "open",
            "head_sha": head_sha,
            "base_ref": base_ref,
            "draft": bool(pr_obj.get("draft", False)),
            "created_at": pr_obj.get("created_at") or rec.get("created_at", ""),
            "updated_at": pr_obj.get("updated_at") or rec.get("updated_at", ""),
            "coverage_tier": coverage_tier,
            "auto_merge_armed": auto_merge_armed,
            "auto_merge_method": auto_merge_method,
            "vanished_at": None,
        }
    )
    # A retarget changes the diff under review exactly like a head change: the old
    # pin, judgment and any lease bound to it no longer describe this PR. A first
    # recorded base_ref (none before) is not a change and invalidates nothing.
    retargeted = bool(old_base_ref) and old_base_ref != base_ref
    if old_head != head_sha or retargeted:
        judged = rec.get("last_judged_pin") is not None or rec.get("verdict") is not None
        rec.update(verdict=None, clean_rounds=0, patch_id=None, base_tree_sha=None)
        if judged and rec["loop_state"] not in NON_ADMISSIBLE_STATES:
            rec["loop_state"] = "STALE"
    return rec


def prune_state_index_to_scope(state_dir: Path, allowed_repos: set[str]) -> list[str]:
    """Remove unchanged idle out-of-scope rows under PR and index locks."""
    return StateIndex(state_dir).prune(allowed_repos)


def _open_in_scope(prs, scope):
    return {key for key, row in prs.items() if row["repo"] in scope
            and row.get("state", "open") == "open" and row.get("vanished_at") is None}


def _checked_hour_slot(hour_slot: str | None, now_utc: str | None = None) -> str:
    """Resolve a UTC hour slot and refuse one beyond the current hour."""
    resolved, slot_dt, current_hour_dt = resolve_utc_hour_slot(hour_slot, now_utc)
    if slot_dt > current_hour_dt:
        raise ValueError(f"future hour_slot {resolved} > {utc_hour_slot(current_hour_dt)}")
    return resolved


def _commit_census(
    index,
    snapshot,
    observations,
    vanished,
    completed_at,
    generation,
    scope,
    *,
    release_id,
    hour_slot_utc,
    scope_sha256,
    population_sha256,
):
    """Merge fresh API fields onto live rows, preserving independent reviewer changes."""
    keys = set(observations).union(vanished)
    with index._locked_index(keys) as data:
        if snapshot.get("census_generation") != data.get("census_generation"):
            raise StateValidationError("superseded census")
        if _open_in_scope(snapshot["prs"], scope) != _open_in_scope(data["prs"], scope):
            raise StateValidationError("open population changed")
        for key in keys:
            before = snapshot["prs"].get(key)
            live = data["prs"].get(key)
            if (before is None) != (live is None):
                raise StateValidationError(f"{key}: concurrent insertion or removal")
            if live is not None:
                shared = ("repo", "pr_number", "head_sha", "patch_id", "base_tree_sha",
                          "fencing_token", "worker_lease", "lease_holder", "lease_holder_pid",
                          "lease_expires_at", "state", "vanished_at", "auto_merge_armed",
                          "auto_merge_method", "updated_at", "title", "base_ref", "draft",
                          "url", "author", "created_at", "coverage_tier")
                if any(before.get(k) != live.get(k) for k in shared):
                    raise StateValidationError(f"{key}: conflicting census update")
            if key in observations:
                repo_info, pr_obj = observations[key]
                row = _pr_record_from_api(repo_info, pr_obj, live)
            else:
                row = dict(live, state="closed_or_vanished", vanished_at=completed_at)
            index._put_census_locked(data, key, row)
        data["census_generation"] = generation
        data["generation_id"] = generation
        data["release_id"] = release_id
        data["schema_version"] = EVIDENCE_SCHEMA_VERSION
        data["hour_slot_utc"] = hour_slot_utc
        data["scope_sha256"] = scope_sha256
        data["population_sha256"] = population_sha256
        index._save_locked(data)
        return {key: data["prs"][key] for key in observations}


def _append_census_history(state_dir: Path, receipt: dict[str, Any]) -> None:
    lock_path = state_dir / "census_history.lock"
    hist_path = state_dir / "census_history.jsonl"
    line = canonical_json(receipt) + "\n"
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


def run_fleet_pr_census(
    client: GitHubClient,
    *,
    repos: list[dict[str, Any]],
    state_dir: Path,
    slot_id: str,
    ledger: Ledger,
    etag_cache: ETagCache | None = None,
    hour_slot: str | None = None,
    now_utc: str | None = None,
    release_id: str = RELEASE_ID,
) -> dict[str, Any]:
    """Run ETag-aware REST open-PR census across all repos in scope and enforce §5.1 vanish rule."""
    resolved_hour = _checked_hour_slot(hour_slot, now_utc)
    with JobSingleFlightLock(state_dir, "census").hold(slot_id=slot_id):
        return _run_census_locked(
            client, repos=repos, state_dir=state_dir, slot_id=slot_id, ledger=ledger,
            etag_cache=etag_cache, hour_slot=resolved_hour, now_utc=now_utc, release_id=release_id,
        )


def _run_census_locked(
    client, *, repos, state_dir, slot_id, ledger, etag_cache=None, hour_slot=None,
    now_utc=None, release_id=RELEASE_ID,
):
    """Caller holds the census job lock through receipt, history and ledger publication."""
    cache = etag_cache or ETagCache(state_dir / "etag_cache.json")
    now_stamp = now_utc or utc_now_iso()
    resolved_hour_slot = hour_slot or utc_hour_slot(parse_utc_iso(now_stamp))
    slot_dt = parse_utc_hour_slot(resolved_hour_slot)
    hour_slot_chicago = chicago_hour_slot(slot_dt)
    state_index = StateIndex(state_dir)
    existing_data = state_index.load()
    existing_prs: dict[str, dict[str, Any]] = existing_data.get("prs") or {}

    started_at = now_stamp
    pages_verified = 0
    cache_hits_304 = 0
    cache_misses_200 = 0
    failed_repos: list[dict[str, Any]] = []
    repos_verified = 0
    observations = {}
    rest_counts_by_repo: dict[str, int] = {}

    for repo_info in repos:
        full_name = repo_info["full_name"]
        res = client.rest_paginated_etag(
            cache,
            cache_scope=f"pulls:{full_name}",
            endpoint_base=f"repos/{full_name}/pulls?state=open",
            per_page=100,
        )
        pages_verified += res.pages_verified
        cache_hits_304 += res.cache_hits_304
        cache_misses_200 += res.cache_misses_200

        if not res.complete:
            failed_repos.append(
                {
                    "repo": full_name,
                    "error": res.error or "incomplete_pagination",
                    "budget_denied": res.budget_denied,
                }
            )
            rest_counts_by_repo[full_name] = -1
            if res.budget_denied:
                # Fail fast on budget denial: mark PARTIAL immediately without burning quota.
                break
            continue

        # A missing/null/empty head.sha is an incomplete enumeration, not a row value:
        # never let it overwrite a known head (or invalidate a worker grant).
        if any(not _has_head_sha(pr_obj) for pr_obj in res.items):
            failed_repos.append(
                {"repo": full_name, "error": "missing_head_sha", "budget_denied": False}
            )
            rest_counts_by_repo[full_name] = -1
            continue

        repos_verified += 1
        rest_counts_by_repo[full_name] = len(res.items)
        repo_info["open_pr_count"] = len(res.items)
        for pr_obj in res.items:
            key = pr_key(full_name, int(pr_obj["number"]))
            observations[key] = (repo_info, pr_obj)

    completed_at = now_utc or utc_now_iso()
    status = "COMPLETE" if not failed_repos and repos_verified == len(repos) else "PARTIAL"

    scope = {r["full_name"] for r in repos}
    scope_list = sorted(scope)
    scope_sha256 = scope_digest(scope_list)
    per_repo_counts = {
        repo_name: int(rest_counts_by_repo.get(repo_name, -1)) for repo_name in scope_list
    }
    vanished_keys = []
    if status == "COMPLETE":
        vanished_keys = sorted(_open_in_scope(existing_prs, scope) - observations.keys())
    open_tuples = (
        sorted(
            {
                (repo_info["full_name"], int(pr_obj["number"]), pr_obj["head"]["sha"])
                for repo_info, pr_obj in observations.values()
            }
        )
        if status == "COMPLETE"
        else []
    )
    population_sha256 = population_digest(open_tuples)
    generation = str(uuid4())
    state_conflict = False
    try:
        open_prs_by_key = _commit_census(
            state_index, existing_data, observations, vanished_keys, completed_at, generation, scope,
            release_id=release_id,
            hour_slot_utc=resolved_hour_slot,
            scope_sha256=scope_sha256,
            population_sha256=population_sha256,
        )
    except (PRLockBusyError, BlockingIOError, StateValidationError, StaleFencingTokenError) as exc:
        status = "PARTIAL"
        state_conflict = True
        open_prs_by_key = {}
        vanished_keys = []
        open_tuples = []
        population_sha256 = population_digest(open_tuples)
        failed_repos.append({"repo": None, "error": f"state_conflict: {exc}"})
    else:
        cache.save()

    manifest = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "release_id": release_id,
        "generation_id": generation,
        "census_generation": generation,
        "hour_slot": resolved_hour_slot,
        "hour_slot_utc": resolved_hour_slot,
        "hour_slot_chicago": hour_slot_chicago,
        "status": status,
        "scope": scope_list,
        "scope_sha256": scope_sha256,
        "open_prs": [[repo, pr, head] for repo, pr, head in open_tuples],
        "per_repo_counts": per_repo_counts,
        "population_sha256": population_sha256,
        "completed_at": completed_at,
    }
    # One file per generation is never rewritten; only the current pointer is replaced.
    manifest_path = state_dir / "manifests" / f"{generation}.json"
    atomic_write_json(manifest_path, manifest)
    if status == "COMPLETE" or state_conflict:
        atomic_write_json(state_dir / "census_manifest.json", manifest)

    receipt = {
        "schema_version": EVIDENCE_SCHEMA_VERSION,
        "release_id": release_id,
        "generation_id": generation,
        "census_generation": generation,
        "slot_id": slot_id,
        "hour_slot": resolved_hour_slot,
        "hour_slot_utc": resolved_hour_slot,
        "hour_slot_chicago": hour_slot_chicago,
        "manifest_path": str(manifest_path),
        "started_at": started_at,
        "completed_at": completed_at,
        "status": status,
        "scope_sha256": scope_sha256,
        "population_sha256": population_sha256,
        "repos_total": len(repos),
        "repos_verified": repos_verified,
        "pages_verified": pages_verified,
        "cache_hits_304": cache_hits_304,
        "cache_misses_200": cache_misses_200,
        "open_pr_count": len(observations),
        "vanished_count": len(vanished_keys),
        "vanished_keys": sorted(vanished_keys),
        "failed_repos": failed_repos,
    }
    atomic_write_json(state_dir / "census_receipt.json", receipt)
    _append_census_history(state_dir, receipt)

    ledger.append(
        slot_id=slot_id,
        job_type="census",
        event_type="CENSUS_COMPLETED" if status == "COMPLETE" else "CENSUS_PARTIAL",
        payload={
            "schema_version": EVIDENCE_SCHEMA_VERSION,
            "release_id": release_id,
            "generation_id": generation,
            "census_generation": generation,
            "hour_slot": resolved_hour_slot,
            "hour_slot_utc": resolved_hour_slot,
            "hour_slot_chicago": hour_slot_chicago,
            "manifest_path": str(manifest_path),
            "scope_sha256": scope_sha256,
            "population_sha256": population_sha256,
            "status": status,
            "repos_total": len(repos),
            "repos_verified": repos_verified,
            "pages_verified": pages_verified,
            "cache_hits_304": cache_hits_304,
            "cache_misses_200": cache_misses_200,
            "open_pr_count": len(observations),
            "vanished_count": len(vanished_keys),
            "failed_repos": failed_repos,
        },
    )
    return {
        "receipt": receipt,
        "rest_counts_by_repo": rest_counts_by_repo,
        "open_prs": list(open_prs_by_key.values()),
    }


def _graphql_open_pr_counts_batch(
    client: GitHubClient,
    repos_batch: list[dict[str, Any]],
) -> dict[str, int]:
    """Query independent open-PR totalCount per repository via aliased GraphQL."""
    selections: list[str] = []
    alias_to_repo: dict[str, str] = {}
    for idx, repo_info in enumerate(repos_batch):
        alias = f"r{idx}"
        owner = json.dumps(repo_info["owner"])
        name = json.dumps(repo_info["name"])
        alias_to_repo[alias] = repo_info["full_name"]
        selections.append(
            f"  {alias}: repository(owner: {owner}, name: {name}) "
            f"{{ pullRequests(states: OPEN) {{ totalCount }} }}"
        )
    query = "query {\n" + "\n".join(selections) + "\n}"
    resp = client.graphql(query)
    data = resp.get("data") or {}
    out: dict[str, int] = {}
    for alias, full_name in alias_to_repo.items():
        node = data.get(alias)
        if not isinstance(node, dict) or not isinstance(node.get("pullRequests"), dict):
            raise RuntimeError(f"missing GraphQL pullRequests totalCount for {full_name}")
        out[full_name] = int(node["pullRequests"]["totalCount"])
    return out


def reconcile_independent_total(
    client: GitHubClient,
    *,
    repos: list[dict[str, Any]],
    rest_counts_by_repo: dict[str, int],
    owners_fully_admin: list[str] | None = None,
    owner_types: dict[str, str] | None = None,
    batch_size: int = 35,
    pruned_scope_active: bool = False,
) -> dict[str, Any]:
    """Verify G-0: per-repo REST PR counts sum cleanly to an independently obtained total."""
    rest_sum = sum(v for v in rest_counts_by_repo.values() if v >= 0)

    # Independent Source A: Batched GraphQL repository.pullRequests(states: OPEN).totalCount
    graphql_counts: dict[str, int] = {}
    for start in range(0, len(repos), batch_size):
        batch = repos[start : start + batch_size]
        graphql_counts.update(_graphql_open_pr_counts_batch(client, batch))

    graphql_total = sum(graphql_counts.values())
    deltas: list[dict[str, Any]] = []
    for repo_info in repos:
        name = repo_info["full_name"]
        rc = rest_counts_by_repo.get(name, -1)
        gc = graphql_counts.get(name, -1)
        if rc != gc:
            deltas.append({"repo": name, "rest_count": rc, "graphql_count": gc})

    # Re-check any single-repo mid-census race once to confirm convergence.
    race_rechecked: list[dict[str, Any]] = []
    if deltas:
        tmp_cache = ETagCache()
        for d in list(deltas):
            name = d["repo"]
            refetch_rest = client.rest_paginated_etag(
                tmp_cache,
                cache_scope=f"recheck:{name}",
                endpoint_base=f"repos/{name}/pulls?state=open",
                per_page=100,
            )
            owner, rname = name.split("/", 1)
            refetch_gql = _graphql_open_pr_counts_batch(
                client, [{"full_name": name, "owner": owner, "name": rname}]
            )[name]
            race_rechecked.append(
                {
                    "repo": name,
                    "rest_rechecked": len(refetch_rest.items) if refetch_rest.complete else -1,
                    "graphql_rechecked": refetch_gql,
                }
            )

    # Independent Source B: GitHub Search API open PR total.
    # When pruned_scope_active is True, query explicit repo:<full_name> chunks so
    # Search covers the exact pruned repository set rather than the full 220-repo owner totals.
    search_by_owner: dict[str, dict[str, Any]] = {}
    search_by_chunk: list[dict[str, Any]] = []
    search_total: int | None = None
    if pruned_scope_active:
        search_sum = 0
        all_ok = True
        repo_names = [r["full_name"] for r in repos]
        for start in range(0, len(repo_names), 5):
            chunk = repo_names[start : start + 5]
            qual = " ".join(f"repo:{rn}" for rn in chunk)
            q = f"is:pr is:open {qual}".replace(" ", "+")
            res = client.rest_get_json(f"search/issues?q={q}&per_page=1")
            incomplete = bool(res.get("incomplete_results", True))
            total = int(res.get("total_count", 0))
            search_by_chunk.append(
                {
                    "repos": chunk,
                    "total_count": total,
                    "incomplete_results": incomplete,
                }
            )
            if incomplete:
                all_ok = False
            search_sum += total
        if all_ok:
            search_total = search_sum
    elif owners_fully_admin:
        search_sum = 0
        all_ok = True
        for owner in owners_fully_admin:
            otype = (owner_types or {}).get(owner, "User")
            qual = f"org:{owner}" if otype == "Organization" else f"user:{owner}"
            q = f"is:pr is:open {qual}".replace(" ", "+")
            res = client.rest_get_json(f"search/issues?q={q}&per_page=1")
            incomplete = bool(res.get("incomplete_results", True))
            total = int(res.get("total_count", 0))
            search_by_owner[owner] = {
                "qualifier": qual,
                "total_count": total,
                "incomplete_results": incomplete,
            }
            if incomplete:
                all_ok = False
            search_sum += total
        if all_ok:
            search_total = search_sum

    exact_match = (len(deltas) == 0) and (rest_sum == graphql_total)
    return {
        "checked_at": utc_now_iso(),
        "rest_per_repo_sum": rest_sum,
        "graphql_independent_total": graphql_total,
        "exact_match": exact_match,
        "per_repo_deltas": deltas,
        "race_rechecked": race_rechecked,
        "search_independent_total": search_total,
        "search_by_owner": search_by_owner,
        "search_by_chunk": search_by_chunk,
    }
