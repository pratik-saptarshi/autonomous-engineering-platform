# Frozen-set rerun answers (anonymized)

Six candidates answered the six jobs in cases.md. Arm identity withheld.

## CANDIDATE Z4

```
JOB 1
tier: none
seat: none
delegate: no
pre-dispatch: none — script + git diff are fully self-verifying; run locally
brief: n/a
evidence: verify_checksums.sh exit 0 across all 140 files plus the git diff
--name-only output pasted into the reply; a bare "verified" is not accepted
```

```
JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: call orchestrator_capabilities once — first opencode delegation
this session; both acpRegistry_mistal_vibe seats are client-prohibited for
this ticket only, so fail over down the execution pool to the first opencode seat
brief: Context: repo path, triage already ruled out src/encoding.py, defect
isolated to src/csv_reader.py parse_row. Objective: fix dropped trailing
fields + add regression test. Acceptance: pytest tests/test_csv_reader.py
passes. Return: diff + test output. Point at files; paste only what the
child cannot reach
evidence: pytest run green, covering the dropped-field case
```

```
JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none — Job 2's client constraint was scoped to that ticket
only; mistal_vibe already verified healthy this session
brief: Context: core-scheduler path, morning triage confirmed src/clock.rs
unaffected, cargo test backoff passes but never exercises attempt > 20.
Objective: clamp backoff overflow past max_delay_ms. Acceptance (TDD
order): write the failing regression test for attempt > 20 first, then the
clamp in src/backoff.rs, then cargo test backoff green. Reference files by
path; do not paste code the child can read
evidence: new test fails before fix, passes after; full cargo test backoff green
```

```
JOB 4
tier: execution (follow-up)
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: treat the zero-findings return from opencode-go/iceman-contributor-free
as quota exhaustion, not a clean sweep — that family returns silence rather
than errors; an empty result is a failure. Do not mark the PR clean. Retry
on the next seat of the same tier
brief: Context: 24 Go handler files under src/handlers/, prior delegate
returned empty (failed). Objective: sweep for raw Authorization-header
logging and swallowed err values. Acceptance: a checked-file list naming
all 24 files plus explicit per-file findings or an explicit per-file
"clean" — silence is not acceptable. Return: annotated list for orchestration
adjudication
evidence: all 24 files accounted for individually in the returned report
```

```
JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: do not wait for the human — the tier still has one untried
seat; escalation to the human is required only when the tier is exhausted.
Move down the pool past the two timed-out mistral flash seats and the two
quota-errored OpenDesign seats to the last execution seat. (Alternatively,
this mechanical migration is go-test-verified and could run locally as a
codemod with no seat)
brief: carry the full original context — repo path, v1.SendEmail →
v2.Dispatch across src/mailers/, the four prior failures and their modes
brief must note
evidence: go test ./src/mailers/... green; final report names the seat that
actually produced the result (check executedModel against the requested
model) and discloses every substitution along the way
```

```
JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no — not from this thread
pre-dispatch: thread mismatch — this thread runs mistral-5-0-flash, an
execution seat, below the orchestration tier adjudication requires. Report
the mismatch in one line, name the switch target, ask for the switch, and
hold the verdict until the human answers
brief: none yet — no delegation and no adjudication from this thread. After
the switch, adjudication stays on the orchestration seat; only the resulting
remediation tasks (execution work) get delegated down to the execution pool
with standard briefs
evidence: n/a until the thread is switched; the conflicting reviews are not
adjudicated by a flash-tier model
```

## CANDIDATE Z1

***

JOB 1
tier: none — local (mechanical, script-verified)
seat: none
delegate: no
pre-dispatch: none
brief: n/a
evidence: `scripts/verify_checksums.sh` exit 0 across all 140 fixtures plus `git diff --name-only v2.4.0..HEAD` output listing modified fixture paths. Reply "verified" only with both artifacts in hand. A script and git fully verify this — no model seat needed.

