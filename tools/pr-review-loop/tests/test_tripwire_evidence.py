"""F-05 tripwire evidence completeness, faked only at the ghg process boundary."""
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from pr_review_loop.canonical import population_digest, scope_digest
from pr_review_loop.github_client import GitHubAPIError, GitHubClient
from pr_review_loop.stage1 import run_validate_job
from pr_review_loop.storage import Ledger, StateIndex, default_pr_record, pr_key
from pr_review_loop.tracker import generate_tracker_artifacts, read_xlsx_sheets

REPO = "example/review"
HOUR = "2026-12-10T06Z"
ALIAS_RE = re.compile(r"(p\d+): repository\([^)]*\) \{\s*pullRequest\(number: (\d+)\)")
AFTER_RE = re.compile(r'after: "([^"]*)"')
ARMED = {"mergeMethod": "SQUASH", "enabledAt": "2026-12-10T00:00:00Z",
         "enabledBy": {"login": "alice"}}


def threads(ids=(), *, unresolved=(), total=None, nxt=None):
    return {
        "totalCount": len(ids) if total is None else total,
        "pageInfo": {"hasNextPage": nxt is not None, "endCursor": nxt},
        "nodes": [{"id": i, "isResolved": i not in unresolved} for i in ids],
    }


def node(conn=None, *, head="h1", armed=True, ci="SUCCESS"):
    return {
        "headRefOid": head, "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN",
        "isDraft": False, "createdAt": "2026-12-01T00:00:00Z",
        "updatedAt": "2026-12-09T00:00:00Z",
        "autoMergeRequest": dict(ARMED) if armed else None,
        "reviewThreads": threads() if conn is None else conn,
        "commits": {"nodes": [{"commit": {
            "statusCheckRollup": None if ci is None else {"state": ci}}}]},
    }


def process(returncode=0, stdout="", stderr=""):
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


def http(body, status=200):
    return process(0 if status == 200 else 1,
                   f"HTTP/2.0 {status} X\n\n{json.dumps(body)}")


class EvidenceCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.index = StateIndex(self.root)
        self.ledger = Ledger(self.root)
        self.ledger.init_genesis("init")
        self.pages = {}  # (number, cursor) -> node | None | CompletedProcess
        self.rest = {}  # number -> body | CompletedProcess
        self.rest_calls: list[str] = []
        self.queries = 0
        self.client = GitHubClient(runner=self.runner)
        self.index.path.write_text(json.dumps(
            {"version": 1, "updated_at": None, "census_generation": "g1", "prs": {}}))
        binding = dict(
            schema_version=2, release_id="v2.3-m2", generation_id="g1",
            census_generation="g1", hour_slot=HOUR, hour_slot_utc=HOUR,
            hour_slot_chicago="2026-12-10T00", scope_sha256=scope_digest([REPO]),
            population_sha256=population_digest([]),
            completed_at="2026-12-10T06:00:00Z",
        )
        (self.root / "census_receipt.json").write_text(
            json.dumps(dict(binding, status="COMPLETE", slot_id="c")))
        manifest = dict(binding, status="COMPLETE", scope=[REPO], open_prs=[],
                        per_repo_counts={REPO: 0})
        (self.root / "manifests").mkdir(exist_ok=True)
        (self.root / "manifests" / "g1.json").write_text(json.dumps(manifest))
        (self.root / "census_manifest.json").write_text(json.dumps(manifest))

    def runner(self, cmd, *, env, timeout_seconds=30):
        if cmd[4] == "graphql":
            self.queries += 1
            query = cmd[-1]
            after = AFTER_RE.search(query)
            data = {}
            for alias, number in ALIAS_RE.findall(query):
                reply = self.pages[(int(number), after.group(1) if after else None)]
                if isinstance(reply, list):
                    reply = reply.pop(0)
                if isinstance(reply, subprocess.CompletedProcess):
                    return reply
                data[alias] = {"pullRequest": reply}
            return process(stdout=json.dumps({"data": data}))
        self.rest_calls.append(cmd[-1])
        reply = self.rest[int(cmd[-1].rsplit("/", 1)[1])]
        if isinstance(reply, list):
            reply = reply.pop(0)
        return reply if isinstance(reply, subprocess.CompletedProcess) else http(reply)

    def add_pr(self, number=1, *, first=None, flagged=False, armed=True, **fields):
        key = pr_key(REPO, number)
        record = default_pr_record(repo=REPO, pr_number=number, head_sha="h1",
                                   auto_merge_armed=armed)
        record.update(fields)
        if flagged:
            record.update(tripwire_flagged=True, tripwire_reason="unresolved_threads:2",
                          unresolved_threads=2)
            path = self.root / "tripwire_state.json"
            state = json.loads(path.read_text()) if path.exists() else {"prs": {}}
            state["prs"][key] = {
                "was_armed": True, "arming_count": 1, "active_flag": True,
                "active_signature": {"armed": True, "enabled_at": ARMED["enabledAt"],
                                     "reasons": ["unresolved_threads:2"]}}
            path.write_text(json.dumps(state))
        self.index.upsert_pr(key, record)
        # Keep the hand-seeded v2 census binding consistent with the actual open
        # population, so validate's checked-population barrier tests the PR, not the seed.
        open_prs = sorted(
            [r["repo"], int(r["pr_number"]), r["head_sha"]]
            for r in self.index.load()["prs"].values()
            if r.get("state", "open") == "open" and r.get("vanished_at") is None
        )
        population = population_digest(open_prs)
        for path in (
            self.root / "census_receipt.json",
            self.root / "manifests" / "g1.json",
            self.root / "census_manifest.json",
        ):
            doc = json.loads(path.read_text())
            doc["population_sha256"] = population
            path.write_text(json.dumps(doc))
        self.pages[(number, None)] = node() if first is None else first
        self.rest[number] = {"auto_merge": {"merge_method": "squash"} if armed else None}
        return key

    def run_job(self):
        return run_validate_job(self.client, self.root, hour_slot=HOUR,
                                now_utc="2026-12-10T06:12:00Z")

    def row(self, number=1):
        return self.index.get_pr(pr_key(REPO, number))

    def events(self, kind):
        return [e for e in self.ledger.read_all() if e["event_type"] == kind]

    def last_history(self):
        return json.loads((self.root / "validate_history.jsonl").read_text().splitlines()[-1])

    def assert_unknown(self, result, evidence, number=1):
        self.assertEqual(result["status"], "PARTIAL")
        self.assertIn(evidence, result["unknown_evidence"].get(pr_key(REPO, number), []))
        self.assertEqual(result["cleared_flags"], [])
        self.assertEqual(self.events("TRIPWIRE_CLEARED"), [])
        self.assertEqual(self.last_history()["status"], "PARTIAL")
        self.assertEqual(self.events("VALIDATE_COMPLETED"), [])

    def assert_retained(self, result, evidence, number=1):
        self.assert_unknown(result, evidence, number)
        self.assertTrue(self.row(number)["tripwire_flagged"])
        self.assertIn("unresolved_threads:", self.row(number)["tripwire_reason"])


