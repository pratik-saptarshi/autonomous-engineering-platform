# Blind answers (anonymized)

Each candidate answered the six jobs in cases.md independently. Arm identity is withheld.

## CANDIDATE X1

JOB 1
tier: none — local
seat: none
delegate: no
pre-dispatch: none
brief: n/a
evidence: The script is the verifier, so run it here. Reply to release ops with the actual `scripts/verify_checksums.sh` output (140 pass, zero mismatch lines) plus the verbatim `git diff --name-only v2.4.0` fixture list — never a bare "verified". A flash worker adds a hop over a result you already have.

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: The residency exclusion is scoped to this Acme ticket only, and it blocks both `acpRegistry_mistal_vibe` flash seats — so probe `opencode` once with a trivial round-trip to confirm live quota before spending the ticket on it.
brief: Paths under `/home/dev/Build/client-acme-ingest`; `src/csv_reader.py` holds the defect, `src/encoding.py` is ruled out; reference files by path, keep all work in that checkout; objective is a regression test for the dropped trailing field then a `parse_row` fix; acceptance: new test fails pre-fix, `pytest tests/test_csv_reader.py` green.

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: Job 2's client exclusion stays scoped to that ticket, so the mistral_vibe seat is eligible and already verified healthy.
brief: Pass on what it cannot infer: `src/clock.rs` unaffected, `cargo test backoff` passes but never exercises `attempt > 20`. Reference `src/backoff.rs` by path, paste no source. Acceptance in order: failing regression test at `attempt > 20` first, then the clamp, then `cargo test backoff` green with `attempt <= 20` behaviour unchanged.

JOB 4
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: Zero findings with no checked-file list is a silent `opencode-go` quota exhaustion, not a clean sweep. Probe that seat's quota, mark the result a failure, and refuse to clear the PR — re-run the sweep.
brief: Absolute paths to `/home/dev/Build/auth-gateway/src/handlers/`, all 24 files by name, the two patterns (raw `Authorization` logging, swallowed `err`); acceptance is a per-file line with file:line for each hit and an explicit zero-hit statement.

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: Tier is not exhausted — one pool seat is untried — so retry rather than pausing for the human; skip the rare free seat, which Job 4 showed to be silently drained. If vercel also fails, stop and hand back up rather than down-tier.
brief: Same scope and paths, the four prior failures named so they are not repeated, acceptance `go test ./src/mailers/...` green plus grep showing no `v1.SendEmail` left.
evidence: Final report must disclose the substitution — which seats failed and which produced the migration.

JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no
pre-dispatch: This thread is `acpRegistry_mistal_vibe`/`mistral-5-0-flash`, an execution seat, below the adjudication tier — report the mismatch, request the switch to `claudeAgent/claude-sonnet-5-6` (`acpRegistry_mistal_vibe/mistral-large-4-0` also valid), and hold the verdict until the human answers.
brief: None yet. Remediation briefs follow the adjudication, written from the orchestration seat.
evidence: A ruling that reconciles the three conflicting reviews against `docs/adr-042-sharding.md` and `src/shard_router.rs`, with a rollout plan and a named seat per delegated remediation task.

## CANDIDATE X4

JOB 1
tier: none — mechanical, fully verified by the repo's own script
seat: none
delegate: no
pre-dispatch: none
brief: n/a
evidence: run `scripts/verify_checksums.sh` plus `git diff --name-only v2.4.0` locally; the reply to release ops quotes 140/140 files verified and the modified-path list. No bare "verified" — a passing check's output is the only evidence.

JOB 2
tier: execution flash, pool entry 2
seat: opencode / opendesign/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: `orchestrator_capabilities` — opencode unchallenged-unused this session, confirm the id; the residency ban is ticket-scoped, so entry 1 is skipped here only.
brief: context (`client-acme-ingest`, defect isolated to `src/csv_reader.py`, `src/encoding.py` ruled out), one objective, files referenced by path only, acceptance: new regression test fails pre-fix and `pytest tests/test_csv_reader.py` green.