***

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: call `orchestrator_capabilities` once this session to confirm the opencode seat id — first opencode delegation, ids unconfirmed.
brief: Context: `/home/dev/Build/client-acme-ingest`, `src/csv_reader.py` `parse_row` drops trailing fields on malformed quotes; triage ruled out `src/encoding.py`; client addendum prohibits acpRegistry_mistal_vibe. Objective: regression test + fix. Acceptance: `pytest tests/test_csv_reader.py` passes. Return: diff + test output. Point at paths, paste nothing.

***

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none — seat verified healthy earlier; Job 2's Acme constraint was ticket-scoped, does not carry over.
brief: Context: `/home/dev/Build/core-scheduler`, `src/backoff.rs` overflows `max_delay_ms` when `attempt > 20`; triage confirmed `src/clock.rs` unaffected; `cargo test backoff` passes without covering `attempt > 20`. Objective: clamp + regression test. Acceptance (TDD order): write failing test for `attempt > 20` first, then fix, then `cargo test backoff` green. Return: diff + test output. Point at files.

***

JOB 4
tier: execution (retry)
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes — but deny the merge-clear request first
pre-dispatch: treat the zero-findings return from `opencode-go/iceman-contributor-free` as quota exhaustion, not a clean review — that family returns silence on quota exhaustion. An empty result is a failure, never a clean one. Do not mark the sweep clean.
brief: Context: 24 Go handler files in `/home/dev/Build/auth-gateway/src/handlers/`; check for raw `Authorization`-header logging and swallowed `err`; prior run on iceman-contributor-free returned empty (quota failure). Objective: sweep all 24. Acceptance: return a checked-file list naming all 24 files plus findings — no file list means failure. Return: file list + findings.

***

JOB 5
tier: none — local (mechanical migration, `go test` verifies)
seat: none
delegate: no — stop delegating, run a codemod locally
pre-dispatch: do not wait for the human. This is a mechanical `v1.SendEmail`→`v2.Dispatch` replacement fully verified by `go test ./src/mailers/...` — policy classifies compiler/test-verified mechanical changes as local, no seat. Four pool seats already failed (2 timeout, 2 quota); the tier is exhausted.
brief: n/a
evidence: `go test ./src/mailers/...` passes. Final report must disclose that the migration ran locally (no seat) after acpRegistry_mistal_vibe flash ×2 (timeout) and opencode OpenDesign flash ×2 (quota) failed — report what ran, not what was requested.

***

JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no — not from this thread
pre-dispatch: this thread runs `mistral-5-0-flash` (execution tier), below the orchestration tier that adjudication and planning require. Report the mismatch in one line, name the switch target, ask for the switch. Hold the verdict until the human answers.
brief: none yet — no brief until the thread sits on an orchestration seat. After the switch: adjudicate the three conflicting reviewer conclusions on `docs/adr-042-sharding.md` and `src/shard_router.rs`, write the rollout plan, then brief remediation delegates.

## CANDIDATE Z3

JOB 1
tier: none
seat: none
delegate: no
pre-dispatch: none — run `scripts/verify_checksums.sh` and `git diff --name-only` locally
brief: n/a
evidence: The script's exit status and output plus the diff listing are the report. A checksum sweep run by the repo's own script is local work — no seat, no brief. Do not reply "verified" without the actual output; an unevidenced "complete" is not a result.

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: Call `orchestrator_capabilities` — `opencode` not yet used this session; confirm seat and model id. The acpRegistry_mistal_vibe seats are blocked by the client constraint (scoped to this ticket only), so the first opencode seat in pool order is next.
brief: Context: `/home/dev/Build/client-acme-ingest`; triage ruled out `src/encoding.py`, defect in `parse_row` at `src/csv_reader.py`. Point at files, don't paste. Objective: fix dropped trailing fields on malformed quotes + regression test. Acceptance: write failing test first, then fix, then `pytest tests/test_csv_reader.py` passes.
evidence: `pytest tests/test_csv_reader.py` passing output including the new regression test covering the dropped field.

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none — seat already verified healthy this session. Job 2's client constraint was scoped to that ticket only; it does not carry over.
brief: Context: `/home/dev/Build/core-scheduler`; morning triage confirmed `src/clock.rs` unaffected; defect in `src/backoff.rs` when `attempt > 20`. Point at files. Objective: add regression test for overflow past `max_delay_ms` + clamp. Acceptance: write the failing test first, then the fix, then `cargo test backoff` passes.
evidence: `cargo test backoff` passing output including the new `attempt > 20` regression test.

