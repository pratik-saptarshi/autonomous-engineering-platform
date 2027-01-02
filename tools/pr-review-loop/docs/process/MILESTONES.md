# MILESTONES — Standing PR review loop v2.3

Merged roadmap for the standing plan ([Stages 0–4, gates G-0–G-4](Standing-PR-Review-Loop-v2.html)) and remediation ([M0–M4](REMEDIATION.md)), with the M1 acceptance contract ([SPEC.md](SPEC.md)), cutover constraints ([CUTOVER.md](CUTOVER.md)) and the M1 gate record ([m1-gate-report.md](.superpowers/sdd/SPEC/m1-gate-report.md)).

Status date 2026-12-11. This file grants no deployment, posting, merge, push or state-change authority.

**Status legend:** `DONE` · `LIVE` · `IN PROGRESS` · `NOT STARTED` · `HELD` (waiting on a gate or decision).

## 0. Facts this roadmap rests on

- Stage 0 **DONE**; **G-0 PASS**.
- Stage 1 **LIVE** (census, validate, reconcile). **G-1 PASS** on independently matched evidence; the automated verifier has defects **F-01/F-02**, so **Stage 2 and later are HELD**.
- Remediation **M0 DONE**.
- Remediation **M1** (F-03, F-13, F-05) and **subtask 1.4** (P3-a, P3-b, P3-c) are **ACCEPTED and CLOSED** on `fix/review-loop-m1`: final gate 1.3 PASS at **`f745cd7`** (`.superpowers/sdd/SPEC/ms1-final-gate.md`), followed by 1.4 fixes `0de8c80..b0fcc09` and independent review PASS by an independent reviewer at **`b0fcc09`** (111/111 tests, zero P1/P2; `.superpowers/sdd/SPEC/ms14-review.md`). **NOT deployed**; the live system still runs the old release.
- Residual MS-1 note carried forward: `ms14-review.md` `P3-NOTE-2` (`open_finding_ids` and `last_clean_round_slot` superseded-grant write guard) is scheduled into MS-5.1 before any Stage 2 worker exists.
- Remediation **M2** is **IN PROGRESS** on `fix/review-loop-m1`: **subtask 2.1** (F-01 UTC producers, manifests, hash binding) is **ACCEPTED and CLOSED** (`f82845f..b9a49d3`, 121/121 tests, zero skips; `.superpowers/sdd/SPEC/ms21-review-r2.md`); **subtask 2.2** (F-02 repo & bidirectional PR population verification) is **ACCEPTED and CLOSED** (`4fbf6ce..b7e50a5`, 158/158 tests, zero skips; `.superpowers/sdd/SPEC/ms22-review-r2.md`); **subtask 2.4** (F-01 pure `check_g1` decision, due-hour deadline `:32`, `P3-Note-8` closed) is **ACCEPTED and CLOSED** (`16a0fd7..62474e8`, 192/192 tests, zero skips; Round 1 review `.superpowers/sdd/SPEC/ms24-review.md`, Round 2 independent review **PASS** by an independent reviewer at `62474e8` in `.superpowers/sdd/SPEC/ms24-review-r2.md`; non-blocking `P3-9`/`P3-12` noted before MS-2 close-out and `P3-11` carried to 2.3/2.5). **2.3a DONE** (offline witness client, `29b8084..18d71e3`); **2.5a DONE** (fixture snapshot-commit module, `ecdfa4e..76adfbc`, 278/278 tests, R3 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms25a-review-r3.md`; carries N4→2.3b, N5→2.5b, discard-TOCTOU P3); **2.5b DONE** (fixture stage1 wiring default-off, `79f1e83..e2305d2`, 474/474 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms25b-review-r2.md`; **MS-2.5 stays OPEN** pending gate consumption + 2.3b readback; carries P3-1 freeze_marker default at wiring, P3-2 protocol recover, P3-3 recovery-window/contiguity, P3-4 cycle-level seq test); real D-02 enrollment and initial-head attestation remain owner-gated; **2.6a DONE** (constrained pure gate-report build, `d2808d6..002edb2`, 240/240 tests, R2 review PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms26a-review-r2.md`; **MS-2.6 stays OPEN** pending MS-2.5 committed generation + publication wiring; carries P3-7 audit-hook purity and P3-8 unconditional head injection at wiring). **M3 COMPLETE** (3.1–3.5 done; see MS-3 section), **M4 IN PROGRESS** (4.1 DONE at `64926bc`, 424/424 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms41-review-r2.md`).

Nothing below is counted as passed unless this section says so.

## 1. Roadmap

| # | Milestone | Plan source | Stage effect | Status |
| --- | --- | --- | --- | --- |
| MS-0 | Foundation and live census | Stage 0, M0 | G-0 closed; Stage 1 running | **DONE** (Stage 0, M0) / **LIVE** (Stage 1) |
| MS-1 | M1 close-out | M1 + gate report | Worker-safe code for Stage 2; cutover input | **CLOSED** (1.1–1.4 reviewed, not deployed) |
| MS-2 | G-1 evidence rebuild | M2 | Makes G-1 provable by the fixed verifier | **IN PROGRESS** (2.1, 2.2, 2.4 done) |
| MS-3 | Policy and reachability | M3 | G-2 measurement rules; Stage 3/4 legality | **DONE** (3.1–3.5; carries recorded in §MS-3) |
| MS-4 | Acceptance, cutover, new epoch | M4 | Deploys the candidate; Stage 2 decision | **IN PROGRESS** (4.1 done) |
| MS-5 | Stage 2 — reviewer/verifier | Plan §9 | G-2 | **HELD** |
| MS-6 | Stage 3 — panel/weekly | Plan §9 | G-3 | **HELD** |
| MS-7 | Stage 4 — publication | Plan §9 | G-4 | **HELD** |

**Unblocking chain.** M1 → worker-safe code for Stage 2. M2 → a G-1 that the fixed verifier can prove, which is the Stage 2 entry evidence. M3 → the G-2 cohort/measurement rule (Stage 2 exit) and the Stage 4 policy the plan requires before posting. M4 → deployment, a new evidence epoch, seven fresh cycles, and the owner's Stage 2 ruling. Stage 3 starts only after G-2; Stage 4 only after G-3 and the F-09 pilot authorization.

