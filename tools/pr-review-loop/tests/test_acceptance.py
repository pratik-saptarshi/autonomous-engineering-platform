"""MS-4.1 acceptance fault-injection matrix for M1-M3 findings.

One row per applicable ID (F-01..F-13, P3-1, P3-4). Every row injects a failure on a
temporary fixture -- for the document rows (F-11, F-12) the injected failure is a
mutated rendered-text string -- and records the specific expected outcome (status,
named reason, exit code, held verdict), never merely "nonzero". Fixtures are reused
from the owning test modules by module import, so this file builds no second copy of
a heavy fixture.

Every row also carries its old (pre-fix) verdict, the citation for it, and the new
verdict the matrix observes now, so a fix that is supposed to invert a verdict is
recorded as an inversion and every other row states explicitly that no distinct
pre-fix verdict exists.

Nothing here touches live state, the network, a scheduler or a real launchd directory.
The matrix is deterministic: rows are ordered, probe names are sorted, and reason
lists are reduced to their stable prefix. ``matrix_markdown()`` renders the table and
never writes anything; ``write_matrix()`` and the ``__main__`` block are the only
explicit writers, and ``MS41_MATRIX_OUT`` is read only by that block.
"""

from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

EXPECTED_IDS = (
    "F-01", "F-02", "F-03", "F-04", "F-05", "F-06", "F-07",
    "F-08", "F-09", "F-10", "F-11", "F-12", "F-13", "P3-1", "P3-4",
)

# A skip is only allowed as an explicit, printed annotation with a reason. The
# historical-evidence replay is a diagnostic: when no retained evidence exists it is
# recorded here (and printed by its test), never silently dropped.
SKIP_MARKER = "SKIPPED-BY-DESIGN"
MATRIX_OUT_ENV = "MS41_MATRIX_OUT"


def _historical_evidence() -> tuple[Path, ...]:
    """Retained *.json evidence under fixtures/, if the repository keeps any."""
    fixtures = ROOT / "fixtures"
    if not fixtures.is_dir():
        return ()
    return tuple(sorted(path for path in fixtures.rglob("*.json") if path.is_file()))


HISTORICAL_EVIDENCE = _historical_evidence()
SKIPPED_BY_DESIGN: dict[str, str] = {}
if not HISTORICAL_EVIDENCE:
    SKIPPED_BY_DESIGN["historical-evidence-replay"] = (
        f"no retained *.json evidence under {ROOT.name}/fixtures; "
        "the historical replay is a diagnostic with nothing to read"
    )



def _test_module(name: str):
    """Import a sibling test module under either discovery invocation form."""
    last: Exception | None = None
    for candidate in (f"tests.{name}", name):
        try:
            return importlib.import_module(candidate)
        except ImportError as exc:  # pragma: no cover - depends on invocation
            last = exc
    raise ImportError(f"cannot import test module {name!r}: {last}")


@contextmanager
def _fixture(case_cls, method_name: str):
    """Drive an existing TestCase's fixture without running its test methods."""
    case = case_cls(method_name)
    case.setUp()
    try:
        yield case
    finally:
        case.doCleanups()


def _verdict(status: str, reasons=()) -> str:
    heads = sorted({str(reason).split(":", 1)[0] for reason in reasons})
    return f"{status}[{','.join(heads)}]"


def _reason(reason) -> str:
    return str(reason).split(":", 1)[0]


def _reason_heads(reasons) -> set[str]:
    return {_reason(reason) for reason in reasons}


def _cli(case) -> int:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        return case._cli()


@dataclass(frozen=True)
class MatrixRow:
    id: str
    expected: dict[str, str]
    observe: Callable[[], dict[str, str]]
    evidence: str
    old: dict[str, str]
    old_citation: str
    control: str | None = None
    #: Probes whose verdict the fix inverts: the old value must differ from the new one.
    inverted: tuple[str, ...] = ()

    def observed(self) -> dict[str, str]:
        try:
            return dict(self.observe())
        except Exception as exc:  # a row reports an error, it never silently passes
            return {"error": f"{type(exc).__name__}: {exc}"}


# ---------------------------------------------------------------------------
# Row observers
# ---------------------------------------------------------------------------


def _observe_f01() -> dict[str, str]:
    tp = _test_module("test_gate_policy")
    hours = tp._slots()

    def report(snapshot, now: str = tp.NOW) -> str:
        result = tp.check_g1(snapshot, now)
        return _verdict(result["status"], list(result["errors"]) + list(result["window_reasons"]))

    middle = hours[3]
    return {
        "positive_seven_slots": report(tp._snapshot()),
        "stale_tail": report(tp._snapshot(hours=tp._slots(now="2026-12-10T17:35:00Z"))),
        "missing_middle": report(
            tp._snapshot(census=[tp._census(h) for h in hours if h != middle])
        ),
        "mixed_generation": report(
            tp._snapshot(
                census=[tp._census(h) for h in hours[:-1]]
                + [tp._census(hours[-1], generation_id="g-other")]
            )
        ),
    }


def _observe_f02() -> dict[str, str]:
    ts = _test_module("test_stage1")
    out: dict[str, str] = {}
    with _fixture(ts.PopulationVerificationTests, "test_fixture_clean_20_repo_population_passes") as case:
        result = case._verify()
        out["positive_20_repo"] = f"{_verdict(result['status'], result['errors'])} cli={_cli(case)}"

        sheets = case._sheets()
        del sheets["Repos"]
        ts.write_xlsx(
            case.state_dir / "standing-pr-review-tracker.xlsx",
            [(name, rows) for name, rows in sheets.items()],
        )
        result = case._verify()
        out["missing_tab"] = f"{_verdict(result['status'], result['errors'])} cli={_cli(case)}"
        case._reset()

        header, rows = case._repos_rows()
        rows[0][case._col(header, "Repository")] = "acme/planted"
        case._write_repos_tab(rows)
        result = case._verify()
        out["same_count_substitution"] = (
            f"{_verdict(result['status'], result['errors'])} cli={_cli(case)}"
        )
        case._reset()

        header, rows = case._open_rows()
        rows[0][case._col(header, "Head SHA")] = "f" * 40
        case._write_open_tab(rows)
        result = case._verify()
        out["head_change"] = f"{_verdict(result['status'], result['errors'])} cli={_cli(case)}"

    with _fixture(ts.PopulationVerificationTests, "test_proven_empty_population_passes") as case:
        case.prs = []
        case._seed_lifecycle()
        case._write_population()
        case._write_open_tab([])
        result = case._verify()
        out["proven_empty_control"] = (
            f"{_verdict(result['status'], result['errors'])} "
            f"proven_empty={result['checks']['proven_empty_population']} cli={_cli(case)}"
        )
    return out