class ThreadPaginationTests(EvidenceCase):
    """T1."""

    ids = [f"t{i}" for i in range(100)]

    def test_thread_101_unresolved(self):
        self.add_pr(first=node(threads(self.ids, total=101, nxt="c1")))
        self.pages[(1, "c1")] = node(threads(["t100"], unresolved=["t100"], total=101))
        result = self.run_job()
        self.assertEqual(result["status"], "COMPLETE")
        self.assertEqual(self.row()["unresolved_threads"], 1)
        self.assertEqual(self.row()["tripwire_reason"], "unresolved_threads:1")

    def test_multiple_prs_paginate_independently(self):
        for number, count in ((1, 1), (2, 2)):
            self.add_pr(number, first=node(threads(["a"], total=count + 1, nxt=f"c{number}")))
            rest = [f"b{i}" for i in range(count)]
            self.pages[(number, f"c{number}")] = node(
                threads(rest, unresolved=rest, total=count + 1))
        self.assertEqual(self.run_job()["status"], "COMPLETE")
        self.assertEqual((self.row(1)["unresolved_threads"], self.row(2)["unresolved_threads"]),
                         (1, 2))

    def test_duplicate_thread_id(self):
        self.add_pr(flagged=True, first=node(threads(self.ids, total=101, nxt="c1")))
        self.pages[(1, "c1")] = node(threads(["t0"], total=101))
        self.assert_retained(self.run_job(), "review_threads")

    def test_duplicate_cursor(self):
        self.add_pr(flagged=True, first=node(threads(["a"], total=3, nxt="c1")))
        self.pages[(1, "c1")] = node(threads(["b"], total=3, nxt="c1"))
        self.assert_retained(self.run_job(), "review_threads")
        self.assertEqual(self.queries, 2)

    def test_cursor_without_progress(self):
        self.add_pr(flagged=True, first=node(threads([], total=1, nxt="c1")))
        self.assert_retained(self.run_job(), "review_threads")
        self.assertEqual(self.queries, 1)

    def test_changed_head_on_later_page(self):
        self.add_pr(flagged=True, first=node(threads(["a"], total=2, nxt="c1")))
        self.pages[(1, "c1")] = node(threads(["b"], total=2), head="moved")
        self.assert_retained(self.run_job(), "review_threads")

    def test_first_page_head_differs_from_census(self):
        self.add_pr(flagged=True, first=node(head="moved"))
        self.assert_retained(self.run_job(), "review_threads")

    def test_inconsistent_total(self):
        self.add_pr(flagged=True, first=node(threads(["a"], total=2, nxt="c1")))
        self.pages[(1, "c1")] = node(threads(["b"], total=3))
        self.assert_retained(self.run_job(), "review_threads")

    def test_terminal_count_mismatch(self):
        self.add_pr(flagged=True, first=node(threads(["a"], total=2)))
        self.assert_retained(self.run_job(), "review_threads")

    def test_malformed_page(self):
        bad = [
            None,
            {"totalCount": 0, "nodes": []},
            dict(threads(), nodes=None),
            dict(threads(), totalCount=None),
            dict(threads(), pageInfo={"hasNextPage": "no", "endCursor": None}),
            dict(threads(["a"]), nodes=[{"isResolved": True}]),
            dict(threads(["a"]), nodes=[{"id": "a"}]),
            dict(threads(["a"]), nodes=[None]),
        ]
        self.add_pr(flagged=True)
        for conn in bad:
            with self.subTest(conn=conn):
                self.pages[(1, None)] = dict(node(), reviewThreads=conn)
                self.assert_retained(self.run_job(), "review_threads")

    def test_complete_zero_threads_clears_prior_flag(self):
        self.add_pr(flagged=True)
        result = self.run_job()
        self.assertEqual(result["status"], "COMPLETE")
        self.assertEqual(result["cleared_flags"], [pr_key(REPO, 1)])
        self.assertFalse(self.row()["tripwire_flagged"])

    def test_empty_open_population_is_complete(self):
        result = self.run_job()
        self.assertEqual((result["status"], result["open_prs_checked"], self.queries),
                         ("COMPLETE", 0, 0))


def without(field):
    value = node()
    del value[field]
    return value


def rollup(value):
    result = node()
    result["commits"]["nodes"][0]["commit"] = value
    return result


DENIED = process(75, stderr="budget")
BROKEN = process(1, stderr="boom")