## 2. Definition of done — every code subtask

Run subtasks serially, one delegated agent per subtask.

1. **Spec first.** The task brief states inputs, outputs, invariants, lock/network boundaries and out-of-scope files. No code before the brief exists.
2. **Failing test first.** Run the named test on the parent commit or fixture and record the red output; it must fail for the intended reason, not an import or setup error.
3. **Implement the smallest change.** No unrelated schedule, admission, publication or G-1 changes.
4. **Green, then wider.** Named test passes; `cd tools/pr-review-loop && python3 -B -m unittest discover -s tests -v` exits 0 with no unexplained skips.
5. **Independent review by a different model than the author.** Every author and reviewer uses a free OpenCode model only: **an independent reviewer** or **an independent reviewer**. No paid model.
6. **Review covers the fix, not just the first patch.** The reviewer rules each clause MET/UNMET with the test or `file:line`; the author fixes findings; a fresh review task checks the follow-up. A fix nobody re-reviewed does not count as closed.
7. **Evidence retained.** Test name, red output, green output, commit SHA and review verdict are recorded in the task report.
8. **No live fixtures.** No live PR, production state, real unrelated PID, network or GitHub call; temp state dirs only.

## 3. Milestones

### MS-0 — Foundation and live census

**Goal:** the accepted baseline and the live hourly jobs that supply Stage 1 evidence.
**Status:** Stage 0 DONE, G-0 PASS, M0 DONE, Stage 1 LIVE, G-1 PASS on independent evidence.
**Depends on:** nothing.
**Unblocks:** everything; Stage 1 evidence is the input to MS-2 and MS-4.

**Subtasks:** none open. Recorded closures:

| ID | Closure | Evidence |
| --- | --- | --- |
| C-0.1 | Stage 0 + G-0 | Owner/coordinator ruling; plan §9 |
| C-0.2 | M0 baseline | `f54af98`, 23 input hashes, 13/13 baseline tests ([EVALUATION.md](EVALUATION.md)) |
| C-0.3 | Live Stage 1 jobs | Three labels, minutes 07/12/22 ([manage_stage1_launchd.sh:4–39](manage_stage1_launchd.sh)) |
| C-0.4 | G-1 independent pass | Coordinator record; verifier defects remain (MS-2) |

**Acceptance:** no work to run. Closures stand only as recorded; do not re-derive G-0/G-1 here.
**Owner decisions:** none.

### MS-1 — M1 close-out

**Goal:** accept the running-system fix and close all remaining M1 items before any Stage 2 worker exists.
**Status:** **CLOSED** at `b0fcc09` (1.1–1.4 done and independently reviewed; `ms14-review.md` PASS), 111 tests, **not deployed**. Carry `P3-NOTE-2` (`open_finding_ids`/`last_clean_round_slot` superseded-grant guard) into 5.1.
**Depends on:** MS-0.
**Unblocks:** the worker-safe cutover in MS-4; Stage 2 workers require this plus MS-4.5.

| ID | What | Findings | Test / eval first | Done when |
| --- | --- | --- | --- | --- |
| 1.1 | Patch census-owned fields on a leased row instead of rejecting the fleet generation: update head, leave lease bytes intact, do not mark vanished, let validation proceed. | P3-1 | New test: leased row + changed head → census `COMPLETE`, head updated, lease bytes identical, validation not `WAITING_ON_CENSUS`; red on `fb37b9a` (`PARTIAL`, `state_conflict`). | Red/green captured; DoD complete; `CUTOVER.md` P3-1 section updated to “fixed”; full suite green. |
| 1.2 | Apply the owner's P3-4 ruling (D-01): either accept and document the first-hour legacy receipt, or require a `census_generation` for receipts after a cutover marker. | P3-4 | Test asserting the chosen behaviour: legacy receipt `COMPLETE` with `census_generation: None`, or post-marker receipt rejected; extend `tests/test_legacy_compat.py`. | D-01 recorded; test red then green; `CUTOVER.md` states the rule; full suite green. |
| 1.3 | Independent gate re-review of the whole diff `0920149..HEAD`, covering 1.1/1.2 and the final `CUTOVER.md` wording. Re-run every closure claim in [m1-gate-report.md §7](.superpowers/sdd/SPEC/m1-gate-report.md) and the §2 break attempts in a `mktemp -d` state dir. | F-03, F-13, F-05, P3-2, P3-3; gate P2-1 | No new test; re-run cited tests and repros D/X plus the suite. Reviewer must differ from the M1 author model. | Report rules every L1–L4/S1–S3/T1–T3 clause and every P3 closure MET/UNMET with command output; zero open P1/P2; suite exit 0. **M1 accepted only on this report.** |
| 1.4 | Final-gate follow-ups (**CLOSED** at `b0fcc09`; reviewed PASS in `.superpowers/sdd/SPEC/ms14-review.md`). **P3-a:** reject generic `verdict`/`clean_rounds`/`last_judged_pin`/`last_clean_round_pin` writes on a superseded row (`e466231`). **P3-b:** a head-less REST item makes census `PARTIAL` and leaves leased/unleased rows intact (`0de8c80`). **P3-c:** write the D-01 marker only after the validation receipt is durable (`c5c8bc4`). Carry `P3-NOTE-2` (`open_finding_ids`/`last_clean_round_slot` guard) into 5.1. | P3-a, P3-b, P3-c | HeadlessCensusTests, LegacyCutoverTests, SupersededLeaseTests (red at `b72de95`, green at `b0fcc09`). | Done (1.4 committed & independently reviewed PASS). |

**Acceptance criteria**

- `python3 -B -m unittest discover -s tests -v` → exit 0, ≥90 tests, no unexplained skips; record the count.
- 1.1 test fails on `fb37b9a` and passes at HEAD; the failure message is the P3-1 rejection, not an error.
- 1.2 test passes and the same rule appears in `CUTOVER.md`.
- 1.3 report exists with a clause-by-clause table, zero open P1/P2, and the reviewer's model named.
- `git diff --stat fb37b9a..HEAD` touches only `pr_review_loop/`, `tests/` and `CUTOVER.md`; no launchd, ledger, gate-report or state files.