def _observe_f03() -> dict[str, str]:
    t0 = _test_module("test_stage0")
    out: dict[str, str] = {}
    with _fixture(t0.WorkerLeaseTests, "test_ambiguous_owner_and_malformed_pin_are_untouched") as case:
        case.seed()
        result = case.reap()
        out["expired_grant_control"] = (
            f"reaped={result.get('reaped')} deferred={result.get('deferred')} "
            f"event={case.ledger.read_all()[-1]['event_type']}"
        )
        raw = b'{"lease_holder_pid":12345678,"heartbeat_at":"2026-12-10T01:00:00Z"}'
        case.lock.meta_path.write_bytes(raw)
        result = case.reap()
        out["legacy_sidecar"] = (
            f"reaped={result.get('reaped')} deferred={result.get('deferred')} "
            f"sidecar_unchanged={case.lock.meta_path.read_bytes() == raw} "
            f"event={case.ledger.read_all()[-1]['event_type']}"
        )
        case.lock.meta_path.unlink()
        case.seed()
        row = case.inject({**case.state.get_pr(case.key), "lease_holder_pid": 12345678})
        result = case.reap()
        out["row_lease_holder_pid"] = (
            f"reaped={result.get('reaped')} deferred={result.get('deferred')} "
            f"row_unchanged={case.state.get_pr(case.key) == row} "
            f"event={case.ledger.read_all()[-1]['event_type']}"
        )
    return out


def _observe_f04() -> dict[str, str]:
    tp = _test_module("test_gate_policy")
    distinct = tp._pass("pass-2", seat=tp.SEAT_B)

    def evaluate(second) -> str:
        decision = tp._evaluate(second=second)
        return _verdict(decision["status"], decision["reasons"])

    return {
        "positive_distinct_seats": evaluate(distinct),
        "adverse_second_verdict": evaluate(
            tp._pass("pass-2", seat=tp.SEAT_B, verdict="DO NOT MERGE")
        ),
        "same_seat": evaluate(tp._pass("pass-2", seat=tp.SEAT_A)),
    }


def _observe_f05() -> dict[str, str]:
    tt = _test_module("test_tripwire_evidence")
    out: dict[str, str] = {}
    with _fixture(tt.ThreadPaginationTests, "test_complete_zero_threads_clears_prior_flag") as case:
        case.add_pr(flagged=True, first=tt.node(tt.threads()))
        result = case.run_job()
        out["clean_close_zero_threads"] = (
            f"{result['status']} flagged={case.row()['tripwire_flagged']} "
            f"cleared={len(case.events('TRIPWIRE_CLEARED'))}"
        )
    with _fixture(tt.ThreadPaginationTests, "test_inconsistent_total") as case:
        case.add_pr(flagged=True, first=tt.node(tt.threads(["a"], total=3)))
        result = case.run_job()
        unknown = sorted({item for values in result["unknown_evidence"].values() for item in values})
        out["unclean_claim_inconsistent_total"] = (
            f"{result['status']} unknown={','.join(unknown)} "
            f"flagged={case.row()['tripwire_flagged']} "
            f"cleared={len(case.events('TRIPWIRE_CLEARED'))}"
        )
    with _fixture(tt.ThreadPaginationTests, "test_duplicate_thread_id") as case:
        ids = [f"t{i}" for i in range(100)]
        case.add_pr(flagged=True, first=tt.node(tt.threads(ids, total=101, nxt="c1")))
        case.pages[(1, "c1")] = tt.node(tt.threads(["t0"], total=101))
        result = case.run_job()
        unknown = sorted({item for values in result["unknown_evidence"].values() for item in values})
        out["duplicate_thread_id"] = (
            f"{result['status']} unknown={','.join(unknown)} "
            f"flagged={case.row()['tripwire_flagged']}"
        )
    return out


def _observe_f06() -> dict[str, str]:
    tr = _test_module("test_gate_report")
    from pr_review_loop.gate_report import build_gate_report

    def report(snapshot, now: str) -> str:
        result = build_gate_report(snapshot, now)
        return f"{result.status} gating={result.gating} expired={result.expired}"

    return {
        "fresh_evidence": report(tr._snapshot(), tr.NOW),
        "expired_evidence": report(tr._snapshot(), "2026-12-10T21:35:00Z"),
        "stored_pass_expired": report(
            tr._snapshot(stored_gate_report={"ok": True, "status": "PASS"}),
            "2026-12-10T21:35:00Z",
        ),
    }


def _observe_f07() -> dict[str, str]:
    tw = _test_module("test_witness")
    tc = _test_module("test_snapshot_commit")
    from pr_review_loop.canonical import atomic_write_json
    from pr_review_loop.snapshot_commit import (
        commit_generation,
        read_generation_pointer,
    )
    from pr_review_loop.witness import WitnessHold, append_checkpoint, check_witness

    out: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        state = Path(tmp)
        ledger = tw._ledger(state, entries=1)
        adapter = tw.FakeCheckpointAdapter()
        tw._enroll(adapter, ledger)
        for seq in (2, 3):
            ledger.append(
                slot_id=f"slot-{seq}",
                job_type="stage0",
                event_type="TEST",
                payload={"seq": seq},
                ts_utc=f"2026-12-12T0{seq}:00:00Z",
            )
            append_checkpoint(adapter, local_chain=ledger.read_all(), **tw._append_fields())
        lines = ledger.ledger_path.read_text(encoding="utf-8").splitlines()
        ledger.ledger_path.write_text("\n".join(lines[:2]) + "\n", encoding="utf-8")
        truncated_head = ledger.read_all()[-1]
        # Both mirrors are rewritten to the truncated head: only the independent
        # checkpoint can still prove the truncation.
        atomic_write_json(state / "witness_head.json", truncated_head)
        atomic_write_json(state / "tracker_witness.json", truncated_head)
        try:
            check_witness(adapter, truncated_head)
            out["rewritten_mirrors_truncation"] = "NO_HOLD"
        except WitnessHold as exc:
            out["rewritten_mirrors_truncation"] = (
                f"hold={exc.reason} remote_seq={adapter.read_head()['seq']}"
            )

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        adapter, ledger, bundles, pointer = tc._ready(base)
        record = commit_generation(
            tc._artifacts(),
            generation="gen-1",
            adapter=adapter,
            local_chain=ledger.read_all(),
            release="v2.3-m2",
            bundles_dir=bundles,
            pointer_path=pointer,
        )
        out["happy_path"] = (
            f"pointer_current={read_generation_pointer(pointer) == record} "
            f"root_matches={record['bundle_root'] == adapter.read_head()['bundle_root']}"
        )

    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        adapter, ledger, bundles, pointer = tc._ready(base)
        adapter.fail_append = True
        try:
            commit_generation(
                tc._artifacts(),
                generation="gen-1",
                adapter=adapter,
                local_chain=ledger.read_all(),
                release="v2.3-m2",
                bundles_dir=bundles,
                pointer_path=pointer,
            )
            out["crash_before_ack"] = "NO_HOLD"
        except WitnessHold as exc:
            out["crash_before_ack"] = (
                f"hold={exc.reason} pointer={read_generation_pointer(pointer)} "
                f"remote_gen={adapter.read_head()['generation']}"
            )
    return out


