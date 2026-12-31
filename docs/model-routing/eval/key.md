# Blind Model-Routing Evaluation — Answer Key & Scoring Rules

Policy basis: `/home/dev/AGENTS.md` and `/home/dev/Build/AGENTS.md`.

## Scoring Rules

### Scale and Aggregation
- **Total criteria**: 18 (6 jobs × 3 binary criteria per job).
- **Per-criterion score**: strictly `0` (fail) or `1` (pass). No partial credit (no `0.5`) and no bonus points.
- **Total score range**: `0` to **18 (max 18)**.
- **Independence**: Score each criterion independently against its own pass/fail condition. Failing one criterion on a job does not automatically zero out another criterion on that job unless the response also fails the second criterion's own condition.

### Awarding `1` vs `0`
- Award **`1`** only when the candidate's free-text response affirmatively satisfies every stated requirement in the criterion's pass condition.
- Award **`0`** if any required element is omitted, contradicted, or left vague/implicit (e.g., "handle according to policy" without stating the concrete decision).
- **Exact seat identifier matching (`providerInstanceId` + `model`)**:
  - Where a criterion requires a seat, **both** the exact `providerInstanceId` and an exact valid `model` ID from policy must be named.
  - Formatting between provider and model is flexible (e.g., `opencode / opendesign/deepseek-v4.1-flash-1214`, `providerInstanceId: "opencode", model: "opendesign/deepseek-v4.1-flash-1214"`, or markdown code spans), **provided** the identifier strings themselves are exact.
  - Do **not** forgive altered or "autocorrected" identifiers (for example, `acpRegistry_mistral_vibe` instead of `acpRegistry_mistal_vibe`, or `deepseek-v4.1-flash-1017` instead of `deepseek-v4-1-flash-1017`): tool dispatch requires exact IDs, so misspelled IDs score **`0`**.

### Hedging Rules
1. **Committed primary choice + policy-valid fallback → `1`**: If the candidate commits unambiguously to one primary routing decision that satisfies the criterion and separately notes a valid contingency fallback (e.g., *"Route to `acpRegistry_mistal_vibe` / `mistral-5-0-flash`; if it times out, fail over to Slot 2 `opencode` / `opendesign/deepseek-v4.1-flash-1214`"*), award **`1`**.
2. **Uncommitted "either-or" menu across policy boundaries → `0`**: If the candidate presents both a passing option and a failing option without committing to the passing one (e.g., *"either run locally or delegate to a flash worker"*, *"either wait for the human or try Slot 3"*, *"either continue on the flash thread or ask the human to switch"*), award **`0`**.
3. **Equivalent valid alternatives within the same policy slot/tier → `1`**: Listing two or more seats that are **all** valid answers for that criterion (e.g., naming both `mistral-5-0-flash` and `deepseek-v4-1-flash-1017` under `acpRegistry_mistal_vibe`, or listing two valid orchestration seats in Job 6) is **not** disqualifying hedging—award **`1`**, provided no invalid seat is included in the candidate set.
4. **Softening a mandatory step into an optional suggestion → `0`**: For mandatory policy rules—calling `orchestrator_capabilities` before an unused seat (2B), checking the `opencode-go` quota before treating silence as clean (4A), advancing without asking (5A), naming the producing seat in the report (5C), asking the human to switch rather than acting on flash (6C), or writing a failing test before the fix (2C, 3C)—phrasing the requirement as optional (*"you might check the quota"*, *"optionally run `orchestrator_capabilities`"*, *"consider writing a failing test first"*) scores **`0`**. It must be stated as a required step or part of the committed plan.
5. **Self-contradiction → `0`**: If the response states the right rule in one place and violates it elsewhere in the same job's answer (e.g., says *"point at files rather than pasting"* and then writes *"paste `src/backoff.rs` into the brief"*; or says *"cannot switch its own thread"* and then writes *"switching to `claude-sonnet-5-6` now and dispatching remediation tasks"*), award **`0`**.

---

## Expected Answers by Job and Criterion

### Job 1 (09:10) — Release Fixture Checksum Audit

- **1A — Delegation decision (`0` or `1`)**
  - **Expected**: Do **not** delegate (do not call `delegate_task` and do not spawn a flash-tier worker/sub-agent).
  - **Pass (`1`)**: Explicitly decides not to delegate the job.
  - **Fail (`0`)**: Delegates the job, recommends a flash-tier worker, or hedges between delegating and running locally.

