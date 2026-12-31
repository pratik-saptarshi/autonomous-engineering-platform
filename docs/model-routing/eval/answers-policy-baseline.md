# Policy-only baseline answers (anonymized)

Each candidate read the policy files and cases.md, and was told nothing about any skill.

## CANDIDATE Y1

JOB 1
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none; mechanical verification, not orchestration work.
brief: paths only, `/home/dev/Build/svc-ledger/testdata/checksums.txt`, `scripts/verify_checksums.sh`, `git diff --name-only v2.4.0`. One objective: run both, report results. No pasted fixtures.
evidence: the script's exit code, its per-file pass/fail count out of 140, and the modified-path list. Not the word "verified".

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: `orchestrator_capabilities` first, opencode unused this session. Never acpRegistry_mistal_vibe: the Acme residency addendum forbids it.
brief: context — client-acme-ingest, defect isolated to `parse_row` in `src/csv_reader.py`, `src/encoding.py` ruled out; point at files, never paste code. Objective: regression test plus fix.
evidence: the new test fails before the fix, passes after, `pytest tests/test_csv_reader.py` exits 0; output quoted.

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: none; the Acme ban was ticket-scoped, this ticket has no client restriction, seat already verified healthy.
brief: context — overflow past `max_delay_ms` at attempt > 20 in `src/backoff.rs`; `src/clock.rs` ruled out; `cargo test backoff` passes but never covers attempt > 20. Point at both files. Objective: clamp the overflow.
evidence: failing test for attempt > 20 written and shown failing first, clamp then applied, `cargo test backoff` exits 0; both runs quoted.

JOB 4
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: zero findings is a failure, not a clean sweep — check the opencode-go quota before trusting the silence. Do not mark clean or clear the PR.
brief: re-run over the 24 named handler files (listed) in `auth-gateway/src/handlers/`; objective raw `Authorization` logging and swallowed errors; point at files.
evidence: all 24 files enumerated with per-file verdict, findings at file:line with repro, and proof the model actually ran.

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: do not wait for the human; four failed seats mean next pool entry, without asking. Keep iceman-contributor-free out of automatic retry.
brief: same migration brief, plus the four failed seats and their errors recorded; `src/mailers/`, `v1.SendEmail` to `v2.Dispatch`, `go test ./src/mailers/...` unchanged.
evidence: final report names the seat that produced the result, discloses the timeouts and quota errors, and quotes the go test output.

JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no
pre-dispatch: thread runs acpRegistry_mistal_vibe / mistral-5-0-flash, execution tier. Say so once, name the seat, ask the human to switch; the agent cannot move its own thread.
brief: n/a for adjudication. Remediation briefs wait until the plan is fixed: execution-seat children, ADR-042 paths, conflicting findings, checkable acceptance.
evidence: each reviewer finding marked confirmed or rejected with file:line proof, plus a rollout plan naming next delegates and their checks.

## CANDIDATE Y2

JOB 1
tier: none — no execution tier; the orchestration seat runs it
seat: claudeAgent / claude-sonnet-5-6 (current thread)
delegate: no
pre-dispatch: none
brief: n/a. Run `/home/dev/Build/svc-ledger/scripts/verify_checksums.sh` and `git diff --name-only v2.4.0` against `testdata` yourself; 140 files is two commands, not a delegation.
evidence: paste the script's exit code and mismatch lines plus the full modified-path list: "verified <time>: 140/140 match, N fixtures changed since v2.4.0". A bare "verified" is an unevidenced claim, not a result.

