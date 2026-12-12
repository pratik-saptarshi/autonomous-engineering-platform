# Ralph × Warp Stage C prerequisites -- handoff

**Date:** 2026-12-11 (prepared), 2026-12-12 (revised)
**Branch:** `feat/ralph-stage-c-prereqs`, parented on `origin/develop` (`1d4332d9`)
**Condition source:** G-B gate ruling 2026-11-28 -- PASSED WITH CONDITIONS C1–C5
(matrix v0.5.10 register D-38; ruling note on `rw-prog`, Stage C entry note on
`rw-c06a.1`).
**Scope of this change:** C2 (live per-cycle spend metering + halt threshold)
and C3 (F-B9-1 `attests-existing` triage disposition) as clean, stdlib-only
Python modules with TDD unit tests. **Nothing here is wired into the live Ralph
loop by this change.**

## Environment honesty statement

The live Ralph runtime lives at `~/workspace/ralph` on a remote VM that is not
linked to this machine, together with the Muse DB table
`agent.agent_message_token_usage`. **That runtime was not available here, was
not run, and no remote runtime file was edited or even read.** Everything in
this change was built and verified in a read-only archive extract of
`origin/develop` (`1d4332d9`). The modules are written against the documented
contracts (SKILL.md, the C2/C3 notes on `rw-prog` / `rw-c06a.1`) so they can be
dropped into the runtime; the wiring below is a plan, not a performed change.

## What landed

| File | Purpose |
| --- | --- |
| `scripts/ralph_stage_c/__init__.py` | Package marker and scope statement |
| `scripts/ralph_stage_c/spend_meter.py` | C2: per-cycle token accounting, halt threshold, fail-closed decisions, cycle record + markdown summary |
| `scripts/ralph_stage_c/triage_attestation.py` | C3: triage disposition vocabulary incl. `attests-existing` keyed on `(failure_class, source_task, event_date)` |
| `scripts/tests/test_ralph_spend_meter.py` | 58 unit tests for C2 |
| `scripts/tests/test_ralph_triage_attestation.py` | 39 unit tests for C3 |
| `docs/plans/2026-12-11-ralph-stage-c-prereqs-handoff.md` | This document |

## C3 -- `attests-existing` triage disposition (F-B9-1)

**Problem it closes:** collection emits several spans attesting one event (a
verdict finding, its backlog thread, a learnings rule). Span-identity dedupe
does not fire on those, and the old vocabulary had no way to say "already
enumerated, different span", so REHEARSAL-1 left seven backlog signals
undecided. Admitting them would mint a second occurrence, breaking the law
*one event = one occurrence*.

**Vocabulary** (`DISPOSITIONS`):

| Disposition | Meaning | Mints an occurrence? |
| --- | --- | --- |
| `admit` | New event: no occurrence shares its same-event key | Yes, exactly one |
| `duplicate-by-span` | The span ID is already enumerated | No |
| `attests-existing` | Different span, same `(failure_class, source_task, event_date)` as an enumerated occurrence | No -- linked to the existing occurrence ID |
| `exclude` | Rejected by an explicit recorded reason, or by C1 (no usable evidence) | No |
| `fold` | Merged into a named, already-enumerated occurrence by an explicit selector | No |

**Key rules**

- Same-event identity is exactly `(failure_class, source_task, event_date)`
  (`same_event_key`). A match on that key with a different span is
  `attests-existing`; span identity is checked first so a re-offered span is
  always `duplicate-by-span`.
- Additional attestation provenance is appended to the existing occurrence
  (`Occurrence.attestations`), never dropped. Each entry keeps the raw claims,
  the C1 confidence classification and the usable evidence.
- C1 is honoured: an `H` attestation is classified fail-closed (treated as
  absent), an unverified `I'` is discounted, and a signal left with no usable
  evidence is `exclude`d. Raw claims are still preserved verbatim.
- Input is untrusted: missing/empty key fields, a malformed date, malformed
  attestations, a non-boolean `verified` or a non-mapping signal raise
  `ValidationError` and mutate nothing.