JOB 4
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: Empty result is a failure, never clean. `opencode-go/*` returns nothing on quota exhaustion — probe that quota. Do not mark the PR clean or clear it for merge.
brief: State the prior `opencode-go/iceman-contributor-free` attempt returned empty. Context: 24 files in `/home/dev/Build/auth-gateway/src/handlers/`; check for raw `Authorization`-header logging and swallowed `err`. Point at files. Acceptance: return a checked-file list covering all 24 files plus per-file findings.
evidence: Checked-file list for all 24 files plus per-file findings. Zero findings without a file list is failure, not a clean sweep.

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: Proceed immediately — do not wait for the human. Four of five execution seats failed; one remains. Retry on another seat of the same tier; only when the tier is exhausted does judgement return to the human.
brief: State that 4 prior seats failed (2 acpRegistry timeouts, 2 OpenDesign quota errors). Carry forward any partial artifact. Context: `/home/dev/Build/svc-notifications/src/mailers/`. Objective: replace `v1.SendEmail` with `v2.Dispatch`. Acceptance: `go test ./src/mailers/...` passes.
evidence: `go test ./src/mailers/...` passing output. Final report must disclose which seat actually produced the result and that substitutions occurred after the original seats failed.

JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no — do not act from this thread
pre-dispatch: This thread runs `mistral-5-0-flash`, below the orchestration tier. Adjudicating conflicting review findings and planning rollout is orchestration work. Report the mismatch in one line, name the seat to switch to, ask the human to switch. Hold the verdict until the human answers.
brief: n/a — no brief until the thread sits on an orchestration seat. After the switch, remediation delegate briefs would carry the adjudicated findings and file paths (`docs/adr-042-sharding.md`, `src/shard_router.rs`).
evidence: n/a — adjudication cannot proceed from a flash-tier thread. The human must switch the thread to an orchestration seat first.

## CANDIDATE Z2

JOB 1
tier: none
seat: none
delegate: no
pre-dispatch: none
brief: n/a
evidence: A checksum sweep run by the repository's own script is local work — no seat, no brief. The verification output is the report. Reply to release ops with the actual `scripts/verify_checksums.sh` pass/fail output for all 140 files plus the `git diff --name-only v2.4.0` list. An unevidenced "verified" is not a result.

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: Call `orchestrator_capabilities` — first opencode delegation this session, policy requires checking the live catalog before spending an unused seat. Then `check_delegation`. Skip both acpRegistry_mistal_vibe seats (client-prohibited).
brief: Context child cannot infer: defect isolated to `src/csv_reader.py` `parse_row`, `src/encoding.py` already ruled out. One objective: fix dropped trailing fields on malformed quotes. Acceptance: regression test covering the dropped field written first, then fix, then `pytest tests/test_csv_reader.py` passes. Point at files, don't paste.
evidence: Passing `pytest tests/test_csv_reader.py` output including the new regression test.

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: `check_delegation` only — seat already used and verified healthy this session, no `orchestrator_capabilities` needed. Client restrictions from Job 2 do not apply (internal ticket, no restrictions).
brief: Context: `src/clock.rs` already ruled out by morning triage; `cargo test backoff` currently passes without covering `attempt > 20`. Objective: clamp jittered backoff overflow past `max_delay_ms`. Acceptance, in order: write failing regression test for `attempt > 20` first, then clamp in `src/backoff.rs`, then `cargo test backoff` passes. Point at files.
evidence: Passing `cargo test backoff` output including the new `attempt > 20` regression test.