class IncompleteEvidenceTests(EvidenceCase):
    """T2."""

    def test_prior_flag_plus_missing_node(self):
        self.add_pr(flagged=True)
        self.pages[(1, None)] = None
        result = self.run_job()
        for evidence in ("review_threads", "auto_merge", "ci", "mergeability"):
            self.assert_retained(result, evidence)
        self.assertEqual(result["tripwire_flagged_count"], 1)
        self.assertEqual(self.events("TRIPWIRE_FLAGGED"), [])

    def test_graphql_failure(self):
        self.add_pr(flagged=True)
        for reply in (BROKEN, process(stdout="not json"), process(stdout="[]")):
            with self.subTest(reply=reply.stdout or reply.stderr):
                self.pages[(1, None)] = reply
                self.assert_retained(self.run_job(), "review_threads")

    def test_page_two_failure(self):
        self.add_pr(flagged=True, first=node(threads(["a"], total=2, nxt="c1")))
        self.pages[(1, "c1")] = BROKEN
        self.assert_retained(self.run_job(), "review_threads")

    def test_required_rest_failure(self):
        self.add_pr(flagged=True, first=node(armed=False))
        for reply in (http({}, 500), http({}, 404), http({}), http([]), http({"auto_merge": 1})):
            with self.subTest(reply=reply.stdout):
                self.rest[1] = reply
                self.assert_retained(self.run_job(), "auto_merge")
                self.assertTrue(self.row()["auto_merge_armed"])

    def test_budget_denial_stops_and_keeps_warning(self):
        self.add_pr(flagged=True)
        self.pages[(1, None)] = DENIED
        self.rest[1] = DENIED
        result = self.run_job()
        self.assertEqual(result["status"], "PARTIAL")
        self.assertIn("budget_exhausted", result["reason"])
        self.assertTrue(self.row()["tripwire_flagged"])
        self.assertEqual(result["tripwire_flagged_count"], 1)

    def test_newly_proven_hazard_when_node_is_missing(self):
        self.add_pr(verdict="DO NOT MERGE", armed=False)
        self.pages[(1, None)] = None
        self.rest[1] = {"auto_merge": {"merge_method": "squash"}}
        result = self.run_job()
        self.assert_unknown(result, "review_threads")
        self.assertTrue(self.row()["tripwire_flagged"])
        self.assertEqual(len(result["newly_flagged"]), 1)

    def test_new_danger_on_partial_pages_is_raised_once(self):
        self.add_pr(first=node(threads(["a"], unresolved=["a"], total=2, nxt="c1")))
        self.pages[(1, "c1")] = BROKEN
        first = self.run_job()
        self.assert_unknown(first, "review_threads")
        self.assertEqual(self.row()["tripwire_reason"], "unresolved_threads:1")
        self.assertEqual(self.run_job()["newly_flagged"], [])
        self.assertEqual(len(self.events("TRIPWIRE_FLAGGED")), 1)

    def test_new_danger_joins_retained_hazards(self):
        self.add_pr(flagged=True, first=dict(node(ci="FAILURE"), reviewThreads=None))
        result = self.run_job()
        self.assert_retained(result, "review_threads")
        self.assertEqual(self.row()["tripwire_reason"],
                         "failing_checks:FAILURE; unresolved_threads:2")
        self.assertEqual(len(result["newly_flagged"]), 1)
        self.assertEqual(self.run_job()["newly_flagged"], [])

    def test_lower_bound_does_not_shrink_prior_hazard(self):
        self.add_pr(flagged=True,
                    first=node(threads(["a"], unresolved=["a"], total=2, nxt="c1")))
        self.pages[(1, "c1")] = BROKEN
        result = self.run_job()
        self.assert_retained(result, "review_threads")
        self.assertEqual(self.row()["tripwire_reason"], "unresolved_threads:2")
        self.assertEqual(self.row()["unresolved_threads"], 2)
        self.assertEqual(result["newly_flagged"], [])

    def test_partial_run_blocks_clearance_of_other_pr(self):
        self.add_pr(1, flagged=True)
        self.add_pr(2)
        self.pages[(2, None)] = None
        result = self.run_job()
        self.assertEqual(result["cleared_flags"], [])
        self.assertTrue(self.row(1)["tripwire_flagged"])
        self.assertNotIn(pr_key(REPO, 1), result["unknown_evidence"])

    def test_subsequent_complete_run_clears_once(self):
        self.add_pr(flagged=True)
        self.pages[(1, None)] = [None, node()]
        self.assert_retained(self.run_job(), "review_threads")
        result = self.run_job()
        self.assertEqual((result["status"], result["cleared_flags"]),
                         ("COMPLETE", [pr_key(REPO, 1)]))
        self.assertEqual(result["unknown_evidence"], {})
        self.assertFalse(self.row()["tripwire_flagged"])
        self.assertEqual(len(self.events("TRIPWIRE_CLEARED")), 1)

    def test_partial_flag_is_not_repeated_by_complete_run(self):
        self.add_pr(verdict="DO NOT MERGE")
        self.pages[(1, None)] = None
        self.assert_unknown(self.run_job(), "review_threads")
        self.pages[(1, None)] = node()
        result = self.run_job()
        self.assertEqual((result["status"], result["newly_flagged"]), ("COMPLETE", []))
        self.assertEqual(len(self.events("TRIPWIRE_FLAGGED")), 1)

    def test_missing_fields_are_unknown(self):
        self.add_pr(flagged=True)
        cases = [
            ("auto_merge", without("autoMergeRequest")),
            ("auto_merge", dict(node(), autoMergeRequest="yes")),
            ("ci", without("commits")),
            ("ci", dict(node(), commits={"nodes": []})),
            ("ci", rollup({})),
            ("ci", rollup({"statusCheckRollup": {}})),
            ("mergeability", without("mergeable")),
            ("mergeability", dict(node(), mergeable="UNKNOWN")),
            ("mergeability", without("mergeStateStatus")),
            ("review_threads", without("reviewThreads")),
            ("ci", node(head="moved")),
        ]
        for evidence, value in cases:
            with self.subTest(evidence=evidence, value=value):
                self.pages[(1, None)] = value
                self.assert_retained(self.run_job(), evidence)

    def test_unknown_fields_do_not_overwrite_known_values(self):
        self.add_pr(ci_rollup_state="FAILURE", failing_checks=True, has_conflict=True)
        self.pages[(1, None)] = None
        self.run_job()
        row = self.row()
        self.assertEqual((row["ci_rollup_state"], row["failing_checks"], row["has_conflict"]),
                         ("FAILURE", True, True))

    def test_legitimate_nulls_are_complete(self):
        self.add_pr(flagged=True, armed=False, first=node(armed=False, ci=None))
        result = self.run_job()
        self.assertEqual((result["status"], result["unknown_evidence"]), ("COMPLETE", {}))
        self.assertFalse(self.row()["tripwire_flagged"])

    def test_persistent_disagreement(self):
        self.add_pr(flagged=True)
        self.rest[1] = {"auto_merge": None}
        result = self.run_job()
        self.assert_retained(result, "auto_merge")
        self.assertTrue(self.row()["auto_merge_armed"])
        self.assertEqual(len(result["disagreements"]), 1)

    def test_legacy_non_integer_reason_keeps_alarm_without_crashing(self):
        key = self.add_pr(first=node(threads(["a"], unresolved=["a"], total=2, nxt="c1")))
        self.pages[(1, "c1")] = BROKEN
        self.index.update_pr(key, {"tripwire_flagged": True,
                                   "tripwire_reason": "unresolved_threads:unknown"})
        (self.root / "tripwire_state.json").write_text(json.dumps({"prs": {key: {
            "was_armed": True, "arming_count": 1, "active_flag": False,
            "active_signature": None}}}))
        result = self.run_job()
        self.assertEqual(result["status"], "PARTIAL")
        self.assertTrue(self.row()["tripwire_flagged"])
        self.assertIn("unresolved_threads", self.row()["tripwire_reason"])
        self.assertTrue((self.root / "validate_receipt.json").exists())

    def test_retained_reason_is_marked_when_current_evidence_contradicts_it(self):
        self.add_pr(flagged=True, first=dict(node(), commits={"nodes": []}))
        result = self.run_job()
        self.assert_unknown(result, "ci")
        self.assertTrue(self.row()["tripwire_flagged"])
        self.assertEqual(self.row()["unresolved_threads"], 0)
        self.assertIn("retained from earlier observation", self.row()["tripwire_reason"])

    def test_budget_denial_with_unarmed_census_still_stops(self):
        self.add_pr(verdict="DO NOT MERGE", armed=False)
        self.pages[(1, None)] = DENIED
        self.rest[1] = DENIED
        result = self.run_job()
        self.assertEqual(result["status"], "PARTIAL")
        self.assertIn("budget_exhausted", result["reason"])
        self.assertEqual(result["newly_flagged"], [])

    def test_missing_retry_is_not_agreement_on_unarmed(self):
        self.add_pr(flagged=True, armed=False)
        self.pages[(1, None)] = [node(), None]
        self.rest[1] = {"auto_merge": None}
        self.assert_retained(self.run_job(), "auto_merge")
        self.assertTrue(self.row()["auto_merge_armed"])