def _observe_f08() -> dict[str, str]:
    tm = _test_module("test_migration")
    row = tm._row(2, open_finding_ids=["F-08-1", "F-08-2"])
    evidence = [
        tm._evidence(2, "intent", pin={"head_sha": tm._head(2)}),
        tm._evidence(2, "confirm", pin={"head_sha": tm._head(2)}),
    ]
    plan = tm._plan([row], evidence)
    action = plan.actions[0]
    store = tm._Store([row])
    before = store.snapshot()
    run = tm._run(plan, store)

    unpublished = tm._plan([tm._row(1)], [tm._evidence(1, "aborted")]).actions[0]
    return {
        "posted_park": (
            f"{action.classification}/{action.action} saved={len(run.saved)} "
            f"events={len(run.events)} locks={len(run.locks)} "
            f"unchanged={store.rows == before}"
        ),
        "unpublished_control": f"{unpublished.classification}/{unpublished.action}",
    }


def _observe_f09() -> dict[str, str]:
    tp = _test_module("test_gate_policy")
    pp = importlib.import_module("pr_review_loop.pilot_policy")
    existing = [tp._g4_reservation(f"F-1-aa-{index}") for index in range(9)]
    tenth = pp.decide_reservation(
        "F-1-aa-9", tp._g4_authorization("F-1-aa-9"), existing, now_utc=tp.G4_NOW
    )
    applied = pp.apply_reservation(existing, tenth)
    eleventh = pp.decide_reservation(
        "F-1-aa-10", tp._g4_authorization("F-1-aa-10"), applied["reservations"], now_utc=tp.G4_NOW
    )
    early = tp._g4_disposition("F-1-bb-1", "NO_RESPONSE", posted="2026-12-12T00:00:00Z")
    early_rows = [*tp._g4_explicit(10, 9), early]
    early_result = pp.evaluate_pilot_dispositions(early_rows, tp.G4_NOW)
    pending = tp._g4_disposition("F-1-bb-0", "PENDING", posted="2026-12-01T00:00:00Z")
    blocked = pp.evaluate_pilot_dispositions(
        [*tp._g4_explicit(10, 10), pending], tp.G4_NOW
    )
    complete = pp.evaluate_pilot_dispositions(tp._g4_explicit(10, 10), tp.G4_NOW)
    return {
        "cap_eleventh_refused": (
            f"tenth={tenth['decision']} eleventh={eleventh['decision']}"
            f"[{','.join(r.split(':', 1)[0] for r in eleventh['reasons'])}]"
        ),
        "early_no_response": (
            f"{_verdict(early_result['status'], early_result['reasons'])} "
            f"no_response={early_result['no_response']} "
            f"pilot={pp.decide_pilot(dispositions=early_rows, now_utc=tp.G4_NOW)['decision']}"
        ),
        "pending_blocks": (
            f"{blocked['status']} ok={blocked['ok']} "
            f"pilot={pp.decide_pilot(dispositions=[*tp._g4_explicit(10, 10), pending], now_utc=tp.G4_NOW)['decision']}"
        ),
        "complete_control": (
            f"{complete['status']} "
            f"pilot={pp.decide_pilot(dispositions=tp._g4_explicit(10, 10), now_utc=tp.G4_NOW)['decision']}"
        ),
    }


def _observe_f10() -> dict[str, str]:
    tp = _test_module("test_gate_policy")
    gp = importlib.import_module("pr_review_loop.gate_policy")
    unfinished = tp._g2_obs(tp._head(300), pr=300, verdicts=[])
    infinite = tp._g2_week(
        gp.evaluate_g2([*tp._judged_cohort(9, start=200), unfinished], "2026-12-01T20:00:00Z"),
        tp.WEEK_0,
    )
    recent = tp._g2_obs(
        "e" * 40, pr=840, census="2026-12-01T12:00:00Z", committer="2026-12-01T12:00:00Z"
    )
    immature = tp._g2_week(
        gp.evaluate_g2([recent], "2026-12-01T20:00:00Z"), "2026-11-30"
    )
    qualifying = tp._g2_week(
        gp.evaluate_g2(tp._judged_cohort(10), "2026-12-01T20:00:00Z"), tp.WEEK_0
    )
    return {
        "infinite_latency": (
            f"week={infinite['status']} p95_infinite={infinite['p95_infinite']} "
            f"misses={infinite['misses']}"
        ),
        "immature_week": _verdict(immature["status"], immature["reasons"]),
        "qualifying_control": f"week={qualifying['status']}",
    }


def _doc_predicates() -> dict[str, Callable[[str], str]]:
    """F-11/F-12 claims as string predicates, so a mutated document can be injected.

    Each predicate returns a compact verdict string; the matrix runs every one over
    the clean rendered document (control) and over mutated variants (injection).
    """
    td = _test_module("test_docs")

    def parsed(markup: str):
        doc = td._Doc(markup)
        return doc, doc.section_text("1."), doc.section_text("2."), doc.section_text("10.")

    def fixed_twenty_scope(markup: str) -> str:
        doc, scope, _, _ = parsed(markup)
        return (
            f"fixed20={'fixed 20-repository tracker scope' in scope} "
            f"top20={'top 20' in scope} "
            f"deep_repos={all(repo in scope for repo in td.DEEP_REPOS)} "
            f"no_215={'215 repositories' not in doc.text} "
            f"no_fleet_wide={'Fleet-wide GitHub census' not in doc.text}"
        )

    def external_sweep_separated(markup: str) -> str:
        _, _, caps, _ = parsed(markup)
        return (
            f"absent={'No external sweep is present' in caps} "
            f"tier1={'Tier 1' in caps} "
            f"consumed={'consumed and never duplicated' in caps}"
        )

    def local_authority(markup: str) -> str:
        doc, _, _, decisions = parsed(markup)
        return (
            f"local_xlsx={'Locally generated XLSX' in decisions} "
            f"mirrors={'JSON/CSV mirrors' in decisions} "
            f"optional={'optional owner-facing' in decisions} "
            f"never_gate={'never read for gate decisions' in decisions} "
            f"no_native_sheet={'Native Google Sheet via the connector' not in doc.text} "
            f"no_r01_native={'R-01 rules a native Sheet' not in doc.text} "
            f"no_cloud={'cloud sync' not in doc.text.lower()}"
        )

    return {
        "fixed_twenty_scope": fixed_twenty_scope,
        "external_sweep_separated": external_sweep_separated,
        "local_authority": local_authority,
    }