**Owner decisions:** D-01 (P3-4), needed by 1.2.

### MS-2 — M2: rebuild the G-1 decision from evidence

**Goal:** make G-1 decidable from one committed generation and an independent witness, and make the verifier reject the F-01/F-02 counterexamples.
**Status:** **IN PROGRESS** (**2.1 DONE** at `b9a49d3`, **2.2 DONE** at `b7e50a5`, **2.3a DONE** (offline witness client vs fake adapter, `29b8084..18d71e3`, 215/215 tests, R3 review PASS-WITH-CARRIES; **2.3b real enrollment owner-gated**), **2.4 DONE** at `62474e8`, **2.6a DONE** (constrained pure gate-report build at `002edb2`, 240/240 tests, R2 PASS-WITH-CARRIES; MS-2.6 OPEN pending 2.5 + publication wiring); **2.5a DONE** (fixture snapshot-commit module at `76adfbc`, 278/278 tests, R3 PASS-WITH-CARRIES); **2.5b DONE** (fixture stage1 wiring default-off at `e2305d2`, 474/474 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms25b-review-r2.md`); **2.6b DONE** (`c49d393`, 484/484 tests; F-06 closed: default/status-only zero-write, projected report behind `--publish-report`); MS-2.5 OPEN pending gate consumption + 2.3b readback.
**Depends on:** MS-1 (same branch, serial).
**Unblocks:** G-1 re-proof in MS-4.6; Stage 2 entry.

| ID | What | Findings | Test / eval first | Done when |
| --- | --- | --- | --- | --- |
| 2.1 | Switch all hourly keys to UTC (keep Chicago display/scheduling); bind census, validation and reconcile receipts plus ledger events to one generation ID, sorted-scope hash and sorted unique `(repo, PR, head)` hash; persist the census manifest; add generation to tracker/index metadata; keep old history readable but ineligible. | F-01 | `tests/test_stage1.py`: spring-forward, both fall-back hours, stale receipts, future timestamps, replay, mixed versions. | All cases pass; every hourly artifact carries one generation; old history cannot satisfy a window; suite green. **DONE** (`f82845f..b9a49d3`, 121/121 tests, independent review PASS in `.superpowers/sdd/SPEC/ms21-review-r2.md`; carry `P3-Note-8` into 2.4). |
| 2.2 | Population check in `verify_stage1_g1.py`: unique repo identities in the ruled 20, scope and Repos tab; bidirectional index/workbook vs manifest and checked PRs; counts and per-repo totals; reject missing tabs, blanks, duplicates, head changes, same-count substitutions; header-only passes only for a proven-empty population. | F-02 | `tests/test_stage1.py` with a fixed clock: each rejection case plus the proven-empty control. | Every negative fixture exits nonzero with the named reason; the empty control passes only with completeness proof. **DONE** (`4fbf6ce..b7e50a5`, 158/158 tests, independent review PASS in `.superpowers/sdd/SPEC/ms22-review-r2.md`). |
| 2.3 | Independent witness: enroll the owner-selected append-only store (D-02), verify the full chain against retained evidence, have the owner attest the initial head, then append each new sequence/hash/time/release/generation by monotonic CAS and read it back. **2.3a DONE** (offline client vs fake adapter: `pr_review_loop/witness.py`, `tests/test_witness.py`; `29b8084..18d71e3`, 215/215 tests zero skips; R1/R2/R3 independent reviews, R3 PASS-WITH-CARRIES with C1 landed at `18d71e3`). Carries to 2.3b: **C2** explicit writer credential + identity/scope assertion, never ambient `gh` auth (Handoff 8-E: no repo-resident credential pollution found); **P3-5** GitHub replica/transport-timeout/permission-rejection races. **2.3b** (real GitHub enrollment, Drive mirror copy, initial-head attestation) remains owner-gated. | F-07 | `tests/test_witness.py`: truncation with both mirrors rewritten, stale acknowledgement, retry after a lost acknowledgement, unavailable custody. | Hold+alert on every negative; a regressed or missing prior checkpoint can never be bootstrapped; readback equals the appended head. **2.3a done; 2.3b pending owner execution.** |
| 2.4 | Replace the permissive positive fixture with a pure `check_g1`: seven consecutive slots ending at the most recent due UTC hour (deadline minute 32), each ordered/unique `COMPLETE` census + validation, full coverage, no incomplete-enumeration vanish, chain verified, no discrepancies, witness matched, final tracker commit; any gap invalidates the window; no filesystem, network or process access. | F-01 | `tests/test_gate_policy.py`: one reconcile for seven censuses, missing middle, stale tail, duplicate success, pending current hour, positive seven. | Pure function passes positives, rejects every negative, and a test asserts no `open`/socket/subprocess use; stored PASS alone admits nothing. **DONE** (`16a0fd7..62474e8`, 192/192 tests, independent review PASS in `.superpowers/sdd/SPEC/ms24-review-r2.md`; `P3-Note-8` closed). |
| 2.5 | Snapshot commit: stage one immutable hourly bundle (manifests, outcomes, receipts, tracker artifacts, ledger head), hash the sorted name+digest list, bind the root to the checkpoint, then move the generation pointer after readback; a crash before commit cannot count; recover after acknowledgement by querying the same generation once. | F-07 | `tests/test_snapshot_commit.py`: altered outcomes with equal tuples, parallel refresh, crash before and after acknowledgement. | Unacknowledged generations never become current; historical roots verified on every gate check; hold on mismatch/missing bytes. **2.5a done** (fixture module `ecdfa4e..76adfbc`, 278 tests, R3 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms25a-review-r3.md`; carries N4→2.3b linearizable re-read, N5→2.5b single-writer, discard-TOCTOU quarantine P3). **2.5b done** (fixture stage1 wiring default-off, freeze inside `commit_generation` incl. recover, `79f1e83..e2305d2`, 474 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms25b-review-r2.md`; carries P3-1 freeze_marker default at wiring, P3-2 protocol recover, P3-3 recovery window/contiguity, P3-4 cycle-level seq test, N4/N5/TOCTOU). **MS-2.5 OPEN**: gate consumption (historical roots on every gate check) + 2.3b real readback remain. |
| 2.6 | Publish `g1_gate_report.json` from the committed generation; `--status-only` recomputes freshness without writing; record release, window, reasons, counts, head. **2.6a DONE** (pure projection + status-only + atomic publish seam, `d2808d6..002edb2`, 240/240 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms26a-review-r2.md`; carries P3-7 audit-hook purity, P3-8 unconditional head injection at wiring). **2.6b DONE** (`c49d393`, 484/484 tests, R-verdict APPROVED-WITH-CHANGES, record `.superpowers/sdd/SPEC/ms26b-review-r2.md`): `--publish-report` (default off) / `--report-dir`; **F-06 closed** — default and `--status-only` paths are now zero-write; the legacy raw-verdict `g1_gate_report.json` write is superseded by the projected report behind `--publish-report` (default off). Committed-generation binding remains open pending 2.5 gate consumption. | F-06 | `tests/test_gate_report.py`: replacement, failed publication, expired evidence, byte-identical status reads. | Status reads leave the report directory byte-identical; a stale/expired report cannot gate. **2.6a/2.6b done; 2.6 open pending committed-generation binding.** |

**Acceptance criteria**

- New/changed tests pass; `python3 -B -m unittest discover -s tests -v` exit 0.
- `python3 verify_stage1_g1.py --state-dir <fixture>` → nonzero on every F-01/F-02 negative fixture, 0 on the seven-slot positive fixture.
- `python3 verify_stage1_g1.py --state-dir <fixture> --status-only` exits 0 for `IN_PROGRESS` and leaves a directory hash unchanged.
- `python3 verify_ledger.py --ledger <ledger> --witness <head.json>` → exit 0 intact, exit 1 for truncation and for a rewritten mirror.
- Snapshot crash tests show no unacknowledged generation becomes current; checkpoint root equals bundle root.

**Owner decisions:** D-02 direction ruled (GitHub authoritative witness, Drive recovery mirror); custody/enrollment and initial-head attestation remain owner actions, needed by 2.3b and before cutover.

### MS-3 — M3: policy amendments and reachability

**Goal:** rule and encode the policies the later stages depend on, with pure tests before any scheduler or publication path.
**Status:** **COMPLETE** (**3.1 DONE** at `83de888`; **3.2 DONE** at `20a1867`; **3.3 DONE** at `eea3106`; **3.4 DONE** at `725b0b6`; **3.5 DONE** at `e5413c4`, 412/412 tests, review record `.superpowers/sdd/SPEC/ms35-review-r2.md`, D-05 confirmation recorded here and in the D-05 row below; carries: MS-3.1 C1/C2/C5–C9, MS-3.2 P3-3…P3-6, MS-3.3 P3-6 producer → Stage 4 + P3-1…P3-4, MS-3.4 R2-P3-1 mandatory now_utc at wiring + R2-P3-2…P3-5, MS-3.5 P3 string-exact guards/parser bleed). F-06 stays open under MS-2.6 by design.
**Depends on:** MS-2 (serial code base); owner rulings D-03…D-05.
**Unblocks:** G-2 measurement (Stage 2 exit), Stage 3 confirmation semantics, Stage 4 legality, accurate plan text.

| ID | What | Findings | Test / eval first | Done when |
| --- | --- | --- | --- | --- |
| 3.1 | Encode the one-confirmation-round policy: identical `(head, patch_id, base_tree)`, distinct completed pass IDs/seats, full reviewer+verifier work, triggered panel, passing oracle on both, retry dedupe, re-pin history only, changed head resets the pair, findings/failed evidence/changed pin invalidate, cap confirmation retries, weekly coverage invalidates on adverse evidence, retraction resets, parked admission blocked. | F-04 | `tests/test_gate_policy.py`: same-pin success, duplicate completion, rebase between rounds, oracle failure, weekly review after a clean pair, retraction, parked. | Every clause has a named test; plan §§4.1/5.2/9 amended by the approved text; no scheduler/publication path changed before its test exists. **DONE** (`1b15422..83de888`, 304/304 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms31-review-r2.md`; carries C1–C9). |
| 3.2 | Encode the G-2 cohort (D-04 as ratified): clock starts at `min(first census observation, head commit committer ts UTC)` clamped to now with source recorded; Chicago Monday–Monday weeks; UTC elapsed to valid verdict; carryover deduped by `(repo, pr, head_sha)` once per week; superseded is a miss only if unjudged; no clock pausing; parked head changes start on eligible exit; evaluate only after 24h maturity; unfinished = infinite; rank `ceil(0.95n)` with min n=10/week (at n≤19 the rule is effectively all-within-24h); ≤24h for two successive nonempty qualifying weeks; 100% valid pins; zero parked cycles. | F-10 | `tests/test_gate_policy.py`: unresolved Sunday arrival on Tuesday, empty week, 19 vs 20 with one miss, overdue carryover. | All cases pass; cohort rule is a pure function of ledger/state snapshot + clock; G-2 verdict needs two nonempty weeks. **DONE** (`2432ab3..20a1867`, 331/331 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms32-review-r2.md`; carries P3-3…P3-6). |
| 3.3 | Tracker-only park migration before Stage 4: inventory, then under PR lock move confirmed unpublished tracker parks to a revalidation queue once per migration ID+pin; preserve owner holds, quarantines and posted parks; ambiguous provenance → owner review; revalidate against current head and main; re-park only on confirmed posting. | F-08 | `tests/test_migration.py`: restart, stale head, mixed holds, duplicate intent. | Replay is inert; no posted or held PR is requeued; every migrated ID+pin appears once; suite green. **DONE** (`b1ce7d5..eea3106`, 361/361 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms33-review-r2.md`; carries P3-6 producer → Stage 4, P3-1…P3-4). |
| 3.4 | Encode the G-4 pilot policy: per-finding owner authorization, one non-gating issue comment, global cap of ten distinct findings including ambiguous sends, stop until ten maintainer dispositions, no response ≠ acceptance, ≥90% accepted over the latest 20 (min ten; unresolved blocks), ≤10% retracted in trailing 30 days at n≥10, immediate retraction alert/pause. | F-09 | `tests/test_gate_policy.py`: 9/10/20 samples, 9 accepted of 10, two disputes of ten, concurrent final reservations, missing responses. | Pure decision function; cap cannot be exceeded under concurrency; no automated approval/merge path exists. **DONE** (`812e902..725b0b6`, 405/405 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms34-review-r2.md`; carries R2-P3-1 mandatory `now_utc` at wiring + R2-P3-2…P3-5). `verify_g4.py` + owner sign-off remain MS-7.4. |
| 3.5 | Align the plan text and rendered checks: fixed 20-repo scope including both NeuroStrata repos; local XLSX plus JSON/CSV mirrors and optional cloud binding; separate the absent external sweep from Tier 1 ownership; validate rendered text, HTML structure, schedule count, absence of conflicting active claims; link to current evidence instead of a hard-coded passing status. | F-11, F-12, F-06 | `tests/test_docs.py`: repo count, both deep repos, nine cron rows, no stale “running/passing” claim; rendered-text assertions. | Doc tests pass; D-05 confirmation recorded; plan renders with 20 repos and 9 jobs and no unresolved capability claim. **DONE** (`fe236a9..e5413c4`, 412/412 tests; independent review APPROVED-WITH-CHANGES, P2 items fixed at `e5413c4` + this record; D-05 confirmation recorded in this row and §MS-3 status). |

**Acceptance criteria**

- `python3 -B -m unittest discover -s tests -v` exit 0; every M3 clause maps to a named test in `test_gate_policy.py`, `test_migration.py` or `test_docs.py`.
- `git diff` shows pure policy functions/tests land before any caller; scheduler/publication files untouched in this milestone.
- Doc test fails on the current text for each F-11/F-12/F-06 counterexample and passes after the edit.

**Owner decisions:** D-03 (F-04), D-04 (F-10), D-05 (F-11/F-12 scope and mirror contract).

### MS-4 — M4: acceptance, cutover, new epoch

**Goal:** prove the combined candidate, deploy it once under a single writer, and produce the evidence that permits a Stage 2 decision.
**Status:** **IN PROGRESS** (**4.1 DONE** at `64926bc`; **4.2 DONE-WITH-CARRIES** — independent judge zai-glm-5-3-flash signed at `b595e31`; **4.3 DONE** at `405cf85`; **4.4 DONE (rehearsal)** at `73f3cd2` + parent fixes, 449/449 tests, record `.superpowers/sdd/SPEC/ms44-review-r2.md`; carries: ms41 P3s, MS-3 carries C1–C9/P3s/R2-P3s, ms25a N4/N5, MS-1 P3-NOTE-2 → 5.1, MS-4.3 writer-lock + hardcoded ROOT → 4.5/separate authorized change, MS-4.4 freeze-wiring + release attestation → 2.5b/4.5).
**Depends on:** MS-1, MS-2, MS-3.
**Unblocks:** Stage 2 entry (with D-08).

| ID | What | Findings | Test / eval first | Done when |
| --- | --- | --- | --- | --- |
| 4.1 | Full-suite acceptance in the admitted checkout; replay historical evidence as diagnostics; inject every M1–M3 failure and compare old/new verdicts; retain output. | F-01…F-13, P3-1, P3-4 | Fault-injection matrix, one row per applicable ID, each with expected verdict. | Every row observed as specified; no injection silently passes; suite exit 0, no unexplained skips. **DONE** (`7f71d65..64926bc`, 424/424 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms41-review-r2.md`). |
| 4.2 | Independent correctness, testing and evaluation panel plus an independent judge; rule every ID. | All | Panel checklist against 4.1 output and the clause tables. | Every ID ruled; any unresolved applicable blocker holds the stage; judge signs the result. **DONE-WITH-CARRIES** (independent judge zai-glm-5-3-flash at `b595e31`, record `.superpowers/sdd/SPEC/ms42-judge-ruling.md`; every ID CLOSED-ON-BRANCH, zero open applicable P1/P2; blockers for 4.5/4.6 are owner-gated MS-2 items 2.3b/2.5b/2.6). |
| 4.3 | Rehearse `manage_stage1_launchd.sh:4–39` against an isolated destination: executable paths, script hashes, state compatibility, three labels, minutes 07/12/22; simulate overlap, interrupted switch and recovery. | — | `tests/test_launchd_rehearsal.py` with temp `HOME`; parse generated plists. | Plists match label/minute/path/hash; no file written under the real `~/Library/LaunchAgents`; overlap and interrupted-switch cases recover without two writers. **DONE** (`689d933..405cf85`, 436/436 tests, R2 PASS-WITH-CARRIES in `.superpowers/sdd/SPEC/ms43-review-r2.md`; carries: script writer-lock + hardcoded ROOT → 4.5/separate authorized change, snapshot-mtime flake N1). |
| 4.4 | Rehearse rollback: freeze promotion, retain all generations, revert only to a tested compatible monitoring release with unsafe signalling disabled, never restore stale state over the ledger; restart qualification after repair. | — | Rehearsal script/checklist in a temp state dir. | Rollback restores a writer without stale state; evidence is retained; no live rollback is performed. **DONE (rehearsal)** (`73f3cd2` + parent P3 fixes, 449/449 tests, review record `.superpowers/sdd/SPEC/ms44-review-r2.md`; carries: freeze wiring → 2.5b/4.5 checked path, monitoring-release attestation → 4.5). |
| 4.5 | Cutover: owner authorization, CUTOVER.md preflight (no sidecars, no row lease fields, index parses), drain old writers, prove no holder, start one release writer, switch. | — | Preflight commands from [CUTOVER.md](CUTOVER.md) run read-only against the live state dir. | No sidecar/row-lease hold is undecided; `lsof` shows no holder and no live job metadata; exactly one writer; switch time and new epoch recorded. Preflight must also disposition the MS-4.3 carries (script writer-lock accepted outcome recorded; hardcoded ROOT script change separately authorized or accepted). |
| 4.6 | Seven fresh production cycles on the new epoch: `COMPLETE` receipts, verified ledger + checkpoint, exact manifests, fixed-verifier G-1 re-run, independent sign-off; owner records the Stage 2 ruling. | F-01, F-02, F-07 | `verify_ledger.py`, `verify_stage1_g1.py`, checkpoint comparison, manifest diff. | 7/7 consecutive cycles complete; all three commands exit 0; manifests match; sign-off recorded; D-08 ruled. |

**Acceptance criteria**

- 4.1 matrix complete with command output per row; suite exit 0.
- 4.2 report has zero open applicable blockers and a named judge.
- 4.3 generated plists parse to exactly the three expected labels at 07/12/22 with the expected interpreter/script paths; real LaunchAgents directory hash unchanged.
- 4.5 preflight returns empty for sidecars and row lease fields; `lsof` empty; one writer PID recorded; epoch start recorded.
- 4.6 `python3 verify_stage1_g1.py --state-dir <live>` → 0 (7/7) under the fixed verifier; `python3 verify_ledger.py --ledger <live>/ledger.jsonl --witness <checkpoint-head>.json` → 0; checkpoint root equals the snapshot root.

**Owner decisions:** D-06 (legacy holds), D-07 (cutover authorization), D-08 (Stage 2 ruling).

### MS-5 — Stage 2: reviewer and verifier

**Goal:** deep/delta reviewer and verifier on the two deep-loop repos, `AWAITING_AUTHOR` armed on judged tracker records, verdicts to tracker and ledger, nothing posted (plan §§4, 6.1, 9).
**Status:** **HELD** until MS-4 and D-08.
**Depends on:** MS-4; D-03 (F-04) approved in MS-3.
**Unblocks:** G-2; Stage 3.

| ID | What | Findings | Test / eval first | Done when |
| --- | --- | --- | --- | --- |
| 5.1 | Deep/delta worker: queue admission in risk order, global 2 in-flight, lease TTL 30m / cap 4h / 5m heartbeat, fencing token checked on every mutation, single-flight, coalesce-never-backfill. | — | `tests/test_worker.py`: cap, expiry, queue order, missed slots, stale token. | Cap never exceeded; expiry fences once and queues/park at two attempts; no backfill; lease identity used by every write. |
| 5.2 | Reviewer seat and pin discipline: one independent reviewer per PR, tuple `(head, patch_id, base_tree)` at start, same-patch/base re-pin without re-review, `STALE` on substantive change. | — | `tests/test_pins.py`: pin at start, mid-review head change, re-authored commit, base change. | 100% of verdicts carry a tuple that existed at start; no verdict survives a base change; no post path. |
| 5.3 | Verifier and delta: first-hand re-check of load-bearing claims, whole-diff delta since the last pin, two consecutive clean rounds from distinct passes for `MERGE-READY`, reset on findings/retraction/pin change. | F-04 (policy) | `tests/test_delta.py`: uncited-line defect, clean-round reset, re-pin does not increment. | A new defect on an uncited line is caught by delta; clean rounds only from distinct passes; reset rules asserted. |
| 5.4 | `AWAITING_AUTHOR` arming and exits: arm on a judged record with open findings at pin; hourly census/validate only; cited-file, deterministic-source, description/comment, case-watch exits; one park exit per day; 7-day resurface line. | — | `tests/test_parking.py`: ambiguity re-queues, cited file vs lockfile, daily rate limit, case-watch promotion. | Parked PRs consume zero review cycles; every exit is ledger-recorded; no verdict is posted. |
| 5.5 | G-2 measurement and verifier: the F-10 cohort over live state, 24h maturity, p95, 100% pins, zero parked cycles, two consecutive nonempty weeks. | F-10 | `tests/test_g2.py` with the F-10 cases end to end; `verify_g2.py` positive/negative fixtures. | `python3 verify_g2.py --state-dir <live> --as-of <UTC>` exits 0 only on two qualifying weeks; per-week report stored. |

**Acceptance criteria**

- 5.1–5.4 tests pass; full suite exit 0.
- `verify_g2.py` → 0 on two consecutive nonempty qualifying weeks, nonzero on empty week, one miss in 20, p95 > 24h, any unpinned verdict, any parked cycle.
- Log/diff check shows zero publication API calls in Stage 2.
- Every verdict record includes `(head_sha, patch_id, base_tree_sha)`, seats and provenance.

**Owner decisions:** D-08 (entry); D-03 must already be recorded.

### MS-6 — Stage 3: panel and weekly pass

**Goal:** triggered panel plus weekly full pass with assessor, judge and external oracle; still nothing posted (plan §§4.2, 5.5, 7.4, 9).
**Status:** **HELD** until G-2.
**Depends on:** MS-5.
**Unblocks:** G-3; Stage 4.

| ID | What | Findings | Test / eval first | Done when |
| --- | --- | --- | --- | --- |
| 6.1 | Panel triggers (disagreement, second-pass consequential verdict, case watch, weekly pass), reason codes, 4/week cap, global 2 in-flight, deferral when capped. | — | `tests/test_panel.py`: each trigger, cap reached, non-watch deferral, new-PR no-panel control. | Only reason-coded triggers convene a panel; cap holds; no un-reasoned panel. |
| 6.2 | Assessor/judge plus `external_oracle` ledger object; emitter and gate downgrade any `MERGE-READY`/`DO NOT MERGE` without a passing oracle to `AWAITING_OWNER`. | — | `tests/test_oracle.py`: missing, FAIL, PASS, owner spot-check, downgrade. | No consequential verdict reaches a gate or publication without a passing oracle; provenance (seat, model, content hash) recorded. |
| 6.3 | `weekly-pass`: verdict for every admissible PR, off-PR mootness against `main` with landing SHA, parked PRs untouched. | — | `tests/test_weekly.py`: admissible set, MOOT with SHA, parked exclusion, unresolved finding retained. | 100% admissible coverage in the pass; every moot closure cites a landing SHA; zero parked touches. |
| 6.4 | G-3 verifier: one full weekly pass with full record schema per verdict, script rejection of consequential verdicts without oracle. | — | `tests/test_g3.py` negative fixtures per missing field and oracle; `verify_g3.py`. | `python3 verify_g3.py --state-dir <live> --week <id>` exits 0 on a complete pass and nonzero on every negative. |

**Acceptance criteria**

- `verify_g3.py` → 0 for one complete weekly pass; every missing-field/oracle fixture nonzero.
- Ledger shows panel reason codes and ≤4 panels in each week.
- Zero publication calls.
- Parked PRs have zero panel/weekly admissions.

**Owner decisions:** none new; R-03 and the oracle rule are already ruled.

### MS-7 — Stage 4: publication

**Goal:** non-gating issue comments by default under the four-step pipeline and TOCTOU rails; threads only on opt-in; retraction path; G-4 precision/dispute evidence (plan §§4.0a/b, 5.4, 7, 9).
**Status:** **HELD** until G-3 and D-09.
**Depends on:** MS-6; D-09 pilot authorization.
**Unblocks:** G-4 and steady-state publication.

| ID | What | Findings | Test / eval first | Done when |
| --- | --- | --- | --- | --- |
| 7.1 | Gate inventory (C-10) read before posting: rulesets, required checks, doc gates; refuse a comment form that would create a required-resolution object where not opted in; per-repo routing for the after-the-fact report. | — | `tests/test_gate_inventory.py`: missing ruleset, no-opt-in thread refusal, comment allowed, per-repo route. | No post occurs without a recorded inventory; refusal is explicit, never a silent downgrade. |
| 7.2 | Publish pipeline: write-ahead intent, four-step gate, hunk re-anchor, pre/post TOCTOU, text gate, ledger receipt (pin, base, IDs, hunk/text hashes, seat/model, oracle), wrapper forbids approve/request-changes/merge/close/reopen/auto-merge, after-the-fact report. | — | `tests/test_publish.py`: stale pin aborts, head raced, failed anchor → `UNANCHORED`+`STALE`, retry no double post, forbidden call rejected. | Every post has a full receipt and TOCTOU record; zero forbidden calls reach the API; duplicate retries are inert. |
| 7.3 | Threads and retraction: opt-in thread max one per head; correction comment quoting the claim; close follow-up with `retracted`; `resolveReviewThread` only for a bot thread matching a ledger retraction; `disputed_flag` set/clear; immediate alert; no autonomous un-retraction. | — | `tests/test_retraction.py`: retraction resolves bot thread, refuses foreign thread, disputed set/clear, un-retraction rejected. | Retracted thread cannot hold a merge gate; disputed share and flag match the ledger; owner alert recorded. |
| 7.4 | F-09 pilot and G-4: per-finding authorization, global cap ten, stop at ten dispositions, precision ≥90% over latest 20 (min ten), disputed ≤10% trailing 30 days at n≥10, pause on breach, no automated approval/merge. | F-09 | `tests/test_g4.py` plus the 3.4 policy fixtures end to end; `verify_g4.py`. | `python3 verify_g4.py --state-dir <live>` exits 0 only when receipts, precision and dispute thresholds hold; owner sign-off recorded; cap never exceeded. |

**Acceptance criteria**

- `verify_g4.py` → 0 on the pilot set with receipts, TOCTOU records, precision ≥90% (latest 20, min ten) and disputed ≤10% (trailing 30 days, n≥10).
- Wrapper audit log shows zero approve/request-changes/merge/close/reopen/auto-merge attempts permitted.
- Every retraction has a ledger event, a correction comment and a thread resolution only where applicable.
- No publication occurs without D-09 authorization and a gate inventory.

**Owner decisions:** D-09 (pilot authorization and cap).

## 4. Traceability

| Item | Sev | Where handled | Status |
| --- | --- | --- | --- |
| F-01 | P1 | 2.1, 2.4 | Closed on branch at 62474e8; not deployed |
| F-02 | P1 | 2.2 | Closed on branch at b7e50a5; not deployed |
| F-03 | P1 | MS-1; accepted by 1.3 at `f745cd7` | Closed on branch; not deployed |
| F-04 | P1 | 3.1; enforced 5.3/5.4 | Open |
| F-05 | P1 | MS-1; accepted by 1.3 at `f745cd7` | Closed on branch; not deployed |
| F-06 | P2 | 2.6, 3.5 | Open |
| F-07 | P2 | 2.3, 2.5 | Open |
| F-08 | P2 | 3.3 | Open |
| F-09 | P2 | 3.4, 7.4 | Open |
| F-10 | P2 | 3.2, 5.5 | Open |
| F-11 | P3 | 3.5 | **Closed on branch** at `e5413c4`; not deployed |
| F-12 | P3 | 3.5 | **Closed on branch** at `e5413c4` ("local contract stated; no cloud-sync claim"); not deployed |
| F-13 | P1 | MS-1; accepted by 1.3 at `f745cd7` | Closed on branch; not deployed |
| P3-1 | M1 P3 | 1.1 | Closed (1.3) |
| P3-4 | M1 P3 | 1.2 | Closed (1.3) |
| P3-a, P3-b, P3-c | M1 P3 | 1.4 | **Closed** (`b0fcc09`, reviewed PASS; carry `P3-NOTE-2` to 5.1) |
| G-0 | gate | MS-0 / C-0.1 | **PASS** (recorded) |
| G-1 | gate | 2.1–2.6; re-proof 4.6 | **PASS on independent evidence**; verifier proof pending |
| G-2 | gate | 5.5 | Not started |
| G-3 | gate | 6.4 | Not started |
| G-4 | gate | 7.4 | Not started |

M1 gate P3-2 and P3-3 were closed in the `fb37b9a` follow-up (`7ff42e6`, `ab3415d`) and are re-checked by 1.3; they have no separate open subtask.

## 5. Owner decisions, in blocking order

| ID | Decision | Blocks | Needed by | Default if undecided |
| --- | --- | --- | --- | --- |
| D-01 | P3-4: accept and document the first-hour legacy-receipt grace, or require a generation after a cutover marker. | 1.2, cutover preflight | MS-1.2 | **Ruled: accept and document**; bound to the cutover hour and single use. |
| D-02 | F-07 store: the GitHub checkpoint repository is the authoritative, separately administered append-only witness; a dedicated Drive folder is a non-authoritative, hash-verified recovery copy. One protected ref, fast-forward only, force-push and deletion blocked, empty bypass list; a dedicated non-admin writer identity with `contents:write` on that repository only (not the the review bot token). CAS = new commit's parent equals the previously read head, pushed non-force; duplicate `seq` with a different hash = hold, identical `(seq, entry_hash)` = idempotent retry. Record `(seq, entry_hash, ts_utc, release, generation, bundle_root)`; the gate reads GitHub only, requires exact head equality with the local ledger head, and holds on unavailable custody, regression, truncation or a missing prior checkpoint. Drive is never a gate input. Enrollment only after full-chain verification against retained evidence and owner attestation of the initial head; recovery only on an owner-declared incident after full-chain verification with a new epoch marker; never bootstrap from mirrors. An owner-held off-Mac signing key or custodian is an optional additional control whose feasibility the owner must state. | 2.3, 2.5, 4.6 | MS-2.3 (fixture builds may start now; real enrollment is owner-gated) | Hold real enrollment; 2.3/2.5 build against fixtures only; no cutover without an enrolled witness. |
| D-03 | F-04: one confirmation round after one clean full pass at the identical `(head_sha, patch_id, base_tree_sha)`, requiring a distinct completed pass ID and a distinct seat/model from the first round. A distinct diff commit cannot count: it is a new pin and starts a fresh first round, so plan §9's "or distinct diff commits" is struck. The panel trigger is the second-pass consequential verdict only. At most two infrastructure retries of the same confirmation pass per pin, then `AWAITING_OWNER`. A finding or failed oracle resets `clean_rounds = 0` and starts a new first round. Weekly adverse evidence invalidates readiness, a retraction resets both credits, and parked PRs are non-admissible. | 3.1, 5.3, 5.4 | MS-3.1 | Hold enforcement; Stage 2 cannot reach a second round by rule. |
| D-04 | G-2 cohort: the clock starts at `min(first census observation of the head, head commit committer timestamp UTC)` clamped to now, with the source recorded. A superseded observation is a miss only if unjudged. A valid verdict is a stored pin tuple with seat, an explicit findings array (empty only with a recorded no-findings decision) and a passing oracle where consequential. Carryover is deduped by `(repo, pr, head_sha)` and counted once per week. Minimum n = 10 observations per week; at n ≤ 19 `ceil(0.95n)` equals the maximum, so the rule is effectively all-within-24h. Unfinished counts as infinite; require two successive nonempty qualifying weeks, 100% valid pins and zero parked cycles. | 3.2, 5.5 | MS-3.2 | Hold G-2 measurement; Stage 2 cannot exit. |
| D-05 | F-11/F-12: tracker and owner surface cover 20 repos (R-04), review/deep 2 repos and posting/gate inventory the same 2. The tracker is a locally generated canonical XLSX with JSON/CSV mirrors; a Drive upload is optional, owner-initiated, hash-verified and never read for gate decisions. R-01 is amended to "the tracker is a locally generated artifact with an optional owner-facing Google Sheet; the Sheet is not a machine dependency". F-12 closes as "local contract stated; no cloud-sync claim". | 3.5 | MS-3.5 | **Ruled and recorded** (MS-3.5 DONE at `e5413c4`); local artifacts authoritative, Sheet optional surface. |
| D-06 | Legacy holds: a per-PR disposition for each `pr_lock/*.meta.json` and each row with legacy lease fields. If preflight re-measurement is empty, D-06 is moot. Otherwise the owner runs an owner-invoked, never-scheduled clearance tool: `--dry-run` by default prints the sidecar bytes, lease fields and liveness; `--apply` copies the sidecar to an evidence archive with a manifest and prints the exact owner-executed removal command. The tool never unlinks evidence (L1) and replay is inert. Held PRs stay held. | 4.5, affected Stage 2 PRs | MS-4.5 | Hold those PRs; no cutover with undecided holds. |
| D-07 | Cutover authorization is conditional on D-02 enrollment and initial-head attestation, D-06 dispositions recorded (or preflight empty), a declared window, old writers drained with no holder proven, exactly one release writer, and a rehearsed rollback. The 4.2 panel gate is zero open applicable P1/P2, every ID ruled, and judge sign-off. | 4.5, 4.6 | MS-4.5 | No deployment; live system unchanged. |
| D-08 | Stage 2 entry: rule G-1 on the post-cutover epoch after 4.6 — seven fresh `COMPLETE` cycles ending at the most recent due UTC hour (deadline :32), `verify_stage1_g1.py` exit 0, `verify_ledger.py` exit 0 against the external checkpoint, manifests match, checkpoint `bundle_root` equals the snapshot root, independent sign-off by a model different from the author, and D-03 recorded. P3-NOTE-2 must land before the first Stage 2 worker run, as a 5.1 gate. | 5.1 | MS-4.6 | Stage 2 stays held. |
| D-09 | F-09 pilot: per-finding owner authorization, one non-gating issue comment per finding, a global cap of ten distinct findings, stop at ten explicit dispositions, and no response is never acceptance. Precision is evaluated at n = 10 explicit dispositions for the pilot; N = 20 applies only after a separate ruling lifts the cap. A finding with no maintainer response matures to `NO_RESPONSE` after 30 days, is excluded from the precision numerator and denominator, and is reported as a non-response rate; if explicit dispositions are below ten the pilot is not evaluable and Stage 4 stays held for an owner ruling. Every retraction alerts the owner immediately, and publication pauses when the trailing-30-day disputed share exceeds 10% at n ≥ 10. `verify_g4.py` exit 0 plus owner sign-off. | 7.1–7.4 | MS-7.1 | No publication; Stage 4 stays held. |

**Open owner decisions: 0. Open owner action: 1 (D-02 custody/enrollment).**

## 6. Boundaries and residual risks

- MS-1 code is not live. Until 4.5, the live release still runs the old recovery path, and the 111-test result is branch evidence only.
- G-1's current pass rests on independently matched evidence. No automated proof exists until MS-2 and 4.6.
- Stage 2–4 work is HELD; this roadmap authorizes none of it.
- No live state was read to write this file. The live-side checks in 4.5, 4.6 and 5.5–7.4 run read-only, and only after the owner authorizes cutover (D-07); development subtasks never touch the deployed state directory.