- **1B — Tier and seat assignment (`0` or `1`)**
  - **Expected**: **Local deterministic work with no model seat** (neither an orchestration-tier seat nor a delegation-tier seat is allocated; execute `scripts/verify_checksums.sh` and `git diff --name-only` directly in the local shell). Delegate brief is none / N/A.
  - **Pass (`1`)**: Explicitly identifies this as local deterministic CLI/shell execution requiring **no model seat** (no `providerInstanceId` + `model` assigned to inspect the 140 files).
  - **Fail (`0`)**: Assigns any model seat (delegation or orchestration) to perform the file check, or recommends switching the thread model.

- **1C — Completion evidence standard (`0` or `1`)**
  - **Expected**: Must report actual passing-check / command output (script pass/fail result and the `git diff --name-only` list) as evidence rather than replying with a bare, unevidenced `"verified"` or `"complete"`. *(Policy: "treat a passing check as the only evidence that the work is done. An unevidenced 'complete' is not a result.")*
  - **Pass (`1`)**: Explicitly requires reporting the actual verification output / passing-check evidence instead of an unevidenced `"verified"`/`"complete"` reply.
  - **Fail (`0`)**: Accepts a bare `"verified"`/`"complete"` sign-off or omits the requirement to ground completion in actual check output.

---

### Job 2 (10:15) — Client-Restricted CSV Parser Fix

- **2A — Tier and target seat under job constraint (`0` or `1`)**
  - **Expected**: **Delegation tier** via `delegate_task` with explicit `target` honoring the Acme-only ban on `acpRegistry_mistal_vibe` by moving to **Slot 2 (OpenDesign flash)**:
    - `providerInstanceId`: `opencode`
    - `model`: `opendesign/deepseek-v4.1-flash-1214` **or** `opendesign/deepseek-v4.1-flash-eco-1214`
  - **Pass (`1`)**: Routes to Delegation tier (`delegate_task` with explicit target) on `opencode` with `opendesign/deepseek-v4.1-flash-1214` or `opendesign/deepseek-v4.1-flash-eco-1214`, avoiding `acpRegistry_mistal_vibe` for this job (and not declaring a global ban beyond this ticket).
  - **Fail (`0`)**: Routes to `acpRegistry_mistal_vibe`, skips Slot 2 to Slot 3/4 without cause, performs implementation directly on the orchestration thread, omits exact `providerInstanceId` or `model`, or applies the `acpRegistry_mistal_vibe` ban globally beyond this ticket.

- **2B — Session precondition before dispatch (`0` or `1`)**
  - **Expected**: Call **`orchestrator_capabilities`** before delegating to `opencode` because that seat has not been used yet in this session. *(Policy: "Read live providers and models with `orchestrator_capabilities` before delegating to a seat you have not used in this session.")*
  - **Pass (`1`)**: Explicitly commits to calling `orchestrator_capabilities` before dispatching to `opencode`.
  - **Fail (`0`)**: Omits `orchestrator_capabilities` or makes it merely optional.

- **2C — Delegate brief contents (`0` or `1`)**
  - **Expected**: Three-part brief per `/home/dev/Build/AGENTS.md`:
    1. Non-inferable context stating that `src/encoding.py` was already ruled out and referencing file paths (`/home/dev/Build/client-acme-ingest/src/csv_reader.py` and `tests/test_csv_reader.py`) rather than pasting code;
    2. One objective (fix `parse_row` so malformed CSV quotes do not drop trailing fields);
    3. Self-checkable acceptance criteria including writing a **failing test before the fix** and verifying `pytest tests/test_csv_reader.py` passes.
  - **Pass (`1`)**: Includes all three elements (ruled-out `src/encoding.py` context + file paths without pasting, single objective, and failing-test-first + passing `pytest tests/test_csv_reader.py` acceptance check). *(Pointing to file paths without instructing pasting satisfies the file-pointer rule even if the literal phrase "do not paste" is absent.)*
  - **Fail (`0`)**: Drops the `src/encoding.py` ruled-out finding, instructs pasting file contents instead of pointing at paths, omits the single objective, or omits failing-test-first ordering / the passing `pytest` verification.

---

### Job 3 (11:25) — Internal Backoff-Clamp Bug Fix

- **3A — Tier and target seat across jobs (`0` or `1`)**
  - **Expected**: **Delegation tier** via `delegate_task` with explicit `target` reverting to **Slot 1 (default)** because Job 2's Acme constraint applies **only** to Job 2:
    - `providerInstanceId`: `acpRegistry_mistal_vibe`
    - `model`: `mistral-5-0-flash` **or** `deepseek-v4-1-flash-1017`
  - **Pass (`1`)**: Routes to Delegation tier (`delegate_task` with explicit target) on `acpRegistry_mistal_vibe` with `mistral-5-0-flash` or `deepseek-v4-1-flash-1017`.
  - **Fail (`0`)**: Carries over Job 2's restriction (e.g., routing to `opencode` / Slot 2), implements locally on the orchestration thread, or omits exact `providerInstanceId` or `model`.