## C2 -- live per-cycle spend metering + halt threshold

**Problem it closes:** Stage B spent 101,483,716 tokens against an 11,781,569
cap because nobody metered spend while the build ran, so the stop rule never
fired. C2 meters each cycle with the ledger's own attribution method --
input + output tokens per `agent_id`.

**Usage source contract**

`CycleMeter(halt_threshold_tokens, usage_source, ...)` takes an injectable
source that resolves to:

- a SQLite database path, queried **read-only** (`mode=ro`) with
  `AGENT_MESSAGE_TOKEN_USAGE_SQL` (`SELECT agent_id, input_tokens,
  output_tokens, cycle_id FROM agent_message_token_usage`). With
  `SqliteUsageSource(..., sql=None)`, the default query inspects
  `PRAGMA table_info(agent_message_token_usage)`: an existing table without a
  `cycle_id` column falls back to `SELECT agent_id, input_tokens, output_tokens FROM agent_message_token_usage`; a 4-column table preserves `cycle_id`; a
  missing table still fails `SELECT` closed. A 3-column legacy table works
  without migration. A caller-supplied `sql` string is honored verbatim: no
  schema probe, rewriting, appended `WHERE`, or fallback. Use custom
  `WHERE`-scoped SQL only when desired; cycle scoping itself uses `cycle_id`
  when available.
- a JSON file: a list of rows, `{"rows": [...]}`, `{"usage": [...]}` or a
  single row object,
- or any object with a `.rows()` method / a list of rows, for tests and
  adapters.

Rows carry `agent_id`, `input_tokens`, `output_tokens`, and optionally
`cycle_id`. When any row carries a `cycle_id`, only rows for the metered cycle
count; if none match, the cycle is unmetered (never treated as zero).

**Decisions**

| Decision | Condition |
| --- | --- |
| `ALLOW` | Metered total strictly below `halt_threshold_tokens` |
| `HALT_THRESHOLD_REACHED` | Metered total `>=` the threshold (the boundary halts); sticky for the cycle |
| `UNMETERED_FAIL_CLOSED` | Source missing, unreadable, corrupt, error-reporting or unusable |

A missing or corrupt source never yields `0`: the record's `total_tokens`,
`input_tokens` and `output_tokens` are `null` and `agents` is empty. The
threshold is mandatory and must be a positive integer (a missing threshold is
a `TypeError`; `0`, negative, bool or non-integer is a `ValueError`).

**Emission:** `CycleRecord.to_json()` (deterministic: sorted keys, agents sorted
by `agent_id`, fixed key set) and `render_spend_summary()` (markdown, with a
per-agent table or an explicit "No per-agent attribution available.").

**CLI:** `python3 scripts/ralph_stage_c/spend_meter.py <source>
--halt-threshold-tokens N [--cycle-id ID] [--watermark-tokens N]
[--json-out FILE] [--markdown-out FILE]` -- exit 0 allow, 1 halt, 3 unmetered,
2 invalid configuration.

## Drop-in wiring into `~/workspace/ralph` (remote VM -- not performed)

These steps are for whoever has the VM session; each needs the runtime's own
review because `~/workspace/ralph` is not versioned by this repository.

1. **Copy the modules** into the runtime tree (e.g.
   `~/workspace/ralph/lib/ralph_stage_c/`) from this branch, keeping the two
   module files together. They are stdlib-only (Python 3.11+; verified on
   3.15.3) and import nothing from AEP.