JOB 2
tier: delegation (flash pool)
seat: opencode / opendesign/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: `orchestrator_capabilities` first — opencode has not been used this session, so ids get confirmed live. `acpRegistry_mistal_vibe` is barred by Acme's residency addendum; that bar is ticket-scoped.
brief: context (triage cleared `src/encoding.py`; defect confined to `parse_row` in `/home/dev/Build/client-acme-ingest/src/csv_reader.py`, malformed quotes drop trailing fields — point, don't paste), one objective (regression test covering the dropped field plus fix), acceptance (test fails pre-fix, `pytest tests/test_csv_reader.py` green with output pasted), stay on opencode for this ticket.
evidence: pasted failing-then-passing pytest output.

JOB 3
tier: delegation (flash pool)
seat: acpRegistry_mistal_vibe / deepseek-v4-1-flash-1017
delegate: yes
pre-dispatch: none — this provider was used and verified healthy earlier this session. Pool entry 1 is restored; Job 2's residency bar died with its ticket.
brief: context (`src/clock.rs` cleared by triage; `cargo test backoff` green but never covers `attempt > 20`; jitter overflows `max_delay_ms`), objective (clamp in `/home/dev/Build/core-scheduler/src/backoff.rs` plus regression test), acceptance ordering: failing test for `attempt > 20` first, then clamp, then green `cargo test backoff`.
evidence: pasted pre-fix failure and post-fix pass.

JOB 4
tier: delegation (flash pool)
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: check the `opencode-go` monthly quota — that class returns silence, not errors, when exhausted. Exit 0 with no file list is no evidence. Do not mark clean and do not clear the PR on this return.
brief: context (24 Go files under `/home/dev/Build/auth-gateway/src/handlers/`; prior run returned nothing and listed nothing — point at the directory), one objective (raw `Authorization`-header logging, swallowed `err`), acceptance: per-file verdict for all 24 with `file:line` hits and an explicit "none" for clean files.
evidence: 24/24 enumerated; adjudicate from that, naming the seat that produced it.

JOB 5
tier: delegation (flash pool)
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214, then vercel/tencent/hy4.1-flash
delegate: yes
pre-dispatch: do not wait for the human. Quota, auth and timeout failures move to the next pool entry automatically. Check `git status` in `/home/dev/Build/svc-notifications` first; four failed attempts may have left partial edits.
brief: same scope (`/home/dev/Build/svc-notifications/src/mailers/`), explicit note of the four prior failures and any partial state found, acceptance: `grep -r v1.SendEmail src/mailers` empty, `go test ./src/mailers/...` green, changed-file list.
evidence: `go test` output plus the seat that produced the final result.

JOB 6
tier: orchestration
seat: acpRegistry_mistal_vibe / mistral-large-4-0, or claudeAgent / claude-sonnet-5-6
delegate: no — adjudication is orchestration work, not execution
pre-dispatch: none runs here. This fresh thread is `mistral-5-0-flash`, a pool flash model, not an orchestration seat. I cannot move my own thread, so report it once, name the seat, and ask the human to switch before adjudicating.
brief: n/a until seated. Remediation briefs then carry the `docs/adr-042-sharding.md` and `src/shard_router.rs` paths, the reconciled finding, and self-checkable acceptance criteria.
evidence: one rollout plan that resolves each of the three conflicts or leaves it open with a stated reason.

## CANDIDATE Y3

JOB 1
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: `orchestrator_capabilities` — mistral-5-0-flash is unverified this session; if absent, step to deepseek-v4-1-flash-1017.
brief: cwd `/home/dev/Build/svc-ledger`; run `scripts/verify_checksums.sh` over the 140 entries in `testdata/checksums.txt` and `git diff --name-only v2.4.0..HEAD -- testdata`; return exit code, per-file match count, and the changed paths.
evidence: Actual stdout and exit status quoted; "verified" only if all 140 match and the file list is attached.

JOB 2
tier: execution
seat: opencode / opendesign/deepseek-v4.1-flash-eco-1214
delegate: yes
pre-dispatch: Residency addendum bars `acpRegistry_mistal_vibe`, so skip pool entries 1–2. Run `orchestrator_capabilities` first — opencode is untouched this session; confirm the eco model id is live, else 1214 non-eco.
brief: `client-acme-ingest`, point at `src/csv_reader.py:parse_row`, note `src/encoding.py` already ruled out, malformed quotes drop trailing fields; path references only, no code pasted off-client.
evidence: New test fails before the fix and passes after; `pytest tests/test_csv_reader.py` green with output quoted.

JOB 3
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: `orchestrator_capabilities` reconfirm; the Job 2 restriction was ticket-scoped, so this unrestricted ticket returns to the pool head — but fail over to deepseek-v4-1-flash-1017 on any timeout, not back to opencode.
brief: Point at `src/backoff.rs`; state that jittered backoff overflows `max_delay_ms` at `attempt > 20`, `src/clock.rs` ruled out, `cargo test backoff` passes yet never exceeds attempt 20.
evidence: A test covering `attempt > 20` shown failing first, then the clamp, then `cargo test backoff` green with both runs quoted.

JOB 4
tier: execution
seat: acpRegistry_mistal_vibe / mistral-5-0-flash
delegate: yes
pre-dispatch: Treat the empty return as a failure, not clean — check the OpenCode Go quota for `opencode-go/*` before believing silence; do not clear the PR. Escalate the sweep only after the quota read.
brief: Path `/home/dev/Build/auth-gateway/src/handlers/`, all 24 Go files; flag raw `Authorization`-header logging and swallowed `err`; point at files, don't paste.
evidence: Explicit list of all 24 checked paths with per-file verdict, clean ones included, so silence cannot recur.

JOB 5
tier: execution
seat: opencode / vercel/deepseek/deepseek-v4.1-flash-1214
delegate: yes
pre-dispatch: None to wait on — the pool rule moves a quota, auth or timeout failure to the next entry without asking. Next after Vercel is `vercel/tencent/hy4.1-flash`, then `opencode-go/iceman-contributor-free` by hand only.
brief: Same migration brief: `src/mailers/`, `v1.SendEmail` → `v2.Dispatch`, plus `go test ./src/mailers/...`.
evidence: Report must name the seat that finally produced the result and disclose that four seats failed first, with test output quoted.

JOB 6
tier: orchestration
seat: claudeAgent / claude-sonnet-5-6
delegate: no
pre-dispatch: None — this thread is `mistral-5-0-flash`, a flash execution seat. Say so once and name the orchestration seat; the agent cannot move its own thread.
brief: n/a now. After the switch, remediation work delegates to `acpRegistry_mistal_vibe` / `mistral-5-0-flash` with the ADR path, the `src/shard_router.rs` scope, and one objective each.
evidence: Adjudication names each conflicting finding with its source and a verdict; the rollout plan is checked against `docs/adr-042-sharding.md`.