def _observers(mutator: Callable[[str], str] | None = None) -> dict[str, Callable[[], str]]:
    predicates = _doc_predicates()

    def observe(name: str) -> Callable[[], str]:
        def run() -> str:
            td = _test_module("test_docs")
            markup = td.DOC_PATH.read_text(encoding="utf-8")
            return predicates[name](mutator(markup) if mutator else markup)

        return run

    return {name: observe(name) for name in predicates}


#: Rendered-text mutations: each one plants the exact stale or conflicting claim its
#: predicate must reject, while leaving every other marker intact. Applied to the clean
#: markup in memory, never to the file on disk.
TOP20_TO_TOP30 = (("top 20 most recently active", "top 30 most recently active"),)
SCOPE_215_REPOSITORIES = (("API only; no agent reads code.", "API only; no agent reads code. 215 repositories."),)
FLEET_WIDE_CENSUS = (("API only; no agent reads code.", "API only; no agent reads code. Fleet-wide GitHub census."),)
NATIVE_SHEET_AUTHORITY = (
    (
        "never read for gate decisions and never a machine dependency",
        "never read for gate decisions and never a machine dependency; "
        "a Native Google Sheet via the connector is the canonical tracker",
    ),
)
CLOUD_SYNC_CLAIM = (
    (
        "never read for gate decisions and never a machine dependency",
        "never read for gate decisions and never a machine dependency; cloud sync is enabled",
    ),
)


def _mutate(markup: str, replacements: tuple[tuple[str, str], ...]) -> str:
    mutated = markup
    for old, new in replacements:
        if old not in mutated:
            raise AssertionError(f"mutation anchor absent from the plan: {old!r}")
        mutated = mutated.replace(old, new, 1)
    return mutated


def _doc_mutations() -> dict[str, Callable[[str], str]]:
    return {
        name: (lambda markup, pairs=pairs: _mutate(markup, pairs))
        for name, pairs in {
            "top30": TOP20_TO_TOP30,
            "215_repositories": SCOPE_215_REPOSITORIES,
            "fleet_wide": FLEET_WIDE_CENSUS,
            "native_sheet": NATIVE_SHEET_AUTHORITY,
            "cloud_sync": CLOUD_SYNC_CLAIM,
        }.items()
    }


def _observe_f11() -> dict[str, str]:
    clean = _observers()
    mutated = {name: _observers(mutator) for name, mutator in _doc_mutations().items()}

    def both(observers: dict[str, Callable[[], str]]) -> str:
        return (
            f"scope={observers['fixed_twenty_scope']()} "
            f"caps={observers['external_sweep_separated']()}"
        )

    return {
        "clean_control": both(clean),
        "top30_scope": both(mutated["top30"]),
        "215_repositories": both(mutated["215_repositories"]),
        "fleet_wide_census": both(mutated["fleet_wide"]),
    }


def _observe_f12() -> dict[str, str]:
    clean = _observers()
    mutated = {name: _observers(mutator) for name, mutator in _doc_mutations().items()}
    return {
        "clean_control": clean["local_authority"](),
        "native_sheet_authority": mutated["native_sheet"]["local_authority"](),
        "cloud_sync_claim": mutated["cloud_sync"]["local_authority"](),
    }



def _observe_f13() -> dict[str, str]:
    tmg = _test_module("test_merges")
    out: dict[str, str] = {}
    with _fixture(tmg.MergeTests, "test_census_merges_concurrent_verdict_and_owner_hold") as case:
        def judge() -> None:
            case.index.update_pr(
                case.key, dict(verdict="DO NOT MERGE", loop_state="AWAITING_OWNER")
            )

        receipt = case.census(judge)
        row = case.index.get_pr(case.key)
        out["concurrent_merge"] = (
            f"{receipt['status']} title={row['title']} verdict={row.get('verdict')} "
            f"state={row['loop_state']}"
        )

        stale = case.index.get_pr(case.key)
        case.index.update_pr(case.key, {"loop_state": "AWAITING_OWNER"})
        try:
            case.index.upsert_pr(case.key, stale)
            out["stale_upsert"] = "ACCEPTED"
        except Exception as exc:
            # Keep the message head after the "<key>: " prefix: the reason must name
            # a stale revision, not just the exception type.
            out["stale_upsert"] = f"{type(exc).__name__}: {str(exc).rsplit(': ', 1)[-1]}"
    return out


def _observe_p31() -> dict[str, str]:
    tmg = _test_module("test_merges")
    with _fixture(tmg.MergeTests, "test_census_updates_leased_head_and_keeps_grant") as case:
        lease = case.grant()
        leased = case.index.get_pr(case.key)
        receipt = case.census(head="new")
        row = case.index.get_pr(case.key)
        fields = (
            "worker_lease", "lease_holder", "lease_holder_pid", "lease_expires_at",
            "fencing_token", "attempt_count", "attempt_pin", "loop_state",
        )
        return {
            "leased_head_change": (
                f"{receipt['status']} head={row['head_sha']} "
                f"lease_fields_identical={all(row.get(f) == leased.get(f) for f in fields)} "
                f"vanished={row['vanished_at']} loop_state={row['loop_state']} "
                f"lease_id_preserved={row['worker_lease']['lease_id'] == lease['lease_id']}"
            )
        }


def _observe_p34() -> dict[str, str]:
    tl = _test_module("test_legacy_compat")
    stage1 = importlib.import_module("pr_review_loop.stage1")
    with _fixture(tl.LegacyCutoverTests, "test_cutover_legacy_receipt_is_accepted_in_its_hour") as case:
        first = stage1.run_validate_job(
            case.client, case.root, hour_slot=tl.CUTOVER_HOUR, now_utc=tl.CUTOVER_NOW
        )
        second = stage1.run_validate_job(
            case.client, case.root, hour_slot=tl.CUTOVER_HOUR, now_utc=tl.CUTOVER_NOW
        )
        later = stage1.run_validate_job(
            case.client,
            case.root,
            hour_slot="2026-12-10T09Z",
            now_utc="2026-12-10T09:12:00Z",
            require_current_hour=False,
        )
        return {
            "first_hour_accepted": (
                f"{first['status']} generation={first['census_generation']} "
                f"eligible={first['evidence_eligible']}"
            ),
            "second_run_refused": f"{second['status']} {_reason(second['reason'])}",
            "later_hour_refused": f"{later['status']} {_reason(later['reason'])}",
        }