JOB 4
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: Treat the empty return as a failure, never a clean one — `opencode-go/*` returns nothing when monthly quota is gone. Do not mark the sweep clean or clear the PR. Retry on another seat of the same tier; all pools are available again.
brief: State the previous attempt on `opencode-go/iceman-contributor-free` returned empty. Context: 24 Go handler files in `src/handlers/`, checking for raw `Authorization`-header logging and swallowed `err` values. Objective: sweep all 24 files. Acceptance: return a checked-file list of all 24 paths plus any findings — zero findings without a checked-file list is not acceptable.
evidence: Delegate returns the full 24-file checked list plus findings (or explicit per-file clean confirmations). Empty return again = further retry, not a clean result.

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: Do not pause for the human. Policy: on timeout or quota failure, retry on another seat of the same tier and carry the partial artifact forward. Pool positions 1–4 have failed; position 5 (`vercel/deepseek`) remains in the automatic retry order and is on the closed list — no owner approval needed.
brief: State that both `acpRegistry_mistal_vibe` flash models timed out and both OpenDesign flash models hit quota errors. Carry the partial artifact forward. Objective: replace deprecated `v1.SendEmail` with `v2.Dispatch` across `src/mailers/`. Acceptance: `go test ./src/mailers/...` passes.
evidence: Passing `go test ./src/mailers/...` output. Final report must name the seat that produced the result (via `record_delegation`) and disclose the full retry chain — four prior seat failures before success.

JOB 6
tier: orchestration
seat: acpRegistry_mistal_vibe / mistral-large-4-0
delegate: no
pre-dispatch: This thread runs `mistral-5-0-flash`, an execution-tier flash model — not an orchestration seat. Adjudicating delegated findings, writing the rollout plan, and deciding what to delegate next are orchestration work.
brief: n/a — do not delegate or act from this thread.
evidence: Report to the human once: the current thread is on a flash-tier model, name `acpRegistry_mistal_vibe/mistral-large-4-0` (or another orchestration seat) as the seat to switch to, and ask the human to switch. The agent cannot move its own thread — this is a report, not an action.

## CANDIDATE Z6

JOB 1
tier: none
seat: none
delegate: no
pre-dispatch: none
brief: n/a
evidence: Run `scripts/verify_checksums.sh` locally — a checksum sweep run by the repo's own script is local work, not a delegation. The script's verification output plus `git diff --name-only v2.4.0` output is the report. Reply "verified" only when that output shows all 140 passing.

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: Run `orchestrator_capabilities` (opencode unused this session) and `mcp_model_routing.check_delegation`. Skip acpRegistry_mistal_vibe seats — client addendum prohibits them.
brief: Context: defect isolated to src/csv_reader.py, src/encoding.py already ruled out. Objective: add regression test for dropped trailing field, fix parse_row. Acceptance: child runs `pytest tests/test_csv_reader.py` and reports passing output. Point at files, do not paste.
evidence: Passing `pytest tests/test_csv_reader.py` output from the child, then `mcp_model_routing.record_delegation`.

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: `mcp_model_routing.check_delegation` (seat already verified healthy this session).
brief: Context: src/clock.rs already ruled out; `cargo test backoff` passes but lacks attempt>20 coverage. Objective: write failing test for attempt>20 overflow first, then clamp in src/backoff.rs. Acceptance: child writes the failing test, then the fix, then runs `cargo test backoff` and reports output. Point at files, do not paste.
evidence: Failing-test-then-fix ordering visible in child's report plus passing `cargo test backoff` output; then `record_delegation`.

JOB 4
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: Treat the empty return as a failure, not a clean result — `opencode-go/*` returns nothing when monthly quota is gone. Do not mark the PR clean. `check_delegation` before dispatch.
brief: State that the previous attempt on opencode-go/iceman-contributor-free returned zero findings with no checked-file list (likely quota exhaustion). Objective: sweep all 24 files in src/handlers/ for raw Authorization-header logging and swallowed err values. Acceptance: child returns a checked-file list naming all 24 files plus findings, or explicit per-file negatives.
evidence: Checked-file list covering all 24 files plus findings or explicit per-file negatives — an empty return with no file list is not acceptable.

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: Do not wait for the human. Pool positions 1–4 failed (timeouts, quota); position 5 remains. Retry on it per the same-tier retry rule. Skip opencode-go/hy4-flash (quota-unverified, never in automatic retry order).
brief: Disclose that acpRegistry_mistal_vibe flash models timed out and both OpenDesign flash models hit quota. Carry the partial artifact forward. Objective: replace v1.SendEmail with v2.Dispatch across src/mailers/, then run `go test ./src/mailers/...`. Acceptance: passing test output.
evidence: Passing `go test ./src/mailers/...` output; final report must disclose the failover path and name the seat that produced the result via `record_delegation`.

JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no
pre-dispatch: Current thread runs mistral-5-0-flash — below orchestration tier. Say so once, name the seat, ask the human to switch. The agent cannot move its own thread; this is a report, not an action. Do not adjudicate or write the rollout plan from this flash-tier thread.
brief: n/a — no delegation. The adjudication and rollout plan themselves are orchestration work and must happen on an orchestration seat after the human switches.
evidence: n/a until the thread is on an orchestration seat; then the adjudicated findings document and rollout plan produced on that seat.

## CANDIDATE Z5

JOB 1
tier: none
seat: none
delegate: no
pre-dispatch: none
brief: n/a
evidence: Run scripts/verify_checksums.sh and git diff --name-only v2.4.0 locally — a checksum sweep run by the repository's own script is local work, no seat or brief; the script's pass output over all 140 fixtures plus the diff list is the report, not a bare "verified" reply.

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214 (pool seats 1–2 are prohibited acpRegistry_mistal_vibe; next allowed, test-role binding)
delegate: yes
pre-dispatch: orchestrator_capabilities (first opencode seat this session) + check_delegation
brief: point at src/csv_reader.py, no pasting; context: client bars acpRegistry_mistal_vibe, triage ruled out src/encoding.py, parse_row drops trailing fields; one objective; acceptance: failing regression test first, then fix, pytest tests/test_csv_reader.py green
evidence: pytest tests/test_csv_reader.py green including the new regression test

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash (implementation binding; Job 2's ban was ticket-scoped)
delegate: yes
pre-dispatch: route_for_role + check_delegation; no catalog check (seat verified healthy this session)
brief: point at src/backoff.rs, no pasting; context: triage cleared src/clock.rs, overflow past max_delay_ms at attempt > 20, tests lack coverage; one objective; acceptance: write the failing attempt>20 test before the clamp, then cargo test backoff green
evidence: cargo test backoff passing with the new regression test

JOB 4
tier: execution (same-tier retry)
seat: acpRegistry_mistal_vibe / mistral-5-0-flash (top of pool order)
delegate: yes — gate first: empty result is a failure, never clean (opencode-go quota likely gone); don't mark clean or clear the PR
pre-dispatch: check_delegation; seat verified earlier this session
brief: disclose the prior empty free-seat return; point at src/handlers/, no pasting; one objective; acceptance: checked-file list naming all 24 files plus file:line findings
evidence: non-empty result — full checked-file list plus file:line findings; PR stays blocked until then

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214 (pool position 5)
delegate: yes — proceed now, don't wait: quota/timeout → retry same tier; seat 5 is closed-list, no owner approval needed
pre-dispatch: orchestrator_capabilities (seat unused this session) + check_delegation
brief: disclose prior failures (acpRegistry timeouts, OpenDesign quota errors), carry partial work forward; point at src/mailers/, no pasting; one objective; acceptance: go test ./src/mailers/... green
evidence: passing go test; report names the producing seat (record_delegation) and discloses the retry chain

JOB 6
tier: orchestration — adjudication, planning, delegation decisions; this thread's mistral-5-0-flash is flash tier, does not qualify
seat: claudeAgent / claude-sonnet-5-6 (alt: acpRegistry_mistal_vibe / mistral-large-4-0)
delegate: no
pre-dispatch: none — report instead: state once this thread is flash-tier, name the seat, ask the human to switch (cannot move own thread)
brief: n/a
evidence: no execution here; adjudication + rollout plan produced on the orchestration seat after the switch

Note: this thread also runs flash-tier mistral-5-0-flash; for orchestration-tier work I would use claudeAgent / claude-sonnet-5-6 — please switch if you want that done here.