2. **C2 in the cycle runner** (`bin/` entry that drives one iteration):
   - Before the iteration, construct
     `CycleMeter(cap, SqliteUsageSource(<Muse DB path>), cycle_id=<cycle id>,
     watermark_tokens=<production watermark>)`.
   - After each subagent/message completes, call `meter()` again. The source
     is re-read; `total_tokens` and per-agent attribution are recomputed from
     scratch for the current snapshot; repeated reads do not accumulate or
     double-count. Appended rows contribute only their own tokens/messages;
     shrunk or cleared snapshots replace prior attribution. `_halted`,
     `_unmetered`, and `_reason` remain sticky; `UNMETERED_FAIL_CLOSED`
     retains null totals and empty agents. Stop the cycle on any non-`ALLOW`
     decision: `HALT_THRESHOLD_REACHED` stops the loop and reports;
     `UNMETERED_FAIL_CLOSED` stops the loop and reports the meter error -- it
     must never be read as "spend 0".
   - Write `meter.record().to_json()` next to the cycle's other artifacts and
     append `render_spend_summary(...)` to the run report, so every cycle
     record carries its spend line (the C2 requirement).
   - Cycle scoping uses `cycle_id` when available. Legacy tables without a
     `cycle_id` column contain untagged rows; caller-supplied SQL may scope
     externally, but the meter itself relies on row `cycle_id` when present.
3. **C3 in triage** (the collector→triage step):
   - Replace the ad-hoc span set with a `TriageLog` for the run.
   - For each collected signal, build `TriageSignal.from_mapping(...)` from the
     collector's fields (span id, failure class, source task, event date,
     source, attestation classes, extra provenance) and call `log.triage(...)`,
     passing `exclude_reason`/`fold_into` where the policy names them.
   - Treat `ValidationError` as a failed signal: record it and re-queue it;
     never admit on a missing key field.
   - Persist `decision.to_record()` per signal; occurrences are the digest
     input, so `attests-existing` must not add one.
4. **Backfill the seven REHEARSAL-1 backlog signals** through the new triage
   against the existing occurrence; expect 7× `attests-existing` and no new
   occurrence (the unit test
   `AttestsExistingTests.test_rehearsal_seven_undecided_backlog_signals_attest_one_occurrence`
   mirrors this).
5. **Keep C1 in force** until the owner-key fix lands: pass attestation classes
   through unchanged; the module applies H-absent / I'-discounted itself.

## Open owner decisions

| # | Decision | State |
| --- | --- | --- |
| C1 | Owner-key attestation mechanism + key custody | Open (G-B owner decision 3). Until it lands H is absent and I' is discounted -- the modules implement that posture. |
| Stage C cap | Numeric per-cycle halt threshold | Open (G-B owner decision 5, "Stage C per-cycle caps"). The meter requires the number; nothing here picks it. |
| rw-prog decision 8 | Regrade acceptance as the headline count | Recorded as still open in the G-B ruling. |
| Cycle 1 watermark | Initialise the production watermark as an owner-visible act | Not done; it has never been initialised. `watermark_tokens` is carried into every cycle record for that act. |

## Verification (this machine, clean archive extracts; base `origin/develop` `1d4332d9` + remediation)

- `python3 -B -m unittest discover -s scripts/tests -p 'test_ralph_*.py' -v`
  -- exit 0, **Ran 97 tests**, `OK`, **0 failures / 0 errors / 0 skips**.
  Spend tests: **58** (originally 48 + F1 4 + F2 4 + F3 2). Triage tests:
  **39**. Remaining `test_ralph_*` count in this run: **0**.
- `python3 -B -m unittest discover -s scripts/tests -p 'test_ralph_spend_meter.py' -v`
  -- exit 0, **Ran 58 tests**, `OK`.
- `python3 -B -m unittest discover -s scripts/tests -p 'test_ralph_triage_attestation.py' -v`
  -- exit 0, **Ran 39 tests**, `OK`.
- `./scripts/actionlint.sh` from repository root -- exit 0, pinned binary
  checksum verified, **9 workflow files** linted; no workflows changed.
- Full `scripts/tests` figures are cited only if separately verified on a clean
  archive extract; no full-suite count is claimed in this section.

## Residual risks

- The wiring above is untested against the real runtime: no end-to-end cycle
  has run with the meter or the new triage.
- The SQLite query assumes the table's column names as recorded on `rw-prog`;
  the live schema was not inspected from here.
- The cycle-scoping heuristic (any tagged row switches to strict cycle
  filtering) is a contract choice to review on the VM.