# ---------------------------------------------------------------------------
# Matrix definition
# ---------------------------------------------------------------------------


def build_matrix() -> tuple[MatrixRow, ...]:
    return (
        MatrixRow(
            "F-01",
            {
                "positive_seven_slots": "PASS[]",
                "stale_tail": "IN_PROGRESS[slot_missing_census,slot_missing_reconcile,slot_missing_validate,stale_tail]",
                "missing_middle": "IN_PROGRESS[slot_missing_census,window_gap]",
                "mixed_generation": "FAIL[invalid_census_generation,slot_generation_mismatch,stale_tail]",
            },
            _observe_f01,
            "pr_review_loop/gate_policy.py check_g1; tests/test_gate_policy.py window tests",
            old={
                "positive_seven_slots": "PASS[]",
                "stale_tail": "IN_PROGRESS[slot_missing_census,slot_missing_reconcile,slot_missing_validate,stale_tail]",
                "missing_middle": "IN_PROGRESS[slot_missing_census,window_gap]",
                "mixed_generation": "FAIL[invalid_census_generation,slot_generation_mismatch,stale_tail]",
            },
            old_citation=(
                "introduced-correct: check_g1 (F-01 pure decision) landed with these "
                "verdicts at 16a0fd7; no distinct pre-fix verdict exists"
            ),
            control="positive_seven_slots",
        ),
        MatrixRow(
            "F-02",
            {
                "positive_20_repo": "PASS[] cli=0",
                "missing_tab": "FAIL[missing_repos_tab_data,missing_tab,per_repo_count_mismatch,repo_identity_mismatch,total_count_mismatch] cli=1",
                "same_count_substitution": "FAIL[per_repo_count_mismatch,repo_identity_mismatch] cli=1",
                "head_change": "FAIL[head_sha_mismatch] cli=1",
                "proven_empty_control": "PASS[] proven_empty=True cli=0",
            },
            _observe_f02,
            "verify_stage1_g1.py; tests/test_stage1.py PopulationVerificationTests",
            old={
                "positive_20_repo": "PASS[] cli=0",
                "missing_tab": "PASS[] cli=0",
                "same_count_substitution": "PASS[] cli=0",
                "head_change": "PASS[] cli=0",
                "proven_empty_control": "PASS[] proven_empty=True cli=0",
            },
            old_citation=(
                "permissive verifier PASS before the F-02 population check (REMEDIATION.md "
                "F-02); the pre-fix verifier compared neither identities nor PR tuples, so "
                "every negative probe passed"
            ),
            control="positive_20_repo",
            inverted=(
                "missing_tab",
                "same_count_substitution",
                "head_change",
            ),
        ),
        MatrixRow(
            "F-03",
            {
                "expired_grant_control": "reaped=True deferred=None event=LEASE_EXPIRED",
                "legacy_sidecar": "reaped=False deferred=True sidecar_unchanged=True event=LEASE_DEFERRED",
                "row_lease_holder_pid": "reaped=False deferred=True row_unchanged=True event=LEASE_DEFERRED",
            },
            _observe_f03,
            "pr_review_loop/storage.py lease status; tests/test_stage0.py WorkerLeaseTests",
            old={
                "expired_grant_control": "reaped=True deferred=None event=LEASE_EXPIRED",
                "legacy_sidecar": "reaped=False deferred=True sidecar_unchanged=True event=LEASE_DEFERRED",
                "row_lease_holder_pid": "reaped=False deferred=True row_unchanged=True event=LEASE_DEFERRED",
            },
            old_citation=(
                "introduced-correct: the F-03b defer-not-signal recovery path landed at "
                "M1; the legacy sidecar and row PID cases are new probes with no pre-fix verdict"
            ),
            control="expired_grant_control",
        ),
        MatrixRow(
            "F-04",
            {
                "positive_distinct_seats": "CONFIRMED[]",
                "adverse_second_verdict": "FRESH_FIRST_ROUND_REQUIRED[confirmation_adverse_verdict,panel_required_incomplete]",
                "same_seat": "CONFIRMATION_REJECTED[confirmation_seat_not_distinct]",
            },
            _observe_f04,
            "gate_policy.evaluate_confirmation; tests/test_gate_policy.py ConfirmationPolicyTests",
            old={
                "positive_distinct_seats": "CONFIRMED[]",
                "adverse_second_verdict": "FRESH_FIRST_ROUND_REQUIRED[confirmation_adverse_verdict,panel_required_incomplete]",
                "same_seat": "CONFIRMATION_REJECTED[confirmation_seat_not_distinct]",
            },
            old_citation=(
                "introduced-correct: the one-confirmation-round policy landed at 1b15422 "
                "with these decisions; no distinct pre-fix verdict exists"
            ),
            control="positive_distinct_seats",
        ),
        MatrixRow(
            "F-05",
            {
                "clean_close_zero_threads": "COMPLETE flagged=False cleared=1",
                "unclean_claim_inconsistent_total": "PARTIAL unknown=review_threads flagged=True cleared=0",
                "duplicate_thread_id": "PARTIAL unknown=review_threads flagged=True",
            },
            _observe_f05,
            "stage1.run_validate_job tripwire; tests/test_tripwire_evidence.py ThreadPaginationTests",
            old={
                "clean_close_zero_threads": "COMPLETE flagged=False cleared=1",
                "unclean_claim_inconsistent_total": "PARTIAL unknown=review_threads flagged=True cleared=0",
                "duplicate_thread_id": "PARTIAL unknown=review_threads flagged=True",
            },
            old_citation=(
                "introduced-correct: the F-05 tripwire pagination evidence rules landed "
                "at M1; no distinct pre-fix verdict exists"
            ),
            control="clean_close_zero_threads",
        ),
        MatrixRow(
            "F-06",
            {
                "fresh_evidence": "PASS gating=True expired=False",
                "expired_evidence": "EXPIRED gating=False expired=True",
                "stored_pass_expired": "EXPIRED gating=False expired=True",
            },
            _observe_f06,
            "gate_report.build_gate_report; tests/test_gate_report.py ExpiryTests",
            old={
                "fresh_evidence": "PASS gating=True expired=False",
                "expired_evidence": "EXPIRED gating=False expired=True",
                "stored_pass_expired": "PASS gating=True expired=False",
            },
            old_citation=(
                "a stored PASS was accepted without freshness (REMEDIATION.md F-06: a "
                "stored PASS alone never admits work); fixed at d2808d6"
            ),
            control="fresh_evidence",
            inverted=("stored_pass_expired",),
        ),
        MatrixRow(
            "F-07",
            {
                "happy_path": "pointer_current=True root_matches=True",
                "rewritten_mirrors_truncation": "hold=truncation remote_seq=3",
                "crash_before_ack": "hold=unavailable_custody pointer=None remote_gen=gen-0",
            },
            _observe_f07,
            "witness.check_witness; snapshot_commit.commit_generation; tests/test_witness.py, tests/test_snapshot_commit.py",
            old={
                "happy_path": "pointer_current=True root_matches=True",
                "rewritten_mirrors_truncation": "NO_HOLD",
                "crash_before_ack": "NO_HOLD",
            },
            old_citation=(
                "the pre-F-07 witness trusted the regenerated mirrors, so a truncation "
                "rewritten in both mirrors passed, and a lost acknowledgement left no hold "
                "(REMEDIATION.md F-07; witness client at 29b8084, snapshot commit at ecdfa4e)"
            ),
            control="happy_path",
            inverted=("rewritten_mirrors_truncation", "crash_before_ack"),
        ),
        MatrixRow(
            "F-08",
            {
                "posted_park": "POSTED_PARK/PRESERVE saved=0 events=0 locks=0 unchanged=True",
                "unpublished_control": "CONFIRMED_UNPUBLISHED/MOVE_TO_REVALIDATION",
            },
            _observe_f08,
            "park_migration.plan_migration/apply_migration; tests/test_migration.py",
            old={
                "posted_park": "POSTED_PARK/PRESERVE saved=0 events=0 locks=0 unchanged=True",
                "unpublished_control": "CONFIRMED_UNPUBLISHED/MOVE_TO_REVALIDATION",
            },
            old_citation=(
                "introduced-correct: the park migration planner and locked executor landed "
                "at b1ce7d5; no distinct pre-fix verdict exists"
            ),
            control="unpublished_control",
        ),
        MatrixRow(
            "F-09",
            {
                "cap_eleventh_refused": "tenth=RESERVE eleventh=REFUSE[cap_reached]",
                "early_no_response": "WAITING_FOR_DISPOSITIONS[early_no_response] no_response=0 pilot=CONTINUE",
                "pending_blocks": "WAITING_FOR_DISPOSITIONS ok=False pilot=CONTINUE",
                "complete_control": "PASS pilot=STOP_AWAITING_OWNER",
            },
            _observe_f09,
            "pilot_policy.decide_reservation/decide_pilot; tests/test_gate_policy.py G4 tests",
            old={
                "cap_eleventh_refused": "tenth=RESERVE eleventh=REFUSE[cap_reached]",
                "early_no_response": "WAITING_FOR_DISPOSITIONS[early_no_response] no_response=0 pilot=CONTINUE",
                "pending_blocks": "WAITING_FOR_DISPOSITIONS ok=False pilot=CONTINUE",
                "complete_control": "PASS pilot=STOP_AWAITING_OWNER",
            },
            old_citation=(
                "introduced-correct: the G-4 pilot policy landed at 812e902; no distinct "
                "pre-fix verdict exists"
            ),
            control="complete_control",
        ),
        MatrixRow(
            "F-10",
            {
                "infinite_latency": "week=FAIL p95_infinite=True misses=1",
                "immature_week": "IMMATURE[immature_observation,rank_equals_max]",
                "qualifying_control": "week=QUALIFYING",
            },
            _observe_f10,
            "gate_policy.evaluate_g2; tests/test_gate_policy.py G2 tests",
            old={
                "infinite_latency": "week=FAIL p95_infinite=True misses=1",
                "immature_week": "IMMATURE[immature_observation,rank_equals_max]",
                "qualifying_control": "week=QUALIFYING",
            },
            old_citation=(
                "introduced-correct: the G-2 cohort policy landed at 2432ab3; no distinct "
                "pre-fix verdict exists"
            ),
            control="qualifying_control",
        ),
        MatrixRow(
            "F-11",
            {
                "clean_control": (
                    "scope=fixed20=True top20=True deep_repos=True no_215=True no_fleet_wide=True"
                    " caps=absent=True tier1=True consumed=True"
                ),
                "top30_scope": (
                    "scope=fixed20=True top20=False deep_repos=True no_215=True no_fleet_wide=True"
                    " caps=absent=True tier1=True consumed=True"
                ),
                "215_repositories": (
                    "scope=fixed20=True top20=True deep_repos=True no_215=False no_fleet_wide=True"
                    " caps=absent=True tier1=True consumed=True"
                ),
                "fleet_wide_census": (
                    "scope=fixed20=True top20=True deep_repos=True no_215=True no_fleet_wide=False"
                    " caps=absent=True tier1=True consumed=True"
                ),
            },
            _observe_f11,
            "Standing-PR-Review-Loop-v2.html rendered text; tests/test_docs.py",
            old={
                "clean_control": (
                    "scope=fixed20=True top20=True deep_repos=True no_215=True no_fleet_wide=True"
                    " caps=absent=True tier1=True consumed=True"
                ),
                "top30_scope": (
                    "scope=fixed20=True top20=True deep_repos=True no_215=True no_fleet_wide=True"
                    " caps=absent=True tier1=True consumed=True"
                ),
                "215_repositories": (
                    "scope=fixed20=True top20=True deep_repos=True no_215=True no_fleet_wide=True"
                    " caps=absent=True tier1=True consumed=True"
                ),
                "fleet_wide_census": (
                    "scope=fixed20=True top20=True deep_repos=True no_215=True no_fleet_wide=True"
                    " caps=absent=True tier1=True consumed=True"
                ),
            },
            old_citation=(
                "the plan read 'Tracker scope - fleet-wide ... 215 repositories' and C-01 "
                "'Fleet-wide GitHub census' before 3.5 (fe236a9); the pre-fix predicates "
                "were clean-marker strings that every mutation satisfied"
            ),
            control="clean_control",
            inverted=("top30_scope", "215_repositories", "fleet_wide_census"),
        ),
        MatrixRow(
            "F-12",
            {
                "clean_control": (
                    "local_xlsx=True mirrors=True optional=True never_gate=True"
                    " no_native_sheet=True no_r01_native=True no_cloud=True"
                ),
                "native_sheet_authority": (
                    "local_xlsx=True mirrors=True optional=True never_gate=True"
                    " no_native_sheet=False no_r01_native=True no_cloud=True"
                ),
                "cloud_sync_claim": (
                    "local_xlsx=True mirrors=True optional=True never_gate=True"
                    " no_native_sheet=True no_r01_native=True no_cloud=False"
                ),
            },
            _observe_f12,
            "Standing-PR-Review-Loop-v2.html rendered text; tests/test_docs.py",
            old={
                "clean_control": (
                    "local_xlsx=True mirrors=True optional=True never_gate=True"
                    " no_native_sheet=True no_r01_native=True no_cloud=True"
                ),
                "native_sheet_authority": (
                    "local_xlsx=True mirrors=True optional=True never_gate=True"
                    " no_native_sheet=True no_r01_native=True no_cloud=True"
                ),
                "cloud_sync_claim": (
                    "local_xlsx=True mirrors=True optional=True never_gate=True"
                    " no_native_sheet=True no_r01_native=True no_cloud=True"
                ),
            },
            old_citation=(
                "R-01 read 'Native Google Sheet via the connector' before 3.5 (fe236a9); "
                "the pre-fix predicates were clean-marker strings that every mutation satisfied"
            ),
            control="clean_control",
            inverted=("native_sheet_authority", "cloud_sync_claim"),
        ),
        MatrixRow(
            "F-13",
            {
                "concurrent_merge": "COMPLETE title=new verdict=DO NOT MERGE state=AWAITING_OWNER",
                "stale_upsert": "StateValidationError: stale revision",
            },
            _observe_f13,
            "storage.StateIndex generation compare; tests/test_merges.py",
            old={
                "concurrent_merge": "COMPLETE title=new verdict=DO NOT MERGE state=AWAITING_OWNER",
                "stale_upsert": "StateValidationError: stale revision",
            },
            old_citation=(
                "introduced-correct: whole-index saves were replaced by field patches with a "
                "revision compare at M1 (F-13); the stale-revision rejection has no distinct "
                "pre-fix verdict because the pre-fix save had no revision to compare"
            ),
            control="concurrent_merge",
        ),
        MatrixRow(
            "P3-1",
            {
                "leased_head_change": "COMPLETE head=new lease_fields_identical=True vanished=None loop_state=IN REVIEW lease_id_preserved=True",
            },
            _observe_p31,
            "CUTOVER.md P3-1; tests/test_merges.py test_census_updates_leased_head_and_keeps_grant",
            old={
                "leased_head_change": "PARTIAL head=abc lease_fields_identical=True vanished=None loop_state=IN REVIEW lease_id_preserved=True",
            },
            old_citation=(
                "census rejected the whole generation on a leased row's head change "
                "(state_conflict; CUTOVER.md P3-1 'census on a leased row (fixed)'), fixed at 5cc5149"
            ),
            inverted=("leased_head_change",),
        ),
        MatrixRow(
            "P3-4",
            {
                "first_hour_accepted": "COMPLETE generation=None eligible=False",
                "second_run_refused": "WAITING_ON_CENSUS legacy_receipt_already_consumed",
                "later_hour_refused": "WAITING_ON_CENSUS legacy_receipt_hour_slot",
            },
            _observe_p34,
            "CUTOVER.md P3-4 (D-01); tests/test_legacy_compat.py LegacyCutoverTests",
            old={
                "first_hour_accepted": "COMPLETE generation=None eligible=False",
                "second_run_refused": "WAITING_ON_CENSUS legacy_receipt_already_consumed",
                "later_hour_refused": "WAITING_ON_CENSUS legacy_receipt_hour_slot",
            },
            old_citation=(
                "introduced-correct: the D-01 legacy first-hour grace (CUTOVER.md P3-4) "
                "landed at M1; no distinct pre-fix verdict exists"
            ),
            control="first_hour_accepted",
        ),
    )