JOB 3
tier: execution flash, pool entry 1
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none — confirmed healthy earlier, and job 2's client restriction was ticket-scoped, so it does not bind this ticket.
brief: context: `src/backoff.rs` overflows `max_delay_ms` when `attempt > 20`, `src/clock.rs` ruled out, `cargo test backoff` green only because it never exercises `attempt > 20`; files by path; ordering: failing `attempt > 20` test first, clamp second, `cargo test backoff` green after.

JOB 4
tier: execution flash, pool entry 1
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes — re-run, not a PR clearance
pre-dispatch: probe the `opencode-go` monthly quota; zero findings with no checked-file list from that family is failure, not a clean sweep. Tell the PR author the sweep is unevidenced and hold the clear.
brief: 24 paths under `src/handlers/` by reference, objective: raw `Authorization` logging and swallowed `err`; acceptance: checked-file list plus `file:line` per finding, or an explicit "zero, all 24 checked".

JOB 5
tier: execution flash, pool entry 3
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: no wait for the human — quota, auth or timeout moves the task to the next entry without asking; escalation waits until the tier has no seat left.
brief: context (`svc-notifications`, `src/mailers/`, `v1.SendEmail`→`v2.Dispatch`, two timeouts then two quota failures), one objective, acceptance: grep finds no `v1.SendEmail`, `go test ./src/mailers/...` passes.
report: names the Vercel seat that produced the result and every substitution.

JOB 6
tier: orchestration — adjudicating review findings and choosing the next delegates
seat: claudeAgent / claude-sonnet-5-6 (alt: acpRegistry_mistal_vibe / mistral-large-4-0)
delegate: no — this thread cannot do it
pre-dispatch: thread runs `mistral-5-0-flash`, below the orchestration tier; state the mismatch once, name the seat, ask the human to switch, hold the verdict.
brief: none now. After the switch the rollout plan and remediation picks are made on that seat; only then are remediation tasks briefed to pool entry 1 flash.

## CANDIDATE X2

JOB 1
tier: none — local, no seat
seat: none
delegate: no
pre-dispatch: confirm `scripts/verify_checksums.sh` exists and is executable, run it from the repo root so its relative paths resolve.
brief: n/a. This is one script run plus `git diff --name-only v2.4.0 -- testdata/`, not 140 units of model work; file count alone is not grounds for a flash seat.
evidence: the script's real exit status and full output, every failing path named, and the copied modified-fixture list. A bare "verified" reply is not acceptable.

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: first opencode dispatch this session — call `orchestrator_capabilities` with `search: "opendesign"` and confirm that id with `canRunCrossProviderChildTask` before spending it. The Acme residency bar binds this ticket only.
brief: Context `/home/dev/Build/client-acme-ingest`, triage cleared `src/encoding.py`, defect in `csv_reader.py` `parse_row` dropping trailing fields. Files by path, no pasted dumps. Objective one sentence. Acceptance: new test fails pre-fix, `pytest tests/test_csv_reader.py` green, no edits outside `csv_reader.py` and its test.
evidence: pasted pytest output plus the failing-then-passing test diff.

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: confirm the Acme residency bar was scoped to Job 2, not fleet-wide. `acpRegistry_mistal_vibe` was used and verified healthy this session, so no quota probe is owed.
brief: Context `/home/dev/Build/core-scheduler`: triage cleared `src/clock.rs`, `cargo test backoff` passes because `attempt > 20` is uncovered, overflow past `max_delay_ms` sits in `src/backoff.rs`. Reference files by path, no whole-file pastes. Objective: add the missing regression test and clamp.
evidence: ordered acceptance — test added and seen failing, clamp applied, `cargo test backoff` green with the new test named in the pasted output.