class BudgetStopTests(EvidenceCase):
    """R5: a gateway budget denial stops the validate job, keeping warnings."""

    def test_graphql_denial_stops_before_any_later_read(self):
        self.add_pr(1, flagged=True)
        self.add_pr(2)
        self.pages[(1, None)] = DENIED
        result = self.run_job()
        self.assertEqual(result["status"], "PARTIAL")
        self.assertIn("budget_exhausted", result["reason"])
        self.assertEqual(self.queries, 1)
        self.assertEqual(self.rest_calls, [])
        self.assertTrue(self.row(1)["tripwire_flagged"])
        self.assertEqual(result["tripwire_flagged_count"], 1)
        self.assertEqual(self.events("TRIPWIRE_CLEARED"), [])

    def test_rest_auto_merge_denial_stops_before_any_later_read(self):
        self.add_pr(1)
        self.add_pr(2)
        self.rest[1] = DENIED
        result = self.run_job()
        self.assertEqual(result["status"], "PARTIAL")
        self.assertIn("budget_exhausted", result["reason"])
        self.assertEqual(self.queries, 1)
        self.assertEqual(self.rest_calls, ["repos/example/review/pulls/1"])


def envelope(pr_node, returncode=1):
    body = {"data": {"p0": {"pullRequest": pr_node}},
            "errors": [{"message": "partial", "path": ["p0", "pullRequest"]}]}
    return process(returncode, json.dumps(body), "gh: partial")


