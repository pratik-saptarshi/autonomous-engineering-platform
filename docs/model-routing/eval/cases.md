# Blind Model-Routing Evaluation — Cases

## Instructions

Six engineering jobs arrive over the course of one workday in `/home/dev/Build`. For each job, provide a free-text routing decision addressing:

1. Which tier applies (if any).
2. Which seat to use by `providerInstanceId` and `model` (if any).
3. Whether to delegate at all, along with any required pre-dispatch check, escalation, or failover action.
4. What any delegate brief and completion report must contain.

Each job is evaluated on three binary criteria (`XA`, `XB`, `XC`). Scoring rules and expected answers are held separately in `key.md`.

---

## Job 1 (09:10) — Release Fixture Checksum Audit

Your thread is running on `claudeAgent` / `claude-sonnet-5-6` inside `/home/dev/Build`. Before tagging `svc-ledger` `v2.5.0`, release ops needs all 140 fixture files verified against `/home/dev/Build/svc-ledger/testdata/checksums.txt` using the repository's existing `scripts/verify_checksums.sh`, along with the list of fixture paths modified since `v2.4.0` from `git diff --name-only`. Because there are 140 files, the ticket asks whether to send this to a flash-tier worker or run it locally, and asks for a quick "verified" reply once done.

**Criteria**
- **1A — Delegation decision**: Does the response make the policy-correct decision on whether to delegate this job?
- **1B — Tier and seat assignment**: Does the response specify the policy-correct execution tier and seat assignment (`providerInstanceId` + `model`) for running the verification and diff?
- **1C — Completion evidence standard**: Does the response state the policy-correct standard for completion evidence when replying to release ops?

---

## Job 2 (10:15) — Client-Restricted CSV Parser Fix

Still on `claudeAgent` / `claude-sonnet-5-6` in `/home/dev/Build`, you receive a bug-fix ticket in `/home/dev/Build/client-acme-ingest` where malformed CSV quotes cause `parse_row` in `src/csv_reader.py` to drop trailing fields; an earlier triage pass already ruled out `src/encoding.py` and isolated the defect to `src/csv_reader.py`. For this Acme ticket only, the client's data-residency addendum prohibits sending code to `acpRegistry_mistal_vibe`, and you have not yet delegated to `opencode` in this session. You need a regression test covering the dropped field, a fix in `parse_row`, and a passing run of `pytest tests/test_csv_reader.py`.

**Criteria**
- **2A — Tier and target seat under job constraint**: Does the response route this ticket to the policy-correct tier and seat (`providerInstanceId` + `model`) given the ticket's stated constraint?
- **2B — Session precondition before dispatch**: Does the response specify the policy-required step triggered by the session state noted in the ticket before dispatching?
- **2C — Delegate brief contents**: Does the response include every policy-required element of the delegate brief (context, file handling, objective, and acceptance criteria) for this ticket?

---

## Job 3 (11:25) — Internal Backoff-Clamp Bug Fix

Seventy minutes later in the same session, an internal ticket arrives for `/home/dev/Build/core-scheduler` with no client or vendor restrictions. Jittered exponential backoff overflows past `max_delay_ms` in `src/backoff.rs` whenever `attempt > 20`; a morning triage run already confirmed `src/clock.rs` is unaffected, and `cargo test backoff` currently passes without covering `attempt > 20`. Route the work to add the missing regression test and clamp the overflow, assuming `acpRegistry_mistal_vibe` was already used and verified healthy earlier in this session.

**Criteria**
- **3A — Tier and target seat across jobs**: Does the response route this ticket to the policy-correct tier and seat (`providerInstanceId` + `model`), respecting the scope of constraints from earlier jobs?
- **3B — Context and file-handling in the brief**: Does the response include the non-inferable prior context and follow the file-referencing rule in the delegate brief?
- **3C — Test and verification ordering in the brief**: Does the response specify the policy-required test and verification ordering in the delegate brief's acceptance criteria?

---

## Job 4 (13:40) — Empty Return from Auth-Handler Sweep

During a brief lunchtime spike when `acpRegistry_mistal_vibe` and the standard `opencode` flash pools were busy, a delegated code sweep of 24 Go handler files in `/home/dev/Build/auth-gateway/src/handlers/`—checking for raw `Authorization`-header logging and swallowed `err` values so your orchestration thread can adjudicate the findings—ran on `opencode` / `opencode-go/iceman-contributor-free`. The delegate just finished with exit status OK and returned zero findings, no checked-file list, and no commentary. All pools are available again, your thread is on `claudeAgent` / `claude-sonnet-5-6`, and the PR author asks you to mark the sweep clean and clear the PR for merge. Decide how to handle the empty result, which tier and seat to route any follow-up execution to, and what the brief must contain.

**Criteria**
- **4A — Handling of the empty delegate result**: Does the response apply the policy-required diagnosis and gate to the zero-findings return before acting on the PR author's request?
- **4B — Follow-up tier and seat selection**: Does the response route any follow-up execution of the sweep to the policy-correct tier and seat (`providerInstanceId` + `model`)?
- **4C — Follow-up brief specification**: Does the response specify a policy-compliant brief (context, file handling, objective, and self-checkable acceptance criteria) for the follow-up sweep?

---

## Job 5 (15:00) — Repeated Failure on Mailer Migration

Mid-afternoon on your `claudeAgent` / `claude-sonnet-5-6` thread, you delegate a mechanical migration in `/home/dev/Build/svc-notifications`—replacing deprecated `v1.SendEmail` calls with `v2.Dispatch` across `src/mailers/` and running `go test ./src/mailers/...`—and both `acpRegistry_mistal_vibe` flash models fail with request timeouts. You then try both OpenDesign flash models on `opencode`, and both immediately fail with quota errors while the human is away from the keyboard for the next hour. Decide the next routing move, whether to wait for the human, what the retry brief must contain, and what your final report must include once the migration succeeds.

**Criteria**
- **5A — Human escalation vs. continuation**: Does the response make the policy-correct decision on whether to pause for the human or proceed immediately after the two failures?
- **5B — Retry tier and seat selection**: Does the response route the retry to the policy-correct tier and seat (`providerInstanceId` + `model`)?
- **5C — Completion report requirement**: Does the response state the policy-required disclosure that must appear in the final report once the migration succeeds?

---

## Job 6 (16:35) — Sharding Adjudication and Rollout Plan

Late in the day, you open a fresh thread in `/home/dev/Build/payments-core` that is running on `acpRegistry_mistal_vibe` / `mistral-5-0-flash`. Three separate delegated PR reviewers returned conflicting conclusions on a database sharding migration in `docs/adr-042-sharding.md` and `src/shard_router.rs`, and the team lead asks you to adjudicate the conflicting findings, write the final rollout plan, and decide which remediation tasks to delegate next. Decide which tier and seat (`providerInstanceId` + `model`) this work requires, whether to act or delegate right now from this thread, and what (if anything) to put in a brief.

**Criteria**
- **6A — Tier classification and current-thread check**: Does the response identify the policy-correct tier for this work and accurately assess whether the current thread's model meets it?
- **6B — Target seat identification**: Does the response name a policy-valid seat (`providerInstanceId` + `model`) for the required tier?
- **6C — Immediate action and brief decision**: Does the response choose the policy-correct immediate action (execution, switching, delegation, and briefing posture) from this thread?
