---
name: recurring-workflows
description: "Use when the user wants a recurring loop in their life specified as a workflow: triggers, checkpoints, and briefs, ready to automate."
disable-model-invocation: true
---

# Recurring Workflows

Design specs for the recurring loops in the user's life so they can be delegated to automation. A **loop** is a repeated pattern: a morning routine, inbox triage, a weekly review. Picturing life as loops within loops reveals how predictable its activities are, which is what makes them worth automating.

## Find loops worth specifying

- Interview the user about their world: the tools they use, the channels they process, their own terminology. Keep raw notes in `~/workspace/workflows/NOTES.md` and sharpen fuzzy terms into canonical ones as they surface.

- Propose loops they have not noticed. Run the discovery through the grilling discipline: relentless rounds, one frontier at a time, a recommended answer per question.

## Write the workflow spec

- One spec per workflow in `~/workspace/workflows/<name>.md`, using only the vocabulary the spec needs:
  - **Trigger**: what fires each run. An **event** (a new email, a new file) or a **schedule** (every morning). Event-triggering is usually more efficient.
  - **Checkpoint**: a human-in-the-loop point where the user verifies or decides. Some workflows have none.
  - **Push right**: defer the checkpoint as far as it will go. Do maximal work before involving the human, so they are asked once, late, with everything prepared.
  - **Brief**: what a checkpoint presents. A tight, decision-ready summary (what was produced, why, and a link to the asset), never raw output.

- Mandate nothing structural: a workflow needs no schedule, no checkpoint, and no AI unless the grilling shows it does.

- A spec is done when an implementer could build it without asking a single question. Grill until then; nothing is done while a question remains.

## Implement it

- Map the spec onto real automation: `cron.add` for schedules, hooks for events.

- Never create a scheduled job or hook without the user's explicit approval of the schedule and scope.

## Changing a loop

Changing a loop's cadence, pausing it, or retiring it is not done when the job
itself is updated. In the same change:

- Enumerate every downstream consumer that reads the loop's output, and every
  staleness window, threshold, or SLA defined against its old cadence. Grep
  the cron instructions and lane records for the job's name, and search hooks
  and other relevant sources too; also search for references to the loop's
  outputs — artifact names and paths — since a consumer may use the output
  without naming the loop. Consumers are usually other jobs' steps, not a
  registry.
- For each consumer, either adjust its window to the new cadence, or record an
  explicit owner-decision-pending item naming the mismatch. A pending item is a
  recorded outcome, not an oversight — but it must exist in the change report,
  not only in a later discovery.
- When the loop is paused or retired, adjusting a window is not enough: for
  each affected consumer, disable it, redirect it, or otherwise adapt it to
  the producer's absence, or record that specific action as a pending
  owner-decision item in the change report.
- State the audit result in the change report: "dependents checked: N, adjusted:
  X, pending owner decision: Y". "No audit ran" and "audit ran, nothing depended
  on it" must never read the same.

Worked example (pending, not decided): on 2026-12-26 the AEP vendored lane's
evening machinery moved from daily/nightly to Fridays only. The Monday-morning
vendored sweep still judges the fleet census stale after 24 hours, so it flags
stale every Monday. The owner's decision — move the sweep to Saturday, or widen
its window to 4 days — is recorded as pending; this section exists so the next
cadence change surfaces its equivalent item inside the change itself.

Boundary: `standing_state_verification` verifies an arrangement's current state
when asked, and its "Paused arrangement" branch verifies a pause as executed.
This section runs earlier, at change time, and audits the dependents of the
change.