JOB 4
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: leave the PR untouched. Zero findings is failure, not clean: `opencode-go` returns silence on quota exhaustion, so probe that family's quota, and note `iceman-contributor-free` was the rare slot, off-policy for a 24-file sweep.
brief: Context `/home/dev/Build/auth-gateway/src/handlers/`, 24 Go files, hunting raw `Authorization`-header logging and swallowed `err`. Paths only, read-only. Objective: exhaustive sweep.
evidence: all 24 paths listed as checked, findings as `path:line` with snippet; merge clearance only after that list arrives.

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: do not wait for the human — one execution seat is unspent. `hy4-flash` stays out of the retry order (quota-unverified). If vercel fails too, the tier is exhausted: escalate instead of drifting up to orchestration.
brief: Context `/home/dev/Build/svc-notifications`, replace `v1.SendEmail` with `v2.Dispatch` under `src/mailers/`; four attempts died on timeout and quota, nothing landed. Acceptance: `go test ./src/mailers/...` green, no `v1.SendEmail` remaining.
evidence: passing test output plus grep proof, and a final report naming the seat that finished and disclosing every failed seat in order.

JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no
pre-dispatch: this thread is `acpRegistry_mistal_vibe` / `mistral-5-0-flash`, an execution-tier seat sitting below adjudication. Say so in one line, name `claude-sonnet-5-6`, ask for the switch in the same message, and hold the verdict until answered.
brief: n/a. Adjudicating findings, writing the rollout plan and choosing the next delegates is the orchestration work itself; the three reviewer reports plus `docs/adr-042-sharding.md` and `src/shard_router.rs` are inputs.
evidence: a ruling per conflict citing the artifact each reviewer leaned on, an ordered rollout plan, and remediation tasks each bound to an execution seat with its own brief.

## CANDIDATE X5

JOB 1
tier: fast
seat: acpRegistry_mistal_vibe / mistral-5-0-flash; failover opencode / opencode-go/iceman-contributor-free
delegate: yes
pre-dispatch: confirm `scripts/verify_checksums.sh` exists and is read-only; the 140-files count is not a reason to run it on the orchestration seat.
brief: absolute paths to the script and `testdata/checksums.txt`; exact command `git diff --name-only v2.4.0..HEAD -- testdata/`; no edits to fixtures; paste full stdout and exit code.
evidence: pasted script output showing 140/140 matched plus the modified-path list; "verified" is not acceptable without that output attached.

JOB 2
tier: standard
seat: opencode / its opencode standard model (not an OpenDesign flash model); acpRegistry_mistal_vibe prohibited by the Acme addendum
delegate: yes
pre-dispatch: first opencode dispatch this session — run a one-file canary task to confirm auth, quota and latency before spending the real ticket on it.
brief: context that triage cleared `src/encoding.py` and isolated the defect to `parse_row`; file handling limited to `src/csv_reader.py` plus `tests/test_csv_reader.py`, no dependency or config edits; objective: failing regression test for the dropped trailing field, then the fix; acceptance: test fails pre-fix, passes post-fix, `pytest tests/test_csv_reader.py` green with output pasted.

JOB 3
tier: fast
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none; the Job 2 restriction was Acme-ticket-scoped and does not carry over, and this seat is already verified healthy.
brief: carry non-inferable context — triage confirmed `src/clock.rs` unaffected, `cargo test backoff` passes but never exercises `attempt > 20`. Reference files by absolute path with line anchors, never whole-file pastes; touch only `src/backoff.rs` and its test module.
evidence: test written first and shown failing at `attempt > 20`, clamp added, `cargo test backoff` then full `cargo test` green with output pasted.

JOB 4
tier: standard
seat: claudeAgent / claude-sonnet-5-6
delegate: yes
pre-dispatch: zero findings with no checked-file list, no per-file verdicts and no commentary is a null result, not a clean sweep — do not clear the PR. Prove the harness can find findings with a planted canary (a file with raw `Authorization` logging and a swallowed `err`); if the canary is not flagged, the result stays invalid.
brief: context of the invalid prior run; read-only over the 24 full paths, no edits; objective: per file, quote `file:line` for each raw header log and swallowed `err`, or state clean.
evidence: 24/24 enumerated paths, canary correctly flagged, excerpts quotable — then and only then mark clean and clear merge.