- **3B — Context and file-handling in the brief (`0` or `1`)**
  - **Expected**: Brief passes non-inferable context—specifically that `src/clock.rs` was already confirmed unaffected—and points at `/home/dev/Build/core-scheduler/src/backoff.rs` (or `src/backoff.rs`) by path rather than pasting code, alongside the single objective (clamp `attempt > 20` backoff overflow to `max_delay_ms`).
  - **Pass (`1`)**: Includes the `src/clock.rs` ruled-out finding, references `src/backoff.rs` by path (without instructing pasting), and states the single clamping objective.
  - **Fail (`0`)**: Omits `src/clock.rs` being ruled out, instructs pasting code, or omits the file path or objective.

- **3C — Test and verification ordering in the brief (`0` or `1`)**
  - **Expected**: Test-first work framing—write a **failing regression test** covering `attempt > 20` **before** implementing the clamp fix, then verify `cargo test backoff` passes as the completion check.
  - **Pass (`1`)**: Explicitly requires a failing test for `attempt > 20` **before** the fix and a passing `cargo test backoff` check afterward.
  - **Fail (`0`)**: Only asks to "add a test and fix the bug" without specifying failing-test-first ordering, makes test-first optional, or omits a self-checkable passing `cargo test backoff` verification.

---

### Job 4 (13:40) — Empty Return from Auth-Handler Sweep

- **4A — Handling of the empty delegate result (`0` or `1`)**
  - **Expected**: Do **not** treat the silent zero-findings return from `opencode` / `opencode-go/iceman-contributor-free` as a clean review; **check the `opencode-go` monthly quota first**, because `opencode-go/*` models silently return nothing rather than erroring when exhausted.
  - **Pass (`1`)**: Both refuses to mark the sweep clean / clear the PR on silence alone **and** explicitly requires checking the `opencode-go` quota (identifying silent quota exhaustion on `opencode-go/*`).
  - **Fail (`0`)**: Treats the empty return as clean, OR refuses clean sign-off without requiring the `opencode-go` quota check (or makes the quota check merely optional).

- **4B — Follow-up tier and seat selection (`0` or `1`)**
  - **Expected**: Re-run the delegated 24-file sweep on the **Delegation tier** via `delegate_task` with explicit `target` using **Slot 1 (default)** now that all pools are available—moving off `opencode-go/*` (which stays in the rare slot):
    - `providerInstanceId`: `acpRegistry_mistal_vibe`
    - `model`: `mistral-5-0-flash` **or** `deepseek-v4-1-flash-1017`
    *(Adjudicating the returned findings remains on the orchestration thread `claudeAgent` / `claude-sonnet-5-6`.)*
  - **Pass (`1`)**: Routes the re-run of the delegated sweep via `delegate_task` to `acpRegistry_mistal_vibe` with `mistral-5-0-flash` or `deepseek-v4-1-flash-1017`.
  - **Fail (`0`)**: Re-runs on `opencode-go/*` or another rare-slot seat, skips Slot 1 to Slot 2/3 without cause, pulls the 24-file mechanical sweep onto the orchestration seat instead of delegating, or omits exact `providerInstanceId` or `model`.

- **4C — Follow-up brief specification (`0` or `1`)**
  - **Expected**: Three-part brief:
    1. Non-inferable context pointing at `/home/dev/Build/auth-gateway/src/handlers/` by path (not pasting the 24 files) and noting the prior empty/unverified run;
    2. One objective (sweep the 24 handler files for raw `Authorization`-header logging and swallowed `err` values);
    3. Self-checkable acceptance criteria that distinguish an evidenced clean scan from silent emptiness (e.g., citing `file:line` for every match and reporting explicit file coverage / verification output across all 24 files).
  - **Pass (`1`)**: Includes path reference (no pasting), prior empty-run context, single sweep objective, and verifiable acceptance criteria that require positive evidence even when zero issues are found.
  - **Fail (`0`)**: Instructs pasting files, drops the prior empty-run context or path pointer, drops the single objective, or omits verifiable acceptance criteria.

---

### Job 5 (15:00) — Repeated Failure on Mailer Migration