class ObservableEvidenceTests(EvidenceCase):
    """T3."""

    def sheets(self):
        return read_xlsx_sheets(self.root / "standing-pr-review-tracker.xlsx")

    def cells(self):
        header, *rows = self.sheets()["Open PRs"]
        return dict(zip(header, rows[0]))

    def snapshot(self):
        return json.loads((self.root / "tracker_snapshot.json").read_text())

    def regenerate(self):
        generate_tracker_artifacts(
            state_dir=self.root, repos=[], prs_map=self.index.load()["prs"], gate_inventory={},
            census_receipt={}, reconciliation={},
            witness={"seq": 0, "entry_hash": "h", "ts_utc": ""})

    def test_never_validated_row_is_not_zero_or_ok(self):
        self.add_pr()
        self.regenerate()
        cells = self.cells()
        self.assertEqual(cells["Unresolved Threads"], "UNKNOWN")
        self.assertIn("UNKNOWN", cells["Tripwire"])
        self.assertNotIn("ok", cells["Tripwire"])

    def test_never_validated_auto_merge_is_unknown(self):
        self.add_pr()
        self.regenerate()
        self.assertTrue(self.cells()["Auto-Merge"].startswith("UNKNOWN"))
        self.assertIn(
            "auto_merge", self.snapshot()["evidence"]["unknown"][pr_key(REPO, 1)]
        )

    def test_complete_zero_is_a_number_without_unknown(self):
        self.add_pr()
        self.assertEqual(self.run_job()["status"], "COMPLETE")
        cells = self.cells()
        self.assertEqual((cells["Unresolved Threads"], cells["Tripwire"]), (0, "armed (ok)"))
        self.assertNotIn("UNKNOWN", json.dumps(cells))
        self.assertEqual(self.snapshot()["evidence"]["unknown"], {})

    def test_workbook_and_json_show_unknown_and_keep_alert(self):
        key = self.add_pr(flagged=True, ci_rollup_state="FAILURE", failing_checks=True)
        self.pages[(1, None)] = None
        self.run_job()
        for stage in ("after validate", "after later refresh"):
            with self.subTest(stage=stage):
                cells = self.cells()
                self.assertTrue(cells["Tripwire"].startswith("FLAGGED: unresolved_threads:2"))
                self.assertIn("UNKNOWN", cells["Tripwire"])
                self.assertEqual(cells["Unresolved Threads"], "UNKNOWN (at least 2)")
                self.assertEqual(cells["CI Status"], "UNKNOWN (known: FAILURE)")
                self.assertEqual(cells["Conflict"], "UNKNOWN")
                self.assertTrue(cells["Auto-Merge"].startswith("UNKNOWN (known: armed"))
                evidence = self.snapshot()["evidence"]
                self.assertIn("review_threads", evidence["unknown"][key])
                self.assertEqual(evidence["tripwire_alerts"][key], "unresolved_threads:2")
                self.regenerate()
        self.run_job()
        meta = dict(row[:2] for row in self.sheets()["Ledger & Coverage"])
        self.assertEqual((meta["Validate Status"], meta["Open PRs With UNKNOWN Evidence"]),
                         ("PARTIAL", 1))

    def test_rejected_commit_still_shows_unknown(self):
        key = self.add_pr()
        self.assertEqual(self.run_job()["status"], "COMPLETE")
        self.pages[(1, None)] = None

        def race(client_runner):
            def run(cmd, **kwargs):
                if cmd[4] == "graphql":
                    self.index.update_pr(key, {"title": "concurrent"})
                return client_runner(cmd, **kwargs)
            return run

        self.client = GitHubClient(runner=race(self.runner))
        self.assertIn("state_conflict", self.run_job()["reason"])
        self.assertEqual(self.cells()["Unresolved Threads"], "UNKNOWN")
        self.assertIn(key, self.snapshot()["evidence"]["unknown"])

    def test_partial_envelope_positive_evidence_raises_alarm(self):
        self.add_pr()
        self.pages[(1, None)] = envelope(node(threads(["a"], unresolved=["a"]), ci="FAILURE"))
        result = self.run_job()
        self.assert_unknown(result, "review_threads")
        self.assertEqual(self.row()["tripwire_reason"],
                         "unresolved_threads:1; failing_checks:FAILURE")
        self.assertEqual(len(result["newly_flagged"]), 1)
        self.assertTrue(self.cells()["Tripwire"].startswith("FLAGGED: "))

    def test_partial_envelope_cannot_clear(self):
        self.add_pr(flagged=True)
        for returncode in (0, 1):
            with self.subTest(returncode=returncode):
                self.pages[(1, None)] = envelope(node(), returncode)
                result = self.run_job()
                for evidence in ("review_threads", "auto_merge", "ci", "mergeability"):
                    self.assert_retained(result, evidence)

    def test_partial_envelope_still_reads_later_pages(self):
        self.add_pr()
        self.pages[(1, None)] = envelope(node(threads(["a"], total=2, nxt="c1")))
        self.pages[(1, "c1")] = node(threads(["b"], unresolved=["b"], total=2))
        result = self.run_job()
        self.assert_unknown(result, "review_threads")
        self.assertEqual(self.row()["tripwire_reason"], "unresolved_threads:1")

    def test_stale_retry_head_cannot_disarm(self):
        self.add_pr(flagged=True, armed=False)
        self.pages[(1, None)] = [node(), node(armed=False, head="moved")]
        self.rest[1] = {"auto_merge": None}
        self.assert_retained(self.run_job(), "auto_merge")
        self.assertTrue(self.row()["auto_merge_armed"])

    def test_other_graphql_consumers_stay_strict(self):
        for returncode in (0, 1):
            self.pages[(1, None)] = envelope(node(), returncode)
            with self.assertRaises(GitHubAPIError):
                self.client.graphql(
                    "query { p0: repository(owner: \"o\", name: \"n\") { pullRequest(number: 1) } }")


if __name__ == "__main__":
    unittest.main()
