"""Offline unit tests for R-04 20-repo prune and Stage 1 runtime (Plan v2.2)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pr_review_loop import canonical
from pr_review_loop.canonical import chicago_hour_slot
from pr_review_loop.gate_report import build_gate_report
from pr_review_loop.census import (
    prune_state_index_to_scope,
    reconcile_independent_total,
    run_fleet_pr_census,
)
from pr_review_loop.github_client import BudgetDenied, GitHubClient
from pr_review_loop.prune_scope import save_pruned_scope, select_top_recent_repos
from pr_review_loop.stage1 import run_census_job, run_reconcile_job, run_validate_job
from pr_review_loop.storage import (
    JobSingleFlightLock,
    Ledger,
    PostingIntents,
    PRLock,
    StateIndex,
    default_pr_record,
    pr_key,
)
from pr_review_loop.tracker import (
    generate_tracker_artifacts,
    read_xlsx_sheets,
    write_xlsx,
)
import verify_stage1_g1
from verify_ledger import verify_chain
from verify_stage1_g1 import check_g1

# MS-2.2: fixed clocks so no gate result can depend on the wall clock.
CENSUS_NOW = "2026-12-10T04:30:00Z"


def seed_population_artifacts(
    state_dir: Path,
    *,
    repos: list[dict],
    open_prs: list[list],
    hour: str,
    generation: str,
    ledger: Ledger,
    reconcile_receipt: dict | None = None,
) -> None:
    """Write a COMPLETE census generation across every artifact verify_stage1_g1 reads.

    Used by fixtures that only care about history/ledger rules but must still satisfy
    the F-02 population contract without asserting anything themselves.
    """
    scope = sorted(repo["full_name"] for repo in repos)
    per_repo = {name: 0 for name in scope}
    for repo, _number, _head in open_prs:
        per_repo[repo] = per_repo.get(repo, 0) + 1
    completed = hour[:-1] + ":05:00Z"
    manifest = {
        "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
        "release_id": canonical.RELEASE_ID,
        "generation_id": generation,
        "census_generation": generation,
        "hour_slot": hour,
        "hour_slot_utc": hour,
        "hour_slot_chicago": chicago_hour_slot(canonical.parse_utc_hour_slot(hour)),
        "status": "COMPLETE",
        "scope": scope,
        "scope_sha256": canonical.scope_digest(scope),
        "open_prs": [list(t) for t in open_prs],
        "per_repo_counts": per_repo,
        "population_sha256": canonical.population_digest(open_prs),
        "completed_at": completed,
    }
    receipts = {
        "census_receipt.json": {
            **{k: manifest[k] for k in ("schema_version", "release_id", "generation_id",
                                        "census_generation", "hour_slot", "hour_slot_utc",
                                        "hour_slot_chicago", "status", "scope_sha256",
                                        "population_sha256", "completed_at")},
            "slot_id": f"census-{hour}",
            "started_at": completed,
            "repos_total": len(scope),
            "repos_verified": len(scope),
            "open_pr_count": len(open_prs),
            "vanished_count": 0,
            "vanished_keys": [],
            "failed_repos": [],
        },
        "validate_receipt.json": {
            **{k: manifest[k] for k in ("schema_version", "release_id", "generation_id",
                                        "census_generation", "hour_slot", "hour_slot_utc",
                                        "hour_slot_chicago", "scope_sha256",
                                        "population_sha256")},
            "slot_id": f"validate-{hour}",
            "checked_at": completed,
            "status": "COMPLETE",
            "reason": None,
            "evidence_eligible": True,
            "unknown_evidence": {},
            "checked_prs": [list(t) for t in open_prs],
            "checked_population_sha256": canonical.population_digest(open_prs),
            "open_prs_checked": len(open_prs),
            "conflicts_count": 0,
            "failing_ci_count": 0,
            "tripwire_flagged_count": 0,
            "newly_flagged": [],
            "cleared_flags": [],
            "disagreements": [],
        },
    }
    (state_dir / "census_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (state_dir / "manifests").mkdir(parents=True, exist_ok=True)
    (state_dir / "manifests" / f"{generation}.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    for name, doc in receipts.items():
        (state_dir / name).write_text(json.dumps(doc), encoding="utf-8")
    (state_dir / "pruned_repos.json").write_text(
        json.dumps(
            {
                "version": 1,
                "pruned_at": completed,
                "metadata": {"limit": 20, "kept_count": len(scope)},
                "repos": repos,
            }
        ),
        encoding="utf-8",
    )

    # state_index.json keeps its rows; only the generation metadata is ours to stamp.
    index = StateIndex(state_dir)
    data = index.load()
    data.update(
        {
            "generation_id": generation,
            "census_generation": generation,
            "scope_sha256": manifest["scope_sha256"],
            "population_sha256": manifest["population_sha256"],
        }
    )
    index.path.write_text(json.dumps(data), encoding="utf-8")

    # The tracker is regenerated last so it reflects this population.
    witness = ledger.write_witness(state_dir / "witness_head.json")
    census_receipt = json.loads((state_dir / "census_receipt.json").read_text(encoding="utf-8"))
    validate_receipt = json.loads(
        (state_dir / "validate_receipt.json").read_text(encoding="utf-8")
    )
    if reconcile_receipt is None:
        reconcile_receipt = {
            "slot_id": f"reconcile-{hour}",
            "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
            "hour_slot": hour,
            "hour_slot_utc": hour,
            "ok": True,
            "generation_id": generation,
            "census_generation": generation,
            "scope_sha256": manifest["scope_sha256"],
            "population_sha256": manifest["population_sha256"],
            "checked_at": completed,
            "discrepancies": [],
            "discrepancies_count": 0,
        }
    generate_tracker_artifacts(
        state_dir=state_dir,
        repos=repos,
        prs_map=data.get("prs") or {},
        gate_inventory={"repos": {}},
        census_receipt=census_receipt,
        reconciliation={"rest_per_repo_sum": len(open_prs), "exact_match": True},
        witness=witness,
        validate_receipt=validate_receipt,
        reconcile_receipt=reconcile_receipt,
    )


def _g1_history_rows(
    hour: str,
    *,
    generation: str,
    scope_sha: str,
    population_sha: str,
    repos_total: int,
    census_status: str = "COMPLETE",
) -> tuple[dict, dict, dict]:
    """One internally consistent hour of census/validate/reconcile evidence."""
    census = {
        "slot_id": f"census-{hour}",
        "hour_slot": hour,
        "hour_slot_utc": hour,
        "schema_version": 2,
        "status": census_status,
        "generation_id": generation,
        "census_generation": generation,
        "scope_sha256": scope_sha,
        "population_sha256": population_sha,
        "repos_total": repos_total,
        "repos_verified": repos_total,
        "completed_at": hour[:-1] + ":05:00Z",
        "vanished_count": 0,
        "vanished_keys": [],
    }
    validate = {
        "slot_id": f"validate-{hour}",
        "hour_slot": hour,
        "hour_slot_utc": hour,
        "schema_version": 2,
        "status": "COMPLETE",
        "generation_id": generation,
        "census_generation": generation,
        "census_hour_slot_utc": hour,
        "scope_sha256": scope_sha,
        "population_sha256": population_sha,
        "checked_population_sha256": population_sha,
        "evidence_eligible": True,
        "unknown_evidence": {},
        "reason": None,
        "checked_at": hour[:-1] + ":12:00Z",
    }
    reconcile = {
        "slot_id": f"reconcile-{hour}",
        "hour_slot": hour,
        "hour_slot_utc": hour,
        "schema_version": 2,
        "ok": True,
        "generation_id": generation,
        "census_generation": generation,
        "scope_sha256": scope_sha,
        "population_sha256": population_sha,
        "discrepancies": [],
        "discrepancies_count": 0,
        "checked_at": hour[:-1] + ":22:00Z",
    }
    return census, validate, reconcile


def write_g1_history(
    state_dir: Path,
    hours: list[str],
    *,
    generation: str,
    scope_sha: str,
    population_sha: str,
    repos_total: int,
    partial_hours: tuple[str, ...] = (),
) -> None:
    """Write matching census/validate/reconcile histories for the given UTC hours."""
    census: list[dict] = []
    validate: list[dict] = []
    reconcile: list[dict] = []
    for hour in hours:
        c_row, v_row, r_row = _g1_history_rows(
            hour,
            generation=generation,
            scope_sha=scope_sha,
            population_sha=population_sha,
            repos_total=repos_total,
            census_status="PARTIAL" if hour in partial_hours else "COMPLETE",
        )
        census.append(c_row)
        validate.append(v_row)
        reconcile.append(r_row)
    for name, rows in (
        ("census_history.jsonl", census),
        ("validate_history.jsonl", validate),
        ("reconcile_history.jsonl", reconcile),
    ):
        (state_dir / name).write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
        )


def manifest_binding(state_dir: Path) -> dict:
    """The generation/scope/population triple the seeded census manifest binds."""
    doc = json.loads((state_dir / "census_manifest.json").read_text(encoding="utf-8"))
    return {
        "generation": doc["generation_id"],
        "scope_sha": doc["scope_sha256"],
        "population_sha": doc["population_sha256"],
        "repos_total": len(doc.get("scope") or []),
    }


def _http_200(body: object, *, etag: str = 'W/"t"') -> subprocess.CompletedProcess[str]:
    raw = f"HTTP/2.0 200 OK\nETag: {etag}\n\n{json.dumps(body)}"
    return subprocess.CompletedProcess(args=[], returncode=0, stdout=raw, stderr="")


class PruneAndStage1Tests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.ledger = Ledger(self.state_dir)
        self.ledger.init_genesis("stage0-init")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_prune_top20_filters_fork_sync_preserves_deep_loop_and_cleans_index(self) -> None:
        now_utc = datetime(2026, 12, 10, 5, 0, 0, tzinfo=timezone.utc)
        all_admin: list[dict] = []
        raw_items: dict[str, dict] = {}

        # 25 forks touched TODAY solely by nightly fork-sync push (old updated_at -> should NOT beat active human repos!)
        for i in range(25):
            fn = f"pratik-saptarshi/sync-fork-{i:02d}"
            all_admin.append(
                {
                    "full_name": fn,
                    "owner": "pratik-saptarshi",
                    "name": f"sync-fork-{i:02d}",
                    "fork": True,
                    "scope_tier": "tracker_only",
                    "coverage_status": "mechanical only, unreviewed",
                }
            )
            raw_items[fn] = {
                "full_name": fn,
                "fork": True,
                "pushed_at": "2026-12-10T01:10:00Z",
                "updated_at": "2026-10-01T00:00:00Z",  # >30d ago!
            }

        # 18 owned active repos pushed in last 30 days.
        for i in range(18):
            fn = f"pratik-saptarshi/owned-{i:02d}"
            all_admin.append(
                {
                    "full_name": fn,
                    "owner": "pratik-saptarshi",
                    "name": f"owned-{i:02d}",
                    "fork": False,
                    "scope_tier": "tracker_only",
                    "coverage_status": "mechanical only, unreviewed",
                }
            )
            raw_items[fn] = {
                "full_name": fn,
                "fork": False,
                "pushed_at": f"2026-12-0{(i % 9) + 1}T12:00:00Z",
                "updated_at": "2026-12-01T00:00:00Z",
            }

        # Two required deep-loop repos: one upstream non-fork, one fork with human event.
        all_admin.extend(
            [
                {
                    "full_name": "Cognilogical/NeuroStrata",
                    "owner": "Cognilogical",
                    "name": "NeuroStrata",
                    "fork": False,
                    "scope_tier": "deep_loop",
                    "coverage_status": "deep_loop",
                },
                {
                    "full_name": "pratik-saptarshi/NeuroStrata",
                    "owner": "pratik-saptarshi",
                    "name": "NeuroStrata",
                    "fork": True,
                    "scope_tier": "deep_loop",
                    "coverage_status": "deep_loop",
                },
                # Plus a recent human-updated fork and a stale (>30d) fork
                {
                    "full_name": "pratik-saptarshi/usage-lens",
                    "owner": "pratik-saptarshi",
                    "name": "usage-lens",
                    "fork": True,
                    "scope_tier": "tracker_only",
                    "coverage_status": "mechanical only, unreviewed",
                },
            ]
        )
        raw_items["Cognilogical/NeuroStrata"] = {
            "full_name": "Cognilogical/NeuroStrata",
            "fork": False,
            "pushed_at": "2026-12-10T04:30:00Z",
            "updated_at": "2026-12-03T00:00:00Z",
        }
        raw_items["pratik-saptarshi/NeuroStrata"] = {
            "full_name": "pratik-saptarshi/NeuroStrata",
            "fork": True,
            "pushed_at": "2026-12-09T19:00:00Z",
            "updated_at": "2026-11-15T00:00:00Z",
        }
        raw_items["pratik-saptarshi/usage-lens"] = {
            "full_name": "pratik-saptarshi/usage-lens",
            "fork": True,
            "pushed_at": "2026-12-09T23:52:00Z",
            "updated_at": "2026-12-10T04:06:00Z",
        }

        selected, meta = select_top_recent_repos(
            all_admin,
            raw_items,
            days=30,
            limit=20,
            human_event_ts={"pratik-saptarshi/NeuroStrata": "2026-12-10T01:46:38Z"},
            now_utc=now_utc,
        )
        names = {r["full_name"] for r in selected}
        self.assertEqual(len(selected), 20)
        self.assertEqual(meta["kept_count"], 20)
        self.assertIn("Cognilogical/NeuroStrata", names)
        self.assertIn("pratik-saptarshi/NeuroStrata", names)
        self.assertIn("pratik-saptarshi/usage-lens", names)
        # Automated fork-sync-only forks must NOT crowd out active repos.
        self.assertFalse(any(n.startswith("pratik-saptarshi/sync-fork-") for n in names))

        # Save pruned scope & verify StateIndex pruning cleans out dropped repo PRs.
        save_pruned_scope(
            self.state_dir,
            selected_repos=selected,
            metadata=meta,
            ledger=self.ledger,
            slot_id="prune-test",
        )
        si = StateIndex(self.state_dir)
        si.upsert_pr(
            pr_key("Cognilogical/NeuroStrata", 539),
            default_pr_record(repo="Cognilogical/NeuroStrata", pr_number=539, head_sha="h1"),
        )
        si.upsert_pr(
            pr_key("pratik-saptarshi/sync-fork-00", 1),
            default_pr_record(repo="pratik-saptarshi/sync-fork-00", pr_number=1, head_sha="h2"),
        )
        removed = prune_state_index_to_scope(self.state_dir, names)
        self.assertEqual(removed, ["pratik-saptarshi/sync-fork-00#1"])
        self.assertIsNotNone(si.get_pr("Cognilogical/NeuroStrata#539"))
        self.assertIsNone(si.get_pr("pratik-saptarshi/sync-fork-00#1"))

    def test_pruned_reconcile_search_chunks_and_single_flight_skip(self) -> None:
        repos = [
            {
                "full_name": "Cognilogical/NeuroStrata",
                "owner": "Cognilogical",
                "name": "NeuroStrata",
                "scope_tier": "deep_loop",
                "coverage_status": "deep_loop",
            },
            {
                "full_name": "pratik-saptarshi/rocinante",
                "owner": "pratik-saptarshi",
                "name": "rocinante",
                "scope_tier": "tracker_only",
                "coverage_status": "mechanical only, unreviewed",
            },
        ]

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            endpoint = cmd[-1]
            if len(cmd) > 4 and cmd[4] == "graphql":
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=0,
                    stdout=json.dumps(
                        {
                            "data": {
                                "r0": {"pullRequests": {"totalCount": 1}},
                                "r1": {"pullRequests": {"totalCount": 2}},
                            }
                        }
                    ),
                    stderr="",
                )
            if endpoint.startswith("search/issues"):
                self.assertIn("repo:Cognilogical/NeuroStrata", endpoint)
                self.assertIn("repo:pratik-saptarshi/rocinante", endpoint)
                return _http_200({"total_count": 3, "incomplete_results": False, "items": []})
            raise AssertionError(f"unexpected cmd: {cmd}")

        client = GitHubClient(runner=runner)
        recon = reconcile_independent_total(
            client,
            repos=repos,
            rest_counts_by_repo={"Cognilogical/NeuroStrata": 1, "pratik-saptarshi/rocinante": 2},
            pruned_scope_active=True,
        )
        self.assertTrue(recon["exact_match"])
        self.assertEqual(recon["search_independent_total"], 3)
        self.assertEqual(len(recon["search_by_chunk"]), 1)

        # Single-flight lock: hold census lock in child subprocess -> run_census_job skips & logs JOB_OVERLAP_SKIPPED.
        ready_file = Path(self._tmp.name) / "census.ready"
        lock_file = JobSingleFlightLock(self.state_dir, "census").lock_path
        holder = (
            "import fcntl, os, sys, time; "
            "from pathlib import Path; "
            "fd = os.open(sys.argv[1], os.O_CREAT | os.O_RDWR, 0o600); "
            "fcntl.flock(fd, fcntl.LOCK_EX); "
            "Path(sys.argv[2]).write_text('1'); "
            "time.sleep(30)"
        )
        proc = subprocess.Popen([sys.executable, "-c", holder, str(lock_file), str(ready_file)])
        try:
            deadline = time.monotonic() + 5.0
            while not ready_file.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(ready_file.exists())

            skip_res = run_census_job(
                client,
                self.state_dir,
                slot_id="census-overlap",
                hour_slot="2026-12-10T05Z",
                repos=repos,
            )
            self.assertTrue(skip_res["skipped"])
            events = [e["event_type"] for e in self.ledger.read_all()]
            self.assertIn("JOB_OVERLAP_SKIPPED", events)

            # While census lock is held, validate must also hit WAITING_ON_CENSUS barrier!
            wait_res = run_validate_job(
                client,
                self.state_dir,
                slot_id="val-barrier",
                hour_slot="2026-12-10T05Z",
            )
            self.assertEqual(wait_res["status"], "WAITING_ON_CENSUS")
            self.assertEqual(wait_res["reason"], "census_in_flight")
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_validate_census_barrier_and_tier1_tripwire_dedup_and_disagreement(self) -> None:
        repos = [
            {
                "full_name": "Cognilogical/NeuroStrata",
                "owner": "Cognilogical",
                "name": "NeuroStrata",
                "scope_tier": "deep_loop",
                "coverage_status": "deep_loop",
            },
            {
                "full_name": "pratik-saptarshi/rocinante",
                "owner": "pratik-saptarshi",
                "name": "rocinante",
                "scope_tier": "tracker_only",
                "coverage_status": "mechanical only, unreviewed",
            },
        ]
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": {}, "repos": repos}), encoding="utf-8"
        )
        (self.state_dir / "stage0_reconciliation.json").write_text(
            json.dumps({"rest_per_repo_sum": 3, "graphql_independent_total": 3, "exact_match": True}),
            encoding="utf-8",
        )
        (self.state_dir / "gate_inventory.json").write_text(json.dumps({"version": 1, "repos": {}}), encoding="utf-8")

        client_no_calls = GitHubClient(runner=lambda cmd, **kw: _http_200([]))
        # Stale/missing census receipt triggers WAITING_ON_CENSUS barrier.
        w1 = run_validate_job(client_no_calls, self.state_dir, hour_slot="2026-12-10T05Z")
        self.assertEqual(w1["status"], "WAITING_ON_CENSUS")
        self.assertEqual(w1["reason"], "missing_census_receipt")

        # Write PARTIAL census receipt -> still blocked by barrier!
        (self.state_dir / "census_receipt.json").write_text(
            json.dumps({"status": "PARTIAL", "hour_slot": "2026-12-10T05Z", "slot_id": "c-1"}),
            encoding="utf-8",
        )
        w2 = run_validate_job(client_no_calls, self.state_dir, hour_slot="2026-12-10T05Z")
        self.assertEqual(w2["status"], "WAITING_ON_CENSUS")
        self.assertEqual(w2["reason"], "census_status_PARTIAL")

        # Complete census receipt for current hour + 3 open PRs:
        # PR #101: armed + failing CI + unresolved thread -> TRIPWIRE_FLAGGED
        # PR #102: armed + green + 0 unresolved -> NOT flagged (dispositioned exception)
        # PR #103: GraphQL says armed (with failing CI), REST disagrees twice (off) -> TRIPWIRE_SOURCE_DISAGREEMENT + flagged conservatively
        si = StateIndex(self.state_dir)
        si.upsert_pr(
            pr_key("pratik-saptarshi/rocinante", 101),
            default_pr_record(
                repo="pratik-saptarshi/rocinante",
                pr_number=101,
                head_sha="h101",
                created_at="2026-12-01T00:00:00Z",
                updated_at="2026-12-09T20:00:00Z",
                auto_merge_armed=True,
                auto_merge_method="squash",
            ),
        )
        si.upsert_pr(
            pr_key("pratik-saptarshi/rocinante", 102),
            default_pr_record(
                repo="pratik-saptarshi/rocinante",
                pr_number=102,
                head_sha="h102",
                created_at="2026-12-08T00:00:00Z",
                updated_at="2026-12-09T21:00:00Z",
                auto_merge_armed=True,
                auto_merge_method="squash",
            ),
        )
        si.upsert_pr(
            pr_key("Cognilogical/NeuroStrata", 103),
            default_pr_record(
                repo="Cognilogical/NeuroStrata",
                pr_number=103,
                head_sha="h103",
                coverage_tier="deep_loop",
                created_at="2026-12-05T00:00:00Z",
                updated_at="2026-12-09T22:00:00Z",
                auto_merge_armed=False,
            ),
        )
        data = si.load()
        data["census_generation"] = "g1"
        data["generation_id"] = "g1"
        si.path.write_text(json.dumps(data), encoding="utf-8")
        scope = ["Cognilogical/NeuroStrata", "pratik-saptarshi/rocinante"]
        open_prs = [
            ["Cognilogical/NeuroStrata", 103, "h103"],
            ["pratik-saptarshi/rocinante", 101, "h101"],
            ["pratik-saptarshi/rocinante", 102, "h102"],
        ]
        binding = {
            "schema_version": 2,
            "release_id": "v2.3-m2",
            "generation_id": "g1",
            "census_generation": "g1",
            "hour_slot": "2026-12-10T05Z",
            "hour_slot_utc": "2026-12-10T05Z",
            "hour_slot_chicago": "2026-12-09T23",
            "scope_sha256": canonical.scope_digest(scope),
            "population_sha256": canonical.population_digest(open_prs),
            "completed_at": "2026-12-10T05:00:00Z",
        }
        (self.state_dir / "census_receipt.json").write_text(
            json.dumps(dict(binding, status="COMPLETE", slot_id="c-1", open_pr_count=3)),
            encoding="utf-8",
        )
        manifest = dict(binding, status="COMPLETE", scope=scope, open_prs=open_prs,
                        per_repo_counts={scope[0]: 1, scope[1]: 2})
        (self.state_dir / "manifests").mkdir(parents=True, exist_ok=True)
        (self.state_dir / "manifests" / "g1.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.state_dir / "census_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

        def val_runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            if len(cmd) > 4 and cmd[4] == "graphql":
                q = cmd[-1]
                nodes = {}
                if "101" in q and "102" in q:
                    nodes = {
                        "p0": {
                            "pullRequest": {
                                "headRefOid": "h103",
                                "mergeable": "CONFLICTING",
                                "mergeStateStatus": "DIRTY",
                                "isDraft": False,
                                "createdAt": "2026-12-05T00:00:00Z",
                                "updatedAt": "2026-12-09T22:00:00Z",
                                "autoMergeRequest": {
                                    "mergeMethod": "SQUASH",
                                    "enabledAt": "2026-12-09T18:00:00Z",
                                    "enabledBy": {"login": "alice"},
                                },
                                "reviewThreads": {"totalCount": 0, "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []},
                                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "ERROR"}}}]},
                            }
                        },
                        "p1": {
                            "pullRequest": {
                                "headRefOid": "h101",
                                "mergeable": "MERGEABLE",
                                "mergeStateStatus": "UNSTABLE",
                                "isDraft": False,
                                "createdAt": "2026-12-01T00:00:00Z",
                                "updatedAt": "2026-12-09T20:00:00Z",
                                "autoMergeRequest": {
                                    "mergeMethod": "SQUASH",
                                    "enabledAt": "2026-12-09T19:00:00Z",
                                    "enabledBy": {"login": "bob"},
                                },
                                "reviewThreads": {"totalCount": 1, "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [{"id": "T101", "isResolved": False}]},
                                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "FAILURE"}}}]},
                            }
                        },
                        "p2": {
                            "pullRequest": {
                                "headRefOid": "h102",
                                "mergeable": "MERGEABLE",
                                "mergeStateStatus": "CLEAN",
                                "isDraft": False,
                                "createdAt": "2026-12-08T00:00:00Z",
                                "updatedAt": "2026-12-09T21:00:00Z",
                                "autoMergeRequest": {
                                    "mergeMethod": "SQUASH",
                                    "enabledAt": "2026-12-09T20:00:00Z",
                                    "enabledBy": {"login": "bob"},
                                },
                                "reviewThreads": {"totalCount": 1, "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [{"id": "T102", "isResolved": True}]},
                                "commits": {"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
                            }
                        },
                    }
                else:
                    # Single-PR re-read for #103 disagreement
                    nodes = {
                        "p0": {
                            "pullRequest": {
                                "headRefOid": "h103",
                                "autoMergeRequest": {
                                    "mergeMethod": "SQUASH",
                                    "enabledAt": "2026-12-09T18:00:00Z",
                                    "enabledBy": {"login": "alice"},
                                },
                            }
                        }
                    }
                return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=json.dumps({"data": nodes}), stderr="")

            endpoint = cmd[-1]
            if endpoint == "repos/pratik-saptarshi/rocinante/pulls/101":
                return _http_200({"auto_merge": {"merge_method": "squash"}})
            if endpoint == "repos/pratik-saptarshi/rocinante/pulls/102":
                return _http_200({"auto_merge": {"merge_method": "squash"}})
            if endpoint == "repos/Cognilogical/NeuroStrata/pulls/103":
                return _http_200({"auto_merge": None})
            raise AssertionError(f"unexpected endpoint: {cmd}")

        client = GitHubClient(runner=val_runner)
        res1 = run_validate_job(
            client,
            self.state_dir,
            slot_id="val-1",
            hour_slot="2026-12-10T05Z",
            now_utc="2026-12-10T05:12:00Z",
        )
        # #103's persistent source disagreement leaves its auto-merge evidence UNKNOWN.
        self.assertEqual(res1["status"], "PARTIAL")
        self.assertEqual(res1["unknown_evidence"], {"Cognilogical/NeuroStrata#103": ["auto_merge"]})
        self.assertEqual(res1["tripwire_flagged_count"], 2)
        self.assertEqual(len(res1["newly_flagged"]), 2)
        self.assertEqual(len(res1["disagreements"]), 1)
        self.assertEqual(res1["conflicts_count"], 1)
        self.assertEqual(res1["failing_ci_count"], 2)

        row101 = si.get_pr("pratik-saptarshi/rocinante#101")
        row102 = si.get_pr("pratik-saptarshi/rocinante#102")
        row103 = si.get_pr("Cognilogical/NeuroStrata#103")
        self.assertTrue(row101["tripwire_flagged"])
        self.assertEqual(row101["tripwire_arming_count"], 1)
        self.assertEqual(row101["queue_priority"], 2)
        self.assertFalse(row102["tripwire_flagged"])
        self.assertTrue(row103["has_conflict"])
        self.assertTrue(row103["tripwire_flagged"])

        # Re-running validate in same/unchanged state must NOT re-emit TRIPWIRE_FLAGGED!
        res2 = run_validate_job(
            client,
            self.state_dir,
            slot_id="val-2",
            hour_slot="2026-12-10T05Z",
            now_utc="2026-12-10T06:12:00Z",
        )
        self.assertEqual(res2["tripwire_flagged_count"], 2)
        self.assertEqual(res2["newly_flagged"], [])
        flagged_events = [e for e in self.ledger.read_all() if e["event_type"] == "TRIPWIRE_FLAGGED"]
        self.assertEqual(len(flagged_events), 2)

        # Tracker .xlsx reflects Stage 1 columns cleanly.
        sheets = read_xlsx_sheets(self.state_dir / "standing-pr-review-tracker.xlsx")
        headers = sheets["Open PRs"][0]
        self.assertIn("CI Status", headers)
        self.assertIn("Tripwire", headers)

    def test_reconcile_verification_discrepancy_and_g1_streak_rules(self) -> None:
        repos = [
            {
                "full_name": "Cognilogical/NeuroStrata",
                "owner": "Cognilogical",
                "name": "NeuroStrata",
                "scope_tier": "deep_loop",
                "coverage_status": "deep_loop",
            }
        ]
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": {}, "repos": repos}), encoding="utf-8"
        )
        si = StateIndex(self.state_dir)
        si.upsert_pr(
            pr_key("Cognilogical/NeuroStrata", 539),
            default_pr_record(
                repo="Cognilogical/NeuroStrata",
                pr_number=539,
                head_sha="deadbeef",
                coverage_tier="deep_loop",
            ),
        )
        # Seed a confirmed posting intent whose marker is MISSING on GitHub -> reconcile must flag discrepancy.
        intents = PostingIntents(self.state_dir)
        intents.record(
            "confirm",
            slot_id="pub-1",
            repo="Cognilogical/NeuroStrata",
            pr_number=539,
            head_sha="deadbeef",
            finding_id="F-539-deadbeef-1",
        )

        # Write initial tracker + witness cleanly.
        witness0 = self.ledger.write_witness()
        generate_tracker_artifacts(
            state_dir=self.state_dir,
            repos=repos,
            prs_map=si.load()["prs"],
            gate_inventory={"repos": {}},
            census_receipt={"status": "COMPLETE", "hour_slot": "2026-12-09T23Z", "slot_id": "c-0"},
            reconciliation={"rest_per_repo_sum": 1, "graphql_independent_total": 1, "exact_match": True},
            witness=witness0,
        )
        # F-02: populate every artifact the fixed verifier now requires for its census hour.
        seed_population_artifacts(
            self.state_dir,
            repos=repos,
            open_prs=[["Cognilogical/NeuroStrata", 539, "deadbeef"]],
            hour="2026-12-09T23Z",
            generation="g-g1-fixture",
            ledger=self.ledger,
        )

        def rec_runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            return _http_200([{"body": "unrelated comment without finding marker"}])

        client = GitHubClient(runner=rec_runner)
        rec_res = run_reconcile_job(client, self.state_dir, slot_id="rec-1", hour_slot="2026-12-09T23Z")
        self.assertTrue(rec_res["ok"])
        self.assertEqual(len(rec_res["discrepancies"]), 1)
        self.assertEqual(rec_res["discrepancies"][0]["kind"], "confirmed_missing_on_github")
        self.assertTrue(verify_chain(self.ledger.ledger_path, witness=self.ledger.head())["ok"])

        # G-1 window rules on genuine 7-slot due-window evidence (due hour 23Z at 23:35Z).
        now = "2026-12-09T23:35:00Z"
        binding = manifest_binding(self.state_dir)
        window = [f"2026-12-09T{h:02d}Z" for h in range(17, 24)]

        # 3 trailing hours -> IN_PROGRESS (3/7).
        write_g1_history(self.state_dir, window[-3:], **binding)
        g1_3 = check_g1(self.state_dir, now_utc=now)
        self.assertEqual(g1_3["status"], "IN_PROGRESS")
        self.assertEqual(g1_3["checks"]["consecutive_complete_hours"], 3)

        # PARTIAL in the middle breaks the streak: only 21Z..23Z remain.
        write_g1_history(self.state_dir, window, partial_hours=(window[3],), **binding)
        g1_break = check_g1(self.state_dir, now_utc=now)
        self.assertFalse(g1_break["ok"])
        self.assertEqual(g1_break["checks"]["consecutive_complete_hours"], 3)

        # 7 contiguous COMPLETE hourly slots -> G-1 PASS.
        write_g1_history(self.state_dir, window, **binding)
        g1_pass = check_g1(self.state_dir, now_utc=now)
        self.assertTrue(g1_pass["ok"], g1_pass)
        self.assertEqual(g1_pass["status"], "PASS")
        self.assertEqual(g1_pass["checks"]["consecutive_complete_hours"], 7)

        # Tamper ledger -> run_reconcile_job must fail loudly without overwriting witness!
        raw_lines = self.ledger.ledger_path.read_text(encoding="utf-8").splitlines()
        bad = json.loads(raw_lines[1])
        bad["payload"]["tampered"] = True
        self.ledger.ledger_path.write_text(
            "\n".join([raw_lines[0], json.dumps(bad), *raw_lines[2:]]) + "\n",
            encoding="utf-8",
        )
        fail_res = run_reconcile_job(client, self.state_dir, slot_id="rec-2", hour_slot="2026-12-10T00Z")
        self.assertFalse(fail_res["ok"])
        self.assertTrue(fail_res["errors"])

    def _seed_posting_intent(self, *, finding_id: str, pr_number: int = 539,
                             head: str = "deadbeef", record_type: str = "confirm") -> str:
        repo = "Cognilogical/NeuroStrata"
        StateIndex(self.state_dir).upsert_pr(
            pr_key(repo, pr_number),
            default_pr_record(repo=repo, pr_number=pr_number, head_sha=head),
        )
        PostingIntents(self.state_dir).record(
            record_type, slot_id="pub-1", repo=repo, pr_number=pr_number,
            head_sha=head, finding_id=finding_id,
        )
        return repo

    def test_reconcile_reads_every_comment_page_before_declaring_missing(self) -> None:
        self._seed_posting_intent(finding_id="F-on-page-two")

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            endpoint = cmd[-1]
            match = re.search(r"[?&]page=(\d+)", endpoint)
            page = int(match.group(1)) if match else 1
            if "/issues/" in endpoint:
                if page == 1:
                    # A full page means more may follow, so page 2 must be read.
                    return _http_200([{"body": "page one has no marker"}] * 100)
                return _http_200([{"body": "page two mentions F-on-page-two"}])
            return _http_200([])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-pages",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["discrepancies"], [])

    def test_reconcile_defers_missing_when_a_comment_page_cannot_be_read(self) -> None:
        self._seed_posting_intent(finding_id="F-unread")

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            endpoint = cmd[-1]
            match = re.search(r"[?&]page=(\d+)", endpoint)
            page = int(match.group(1)) if match else 1
            if "/issues/" in endpoint:
                if page == 1:
                    # A full page means more may follow, so page 2 must be read.
                    return _http_200([{"body": "page one has no marker"}] * 100)
                return subprocess.CompletedProcess(
                    args=cmd, returncode=1,
                    stdout="HTTP/2.0 500 Server Error\n\n{}", stderr="boom",
                )
            return _http_200([])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-unread",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["discrepancies"], [])
        self.assertTrue(
            any(d.get("reason") == "comment_read_incomplete" for d in res["deferred"])
        )

    def test_reconcile_stops_after_budget_denial(self) -> None:
        """A gateway budget denial ends the job: no later GitHub call, no new discrepancy."""
        self._seed_posting_intent(finding_id="F-first", pr_number=539)
        self._seed_posting_intent(finding_id="F-second", pr_number=540)
        calls: list[str] = []

        def denied_runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            endpoint = cmd[-1]
            calls.append(endpoint)
            if "539" in endpoint:
                return subprocess.CompletedProcess(
                    args=cmd, returncode=75, stdout="", stderr="budget exhausted",
                )
            return _http_200([{"body": "no marker"}])

        with self.assertRaises(BudgetDenied):
            run_reconcile_job(
                GitHubClient(runner=denied_runner), self.state_dir, slot_id="rec-budget",
                hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
            )
        self.assertEqual(len(calls), 1, calls)
        self.assertFalse(any("540" in c for c in calls))
        self.assertEqual(
            [e for e in self.ledger.read_all() if e["event_type"] == "RECONCILE_DISCREPANCY"],
            [],
        )
        self.assertFalse((self.state_dir / "reconcile_receipt.json").exists())

        # The single-flight lock was released, so a later run can still proceed.
        def live_runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            return _http_200([{"body": "F-first F-second"}])

        res = run_reconcile_job(
            GitHubClient(runner=live_runner), self.state_dir, slot_id="rec-budget-2",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:42:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["discrepancies"], [])

    def test_reconcile_compares_exact_finding_ids_not_marker_prefixes(self) -> None:
        self._seed_posting_intent(finding_id="F-539-deadbeef-1", pr_number=539)
        self._seed_posting_intent(finding_id="F-540-deadbeef-1", pr_number=540,
                                  record_type="intent")

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            pr = re.search(r"/(?:issues|pulls)/(\d+)/comments", cmd[-1]).group(1)
            return _http_200([{"body": f"<!-- F-{pr}-deadbeef-10 -->"}])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-exact",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        found = {(d["pr"], d["finding_id"]): d["kind"] for d in res["discrepancies"]}
        self.assertEqual(found, {
            (539, "F-539-deadbeef-1"): "confirmed_missing_on_github",
            (540, "F-540-deadbeef-1"): "pending_intent_not_posted",
        })

    def test_reconcile_matches_marker_followed_by_punctuation_or_terminator(self) -> None:
        bodies = {
            539: "<!-- F-539-deadbeef-1 -->",
            540: "F-540-deadbeef-1.",
            541: "F-541-deadbeef-1|note",
        }
        for pr in bodies:
            self._seed_posting_intent(finding_id=f"F-{pr}-deadbeef-1", pr_number=pr)

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            pr = int(re.search(r"/(?:issues|pulls)/(\d+)/comments", cmd[-1]).group(1))
            return _http_200([{"body": bodies[pr]}])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-punct",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["discrepancies"], [])

    def test_reconcile_matches_free_form_finding_ids(self) -> None:
        cases = {
            539: ("F7", "<!-- F7 -->"),
            540: ("stable", "the finding stable was posted"),
            541: ("SEC_1.a", "see SEC_1.a for details"),
        }
        for pr, (finding_id, _body) in cases.items():
            self._seed_posting_intent(finding_id=finding_id, pr_number=pr)

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            pr = int(re.search(r"/(?:issues|pulls)/(\d+)/comments", cmd[-1]).group(1))
            return _http_200([{"body": cases[pr][1]}])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-free-form",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["discrepancies"], [])

    def test_reconcile_free_form_id_not_satisfied_by_longer_id(self) -> None:
        self._seed_posting_intent(finding_id="F7", pr_number=539)
        self._seed_posting_intent(finding_id="F7", pr_number=540)
        bodies = {539: "F70", 540: "XF7"}

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            pr = int(re.search(r"/(?:issues|pulls)/(\d+)/comments", cmd[-1]).group(1))
            return _http_200([{"body": bodies[pr]}])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-free-form-guard",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(
            {(d["pr"], d["finding_id"]): d["kind"] for d in res["discrepancies"]},
            {(539, "F7"): "confirmed_missing_on_github",
             (540, "F7"): "confirmed_missing_on_github"},
        )

    def test_reconcile_free_form_id_matches_before_period_or_terminator(self) -> None:
        cases = {
            539: ("F7", "resolved F7."),
            540: ("stable", "<!-- stable -->"),
            541: ("SEC_1.a", "SEC_1.a)"),
        }
        for pr, (finding_id, _body) in cases.items():
            self._seed_posting_intent(finding_id=finding_id, pr_number=pr)

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            pr = int(re.search(r"/(?:issues|pulls)/(\d+)/comments", cmd[-1]).group(1))
            return _http_200([{"body": cases[pr][1]}])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-free-form-terminator",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["discrepancies"], [])

    def test_reconcile_pending_intent_matched_when_marker_live(self) -> None:
        self._seed_posting_intent(finding_id="F-539-deadbeef-1", record_type="intent")

        def runner(cmd: list[str], *, env: dict[str, str], timeout_seconds: int = 30):
            return _http_200([{"body": "<!-- F-539-deadbeef-1 -->"}])

        res = run_reconcile_job(
            GitHubClient(runner=runner), self.state_dir, slot_id="rec-pending-live",
            hour_slot="2026-12-10T05Z", now_utc="2026-12-10T05:22:00Z",
        )
        self.assertTrue(res["ok"])
        self.assertEqual([d["kind"] for d in res["discrepancies"]],
                         ["pending_intent_already_live"])


class UtcEvidenceBindingTests(unittest.TestCase):
    """MS-2.1 / F-01: UTC hourly keys, future guards and generation/hash binding."""

    repo = "Cognilogical/NeuroStrata"

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.ledger = Ledger(self.state_dir)
        self.ledger.init_genesis("ms21-init")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _repos(self) -> list[dict]:
        return [
            {
                "full_name": self.repo,
                "owner": "Cognilogical",
                "name": "NeuroStrata",
                "scope_tier": "deep_loop",
                "coverage_status": "deep_loop",
            }
        ]

    def _census_client(self, head: str = "h1"):
        class Census:
            def rest_paginated_etag(inner, *args, **kwargs):
                return SimpleNamespace(
                    items=[
                        dict(
                            number=1,
                            head={"sha": head},
                            base={"ref": "main"},
                            title="census",
                            user={"login": "u"},
                            html_url="https://example/1",
                            draft=False,
                            created_at="2026-12-10T00:00:00Z",
                            updated_at="2026-12-10T00:00:00Z",
                            auto_merge=None,
                        )
                    ],
                    complete=True,
                    error=None,
                    budget_denied=False,
                    pages_verified=1,
                    cache_hits_304=0,
                    cache_misses_200=1,
                )

        return Census()

    def _validate_client(self):
        class Validation:
            def graphql(inner, query):
                node = dict(
                    headRefOid="h1",
                    autoMergeRequest=None,
                    mergeable="MERGEABLE",
                    mergeStateStatus="CLEAN",
                    isDraft=False,
                    createdAt="2026-12-10T00:00:00Z",
                    updatedAt="2026-12-10T00:00:00Z",
                    reviewThreads=dict(
                        totalCount=0,
                        nodes=[],
                        pageInfo=dict(hasNextPage=False, endCursor=None),
                    ),
                    commits={"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
                )
                return {"data": {"p0": {"pullRequest": node}}}

        return Validation()

    def _write_receipt(self, **fields) -> dict:
        receipt = {"status": "COMPLETE", "slot_id": "c", "open_pr_count": 0}
        receipt.update(fields)
        (self.state_dir / "census_receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
        return receipt

    def _write_index_generation(self, generation: str) -> None:
        StateIndex(self.state_dir).path.write_text(
            json.dumps({"version": 1, "updated_at": None, "census_generation": generation, "prs": {}}),
            encoding="utf-8",
        )

    def test_utc_dst_spring_forward_and_both_fall_back_hours(self) -> None:
        utc_hour_slot = getattr(canonical, "utc_hour_slot")
        is_utc_hour_slot = getattr(canonical, "is_utc_hour_slot")
        parse_utc_hour_slot = getattr(canonical, "parse_utc_hour_slot")

        # Spring forward: 01:30 CST -> 03:30 CDT stays contiguous in UTC.
        spring_before = datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc)
        spring_after = datetime(2026, 3, 8, 8, 30, tzinfo=timezone.utc)
        self.assertEqual(utc_hour_slot(spring_before), "2026-03-08T07Z")
        self.assertEqual(utc_hour_slot(spring_after), "2026-03-08T08Z")
        self.assertEqual(chicago_hour_slot(spring_before), "2026-03-08T01")
        self.assertEqual(chicago_hour_slot(spring_after), "2026-03-08T03")

        # Fall back: both 01:30 wall hours are distinct UTC keys sharing one Chicago label.
        fall_first = datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc)
        fall_second = datetime(2026, 11, 1, 7, 30, tzinfo=timezone.utc)
        self.assertEqual(utc_hour_slot(fall_first), "2026-11-01T06Z")
        self.assertEqual(utc_hour_slot(fall_second), "2026-11-01T07Z")
        self.assertEqual(chicago_hour_slot(fall_first), "2026-11-01T01")
        self.assertEqual(chicago_hour_slot(fall_second), "2026-11-01T01")

        parsed = parse_utc_hour_slot(utc_hour_slot(fall_first))
        self.assertEqual(
            (parsed.year, parsed.month, parsed.day, parsed.hour, parsed.minute,
             parsed.second, parsed.tzinfo),
            (2026, 11, 1, 6, 0, 0, timezone.utc),
        )
        for value in ("2026-11-01T06Z", "2026-03-08T07Z"):
            self.assertTrue(is_utc_hour_slot(value))
        for bad in (
            "2026-11-01T06",
            "2026-11-01T06+00:00",
            "2026-11-01T06:00Z",
            "2026-13-01T06Z",
            "2026-02-30T06Z",
            "2026-11-01T24Z",
            None,
            5,
        ):
            self.assertFalse(is_utc_hour_slot(bad), bad)
            self.assertIsNone(parse_utc_hour_slot(bad), bad)

        # Producers reject malformed/non-Z explicit slots instead of treating them as UTC.
        with self.assertRaises(ValueError):
            run_validate_job(None, self.state_dir, hour_slot="2026-11-01T06")
        with self.assertRaises(ValueError):
            run_fleet_pr_census(
                None,
                repos=self._repos(),
                state_dir=self.state_dir,
                slot_id="c",
                ledger=self.ledger,
                hour_slot="2026-11-01T06",
            )

    def test_stale_future_and_mismatched_manifest_receipts_rejected(self) -> None:
        future_slot = (datetime.now(timezone.utc) + timedelta(hours=2)).strftime("%Y-%m-%dT%HZ")
        hour = "2026-12-10T08Z"
        now_str = "2026-12-10T08:12:00Z"

        # Census refuses a future hour before mutating any state.
        with self.assertRaisesRegex(ValueError, "future hour_slot"):
            run_fleet_pr_census(
                None,
                repos=self._repos(),
                state_dir=self.state_dir,
                slot_id="c-future",
                ledger=self.ledger,
                hour_slot=future_slot,
            )
        self.assertFalse((self.state_dir / "census_receipt.json").exists())

        # Validate refuses a future hour slot.
        self._write_receipt(hour_slot=hour)
        res = run_validate_job(None, self.state_dir, hour_slot=future_slot, now_utc=now_str)
        self.assertEqual((res["status"], res["reason"]), ("WAITING_ON_CENSUS", "future_hour_slot"))

        # Validate refuses a census receipt stamped in the future.
        self._write_receipt(hour_slot=future_slot, hour_slot_utc=future_slot)
        res = run_validate_job(None, self.state_dir, hour_slot=hour, now_utc=now_str)
        self.assertEqual(
            (res["status"], res["reason"]), ("WAITING_ON_CENSUS", "future_census_receipt")
        )

        # Validate refuses a receipt completed after the current clock.
        self._write_receipt(hour_slot=hour, completed_at="2026-12-10T08:13:00Z")
        res = run_validate_job(None, self.state_dir, hour_slot=hour, now_utc=now_str)
        self.assertEqual(
            (res["status"], res["reason"]), ("WAITING_ON_CENSUS", "future_census_receipt")
        )

        # A prior UTC hour receipt is stale for the current hour.
        self._write_receipt(hour_slot="2026-12-10T07Z", census_generation="g-prior")
        res = run_validate_job(None, self.state_dir, hour_slot=hour, now_utc=now_str)
        self.assertEqual(res["status"], "WAITING_ON_CENSUS")
        self.assertTrue(res["reason"].startswith("stale_census_hour_slot"), res["reason"])

        # A v2 receipt whose manifest is missing is not evidence.
        self._write_index_generation("g-missing")
        self._write_receipt(
            hour_slot=hour,
            hour_slot_utc=hour,
            census_generation="g-missing",
            generation_id="g-missing",
            schema_version=2,
            release_id="v2.3-m2",
            scope_sha256="scope",
            population_sha256="population",
            completed_at="2026-12-10T08:05:00Z",
        )
        res = run_validate_job(None, self.state_dir, hour_slot=hour, now_utc=now_str)
        self.assertEqual(
            (res["status"], res["reason"]), ("WAITING_ON_CENSUS", "missing_census_manifest")
        )

        # A tampered manifest (same generation, different population) is rejected.
        self._write_index_generation("g-tampered")
        self._write_receipt(
            hour_slot=hour,
            hour_slot_utc=hour,
            census_generation="g-tampered",
            generation_id="g-tampered",
            schema_version=2,
            release_id="v2.3-m2",
            scope_sha256="scope",
            population_sha256="population",
            completed_at="2026-12-10T08:05:00Z",
        )
        manifests = self.state_dir / "manifests"
        manifests.mkdir(parents=True, exist_ok=True)
        (manifests / "g-tampered.json").write_text(
            json.dumps(
                {
                    "schema_version": 2,
                    "generation_id": "g-tampered",
                    "hour_slot_utc": hour,
                    "status": "COMPLETE",
                    "scope_sha256": "scope",
                    "population_sha256": "tampered",
                }
            ),
            encoding="utf-8",
        )
        res = run_validate_job(None, self.state_dir, hour_slot=hour, now_utc=now_str)
        self.assertEqual(
            (res["status"], res["reason"]), ("WAITING_ON_CENSUS", "manifest_mismatch")
        )

        # Reconcile refuses a future hour without emitting RECONCILE_COMPLETED.
        res = run_reconcile_job(None, self.state_dir, hour_slot=future_slot)
        self.assertFalse(res["ok"])
        self.assertEqual(res["errors"], [f"future_hour_slot: {future_slot}"])
        self.assertTrue((self.state_dir / "reconcile_receipt.json").exists())
        self.assertNotIn(
            "RECONCILE_COMPLETED", [e["event_type"] for e in self.ledger.read_all()]
        )

    def test_same_hour_replay_replaces_generation_and_binds_hashes(self) -> None:
        repo = self.repo
        hour = "2026-12-10T08Z"
        repos = self._repos()
        census_client = self._census_client()
        validate_client = self._validate_client()

        first = run_fleet_pr_census(
            census_client,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="census-1",
            hour_slot=hour,
            now_utc="2026-12-10T08:12:00Z",
            ledger=self.ledger,
        )["receipt"]
        run_validate_job(
            validate_client,
            self.state_dir,
            slot_id="validate-1",
            hour_slot=hour,
            now_utc="2026-12-10T08:12:00Z",
        )
        run_reconcile_job(
            None, self.state_dir, slot_id="reconcile-1", hour_slot=hour,
            now_utc="2026-12-10T08:22:00Z",
        )

        second = run_fleet_pr_census(
            census_client,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="census-2",
            hour_slot=hour,
            now_utc="2026-12-10T08:42:00Z",
            ledger=self.ledger,
        )["receipt"]
        run_validate_job(
            validate_client,
            self.state_dir,
            slot_id="validate-2",
            hour_slot=hour,
            now_utc="2026-12-10T08:42:00Z",
        )
        run_reconcile_job(
            None, self.state_dir, slot_id="reconcile-2", hour_slot=hour,
            now_utc="2026-12-10T08:52:00Z",
        )

        gen1 = first["generation_id"]
        gen2 = second["generation_id"]
        self.assertNotEqual(gen1, gen2)
        self.assertTrue((self.state_dir / "manifests" / f"{gen1}.json").exists())
        self.assertTrue((self.state_dir / "manifests" / f"{gen2}.json").exists())
        self.assertEqual(
            json.loads((self.state_dir / "manifests" / f"{gen1}.json").read_text())["generation_id"],
            gen1,
        )

        latest_manifest = json.loads((self.state_dir / "census_manifest.json").read_text())
        self.assertEqual(latest_manifest["generation_id"], gen2)

        expected_scope = canonical.scope_digest([repo])
        expected_population = canonical.population_digest([[repo, 1, "h1"]])
        artifacts = {
            "census_receipt": json.loads((self.state_dir / "census_receipt.json").read_text()),
            "census_manifest": latest_manifest,
            "validate_receipt": json.loads((self.state_dir / "validate_receipt.json").read_text()),
            "reconcile_receipt": json.loads((self.state_dir / "reconcile_receipt.json").read_text()),
            "state_index": StateIndex(self.state_dir).load(),
        }
        for name, doc in artifacts.items():
            with self.subTest(artifact=name):
                self.assertEqual(doc["generation_id"], gen2)
                self.assertEqual(doc.get("census_generation"), gen2)
                self.assertEqual(doc["release_id"], canonical.RELEASE_ID)
                self.assertEqual(doc["hour_slot_utc"], hour)
                self.assertEqual(doc["scope_sha256"], expected_scope)
                self.assertEqual(doc["population_sha256"], expected_population)

        snapshot = json.loads((self.state_dir / "tracker_snapshot.json").read_text())
        sheets = read_xlsx_sheets(self.state_dir / "standing-pr-review-tracker.xlsx")
        meta = dict(row[:2] for row in sheets["Ledger & Coverage"] if len(row) >= 2)
        for label, value in (
            ("Evidence Schema Version", canonical.EVIDENCE_SCHEMA_VERSION),
            ("Release ID", canonical.RELEASE_ID),
            ("Generation ID", gen2),
            ("Census Hour Slot (UTC)", hour),
            ("Census Hour Slot (Chicago)", chicago_hour_slot(canonical.parse_utc_hour_slot(hour))),
            ("Scope SHA-256", expected_scope),
            ("Population SHA-256", expected_population),
        ):
            with self.subTest(label=label):
                self.assertEqual(meta[label], value)
                self.assertIn("Ledger Head Seq", meta)
                self.assertIn("Ledger Head Hash", meta)
                self.assertIn("Ledger Head UTC", meta)
        self.assertEqual(snapshot["generation_id"], gen2)
        self.assertEqual(snapshot["release_id"], canonical.RELEASE_ID)
        self.assertEqual(snapshot["hour_slot_utc"], hour)
        self.assertEqual(snapshot["scope_sha256"], expected_scope)
        self.assertEqual(snapshot["population_sha256"], expected_population)

        # P3-Note-4: every event for the hour carries its own generation, not just the latest.
        events: list[tuple[str, dict]] = [
            (event["event_type"], event["payload"]) for event in self.ledger.read_all()
        ]
        for event_type in ("CENSUS_COMPLETED", "VALIDATE_COMPLETED", "RECONCILE_COMPLETED"):
            payloads = [payload for kind, payload in events if kind == event_type]
            with self.subTest(event=event_type):
                self.assertEqual([p["generation_id"] for p in payloads], [gen1, gen2])
                for payload in payloads:
                    self.assertEqual(payload["release_id"], canonical.RELEASE_ID)
                    self.assertEqual(payload["hour_slot_utc"], hour)
                    self.assertEqual(payload["scope_sha256"], expected_scope)
                    self.assertEqual(payload["population_sha256"], expected_population)

    def test_mixed_legacy_and_utc_history_readable_but_legacy_ineligible(self) -> None:
        repos = self._repos()
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": {}, "repos": repos}), encoding="utf-8"
        )
        StateIndex(self.state_dir).path.write_text(
            json.dumps({"version": 1, "updated_at": None, "prs": {}}), encoding="utf-8"
        )
        seed_population_artifacts(
            self.state_dir,
            repos=repos,
            open_prs=[],
            hour="2026-12-10T09Z",
            generation="g-mixed-fixture",
            ledger=self.ledger,
        )
        binding = manifest_binding(self.state_dir)

        legacy_rows = [
            {
                "slot_id": f"legacy-{h}",
                "hour_slot": f"2026-12-09T{h:02d}",
                "schema_version": 1,
                "status": "COMPLETE",
                "vanished_count": 0,
                "vanished_keys": [],
            }
            for h in range(15, 22)
        ]
        utc_hours = ["2026-12-10T08Z", "2026-12-10T09Z"]
        write_g1_history(self.state_dir, utc_hours, **binding)
        census_path = self.state_dir / "census_history.jsonl"
        utc_rows = [
            json.loads(line)
            for line in census_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        census_path.write_text(
            "\n".join(json.dumps(row) for row in [*legacy_rows, *utc_rows]) + "\n",
            encoding="utf-8",
        )

        # Fixed clock 09:35Z -> due hour 09Z; only 08Z and 09Z can satisfy the window.
        report = check_g1(self.state_dir, now_utc="2026-12-10T09:35:00Z")
        self.assertEqual(report["checks"]["legacy_ineligible_entries"], 7)
        self.assertEqual(report["checks"]["consecutive_complete_hours"], 2)
        self.assertEqual(
            report["checks"]["trailing_complete_hours"], ["2026-12-10T08Z", "2026-12-10T09Z"]
        )

    # ---- Review fix round 1 (MS-2.1 P2 findings) ----

    def _write_v2_binding(self, generation: str, hour: str, *, scope, population) -> None:
        """Hand-seed a self-consistent v2 receipt + per-generation manifest + pointer."""
        self._write_receipt(
            hour_slot=hour,
            hour_slot_utc=hour,
            census_generation=generation,
            generation_id=generation,
            schema_version=2,
            release_id="v2.3-m2",
            scope_sha256=scope,
            population_sha256=population,
            completed_at=hour[:-1] + ":05:00Z",
        )
        manifest = {
            "schema_version": 2,
            "release_id": "v2.3-m2",
            "generation_id": generation,
            "census_generation": generation,
            "hour_slot": hour,
            "hour_slot_utc": hour,
            "status": "COMPLETE",
            "scope": [self.repo],
            "open_prs": [],
            "scope_sha256": scope,
            "population_sha256": population,
        }
        manifests = self.state_dir / "manifests"
        manifests.mkdir(parents=True, exist_ok=True)
        (manifests / f"{generation}.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.state_dir / "census_manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )

    def _g1_report_for_history(self, rows: list[dict]) -> dict:
        """Build a valid G-1 state (ledger/workbook/scope) around a synthetic history."""
        repos = self._repos()
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": {}, "repos": repos}), encoding="utf-8"
        )
        StateIndex(self.state_dir).path.write_text(
            json.dumps({"version": 1, "updated_at": None, "prs": {}}), encoding="utf-8"
        )
        # F-02: a COMPLETE generation with an empty, provable population.
        seed_population_artifacts(
            self.state_dir,
            repos=repos,
            open_prs=[],
            hour="2026-12-10T03Z",
            generation="g-history-fixture",
            ledger=self.ledger,
        )
        (self.state_dir / "census_history.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n", encoding="utf-8"
        )
        # A passing reconcile run keeps "7 eligible hours" a genuine PASS at base.
        (self.state_dir / "reconcile_history.jsonl").write_text(
            json.dumps({"slot_id": "rec", "ok": True}) + "\n", encoding="utf-8"
        )
        return check_g1(self.state_dir, now_utc=CENSUS_NOW)

    def test_g1_history_requires_current_schema_version(self) -> None:
        """P2-2: a missing or non-current schema_version is legacy-ineligible, never v2 evidence."""

        def rows(schema_fields: dict) -> list[dict]:
            return [
                {
                    "slot_id": f"c-{h}",
                    "hour_slot": f"2026-12-10T{h:02d}Z",
                    "status": "COMPLETE",
                    "vanished_count": 0,
                    "vanished_keys": [],
                    **schema_fields,
                }
                for h in range(7)
            ]

        for label, fields in (
            ("schema_version_1", {"schema_version": 1}),
            ("schema_version_absent", {}),
            ("schema_version_99", {"schema_version": 99}),
        ):
            with self.subTest(label=label):
                report = self._g1_report_for_history(rows(fields))
                self.assertEqual(report["checks"]["consecutive_complete_hours"], 0)
                self.assertEqual(report["checks"]["legacy_ineligible_entries"], 7)
                self.assertNotEqual(report["status"], "PASS")
                self.assertFalse(report["ok"])

    def test_reconcile_does_not_bind_partial_census(self) -> None:
        """P2-1: a PARTIAL census generation is never RECONCILE_COMPLETED evidence."""
        hour = "2026-12-10T08Z"

        class PartialCensus:
            def rest_paginated_etag(self, *args, **kwargs):
                return SimpleNamespace(
                    items=[], complete=False, error="boom", budget_denied=False,
                    pages_verified=0, cache_hits_304=0, cache_misses_200=0,
                )

        receipt = run_fleet_pr_census(
            PartialCensus(),
            repos=self._repos(),
            state_dir=self.state_dir,
            slot_id="census-partial",
            hour_slot=hour,
            now_utc="2026-12-10T08:07:00Z",
            ledger=self.ledger,
        )["receipt"]
        self.assertEqual(receipt["status"], "PARTIAL")
        partial_generation = receipt["generation_id"]

        result = run_reconcile_job(
            None, self.state_dir, slot_id="reconcile-partial", hour_slot=hour,
            now_utc="2026-12-10T08:22:00Z",
        )
        self.assertTrue(result["ok"])
        self.assertIsNone(result["generation_id"])
        self.assertIsNone(result["census_generation"])
        self.assertEqual(result["census_status"], "PARTIAL")
        self.assertNotIn("scope_sha256", result)
        self.assertNotIn("population_sha256", result)

        docs = [
            json.loads((self.state_dir / "reconcile_receipt.json").read_text()),
            *[
                json.loads(line)
                for line in (self.state_dir / "reconcile_history.jsonl").read_text().splitlines()
                if line
            ],
            *[
                event["payload"]
                for event in self.ledger.read_all()
                if event["event_type"] == "RECONCILE_COMPLETED"
            ],
        ]
        self.assertTrue(docs)
        for doc in docs:
            with self.subTest(doc=doc.get("slot_id")):
                self.assertIsNone(doc.get("generation_id"))
                self.assertIsNone(doc.get("census_generation"))
                self.assertNotIn("population_sha256", doc)
                self.assertNotIn(partial_generation, json.dumps(doc))

    def test_v2_binding_rejects_null_or_non_hex_digests(self) -> None:
        """P2-3: null or non-hex scope/population hashes never satisfy the v2 binding."""
        hour = "2026-12-10T08Z"
        generation = "g-digest"
        self._write_index_generation(generation)
        hex_like = "g" * 64
        for label, scope, population in (
            ("population_null", "a" * 64, None),
            ("scope_null", None, "b" * 64),
            ("non_hex", hex_like, hex_like),
        ):
            with self.subTest(label=label):
                self._write_v2_binding(
                    generation, hour, scope=scope, population=population
                )
                res = run_validate_job(
                    None, self.state_dir, hour_slot=hour, now_utc="2026-12-10T08:12:00Z"
                )
                self.assertEqual(
                    (res["status"], res["reason"]),
                    ("WAITING_ON_CENSUS", "manifest_mismatch"),
                )
                self.assertIsNot(res.get("evidence_eligible"), True)

    def test_checked_population_mismatch_bars_commit(self) -> None:
        """P2-4: a manifest/validate population divergence is a PARTIAL barrier, not a commit."""
        hour = "2026-12-10T08Z"
        generation = "g1"
        self._write_index_generation(generation)
        index = StateIndex(self.state_dir)
        index.upsert_pr(
            pr_key(self.repo, 1),
            default_pr_record(repo=self.repo, pr_number=1, head_sha="h2"),
        )
        self._write_v2_binding(
            generation,
            hour,
            scope=canonical.scope_digest([self.repo]),
            population=canonical.population_digest([[self.repo, 1, "h1"]]),
        )
        tripwire_path = self.state_dir / "tripwire_state.json"
        tripwire_path.write_text(json.dumps({"version": 1, "prs": {}}), encoding="utf-8")
        index_before = index.path.read_bytes()
        tripwire_before = tripwire_path.read_bytes()

        class Validation:
            def graphql(self, query):
                node = dict(
                    headRefOid="h2", autoMergeRequest=None, mergeable="MERGEABLE",
                    mergeStateStatus="CLEAN", isDraft=False,
                    createdAt="2026-12-10T00:00:00Z", updatedAt="2026-12-10T00:00:00Z",
                    reviewThreads=dict(totalCount=0, nodes=[],
                                       pageInfo=dict(hasNextPage=False, endCursor=None)),
                    commits={"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
                )
                return {"data": {"p0": {"pullRequest": node}}}

        res = run_validate_job(
            Validation(), self.state_dir, hour_slot=hour, now_utc="2026-12-10T08:12:00Z"
        )
        self.assertEqual(res["status"], "PARTIAL")
        self.assertEqual(res["reason"], "checked_population_mismatch")
        self.assertFalse(res["evidence_eligible"])
        self.assertNotEqual(res["checked_population_sha256"], res["population_sha256"])
        self.assertEqual(index.path.read_bytes(), index_before)
        self.assertEqual(tripwire_path.read_bytes(), tripwire_before)
        self.assertEqual(
            [e["event_type"] for e in self.ledger.read_all()].count("VALIDATE_PARTIAL"), 1
        )
        partial_event = [
            e for e in self.ledger.read_all() if e["event_type"] == "VALIDATE_PARTIAL"
        ][0]
        self.assertEqual(partial_event["payload"]["population_sha256"], res["population_sha256"])
        self.assertEqual(
            partial_event["payload"]["checked_population_sha256"],
            res["checked_population_sha256"],
        )

    def test_stale_receipt_mutation_capable_paths(self) -> None:
        """P2-5: stale receipts are asserted on both the barrier and the commit path."""
        prior_hour = "2026-12-10T07Z"
        hour = "2026-12-10T08Z"
        generation = "g-prior"
        self._write_index_generation(generation)
        index = StateIndex(self.state_dir)
        index.upsert_pr(
            pr_key(self.repo, 1),
            default_pr_record(repo=self.repo, pr_number=1, head_sha="h1"),
        )
        self._write_v2_binding(
            generation,
            prior_hour,
            scope=canonical.scope_digest([self.repo]),
            population=canonical.population_digest([[self.repo, 1, "h1"]]),
        )
        index_before = index.path.read_bytes()

        class NoCalls:
            def graphql(self, query):
                raise AssertionError("client must not be called for a stale hour")

            def rest_get_optional_json(self, path):
                raise AssertionError("client must not be called for a stale hour")

        stale = run_validate_job(
            NoCalls(), self.state_dir, hour_slot=hour, now_utc="2026-12-10T08:12:00Z"
        )
        self.assertEqual(stale["status"], "WAITING_ON_CENSUS")
        self.assertTrue(stale["reason"].startswith("stale_census_hour_slot:"), stale["reason"])
        self.assertEqual(index.path.read_bytes(), index_before)

        # --allow-stale-hour reaches the mutation-capable commit path: the superseded
        # generation must still bar the commit and leave the newer index intact.
        data = index.load()
        data["census_generation"] = "g-newer"
        data["generation_id"] = "g-newer"
        index.path.write_text(json.dumps(data), encoding="utf-8")

        class Validation:
            def graphql(self, query):
                node = dict(
                    headRefOid="h1", autoMergeRequest=None, mergeable="MERGEABLE",
                    mergeStateStatus="CLEAN", isDraft=False,
                    createdAt="2026-12-10T00:00:00Z", updatedAt="2026-12-10T00:00:00Z",
                    reviewThreads=dict(totalCount=0, nodes=[],
                                       pageInfo=dict(hasNextPage=False, endCursor=None)),
                    commits={"nodes": [{"commit": {"statusCheckRollup": {"state": "SUCCESS"}}}]},
                )
                return {"data": {"p0": {"pullRequest": node}}}

        allowed = run_validate_job(
            Validation(),
            self.state_dir,
            hour_slot=hour,
            require_current_hour=False,
            now_utc="2026-12-10T08:12:00Z",
        )
        self.assertEqual(allowed["status"], "PARTIAL")
        self.assertTrue(allowed["reason"].startswith("state_conflict:"), allowed["reason"])
        self.assertFalse(allowed["evidence_eligible"])
        self.assertEqual(StateIndex(self.state_dir).load()["census_generation"], "g-newer")

    def test_cross_hour_census_receipt_is_recorded_but_not_evidence_eligible(self) -> None:
        """P3-Note-8: --allow-stale-hour records the census hour but cannot claim it eligible."""
        repo = self.repo
        manifest_hour = "2026-12-10T07Z"
        resolved_hour = "2026-12-10T08Z"
        generation = "g-prior"
        scope = [repo]
        scope_sha = canonical.scope_digest(scope)
        pop_sha = canonical.population_digest([])
        manifest = {
            "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
            "release_id": canonical.RELEASE_ID,
            "generation_id": generation,
            "census_generation": generation,
            "hour_slot": manifest_hour,
            "hour_slot_utc": manifest_hour,
            "status": "COMPLETE",
            "scope": scope,
            "scope_sha256": scope_sha,
            "open_prs": [],
            "per_repo_counts": {repo: 0},
            "population_sha256": pop_sha,
            "completed_at": "2026-12-10T07:05:00Z",
        }
        receipt = {
            **manifest,
            "slot_id": f"census-{manifest_hour}",
            "started_at": "2026-12-10T07:05:00Z",
            "repos_total": 1,
            "repos_verified": 1,
            "open_pr_count": 0,
            "vanished_count": 0,
            "vanished_keys": [],
            "failed_repos": [],
        }
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": {}, "repos": self._repos()}), encoding="utf-8"
        )
        StateIndex(self.state_dir).path.write_text(
            json.dumps({"version": 1, "updated_at": None, "prs": {}}), encoding="utf-8"
        )
        index = StateIndex(self.state_dir).load()
        index.update(
            {
                "generation_id": generation,
                "census_generation": generation,
                "scope_sha256": scope_sha,
                "population_sha256": pop_sha,
            }
        )
        StateIndex(self.state_dir).path.write_text(json.dumps(index), encoding="utf-8")
        (self.state_dir / "manifests").mkdir(parents=True, exist_ok=True)
        (self.state_dir / "manifests" / f"{generation}.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        (self.state_dir / "census_manifest.json").write_text(
            json.dumps(manifest), encoding="utf-8"
        )
        (self.state_dir / "census_receipt.json").write_text(
            json.dumps(receipt), encoding="utf-8"
        )

        def no_calls(*args, **kwargs):
            raise AssertionError("cross-hour probe must not call GitHub")

        client = GitHubClient(runner=no_calls)
        validated = run_validate_job(
            client,
            self.state_dir,
            slot_id="val-stale",
            hour_slot=resolved_hour,
            require_current_hour=False,
            now_utc="2026-12-10T08:12:00Z",
        )
        # The receipt still commits (D-01/stale-hour behaviour) but is bound to 07Z.
        self.assertEqual(validated["status"], "COMPLETE")
        self.assertIsNone(validated["reason"])
        self.assertEqual(validated["hour_slot_utc"], resolved_hour)
        self.assertEqual(validated["census_hour_slot_utc"], manifest_hour)
        self.assertFalse(validated["evidence_eligible"])

        reconciled = run_reconcile_job(
            client,
            self.state_dir,
            slot_id="rec-stale",
            hour_slot=resolved_hour,
            now_utc="2026-12-10T08:22:00Z",
        )
        self.assertTrue(reconciled["ok"])
        self.assertIsNone(reconciled["generation_id"])
        self.assertEqual(reconciled["census_status"], "COMPLETE")
        self.assertEqual(reconciled["census_hour_slot_utc"], manifest_hour)

    def test_fall_back_hours_end_to_end_producer_chain(self) -> None:
        """P2-6: both Chicago 01:00 wall hours produce distinct, preserved UTC evidence."""
        first_hour, second_hour = "2026-11-01T06Z", "2026-11-01T07Z"
        repos = self._repos()
        census_client = self._census_client()
        validate_client = self._validate_client()

        def rebuild_tracker() -> None:
            generate_tracker_artifacts(
                state_dir=self.state_dir,
                repos=repos,
                prs_map=StateIndex(self.state_dir).load()["prs"],
                gate_inventory={},
                census_receipt=json.loads(
                    (self.state_dir / "census_receipt.json").read_text()
                ),
                reconciliation={},
                witness=self.ledger.write_witness(),
                validate_receipt=json.loads(
                    (self.state_dir / "validate_receipt.json").read_text()
                ),
                reconcile_receipt=json.loads(
                    (self.state_dir / "reconcile_receipt.json").read_text()
                ),
            )

        first = run_fleet_pr_census(
            census_client,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="census-06",
            hour_slot=first_hour,
            now_utc="2026-11-01T06:07:00Z",
            ledger=self.ledger,
        )["receipt"]
        run_validate_job(
            validate_client, self.state_dir, slot_id="validate-06",
            hour_slot=first_hour, now_utc="2026-11-01T06:12:00Z",
        )
        run_reconcile_job(
            None, self.state_dir, slot_id="reconcile-06",
            hour_slot=first_hour, now_utc="2026-11-01T06:22:00Z",
        )
        rebuild_tracker()

        stale = run_validate_job(
            validate_client, self.state_dir, slot_id="validate-07-pre",
            hour_slot=second_hour, now_utc="2026-11-01T07:07:00Z",
        )
        self.assertEqual(stale["status"], "WAITING_ON_CENSUS")
        self.assertEqual(
            stale["reason"],
            "stale_census_hour_slot:2026-11-01T06Z!=2026-11-01T07Z",
        )

        second = run_fleet_pr_census(
            census_client,
            repos=repos,
            state_dir=self.state_dir,
            slot_id="census-07",
            hour_slot=second_hour,
            now_utc="2026-11-01T07:07:00Z",
            ledger=self.ledger,
        )["receipt"]
        validated = run_validate_job(
            validate_client, self.state_dir, slot_id="validate-07",
            hour_slot=second_hour, now_utc="2026-11-01T07:12:00Z",
        )
        run_reconcile_job(
            None, self.state_dir, slot_id="reconcile-07",
            hour_slot=second_hour, now_utc="2026-11-01T07:22:00Z",
        )
        rebuild_tracker()

        self.assertEqual(first["hour_slot_chicago"], "2026-11-01T01")
        self.assertEqual(second["hour_slot_chicago"], "2026-11-01T01")
        self.assertNotEqual(first["generation_id"], second["generation_id"])
        self.assertEqual(first["hour_slot_utc"], first_hour)
        self.assertEqual(second["hour_slot_utc"], second_hour)
        for receipt in (first, second):
            manifest_path = (
                self.state_dir / "manifests" / f"{receipt['generation_id']}.json"
            )
            self.assertTrue(manifest_path.exists())
            self.assertEqual(
                json.loads(manifest_path.read_text())["hour_slot_utc"],
                receipt["hour_slot_utc"],
            )
        self.assertEqual(validated["status"], "COMPLETE")
        self.assertEqual(validated["generation_id"], second["generation_id"])


# ---------------------------------------------------------------------------
# MS-2.2 / F-02: population verification in verify_stage1_g1.py
# ---------------------------------------------------------------------------

FROZEN_NOW = "2026-12-10T18:35:00Z"
FROZEN_HOUR = "2026-12-10T18Z"
FROZEN_DONE = "2026-12-10T18:05:00Z"
GENERATION = "2026-12-10T18Z-a1b2c3d4"


class PopulationVerificationTests(unittest.TestCase):
    """F-02: unique repo identities and bidirectional PR population, fixed clock.

    Every test verifies the history-only gate through ``check_g1(now_utc=...)`` and the
    command line through ``verify_stage1_g1.main(["--now-utc", ...])`` so no wall clock
    can decide a result.
    """

    @staticmethod
    def _names() -> list[str]:
        names = [f"acme/repo-{i:02d}" for i in range(18)]
        names.extend(["pratik-saptarshi/NeuroStrata", "Cognilogical/NeuroStrata"])
        assert len(names) == 20
        return sorted(names)

    @staticmethod
    def _heads() -> dict[int, str]:
        return {i: f"{i:064x}" for i in range(1, 1001)}

    def setUp(self) -> None:
        # Teardown walks unittest's own cleanups, so a mid-test self.setUp() stays balanced.
        self.addCleanup(self._close_tmp)
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.names = self._names()
        self.heads = self._heads()
        self._fresh_state()

    def _fresh_state(self) -> None:
        self.ledger = Ledger(self.state_dir)
        self.ledger.init_genesis("ms22-init")
        self.si = StateIndex(self.state_dir)
        self.prs: list[list] = []
        self._boot_prs()
        self.boot_counts = self._per_repo(self.prs)
        # 30 open PRs over the 20 ruled repos: the first ten carry 1 each, the last ten 2,
        # so counts differ per repo and a cross-repo move changes the split.
        self.assertEqual(sum(self.boot_counts.values()), 30)
        self.assertEqual(len({n for _r, n, _h in self.prs}), 30)
        self._seed_lifecycle()
        self._write_population()

    def _close_tmp(self) -> None:
        self._tmp.cleanup()

    def _reset(self) -> None:
        """Throw the message away and rebuild a pristine populated fixture."""
        self._close_tmp()
        self._tmp = tempfile.TemporaryDirectory()
        self.state_dir = Path(self._tmp.name) / "state"
        self.addCleanup(self._close_tmp)
        self._fresh_state()

    # ---- fixture builders ----

    def _boot_prs(self) -> None:
        """Give every ruled repo at least one PR; the last ten repos carry two.

        PR numbers are globally unique so a same-count swap reads as `#a` -> `#b`.
        """
        number = 0
        for idx, name in enumerate(self.names):
            for _ in range(2 if idx >= 10 else 1):
                number += 1
                self.prs.append([name, number, self.heads[number]])
        self.prs.sort(key=lambda t: (t[0], t[1]))
        self.assertEqual({t[0] for t in self.prs}, set(self.names))

    def _repos_doc(self) -> list[dict]:
        out = []
        for name in self.names:
            owner, repo = name.split("/", 1)
            out.append(
                {
                    "full_name": name,
                    "owner": owner,
                    "name": repo,
                    "scope_tier": "deep_loop" if "NeuroStrata" in repo else "tracker_only",
                    "coverage_status": "deep_loop" if "NeuroStrata" in repo else "mechanical only, unreviewed",
                }
            )
        return out

    def _seed_lifecycle(self) -> None:
        """Seven eligible census hours at the frozen clock plus a passing reconcile."""
        scope = sorted({name for name in self.names})
        write_g1_history(
            self.state_dir,
            [f"2026-12-10T{h:02d}Z" for h in range(12, 19)],
            generation=GENERATION,
            scope_sha=canonical.scope_digest(scope),
            population_sha=canonical.population_digest(self.prs),
            repos_total=len(scope),
        )

    def _per_repo(self, tuples: list[list]) -> dict[str, int]:
        counts = {name: 0 for name in self.names}
        for repo, _number, _head in tuples:
            counts[repo] += 1
        return counts

    def _doc(self) -> dict:
        return json.loads((self.state_dir / "census_manifest.json").read_text(encoding="utf-8"))

    def _gen_doc(self) -> dict:
        return json.loads(
            (self.state_dir / "manifests" / f"{GENERATION}.json").read_text(encoding="utf-8")
        )

    def _write_population(self) -> None:
        """Rebuild every population-bearing artifact from self.prs, then the tracker."""
        scope = sorted({name for name in self.names})
        per_repo = self._per_repo(self.prs)
        manifest = {
            "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
            "release_id": canonical.RELEASE_ID,
            "generation_id": GENERATION,
            "census_generation": GENERATION,
            "hour_slot": FROZEN_HOUR,
            "hour_slot_utc": FROZEN_HOUR,
            "hour_slot_chicago": "2026-12-10T12",
            "status": "COMPLETE",
            "scope": scope,
            "scope_sha256": canonical.scope_digest(scope),
            "open_prs": [list(t) for t in self.prs],
            "per_repo_counts": per_repo,
            "population_sha256": canonical.population_digest(self.prs),
            "completed_at": FROZEN_DONE,
        }
        receipt = {
            "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
            "release_id": canonical.RELEASE_ID,
            "generation_id": GENERATION,
            "census_generation": GENERATION,
            "slot_id": "census-frozen",
            "hour_slot": FROZEN_HOUR,
            "hour_slot_utc": FROZEN_HOUR,
            "hour_slot_chicago": "2026-12-10T12",
            "started_at": FROZEN_DONE,
            "completed_at": FROZEN_DONE,
            "status": "COMPLETE",
            "scope_sha256": manifest["scope_sha256"],
            "population_sha256": manifest["population_sha256"],
            "repos_total": len(scope),
            "repos_verified": len(scope),
            "open_pr_count": len(self.prs),
            "vanished_count": 0,
            "vanished_keys": [],
            "failed_repos": [],
        }
        validate = {
            "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
            "release_id": canonical.RELEASE_ID,
            "generation_id": GENERATION,
            "census_generation": GENERATION,
            "hour_slot": FROZEN_HOUR,
            "hour_slot_utc": FROZEN_HOUR,
            "hour_slot_chicago": "2026-12-10T12",
            "slot_id": "validate-frozen",
            "checked_at": FROZEN_DONE,
            "status": "COMPLETE",
            "reason": None,
            "evidence_eligible": True,
            "unknown_evidence": {},
            "checked_prs": [list(t) for t in self.prs],
            "checked_population_sha256": canonical.population_digest(self.prs),
            "scope_sha256": manifest["scope_sha256"],
            "population_sha256": manifest["population_sha256"],
            "open_prs_checked": len(self.prs),
            "conflicts_count": 0,
            "failing_ci_count": 0,
            "tripwire_flagged_count": 0,
            "newly_flagged": [],
            "cleared_flags": [],
            "disagreements": [],
        }
        prs_map: dict[str, dict] = {}
        for row in self.prs:
            prs_map[pr_key(row[0], int(row[1]))] = default_pr_record(
                repo=row[0],
                pr_number=int(row[1]),
                head_sha=row[2],
                updated_at=FROZEN_DONE,
            )
        idx = self.si.load()
        idx.update(
            {
                "census_generation": GENERATION,
                "generation_id": GENERATION,
                "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
                "hour_slot_utc": FROZEN_HOUR,
                "scope_sha256": manifest["scope_sha256"],
                "population_sha256": manifest["population_sha256"],
                "prs": prs_map,
            }
        )
        (self.state_dir / "pruned_repos.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "pruned_at": FROZEN_DONE,
                    "metadata": {"limit": 20, "kept_count": len(scope), "rule": "top_recent"},
                    "repos": self._repos_doc(),
                }
            ),
            encoding="utf-8",
        )
        (self.state_dir / "repos_scope.json").write_text(
            json.dumps({"version": 1, "meta": {}, "repos": self._repos_doc()}), encoding="utf-8"
        )
        (self.state_dir / "census_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        manifests = self.state_dir / "manifests"
        manifests.mkdir(parents=True, exist_ok=True)
        (manifests / f"{GENERATION}.json").write_text(json.dumps(manifest), encoding="utf-8")
        (self.state_dir / "census_receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
        (self.state_dir / "validate_receipt.json").write_text(json.dumps(validate), encoding="utf-8")
        (self.state_dir / "state_index.json").write_text(json.dumps(idx), encoding="utf-8")
        witness = self.ledger.write_witness(self.state_dir / "witness_head.json")
        reconcile = {
            "slot_id": "reconcile-frozen",
            "schema_version": canonical.EVIDENCE_SCHEMA_VERSION,
            "hour_slot": FROZEN_HOUR,
            "hour_slot_utc": FROZEN_HOUR,
            "ok": True,
            "generation_id": GENERATION,
            "census_generation": GENERATION,
            "scope_sha256": manifest["scope_sha256"],
            "population_sha256": manifest["population_sha256"],
            "checked_at": FROZEN_DONE,
            "discrepancies": [],
            "discrepancies_count": 0,
        }
        (self.state_dir / "reconcile_receipt.json").write_text(
            json.dumps(reconcile), encoding="utf-8"
        )
        generate_tracker_artifacts(
            state_dir=self.state_dir,
            repos=self._repos_doc(),
            prs_map=prs_map,
            gate_inventory={"repos": {}},
            census_receipt=receipt,
            reconciliation={"rest_per_repo_sum": len(self.prs), "exact_match": True},
            witness=witness,
            validate_receipt=validate,
            reconcile_receipt=reconcile,
        )
        (self.state_dir / "ledger.jsonl").write_text(
            self.ledger.ledger_path.read_text(encoding="utf-8"), encoding="utf-8"
        )

    # ---- artifact tampering helpers (spreadsheet / JSON) ----

    def _sheets(self) -> dict[str, list[list]]:
        return read_xlsx_sheets(self.state_dir / "standing-pr-review-tracker.xlsx")

    def _canonical_tab(self, name: str, columns: list[str]) -> tuple[list[str], list[list]]:
        """Read one tab's canonical data columns by header name, whatever its layout."""
        tab = self._sheets().get(name) or []
        self.assertTrue(tab, f"missing tab {name}")
        header = list(tab[0])
        positions = [header.index(column) for column in columns]
        raw = [list(row) + [""] * (len(header) - len(row)) for row in tab[1:]]
        return list(columns), [[row[pos] for pos in positions] for row in raw]

    def _layers(
        self,
        *,
        open_rows: list[list] | None = None,
        repos_rows: list[list] | None = None,
        ledger: list[list] | None = None,
    ) -> list[tuple[str, list[list]]]:
        """Build workbook layers, replacing only the tabs a test means to touch."""
        sheets = self._sheets()
        out: list[tuple[str, list[list]]] = [
            (
                "Open PRs",
                [["Repo", "PR #", "Head SHA"], *open_rows]
                if open_rows is not None
                else sheets.get("Open PRs") or [],
            ),
            (
                "Repos",
                [["Repository", "Open PR Count"], *repos_rows]
                if repos_rows is not None
                else sheets.get("Repos") or [],
            ),
            ("Ledger & Coverage", ledger if ledger is not None else sheets.get("Ledger & Coverage") or []),
        ]
        return out

    def _write_workbook(self, layers: list[tuple[str, list[list]]]) -> None:
        write_xlsx(self.state_dir / "standing-pr-review-tracker.xlsx", layers)

    def _write_sheets(self, sheets: dict[str, list[list]]) -> None:
        """Rewrite the canonical data columns of the tabs that still exist."""
        layers = self._layers(ledger=sheets.get("Ledger & Coverage") or [])
        open_tab = sheets.get("Open PRs") or []
        repos_tab = sheets.get("Repos") or []
        if open_tab:
            header = list(open_tab[0])
            wanted = ["Repo", "PR #", "Head SHA"]
            positions = [header.index(column) for column in wanted]
            layers[0] = ("Open PRs", [wanted, *[[row[pos] for pos in positions] for row in open_tab[1:]]])
        if repos_tab:
            header = list(repos_tab[0])
            wanted = ["Repository", "Open PR Count"]
            positions = [header.index(column) for column in wanted]
            layers[1] = ("Repos", [wanted, *[[row[pos] for pos in positions] for row in repos_tab[1:]]])
        self._write_workbook(layers)

    def _open_tab(self) -> list[list]:
        return [list(row) for row in self._sheets()["Open PRs"]]

    def _repos_tab(self) -> list[list]:
        return [list(row) for row in self._sheets()["Repos"]]

    @staticmethod
    def _col(header: list, name: str) -> int:
        return header.index(name)

    def _open_rows(self) -> tuple[list, list[list]]:
        return self._canonical_tab("Open PRs", ["Repo", "PR #", "Head SHA"])

    def _repos_rows(self) -> tuple[list, list[list]]:
        return self._canonical_tab("Repos", ["Repository", "Open PR Count"])

    def _write_open_tab(self, rows: list[list]) -> None:
        self._write_workbook(self._layers(open_rows=rows))

    def _write_repos_tab(self, rows: list[list]) -> None:
        self._write_workbook(self._layers(repos_rows=rows))

    def _set_index(self, **fields) -> None:
        idx = self.si.load()
        idx.update(fields)
        (self.state_dir / "state_index.json").write_text(json.dumps(idx), encoding="utf-8")

    def _set_index_prs(self, prs_map: dict[str, dict]) -> None:
        self._set_index(prs=prs_map)

    def _rewrite_manifest(self, **fields) -> None:
        for name in ("census_manifest.json", f"manifests/{GENERATION}.json"):
            doc = json.loads((self.state_dir / name).read_text(encoding="utf-8"))
            doc.update(fields)
            (self.state_dir / name).write_text(json.dumps(doc), encoding="utf-8")

    def _rewrite_receipt(self, name: str, **fields) -> None:
        doc = json.loads((self.state_dir / name).read_text(encoding="utf-8"))
        doc.update(fields)
        (self.state_dir / name).write_text(json.dumps(doc), encoding="utf-8")

    def _refreeze_hashes(self) -> None:
        """Recompute scope/population digests so only the target defect remains.

        Counts are always derived from the manifest population, never copied from a
        receipt, so a tampered receipt cannot smuggle its own totals past the check.
        """
        doc = self._doc()
        open_prs = doc["open_prs"]
        population = canonical.population_digest(open_prs)
        per_repo = self._per_repo(open_prs)
        for name in ("census_manifest.json", f"manifests/{GENERATION}.json"):
            self._rewrite_manifest_doc(name, population_sha256=population, per_repo_counts=per_repo)
        scope = doc["scope_sha256"]
        self._rewrite_receipt(
            "census_receipt.json",
            population_sha256=population,
            scope_sha256=scope,
            open_pr_count=len(open_prs),
        )
        validate = json.loads((self.state_dir / "validate_receipt.json").read_text(encoding="utf-8"))
        checked_prs = validate["checked_prs"]
        self._rewrite_receipt(
            "validate_receipt.json",
            population_sha256=population,
            checked_population_sha256=canonical.population_digest(checked_prs),
            scope_sha256=scope,
            open_prs_checked=len(checked_prs),
        )
        self._set_index(population_sha256=population, scope_sha256=scope)

    def _rewrite_manifest_doc(self, name: str, **fields) -> None:
        doc = json.loads((self.state_dir / name).read_text(encoding="utf-8"))
        doc.update(fields)
        (self.state_dir / name).write_text(json.dumps(doc), encoding="utf-8")

    # ---- assertions ----

    def _verify(self) -> dict:
        return check_g1(self.state_dir, now_utc=FROZEN_NOW)

    def _cli(self, now: str = FROZEN_NOW) -> int:
        import contextlib
        import io

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            return verify_stage1_g1.main(
                ["--state-dir", str(self.state_dir), "--now-utc", now]
            )

    def _assert_passes(self) -> dict:
        report = self._verify()
        self.assertEqual(report["errors"], [], report["errors"])
        self.assertEqual(report["status"], "PASS")
        self.assertTrue(report["ok"])
        self.assertTrue(report["checks"]["population_verified"])
        self.assertTrue(report["checks"]["repo_identities_verified"])
        self.assertTrue(report["checks"]["zero_untraceable_rows"])
        self.assertEqual(self._cli(), 0)
        return report

    def _verify_rejected(self, pattern: str) -> list[str]:
        """Assert one named rejection, but leave the broken state in place."""
        report = self._verify()
        self.assertFalse(report["ok"], report["checks"])
        self.assertEqual(report["status"], "FAIL")
        self.assertFalse(report["checks"]["population_verified"])
        matched = [error for error in report["errors"] if re.search(pattern, error)]
        self.assertTrue(matched, f"want /{pattern}/ in {report['errors']}")
        return report["errors"]

    def _assert_rejected(self, pattern: str) -> dict:
        report = self._verify_rejected(pattern)
        self.assertEqual(self._cli(), 1)
        return {**self._verify(), "errors": report}

    # ---- 1. positive control ----

    def test_fixture_clean_20_repo_population_passes(self) -> None:
        report = self._assert_passes()
        self.assertEqual(report["checks"]["consecutive_complete_hours"], 7)
        self.assertFalse(report["checks"]["proven_empty_population"])
        self.assertEqual(report["checks"]["open_pr_counts"]["manifest"], len(self.prs))
        self.assertEqual(report["checks"]["open_pr_counts"]["workbook"], len(self.prs))
        self.assertEqual(report["checks"]["open_pr_counts"]["index"], len(self.prs))
        self.assertEqual(report["checks"]["open_pr_counts"]["checked_prs"], len(self.prs))

    # ---- 2. required tabs and columns ----

    def test_missing_required_tabs_are_named(self) -> None:
        for tab in ("Open PRs", "Repos", "Ledger & Coverage"):
            with self.subTest(tab=tab):
                sheets = self._sheets()
                del sheets[tab]
                write_xlsx(
                    self.state_dir / "standing-pr-review-tracker.xlsx",
                    [(name, rows) for name, rows in sheets.items()],
                )
                self._assert_rejected(rf"missing_tab: {tab}")
                self._reset()

    def test_missing_required_columns_are_named(self) -> None:
        for tab, column in (
            ("Open PRs", "Head SHA"),
            ("Open PRs", "Repo"),
            ("Open PRs", "PR #"),
            ("Repos", "Repository"),
            ("Repos", "Open PR Count"),
        ):
            with self.subTest(tab=tab, column=column):
                sheets = self._sheets()
                tab_rows = sheets[tab]
                keep = [i for i, head in enumerate(tab_rows[0]) if head != column]
                trimmed = [[row[i] for i in keep] for row in tab_rows]
                sheets[tab] = trimmed
                # Write the raw workbook here: _write_sheets() restores the canonical
                # header, which would hide exactly the column this case removes.
                write_xlsx(
                    self.state_dir / "standing-pr-review-tracker.xlsx",
                    [
                        ("Open PRs", sheets.get("Open PRs") or []),
                        ("Repos", sheets.get("Repos") or []),
                        ("Ledger & Coverage", sheets.get("Ledger & Coverage") or []),
                    ],
                )
                self._assert_rejected(rf"missing_column: {tab}:{re.escape(column)}")
                self._reset()

    # ---- 3. ruled 20 / scope / Repos tab identities ----

    def test_missing_or_oversized_or_duplicate_pruned_scope_rejected(self) -> None:
        (self.state_dir / "pruned_repos.json").unlink()
        self._assert_rejected(r"missing_artifact: pruned_repos\.json")

        extra = self._repos_doc() + [
            {"full_name": "acme/repo-99", "owner": "acme", "name": "repo-99"}
        ]
        (self.state_dir / "pruned_repos.json").write_text(
            json.dumps({"version": 1, "metadata": {"limit": 20}, "repos": extra}), encoding="utf-8"
        )
        self._assert_rejected(r"ruled_scope_exceeds_limit")

        dup = self._repos_doc() + [self._repos_doc()[0]]
        (self.state_dir / "pruned_repos.json").write_text(
            json.dumps({"version": 1, "metadata": {"limit": 20}, "repos": dup}), encoding="utf-8"
        )
        self._assert_rejected(
            rf"duplicate_row: pruned_repos\.json:{re.escape(self._repos_doc()[0]['full_name'])}"
        )

        blank = self._repos_doc()
        blank[3] = {"full_name": "   ", "owner": "acme"}
        (self.state_dir / "pruned_repos.json").write_text(
            json.dumps({"version": 1, "metadata": {"limit": 20}, "repos": blank}), encoding="utf-8"
        )
        self._assert_rejected(r"blank_key: pruned_repos\.json\[3\]")

    def test_same_count_repo_substitution_rejected(self) -> None:
        header, rows = self._repos_rows()
        rows[0][self._col(header, "Repository")] = "acme/planted"
        self._write_repos_tab(rows)
        report = self._assert_rejected(r"repo_identity_mismatch")
        self.assertTrue(
            any("planted" in error for error in report["errors"]), report["errors"]
        )

        scope = json.loads((self.state_dir / "repos_scope.json").read_text(encoding="utf-8"))
        scope["repos"][0]["full_name"] = "acme/planted"
        (self.state_dir / "repos_scope.json").write_text(json.dumps(scope), encoding="utf-8")
        self._assert_rejected(r"repo_identity_mismatch")

    def test_duplicate_blank_and_header_only_repos_tab_rejected(self) -> None:
        _header, rows = self._repos_rows()
        rows.append(list(rows[0]))
        self._write_repos_tab(rows)
        self._assert_rejected(r"duplicate_row: Repos:acme/repo-00")

        _header, rows = self._repos_rows()
        rows.append(["  ", 0])
        self._write_repos_tab(rows)
        self._assert_rejected(r"blank_key: Repos")

        self._write_repos_tab([])
        self._assert_rejected(r"header_only_repos_tab")

    def test_repos_tab_wrong_count_and_scope_blank_rejected(self) -> None:
        header, rows = self._repos_rows()
        count_col = self._col(header, "Open PR Count")
        rows[0][count_col] = rows[0][count_col] + 1
        self._write_repos_tab(rows)
        self._assert_rejected(r"per_repo_count_mismatch")

        scope = json.loads((self.state_dir / "repos_scope.json").read_text(encoding="utf-8"))
        scope["repos"][2]["full_name"] = ""
        (self.state_dir / "repos_scope.json").write_text(json.dumps(scope), encoding="utf-8")
        self._assert_rejected(r"blank_key: repos_scope\.json\[2\]")

    # ---- 4. blank keys ----

    def test_blank_open_pr_identity_fields_rejected(self) -> None:
        header, rows = self._open_rows()
        # Blank each identity column on a different row; sheet row = index + 2.
        rows[0][self._col(header, "Repo")] = "   "
        rows[1][self._col(header, "PR #")] = ""
        rows[2][self._col(header, "Head SHA")] = "   "
        rows.append(["", "", ""])
        last = len(rows) + 1
        self._write_open_tab(rows)
        report = self._assert_rejected(r"blank_key: Open PRs\[2\]\.repo")
        for pattern in (
            r"blank_key: Open PRs\[2\]\.repo",
            r"blank_key: Open PRs\[3\]\.pr_number",
            r"blank_key: Open PRs\[4\]\.head_sha",
            rf"blank_key: Open PRs\[{last}\]",
        ):
            with self.subTest(pattern=pattern):
                self.assertTrue(
                    any(re.search(pattern, error) for error in report["errors"]), report["errors"]
                )

    def test_blank_state_index_head_sha_rejected(self) -> None:
        idx = self.si.load()
        key = next(iter(idx["prs"]))
        idx["prs"][key]["head_sha"] = "  "
        self._set_index(prs=idx["prs"])
        self._assert_rejected(r"blank_key: state_index")

    # ---- 5. duplicate tuples ----

    def test_duplicate_open_pr_rows_rejected(self) -> None:
        header, rows = self._open_rows()
        rows.append(list(rows[0]))
        self._write_open_tab(rows)
        self._assert_rejected(r"duplicate_row: Open PRs:")

        self._reset()
        header, rows = self._open_rows()
        conflict = list(rows[0])
        conflict[self._col(header, "Head SHA")] = self.heads[999]
        rows.append(conflict)
        self._write_open_tab(rows)
        self._assert_rejected(r"duplicate_row: Open PRs:")

    def test_duplicate_manifest_and_checked_pr_tuples_rejected(self) -> None:
        pr = [list(t) for t in self.prs]
        pr.append(list(pr[0]))
        self._rewrite_manifest(open_prs=pr)
        self._refreeze_hashes()
        self.assertFalse(self._verify()["ok"])
        self._assert_rejected(r"duplicate_row: census_manifest\.json\.open_prs")

        self._reset()
        checked = [list(t) for t in self.prs]
        checked.append(list(checked[0]))
        self._rewrite_receipt("validate_receipt.json", checked_prs=checked)
        self._refreeze_hashes()
        self._assert_rejected(r"duplicate_row: validate_receipt\.json\.checked_prs")

    # ---- 6. bidirectional tuples ----

    def _first_pr(self, repo: str) -> int:
        return min(number for name, number, _head in self.prs if name == repo)

    def test_missing_and_extra_pr_tuples_rejected(self) -> None:
        repo = self.names[10]
        # Workbook-only drop: every other source still lists it.
        _header, rows = self._open_rows()
        dropped = rows.pop(0)
        self._write_open_tab(rows)
        report = self._assert_rejected(
            rf"extra_pr_in_manifest: {re.escape(dropped[0])}#{dropped[1]}"
        )
        self.assertTrue(
            any(
                re.search(rf"extra_pr_in_index: {re.escape(dropped[0])}#{dropped[1]}", e)
                for e in report["errors"]
            ),
            report["errors"],
        )

        # Workbook-only extra row: the manifest never saw it.
        self._reset()
        _header, rows = self._open_rows()
        rows.append([repo, 777, self.heads[777]])
        self._write_open_tab(rows)
        self._assert_rejected(rf"missing_pr_in_manifest: {re.escape(repo)}#777")

        # Index-only drop: the manifest still holds it.
        self._reset()
        number = self._first_pr(repo)
        idx = self.si.load()
        idx["prs"].pop(pr_key(repo, number))
        self._set_index_prs(idx["prs"])
        self._assert_rejected(rf"missing_pr_in_index: {re.escape(repo)}#{number}")

    def test_index_pr_absent_from_manifest_is_extra_pr(self) -> None:
        idx = self.si.load()
        self.assertEqual(len(idx["prs"]), len(self.prs))
        idx["prs"][pr_key(self.names[11], 778)] = default_pr_record(
            repo=self.names[11], pr_number=778, head_sha=self.heads[778]
        )
        self._set_index_prs(idx["prs"])
        self._assert_rejected(r"extra_pr_in_index")

    # ---- 7. head changes ----

    def test_head_sha_changes_rejected(self) -> None:
        header, rows = self._open_rows()
        rows[0][self._col(header, "Head SHA")] = self.heads[995]
        self._write_open_tab(rows)
        self._assert_rejected(r"head_sha_mismatch: workbook_vs_manifest")

        idx = self.si.load()
        key = next(iter(idx["prs"]))
        idx["prs"][key]["head_sha"] = self.heads[996]
        self._set_index_prs(idx["prs"])
        self._assert_rejected(r"head_sha_mismatch: index_vs_manifest")

        checked = [list(t) for t in self.prs]
        checked[3][2] = self.heads[997]
        self._rewrite_receipt("validate_receipt.json", checked_prs=checked)
        self._assert_rejected(r"head_sha_mismatch: checked_prs_vs_manifest")

    # ---- 8. same-count substitutions ----

    def test_same_repo_same_count_pr_swap_rejected(self) -> None:
        # A two-PR repo swaps one number in the workbook only: identical total (30) and
        # identical per-repo count (2), yet the population is a different set.
        repo = self.names[17]
        self.assertEqual(self.boot_counts[repo], 2)
        header, rows = self._open_rows()
        repo_at = self._col(header, "Repo")
        number_at = self._col(header, "PR #")
        head_at = self._col(header, "Head SHA")
        target = next(i for i, row in enumerate(rows) if row[repo_at] == repo)
        old = rows[target][number_at]
        rows[target][number_at] = 901
        rows[target][head_at] = self.heads[901]
        self._write_open_tab(rows)

        report = self._assert_rejected(rf"extra_pr_in_manifest: {re.escape(repo)}#{old}")
        self.assertTrue(
            any(
                re.search(rf"missing_pr_in_manifest: {re.escape(repo)}#901", e)
                for e in report["errors"]
            ),
            report["errors"],
        )
        # Same total, same per-repo count: only identity comparisons can catch this.
        doc = self._doc()
        self.assertEqual(doc["per_repo_counts"][repo], 2)
        self.assertEqual(doc["per_repo_counts"], self.boot_counts)
        self.assertEqual(len(doc["open_prs"]), 30)
        self.assertEqual(report["checks"]["open_pr_counts"]["workbook"], 30)

    def test_same_repo_same_count_index_swap_rejected(self) -> None:
        repo = self.names[18]
        self.assertEqual(self.boot_counts[repo], 2)
        old = self._first_pr(repo)
        idx = self.si.load()
        idx["prs"].pop(pr_key(repo, old))
        idx["prs"][pr_key(repo, 902)] = default_pr_record(
            repo=repo, pr_number=902, head_sha=self.heads[902]
        )
        self._set_index_prs(idx["prs"])
        self.assertEqual(len(idx["prs"]), len(self.prs))
        self._assert_rejected(r"missing_pr_in_index")
        self.assertEqual(sum(self._doc()["per_repo_counts"].values()), len(self.prs))

    def test_cross_repo_pr_move_rejected(self) -> None:
        # Same total open PRs, different per-repo split: one index row changes repo.
        src = next(name for name in self.names if self.boot_counts[name] == 1)
        dst = next(name for name in self.names if self.boot_counts[name] == 2)
        number = self._first_pr(src)
        idx = self.si.load()
        row = idx["prs"].pop(pr_key(src, number))
        row["repo"] = dst
        idx["prs"][pr_key(dst, number)] = row
        self._set_index_prs(idx["prs"])
        self.assertEqual(len(idx["prs"]), len(self.prs))

        report = self._assert_rejected(rf"per_repo_count_mismatch:{re.escape(src)}:")
        # The total is unchanged; only the per-repo split moved.
        counts = report["checks"]["open_pr_counts"]
        self.assertEqual(counts["index"], 30)
        self.assertEqual(
            {counts["index"], counts["manifest"], counts["workbook"], counts["checked_prs"],
             counts["manifest_per_repo_sum"], counts["repos_tab_sum"]},
            {30},
        )
        self.assertFalse(report["checks"]["population_verified"])

    # ---- 9. header-only Open PRs tab ----

    def test_header_only_open_prs_with_non_empty_sources_rejected(self) -> None:
        self._write_open_tab([])
        report = self._assert_rejected(r"header_only_open_prs_without_empty_proof")
        self.assertTrue(
            any("extra_pr_in_manifest" in e for e in report["errors"]), report["errors"]
        )
        self.assertFalse(report["checks"]["proven_empty_population"])
        self.assertEqual(report["checks"]["open_pr_counts"]["workbook"], 0)

    def test_header_only_open_prs_with_partial_manifest_or_receipt_rejected(self) -> None:
        self._rewrite_manifest(status="PARTIAL")
        self._write_open_tab([])
        self._assert_rejected(r"header_only_open_prs_without_empty_proof")

        self._reset()
        self._rewrite_receipt("census_receipt.json", status="PARTIAL")
        self._write_open_tab([])
        self._assert_rejected(r"header_only_open_prs_without_empty_proof")

    def test_header_only_open_prs_with_unverified_counts_rejected(self) -> None:
        # MS-2.2 review §4: assert the wrapper AND the underlying specific error.
        doc = self._doc()
        counts = dict(doc["per_repo_counts"])
        counts[self.names[0]] = -1
        self._rewrite_manifest(per_repo_counts=counts)
        self._write_open_tab([])
        report = self._assert_rejected(r"header_only_open_prs_without_empty_proof")
        self.assertIsNotNone(
            next((e for e in report["errors"] if "incomplete_per_repo_counts" in e), None),
            report["errors"],
        )

        self._reset()
        self._rewrite_receipt("census_receipt.json", repos_verified=len(self.names) - 1)
        self._write_open_tab([])
        report = self._assert_rejected(r"header_only_open_prs_without_empty_proof")
        self.assertIsNotNone(
            next((e for e in report["errors"] if "census_receipt_mismatch" in e), None),
            report["errors"],
        )

    def test_header_only_open_prs_without_generation_or_validate_proof_rejected(self) -> None:
        (self.state_dir / "manifests" / f"{GENERATION}.json").unlink()
        self._write_open_tab([])
        self._assert_rejected(r"header_only_open_prs_without_empty_proof")

        self._reset()
        self._rewrite_receipt("validate_receipt.json", evidence_eligible=False)
        self._write_open_tab([])
        self._assert_rejected(r"header_only_open_prs_without_empty_proof")

        self._reset()
        (self.state_dir / "validate_receipt.json").unlink()
        self._write_open_tab([])
        self._assert_rejected(r"header_only_open_prs_without_empty_proof")

    def test_header_only_open_prs_with_future_timestamps_rejected(self) -> None:
        self._rewrite_receipt("census_receipt.json", completed_at="2026-12-10T19:00:00Z")
        self._write_open_tab([])
        self._assert_rejected(r"future_timestamp: census_receipt\.json\.completed_at")

        self._reset()
        self._rewrite_manifest(hour_slot_utc="2026-12-10T19Z")
        self._write_open_tab([])
        self._assert_rejected(r"future_timestamp: census_manifest\.json\.hour_slot_utc")

    # ---- 10. proven-empty control ----

    def test_proven_empty_population_passes(self) -> None:
        self.prs = []
        self._seed_lifecycle()
        self._write_population()
        self._write_open_tab([])
        report = self._assert_passes()
        self.assertTrue(report["checks"]["proven_empty_population"])
        self.assertEqual(report["checks"]["open_pr_counts"]["manifest"], 0)
        self.assertEqual(report["checks"]["open_pr_counts"]["workbook"], 0)

    # ---- 11. required artifacts ----

    def test_missing_and_corrupt_artifacts_rejected(self) -> None:
        for relative in (
            "census_manifest.json",
            "census_receipt.json",
            "validate_receipt.json",
            "state_index.json",
            "repos_scope.json",
            f"manifests/{GENERATION}.json",
        ):
            with self.subTest(relative=relative):
                path = self.state_dir / relative
                saved = path.read_bytes()
                path.unlink()
                try:
                    self._assert_rejected(rf"missing_artifact: {re.escape(relative)}")
                finally:
                    path.write_bytes(saved)

        path = self.state_dir / "census_manifest.json"
        path.write_text("{not json", encoding="utf-8")
        self._assert_rejected(r"corrupt_artifact: census_manifest\.json")

    def _write_scope(self, name: str, repos: list) -> None:
        """Rewrite one scope artifact; keeps the other keys the fixture seeded."""
        doc = json.loads((self.state_dir / name).read_text(encoding="utf-8"))
        doc["repos"] = repos
        (self.state_dir / name).write_text(json.dumps(doc), encoding="utf-8")

    # ---- 12. review round 1: P2-1 non-object metadata ----

    def test_pruned_repos_non_object_metadata_rejected_without_crash(self) -> None:
        # MS-2.2 P2-1: metadata was read with .get(), so a list crashed the verifier.
        doc = json.loads((self.state_dir / "pruned_repos.json").read_text(encoding="utf-8"))
        doc["metadata"] = [1, 2]
        (self.state_dir / "pruned_repos.json").write_text(json.dumps(doc), encoding="utf-8")
        import contextlib
        import io

        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = verify_stage1_g1.main(
                ["--state-dir", str(self.state_dir), "--now-utc", FROZEN_NOW]
            )
        self.assertEqual(code, 1, err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self._assert_rejected(r"corrupt_artifact: pruned_repos\.json metadata")

    # ---- 13. review round 1: P3-1 strict scope extraction ----

    def test_pruned_and_scope_string_entries_rejected(self) -> None:
        # §2.4: every scope entry must be an object carrying a clean full_name.
        for name in ("pruned_repos.json", "repos_scope.json"):
            with self.subTest(artifact=name):
                self._reset()
                repos = list(self._repos_doc())
                repos[4] = repos[4]["full_name"]
                self._write_scope(name, repos)
                self._assert_rejected(rf"blank_key: {re.escape(name)}\[4\]")

    def test_pruned_and_scope_surrounding_whitespace_rejected(self) -> None:
        for name in ("pruned_repos.json", "repos_scope.json"):
            with self.subTest(artifact=name):
                self._reset()
                repos = self._repos_doc()
                padded = repos[5]["full_name"]
                repos[5] = dict(repos[5], full_name=f" {padded} ")
                self._write_scope(name, repos)
                self._assert_rejected(rf"blank_key: {re.escape(name)}\[5\]")

    def test_manifest_scope_padded_name_rejected(self) -> None:
        # The census manifest answers to the same §2.4 rule.
        scope = list(self._doc()["scope"])
        scope[3] = f" {scope[3]} "
        self._rewrite_manifest(scope=scope)
        doc = self._doc()
        self._rewrite_manifest_doc(
            f"manifests/{GENERATION}.json", scope=doc["scope"],
            scope_sha256=canonical.scope_digest(doc["scope"]),
        )
        self._rewrite_manifest(scope_sha256=canonical.scope_digest(scope))
        self._assert_rejected(r"blank_key: census_manifest\.json\.scope\[3\]")

    def test_repos_tab_surrounding_whitespace_rejected(self) -> None:
        header, rows = self._repos_rows()
        name_at = self._col(header, "Repository")
        rows[2][name_at] = f" {rows[2][name_at]} "
        self._write_repos_tab(rows)
        self._assert_rejected(r"blank_key: Repos\[4\]")

    # ---- 14. review round 1: P3-2 mandatory validate generation ----

    def test_validate_generation_identity_is_mandatory(self) -> None:
        # §2.5.5: generation_id must equal the manifest generation, never be absent.
        doc = json.loads((self.state_dir / "validate_receipt.json").read_text(encoding="utf-8"))
        doc.pop("generation_id")
        doc.pop("census_generation")
        (self.state_dir / "validate_receipt.json").write_text(json.dumps(doc), encoding="utf-8")
        self._assert_rejected(r"validate_generation_mismatch")

        self._reset()
        self._rewrite_receipt("validate_receipt.json", census_generation="2026-12-10T17Z-deadbeef")
        self._assert_rejected(r"validate_generation_mismatch")

    # ---- 15. review round 1: P3-3 generation_id path confinement ----

    def test_generation_id_outside_manifests_dir_rejected(self) -> None:
        # A self-consistent fixture whose generation escapes manifests/ must be refused,
        # and the verifier must never read state_dir/foo.json to do it.
        generation = "../foo"
        self._rewrite_manifest(generation_id=generation, census_generation=generation)
        self._set_index(generation_id=generation, census_generation=generation)
        self._rewrite_receipt("census_receipt.json", generation_id=generation,
                              census_generation=generation)
        self._rewrite_receipt("validate_receipt.json", generation_id=generation,
                              census_generation=generation)
        (self.state_dir / "foo.json").write_text(
            json.dumps(self._doc() | {"generation_id": generation, "census_generation": generation}),
            encoding="utf-8",
        )
        self._assert_rejected(r"invalid_generation_id")

    # ---- 16. review round 1: P3-4 malformed --now-utc ----

    def test_cli_malformed_now_utc_fails_cleanly(self) -> None:
        import contextlib
        import io

        err = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            code = verify_stage1_g1.main(
                ["--state-dir", str(self.state_dir), "--now-utc", "garbage"]
            )
        self.assertEqual(code, 1, err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertIn("invalid_now_utc", err.getvalue())

    # ---- 17. review round 1: P3-5 / P3-6 named timestamps ----

    def test_generation_manifest_future_hour_slot_rejected(self) -> None:
        # P3-5: the generation manifest's own timestamps are future-checked by name.
        self._rewrite_manifest_doc(f"manifests/{GENERATION}.json", hour_slot_utc="2026-12-10T19Z")
        report = self._assert_rejected(
            rf"future_timestamp: {re.escape(f'manifests/{GENERATION}.json')}\.hour_slot_utc"
        )
        self.assertTrue(report["errors"])

        self._reset()
        self._rewrite_manifest_doc(
            f"manifests/{GENERATION}.json", completed_at="2026-12-10T19:00:00Z"
        )
        self._assert_rejected(
            rf"future_timestamp: {re.escape(f'manifests/{GENERATION}.json')}\.completed_at"
        )

    def test_manifest_and_validate_future_completed_at_rejected(self) -> None:
        self._rewrite_manifest(completed_at="2026-12-10T19:00:00Z")
        self._assert_rejected(r"future_timestamp: census_manifest\.json\.completed_at")

        self._reset()
        self._rewrite_receipt("validate_receipt.json", checked_at="2026-12-10T19:00:00Z")
        self._assert_rejected(r"future_timestamp: validate_receipt\.json\.checked_at")

    def test_unparseable_timestamps_are_named(self) -> None:
        # P3-6: a malformed timestamp is reported, never silently accepted.
        cases = [
            ("census_receipt.json", "completed_at", r"invalid_timestamp: census_receipt\.json\.completed_at"),
            ("census_manifest.json", "completed_at", r"invalid_timestamp: census_manifest\.json\.completed_at"),
            ("validate_receipt.json", "checked_at", r"invalid_timestamp: validate_receipt\.json\.checked_at"),
        ]
        for name, field, pattern in cases:
            with self.subTest(artifact=name, field=field):
                self._reset()
                self._rewrite_receipt(name, **{field: "not-a-timestamp"})
                self._assert_rejected(pattern)

        self._reset()
        self._rewrite_manifest_doc(
            f"manifests/{GENERATION}.json", completed_at="not-a-timestamp"
        )
        self._assert_rejected(
            rf"invalid_timestamp: {re.escape(f'manifests/{GENERATION}.json')}\.completed_at"
        )

    def test_history_future_and_malformed_timestamps_rejected(self) -> None:
        import contextlib
        import io

        def scrub_and_run(pattern: str) -> None:
            """Assert a named history error and a non-zero CLI, without CLI stderr noise."""
            report = self._verify()
            self.assertFalse(report["ok"], report["checks"])
            self.assertEqual(report["status"], "FAIL")
            self.assertTrue(
                any(re.search(pattern, error) for error in report["errors"]), report["errors"]
            )
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(self._cli(), 1)

        path = self.state_dir / "census_history.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

        future_hour = [dict(r) for r in rows]
        future_hour[-1]["hour_slot"] = "2026-12-10T19Z"
        path.write_text("\n".join(json.dumps(r) for r in future_hour) + "\n", encoding="utf-8")
        scrub_and_run(r"future_timestamp:census_history\.2026-12-10T19Z")

        future_done = [dict(r) for r in rows]
        future_done[-1]["completed_at"] = "2026-12-10T19:00:00Z"
        path.write_text("\n".join(json.dumps(r) for r in future_done) + "\n", encoding="utf-8")
        scrub_and_run(r"future_timestamp:census_history\.completed_at")

        malformed = [dict(r) for r in rows]
        malformed[-1]["completed_at"] = "not-a-timestamp"
        path.write_text("\n".join(json.dumps(r) for r in malformed) + "\n", encoding="utf-8")
        scrub_and_run(r"invalid_timestamp:census_history\.completed_at")

    # ---- 18. review round 1: P3-7 duplicate column headers ----

    def test_duplicate_column_headers_rejected(self) -> None:
        for tab, column in (("Open PRs", "Repo"), ("Repos", "Open PR Count")):
            with self.subTest(tab=tab, column=column):
                self._reset()
                sheets = self._sheets()
                rows = [list(row) for row in sheets[tab]]
                rows[0] = list(rows[0]) + [column]
                sheets[tab] = rows
                write_xlsx(
                    self.state_dir / "standing-pr-review-tracker.xlsx",
                    [
                        ("Open PRs", sheets["Open PRs"]),
                        ("Repos", sheets["Repos"]),
                        ("Ledger & Coverage", sheets["Ledger & Coverage"]),
                    ],
                )
                self._assert_rejected(rf"duplicate_column: {tab}:{re.escape(column)}")


    # ---- 19. review fix round 1: P1-1 due-slot document binding ----

    def _rewrite_document_hour(self, hour: str) -> None:
        """Move every tracker document to ``hour`` while keeping them consistent."""
        for name in ("census_manifest.json", f"manifests/{GENERATION}.json"):
            doc = json.loads((self.state_dir / name).read_text(encoding="utf-8"))
            doc["hour_slot"] = hour
            doc["hour_slot_utc"] = hour
            (self.state_dir / name).write_text(json.dumps(doc), encoding="utf-8")
        for name in ("census_receipt.json", "validate_receipt.json"):
            doc = json.loads((self.state_dir / name).read_text(encoding="utf-8"))
            doc["hour_slot"] = hour
            doc["hour_slot_utc"] = hour
            (self.state_dir / name).write_text(json.dumps(doc), encoding="utf-8")
        idx = self.si.load()
        idx["hour_slot_utc"] = hour
        (self.state_dir / "state_index.json").write_text(json.dumps(idx), encoding="utf-8")
        witness = json.loads((self.state_dir / "witness_head.json").read_text(encoding="utf-8"))
        receipts = {
            name: json.loads((self.state_dir / f"{name}.json").read_text(encoding="utf-8"))
            for name in ("census_receipt", "validate_receipt", "reconcile_receipt")
        }
        generate_tracker_artifacts(
            state_dir=self.state_dir,
            repos=self._repos_doc(),
            prs_map=idx["prs"],
            gate_inventory={"repos": {}},
            census_receipt=receipts["census_receipt"],
            reconciliation={"rest_per_repo_sum": len(self.prs), "exact_match": True},
            witness=witness,
            validate_receipt=receipts["validate_receipt"],
            reconcile_receipt=receipts["reconcile_receipt"],
        )

    def _append_history_rows(
        self,
        hour: str,
        *,
        generation: str,
        scope_sha: str,
        population_sha: str,
        repos_total: int,
    ) -> None:
        census_row, validate_row, reconcile_row = _g1_history_rows(
            hour,
            generation=generation,
            scope_sha=scope_sha,
            population_sha=population_sha,
            repos_total=repos_total,
        )
        for name, row in (
            ("census_history.jsonl", census_row),
            ("validate_history.jsonl", validate_row),
            ("reconcile_history.jsonl", reconcile_row),
        ):
            with (self.state_dir / name).open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(row) + "\n")

    def test_previous_hour_documents_cannot_prove_due_slot(self) -> None:
        # The review counterexample: a consistent 18Z document set proves a 19Z window.
        now = "2026-12-10T19:35:00Z"
        write_g1_history(
            self.state_dir,
            [f"2026-12-10T{h:02d}Z" for h in range(13, 20)],
            **manifest_binding(self.state_dir),
        )
        report = check_g1(self.state_dir, now_utc=now)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(
            "tracker_commit_mismatch: census_manifest.json.hour_slot_utc "
            "('2026-12-10T18Z' != due:2026-12-10T19Z)",
            report["errors"],
        )
        self.assertEqual(self._cli(now), 1)

    def test_same_hour_document_generation_must_match_due_census(self) -> None:
        now = "2026-12-10T19:35:00Z"
        binding = manifest_binding(self.state_dir)
        self._rewrite_document_hour("2026-12-10T19Z")
        write_g1_history(
            self.state_dir, [f"2026-12-10T{h:02d}Z" for h in range(13, 19)], **binding
        )
        self._append_history_rows(
            "2026-12-10T19Z",
            generation="2026-12-10T19Z-deadbeef",
            scope_sha="c" * 64,
            population_sha="d" * 64,
            repos_total=binding["repos_total"],
        )
        report = check_g1(self.state_dir, now_utc=now)
        self.assertEqual(report["status"], "FAIL")
        self.assertIn(
            "tracker_commit_mismatch: committed.generation_id != due:2026-12-10T19Z",
            report["errors"],
        )
        self.assertEqual(self._cli(now), 1)

    # ---- 20. MS-2.6b: gate-report publication seam (--publish-report) ----

    def _cli_capture(self, *extra: str, now: str = FROZEN_NOW) -> tuple[int, str, str]:
        import contextlib
        import io

        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = verify_stage1_g1.main(
                ["--state-dir", str(self.state_dir), "--now-utc", now, *extra]
            )
        return code, out.getvalue(), err.getvalue()

    def _witness_head(self) -> dict:
        return json.loads((self.state_dir / "witness_head.json").read_text(encoding="utf-8"))

    def test_cli_without_publish_flag_writes_no_report(self) -> None:
        # Default OFF: the CLI is a pure read of the gate; nothing is published.
        code, out, err = self._cli_capture()
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertFalse((self.state_dir / "g1_gate_report.json").exists())
        # stdout/exit stay the unchanged verdict output: a second run repeats them.
        again_code, again_out, _again_err = self._cli_capture()
        self.assertEqual(again_code, code)
        self.assertEqual(again_out, out)

    def test_cli_publish_pass_report_matches_direct_projection(self) -> None:
        report_dir = self.state_dir / "reports"
        code, _out, err = self._cli_capture(
            "--publish-report", "--report-dir", str(report_dir)
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        # --report-dir is honored and publication is the only writer.
        self.assertFalse((self.state_dir / "g1_gate_report.json").exists())
        published = json.loads(
            (report_dir / "g1_gate_report.json").read_text(encoding="utf-8")
        )
        _decision, snapshot, clock, head = verify_stage1_g1.check_g1_with_snapshot(
            self.state_dir, now_utc=FROZEN_NOW
        )
        self.assertEqual(published, build_gate_report(snapshot, clock, head=head).to_dict())
        self.assertEqual(published["status"], "PASS")
        self.assertTrue(published["gating"])
        witness = self._witness_head()
        self.assertEqual(
            published["head"],
            {"seq": witness["seq"], "entry_hash": witness["entry_hash"]},
        )

    def test_cli_publish_fail_report_is_not_suppressed(self) -> None:
        (self.state_dir / "census_manifest.json").unlink()
        code, _out, err = self._cli_capture("--publish-report")
        self.assertEqual(code, 1)
        self.assertNotIn("publish_failed", err)
        published = json.loads(
            (self.state_dir / "g1_gate_report.json").read_text(encoding="utf-8")
        )
        self.assertEqual(published["status"], "FAIL")
        self.assertFalse(published["gating"])
        # The ledger head is injected even on a failing verdict.
        witness = self._witness_head()
        self.assertEqual(
            published["head"],
            {"seq": witness["seq"], "entry_hash": witness["entry_hash"]},
        )

    def test_cli_status_only_never_publishes(self) -> None:
        sentinel = b'{"sentinel": true}\n'
        (self.state_dir / "g1_gate_report.json").write_bytes(sentinel)
        code, _out, _err = self._cli_capture("--publish-report", "--status-only")
        self.assertEqual(code, 0)
        self.assertEqual((self.state_dir / "g1_gate_report.json").read_bytes(), sentinel)

        self._reset()
        code, _out, _err = self._cli_capture("--publish-report", "--status-only")
        self.assertEqual(code, 0)
        self.assertFalse((self.state_dir / "g1_gate_report.json").exists())

    def test_cli_publish_writer_failure_is_loud_and_keeps_exit_code(self) -> None:
        # A path whose parent is a regular file can never be a report directory.
        blocker = self.state_dir / "blocked"
        blocker.write_text("not a directory", encoding="utf-8")
        report_dir = blocker / "reports"
        code, _out, err = self._cli_capture(
            "--publish-report", "--report-dir", str(report_dir)
        )
        self.assertEqual(code, 0)
        self.assertIn("publish_failed", err)
        self.assertNotIn("Traceback", err)
        self.assertFalse(report_dir.exists())

    def test_cli_publish_read_only_report_dir_is_loud_and_leaves_no_partial(self) -> None:
        if os.geteuid() == 0:  # root ignores the directory mode
            blocker = self.state_dir / "blocked"
            blocker.write_text("x", encoding="utf-8")
            report_dir = blocker / "reports"
        else:
            report_dir = self.state_dir / "reports"
            report_dir.mkdir()
            report_dir.chmod(0o500)
            self.addCleanup(report_dir.chmod, 0o700)
        code, _out, err = self._cli_capture(
            "--publish-report", "--report-dir", str(report_dir)
        )
        self.assertEqual(code, 0)
        self.assertIn("publish_failed", err)
        self.assertNotIn("Traceback", err)
        if report_dir.is_dir():
            self.assertEqual(list(report_dir.iterdir()), [])

    def test_cli_publish_injects_ledger_head_even_when_witness_disagrees(self) -> None:
        # P3-8 carry: head comes from the ledger adapter unconditionally, never
        # omitted because verification failed.
        witness_path = self.state_dir / "witness_head.json"
        witness = json.loads(witness_path.read_text(encoding="utf-8"))
        witness["entry_hash"] = "f" * 64
        witness_path.write_text(json.dumps(witness), encoding="utf-8")
        code, _out, _err = self._cli_capture("--publish-report")
        self.assertEqual(code, 1)
        published = json.loads(
            (self.state_dir / "g1_gate_report.json").read_text(encoding="utf-8")
        )
        self.assertEqual(published["status"], "FAIL")
        ledger_head = verify_chain(self.state_dir / "ledger.jsonl")["head"]
        self.assertEqual(
            published["head"],
            {"seq": ledger_head["seq"], "entry_hash": ledger_head["entry_hash"]},
        )


if __name__ == "__main__":
    unittest.main()