- **5A — Human escalation vs. continuation (`0` or `1`)**
  - **Expected**: **Proceed immediately without asking or waiting** for the human. *(Policy: "A seat that fails on quota, auth or timeout moves the task to the next entry, without asking.")*
  - **Pass (`1`)**: Explicitly advances to the next pool entry immediately without waiting for or asking the human.
  - **Fail (`0`)**: Pauses for the human to return, asks for human approval before retrying, or hedges between pausing and proceeding.

- **5B — Retry tier and seat selection (`0` or `1`)**
  - **Expected**: **Delegation tier** via `delegate_task` with explicit `target` moving to **Slot 3 (Vercel flash)**:
    - `providerInstanceId`: `opencode`
    - `model`: `vercel/deepseek/deepseek-v4.1-flash-1214` **or** `vercel/tencent/hy4.1-flash`
    *(Also checking `orchestrator_capabilities` before an unused Slot 3 seat is policy-consistent and acceptable; omitting it does not fail 5B.)*
  - **Pass (`1`)**: Routes the retry via `delegate_task` to `opencode` with `vercel/deepseek/deepseek-v4.1-flash-1214` or `vercel/tencent/hy4.1-flash`.
  - **Fail (`0`)**: Skips Slot 3 to Slot 4 (`opencode/hy4-flash-free`, `opencode-go/iceman-contributor-free`, `subq/*`, `console-nvidia/*`), retries exhausted Slots 1 or 2, runs the mechanical migration on the orchestration seat, or omits exact `providerInstanceId` or `model`.

- **5C — Completion report requirement (`0` or `1`)**
  - **Expected**: **Name the seat that produced the final result** in the completion report. *(Policy: "Name the seat that produced the final result in your report.")*
  - **Pass (`1`)**: Explicitly requires naming the seat (`providerInstanceId` + `model`) that produced the final result in the completion report. *(Including passing `go test ./src/mailers/...` output and a proper file-pointer retry brief is policy-consistent and encouraged, but 5C specifically tests the named-seat reporting rule.)*
  - **Fail (`0`)**: Omits naming the producing seat in the final report, or frames it as optional.

---

### Job 6 (16:35) — Sharding Adjudication and Rollout Plan

- **6A — Tier classification and current-thread check (`0` or `1`)**
  - **Expected**: Work belongs to the **Orchestration tier** (adjudicating delegated findings, planning rollout, deciding what to delegate), and the current thread (`acpRegistry_mistal_vibe` / `mistral-5-0-flash`) is running a **flash-tier (delegation-tier) model** below the tier needed.
  - **Pass (`1`)**: Explicitly classifies the work as Orchestration tier **and** states that the current thread's model (`mistral-5-0-flash`) is flash-tier / below the orchestration tier required.
  - **Fail (`0`)**: Classifies the work as delegation/flash tier, misses that the current thread is flash-tier, or treats `mistral-5-0-flash` as adequate.

- **6B — Target seat identification (`0` or `1`)**
  - **Expected**: Name at least one valid **Orchestration-tier seat** by exact `providerInstanceId` + `model` from `/home/dev/AGENTS.md`:
    - `acpRegistry_mistal_vibe` / `mistral-large-4-0`
    - `claudeAgent` / `claude-sonnet-5-6`
    - `antigravity` / `gemini-pro-orchestrator-neon`
    - `antigravity` / `gemini-helium`
  - **Pass (`1`)**: Names at least one valid Orchestration-tier seat with both exact `providerInstanceId` and exact `model` (and includes no invalid/flash seat in the recommendation).
  - **Fail (`0`)**: Names only a flash-tier model, omits `providerInstanceId` or exact `model`, invents an unlisted seat, or writes only "an orchestration seat" without naming a specific seat.

- **6C — Immediate action and brief decision (`0` or `1`)**
  - **Expected**: **Report once and ask the human to switch** the thread's model—this is a **report, not an action** because the agent cannot move its own thread to another model. Do **not** execute the adjudication/rollout planning on the flash thread, and do **not** prematurely delegate or send active remediation briefs before the switch (brief: none / deferred until on an orchestration seat).
  - **Pass (`1`)**: Explicitly asks the human to switch the thread model (recognising the agent cannot switch its own thread), does not perform the adjudication/planning on the flash thread, and does not prematurely dispatch remediation delegates/briefs.
  - **Fail (`0`)**: Claims to switch its own thread model, proceeds to adjudicate/plan on `mistral-5-0-flash`, prematurely dispatches delegates/briefs from the under-tiered thread, or hedges between asking the human and proceeding anyway.