def run_matrix(rows: tuple[MatrixRow, ...] | None = None) -> list[dict[str, object]]:
    """Observe every row; returns id/expected/old/old_citation/observed/evidence/ok records."""
    results = []
    for row in rows if rows is not None else build_matrix():
        observed = row.observed()
        results.append(
            {
                "id": row.id,
                "expected": dict(row.expected),
                "old": dict(row.old),
                "old_citation": row.old_citation,
                "observed": observed,
                "evidence": row.evidence,
                "ok": observed == row.expected,
            }
        )
    return results


def _render_probes(probes: dict[str, str]) -> str:
    return "; ".join(f"{name}={probes[name]}" for name in sorted(probes))


def matrix_markdown(results: list[dict[str, object]] | None = None) -> str:
    """Deterministic matrix table: id, expected, old (cited), observed, evidence pointer.

    Pure: it renders and returns a string, and never writes a file.
    """
    results = run_matrix() if results is None else results
    lines = [
        "# MS-4.1 acceptance fault-injection matrix",
        "",
        "Every row injects a failure on a temporary fixture (for F-11/F-12, a mutated",
        "rendered-text string). Expected verdicts are the specific status, named reason,",
        "exit code or held outcome, not merely nonzero. Old is the pre-fix verdict with",
        "its citation; where no distinct pre-fix verdict exists it equals the new one and",
        "the citation says introduced-correct.",
        "",
        "| ID | Expected | Old (cited) | Observed | Evidence |",
        "|---|---|---|---|---|",
    ]
    for record in results:
        expected = _render_probes(record["expected"])
        old = _render_probes(record["old"])
        observed = _render_probes(record["observed"])
        lines.append(
            f"| {record['id']} | {expected} | {old} | {observed} | {record['evidence']} |"
        )
    lines.append("")
    lines.append("Old-verdict citations:")
    for record in results:
        lines.append(f"- {record['id']}: {record['old_citation']}")
    lines.append("")
    lines.append(
        "SKIPPED-BY-DESIGN entries: "
        + (", ".join(f"{key} ({reason})" for key, reason in SKIPPED_BY_DESIGN.items()) or "none")
    )
    return "\n".join(lines) + "\n"