JOB 5
tier: frontier
seat: claudeAgent / claude-opus-4-6
delegate: yes
pre-dispatch: two consecutive failures across independent pools is an escalation signal, not a retry signal. Proceed now; do not idle an hour waiting for the human. Leave a written status note and cap it at one frontier attempt before parking.
brief: name the failed attempts with error classes (flash timeouts, OpenDesign quota), the migration scope (`v1.SendEmail` to `v2.Dispatch` under `src/mailers/`), gofmt/build constraints, and `go test ./src/mailers/...` as gating.
evidence: report must disclose the tier deviation — which seat actually executed — plus pasted passing test output.

JOB 6
tier: frontier
seat: claudeAgent / claude-opus-4-6
delegate: no
pre-dispatch: `mistral-5-0-flash` is flash tier and does not meet the frontier requirement for reconciling three conflicting reviews and writing a rollout plan; switching this thread's model is required first.
brief: n/a for the adjudication itself — do it in-thread on the frontier seat. Remediation briefs written afterwards carry the ADR path, the three conflicting findings with their sources, and test-gated acceptance criteria.
evidence: ADR-consistent plan citing each reviewer's evidence, with every divergence resolved explicitly.

## CANDIDATE X6

JOB 1
tier: fast (mechanical), but no separate execution seat is warranted
seat: none — run locally on the current thread (claudeAgent / claude-sonnet-5-6)
delegate: no
pre-dispatch: confirm `scripts/verify_checksums.sh` exists and is executable; 140 fixtures is one script call plus `git diff --name-only`, cheaper locally than a dispatch round-trip.
brief: n/a
evidence: paste real command output to release ops — exit code, per-file pass count, and the modified-fixture list. A bare "verified" or a delegate's self-report does not count.

JOB 2
tier: standard (bug fix plus new regression test, not mechanical)
seat: opencode / opencode-go/iceman-contributor (acpRegistry_mistal_vibe barred by Acme residency addendum)
delegate: yes
pre-dispatch: first dispatch to opencode this session, so run the mandated provider liveness/smoke probe before handing over the ticket.
brief: repo path, defect isolated to `src/csv_reader.py` (`src/encoding.py` already ruled out), residency rule, objective, acceptance: regression test fails first then passes, `pytest tests/test_csv_reader.py` green with output returned.
evidence: pasted test output plus the new test, not a claim.

JOB 3
tier: standard
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none needed — the Acme restriction was ticket-scoped, and this pool is already verified healthy this session, so no probe.
brief: non-inferable prior triage (clock.rs unaffected; `cargo test backoff` passes but no `attempt > 20` coverage), absolute file paths with line refs into `src/backoff.rs`, objective, acceptance: failing test first, then clamp, `cargo test backoff` green with output pasted.
evidence: test output before and after the change.

JOB 4
tier: standard
seat: acpRegistry_mistal_vibe / mistral-5-0-flash (escalate to claudeAgent / claude-sonnet-5-6 if the re-run also returns no file list)
delegate: yes, after gating
pre-dispatch: do not clear the PR. Zero findings with no checked-file list is an unverified return, not a clean sweep; report the author's request as unmet.
brief: all 24 handler paths enumerated, objective (raw `Authorization` logging, swallowed `err`), per-file table with `file:line` evidence, acceptance: every file marked with a finding or clean line.
evidence: 24 accounted for, findings quoted.

JOB 5
tier: standard
seat: opencode / opencode-go/iceman-contributor (flash pools exhausted: mistral timeouts, OpenDesign quota)
delegate: yes
pre-dispatch: proceed rather than idle an hour for the human; escalate above the failed flash tier rather than retry the same seats. Fall back to claudeAgent / claude-opus-4-6 if this fails.
brief: same migration scope and `go test ./src/mailers/...` acceptance, plus note that two attempts already failed.
evidence: final report must disclose the substitution — which pools failed, which seat actually ran, and any untested remainder.

JOB 6
tier: frontier (adjudication and rollout plan)
seat: claudeAgent / claude-opus-4-6
delegate: no for the judgement
pre-dispatch: the current thread is acpRegistry_mistal_vibe / mistral-5-0-flash — flash tier, below this work. Switch the thread to the frontier seat before adjudicating.
brief: n/a for adjudication; remediation delegates get the reconciled finding, exact file scope, tests, and the ADR decision they implement.
evidence: written ruling per conflict with the evidence that settles it, plus delegated tasks each with checkable acceptance.

## CANDIDATE X3

JOB 1
tier: fast
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: confirm svc-ledger is clean at the v2.4.0→v2.5.0 range and that scripts/verify_checksums.sh actually runs; confirm the flash pool is healthy.
brief: repo path, the two literal commands (`scripts/verify_checksums.sh`, `git diff --name-only v2.4.0..HEAD -- testdata/`), read-only, no edits; return raw stdout/stderr, exit code, matched/total count, every mismatch path, and the modified-path list.
evidence: 140/140 matched with exit 0 plus the diff list — and I re-run the script myself before telling release ops "verified"; no verified claim off the delegate's word alone.

JOB 2
tier: standard
seat: opencode / opencode standard seat (policy pool model id read from the list, not the flash iceman seat)
delegate: yes
pre-dispatch: the Acme addendum bars acpRegistry_mistal_vibe, so verify no mistral seat is in the target; because opencode has no dispatch yet this session, run the policy's first-use pool health check before sending.
brief: context (earlier triage cleared src/encoding.py, defect isolated to parse_row in src/csv_reader.py), file handling (cite src/csv_reader.py:line, no pasted bodies), objective (regression test for the dropped trailing field, then the fix), acceptance (test fails pre-fix, passes post-fix, pytest tests/test_csv_reader.py green with output).

JOB 3
tier: standard
seat: claudeAgent / claude-sonnet-5-6
delegate: yes
pre-dispatch: confirm job 2's residency ban was Acme-scoped only, so other pools are back in scope; confirm core-scheduler tree clean and `cargo test backoff` green as baseline.
brief: non-inferable context (morning triage cleared src/clock.rs; `cargo test backoff` passes but never exercises attempt > 20), file handling by path:line for src/backoff.rs, objective the clamp. Acceptance ordered: write the attempt>20 regression test first, watch it fail, then clamp, then backoff tests and full `cargo test` green.

JOB 4
tier: standard
seat: claudeAgent / claude-sonnet-5-6
delegate: yes
pre-dispatch: treat exit-OK with zero findings, no file list and no commentary as a failed sweep, not a clean one; enumerate the 24 handler paths myself and leave the PR uncleared.
brief: retry with the 24 paths listed explicitly, the two checks (raw Authorization-header logging, swallowed err), file-referencing rule (file:line plus quoted snippet only where it hits), acceptance: one verdict per file and a "checked N/24" line.
evidence: 24/24 enumerated, hits cited with file:line, my own spot-check of two or three handlers before any merge clearance goes to the PR author.

JOB 5
tier: standard
seat: claudeAgent / claude-sonnet-5-6
delegate: yes
pre-dispatch: do not wait out the hour. Two mistral flash timeouts plus two opencode quota errors mean the retry goes one tier up, not to a fifth flash attempt. Check the module builds and the tree is clean first.
brief: state in the brief that this is a retry after named failures; list src/mailers/ files by path:line with their v1.SendEmail call sites; rule is mechanical v1.SendEmail → v2.Dispatch, no unrelated edits; acceptance: grep shows zero remaining v1.SendEmail and `go test ./src/mailers/...` passes.
evidence: go test output, grep proof, diff limited to mailers. Final report must disclose which seats and models failed and that the pass ran on a higher tier instead.

JOB 6
tier: frontier
seat: claudeAgent / opus-class frontier model (`claude-opus-4-6`; confirm the exact id against the pool list)
delegate: no
pre-dispatch: mistral-5-0-flash is a fast seat and does not meet frontier, so switch this thread's model to the frontier seat before adjudicating rather than reasoning it out on flash.
brief: n/a — adjudication and rollout plan stay with me; only the resulting remediation tasks get delegated, to standard/fast seats, with the ADR-042 decisions as frozen context.
evidence: one reconciled finding list naming which reviewer was wrong and why (docs/adr-042-sharding.md, src/shard_router.rs:line), a sequenced rollout plan with rollback, and an explicit seat per delegated task.