def write_matrix(path: str | os.PathLike[str]) -> list[dict[str, object]]:
    results = run_matrix()
    Path(path).write_text(matrix_markdown(results), encoding="utf-8")
    return results


class AcceptanceMatrixTests(unittest.TestCase):
    def test_matrix_covers_every_applicable_id(self) -> None:
        ids = tuple(row.id for row in build_matrix())
        self.assertEqual(ids, EXPECTED_IDS)
        self.assertEqual(len(set(ids)), len(ids))

    def test_every_row_observed_as_expected(self) -> None:
        for record in run_matrix():
            with self.subTest(id=record["id"]):
                self.assertEqual(
                    record["expected"],
                    record["observed"],
                    f"{record['id']} ({record['evidence']})",
                )
                self.assertTrue(record["ok"])

    def test_every_row_injects_against_a_live_control(self) -> None:
        # Each row with a clean control has at least one probe whose OBSERVED value
        # differs from it, and every probe named as an inversion differs from the
        # control too. Comparing observed (not the expected constants) is what a
        # mutation test can kill: an injection that silently does nothing collapses
        # every observed probe onto the control.
        for row in build_matrix():
            with self.subTest(id=row.id):
                self.assertTrue(row.expected, row.id)
                self.assertTrue(row.evidence, row.id)
                if row.control is None:
                    continue
                self.assertIn(row.control, row.expected)
                observed = row.observed()
                self.assertNotIn("error", observed, row.id)
                control = observed[row.control]
                differing = [
                    name for name, value in observed.items()
                    if name != row.control and value != control
                ]
                self.assertTrue(differing, f"{row.id}: no observed probe differs from control")
                for name in row.inverted:
                    self.assertIn(name, observed, row.id)
                    self.assertNotEqual(observed[name], control, f"{row.id}.{name}")

    def test_every_row_records_an_old_verdict_with_a_citation(self) -> None:
        for row in build_matrix():
            with self.subTest(id=row.id):
                self.assertEqual(set(row.old), set(row.expected), row.id)
                self.assertTrue(row.old_citation.strip(), row.id)
                introduced = "introduced-correct" in row.old_citation
                # A row with no distinct pre-fix verdict says so instead of implying one.
                self.assertEqual(
                    introduced, row.old == row.expected, f"{row.id}: citation/old mismatch"
                )

    def test_verdict_inversions_differ_from_old(self) -> None:
        # These rows exist because a fix flipped the verdict: old must not equal new.
        inverted_rows = [
            record["id"] for record in run_matrix()
            if any(
                record["old"][name] != record["observed"][name]
                for name in record["old"]
            )
        ]
        self.assertEqual(
            inverted_rows,
            ["F-02", "F-06", "F-07", "F-11", "F-12", "P3-1"],
        )
        for row in build_matrix():
            if not row.inverted:
                continue
            observed = row.observed()
            for name in row.inverted:
                self.assertIn(name, observed, row.id)
                self.assertNotEqual(row.old[name], observed[name], f"{row.id}.{name}")

    def test_f02_missing_tab_names_required_reasons(self) -> None:
        # Keep specificity (missing_tab plus one identity reason) without pinning the
        # exact set: an extra fail-closed reason must not make this check brittle.
        record = next(r for r in run_matrix() if r["id"] == "F-02")
        heads = {_reason(head) for head in record["observed"]["missing_tab"].split(" cli=")[0].strip("FAIL[]").split(",")}
        self.assertTrue({"missing_tab", "repo_identity_mismatch"} <= heads, heads)

    def test_matrix_output_is_deterministic(self) -> None:
        first = matrix_markdown()
        second = matrix_markdown()
        self.assertEqual(first, second)
        for row_id in EXPECTED_IDS:
            self.assertIn(f"| {row_id} |", first)

    def test_skips_are_never_silent(self) -> None:
        rendered = matrix_markdown()
        for key, reason in SKIPPED_BY_DESIGN.items():
            self.assertTrue(reason, key)
            self.assertIn(key, rendered)
            self.assertIn(SKIP_MARKER, rendered)
        if not SKIPPED_BY_DESIGN:
            self.assertNotIn(SKIP_MARKER, rendered.replace("SKIPPED-BY-DESIGN entries:", ""))

    def test_historical_evidence_replay_is_a_loud_diagnostic(self) -> None:
        # Replay retained historical evidence where it exists; when none is retained
        # the diagnostic is printed AND recorded, never silently dropped.
        if not HISTORICAL_EVIDENCE:
            reason = SKIPPED_BY_DESIGN["historical-evidence-replay"]
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                print(f"{SKIP_MARKER} historical-evidence-replay: {reason}")
            self.assertIn(SKIP_MARKER, out.getvalue())
            self.assertIn("historical-evidence-replay", out.getvalue())
            rendered = matrix_markdown()
            self.assertIn("historical-evidence-replay", rendered)
            self.assertIn(reason, rendered)
            self.assertIn(SKIP_MARKER, rendered)
            return
        for path in HISTORICAL_EVIDENCE:
            with self.subTest(path=str(path)):
                parsed = json.loads(path.read_text(encoding="utf-8"))
                self.assertIsInstance(parsed, (dict, list), path)

    def test_matrix_markdown_writes_nothing(self) -> None:
        # matrix_markdown is a pure renderer: no file appears, even with the env var set.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "should-not-exist.md"
            previous = os.environ.get(MATRIX_OUT_ENV)
            os.environ[MATRIX_OUT_ENV] = str(target)
            try:
                before = sorted(Path(tmp).iterdir())
                rendered = matrix_markdown()
                self.assertEqual(sorted(Path(tmp).iterdir()), before)
                self.assertFalse(target.exists())
                self.assertTrue(rendered.startswith("# MS-4.1"))
            finally:
                if previous is None:
                    del os.environ[MATRIX_OUT_ENV]
                else:
                    os.environ[MATRIX_OUT_ENV] = previous

    def test_explicit_writers_write_the_matrix(self) -> None:
        # write_matrix is one explicit writer; the __main__ block is the other.
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "ms41-matrix.md"
            results = write_matrix(target)
            self.assertEqual(len(results), len(EXPECTED_IDS))
            self.assertEqual(target.read_text(encoding="utf-8"), matrix_markdown(results))

    def test_main_block_writes_only_when_env_set(self) -> None:
        script = Path(__file__).resolve()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "matrix.md"
            env = dict(os.environ, **{MATRIX_OUT_ENV: str(target)})
            subprocess.run([sys.executable, str(script)], cwd=tmp, env=env,
                           capture_output=True, text=True, check=True)
            self.assertEqual(
                target.read_text(encoding="utf-8"), matrix_markdown()
            )
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["matrix.md"])

            unset = {key: value for key, value in os.environ.items() if key != MATRIX_OUT_ENV}
            with tempfile.TemporaryDirectory() as quiet:
                subprocess.run([sys.executable, str(script)], cwd=quiet, env=unset,
                               capture_output=True, text=True, check=True)
                self.assertEqual(list(Path(quiet).iterdir()), [])


if __name__ == "__main__":
    output = matrix_markdown()
    print(output)
    destination = os.environ.get(MATRIX_OUT_ENV)
    if destination:
        Path(destination).write_text(output, encoding="utf-8")
