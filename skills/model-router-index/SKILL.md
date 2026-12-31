---
name: model-router-index
description: Use when deciding which provider and model should run a task, whether to delegate it or do it locally, how to brief a delegate, or what to do when a delegate fails, returns nothing, or the current thread's model sits below the tier the work needs.
metadata:
  display-name: ModelRouterIndex
  short-description: Resolve a task to a tier, a provider/model seat, and a delegation brief.
---

# Model Router Index

Work splits into the part that decides and the part that executes. Route first, delegate second.

Scope: local development environment only. NeuroStrata is out of scope; do not sync or open a PR for
this skill there.

Seats, pool order, the quota note and the briefing rule live in the host's orchestration and
delegation instruction files and in `role-models.json`. This skill decides; those files name. Where
they disagree, they win. The policy, its machine-readable form and the evaluation of this skill are in
`docs/model-routing/` in the autonomous-engineering-platform repository.

## Route in one pass

1. **Classify.** Judgement about whether something should land, or about what other work to do —
   independent review, approval, adjudicating findings, planning, choosing delegates — is
   orchestration. Reading, extracting, summarising, applying a change is execution. A change a
   compiler, test or codemod fully verifies on its own — a mechanical rename, a codemod — is local:
   no seat.
2. **Resolve the seat** from the policy, not from memory: `mcp_model_routing.route_for_role` for a
   role, `mcp_model_routing.check_delegation` for a target you already have in mind, and
   `~/.config/t3code/role-models.json` when the tools are absent. The host instruction
   files hold prose copies.
3. **Scope the constraints.** A constraint sits on the job whose text states it. Apply it to another
   job only when that text says fleet-wide, or the day's brief says so. Write the scope you used
   beside each seat, so a misread shows up in the plan.
4. **Confirm ids before spending them.** Call `orchestrator_capabilities` once per session. Its
   default answer is a short list with an omitted-model count, so a seat missing from that list is
   unconfirmed, not absent; confirm absence only after `search: "<id>"` returns nothing. A model id
   may itself contain a slash: pass `providerInstanceId` and `model` separately to `delegate_task`
   through `target`.
5. **Brief.** Context the child cannot infer (paths, prior findings, what is ruled out), one
   objective, acceptance criteria it can check itself. Point at files; paste only what it cannot
   reach.
6. **Failure ladder.** Quota, auth, timeout, or an empty result moves the task to another seat of
   the same tier, carrying whatever artifact the failed child produced. When the tier has no seat
   left, the judgement comes back to the human rather than down to an execution seat. An empty
   result is a failure, never a clean one.
7. **Report the seat** that produced the final answer, and any substitution. Check the result's
   `executedModel` against the model you asked for: a provider can accept an id and run something
   smaller, so report what ran, not what was requested. Some drivers leave `executedModel` empty;
   then say the model that ran is unconfirmed.

## Thread mismatch

When this thread's own model sits below the tier the work needs — a flash model adjudicating a
review — report it in one line before the verdict, name the seat to switch to, and ask for the
switch in the same message: "this thread is deepseek-v4-1-flash-1017; switch to claude-sonnet-5-6
before I adjudicate." Hold the verdict until the human answers.

## Brief template

```
Context: <paths, prior findings, ruled out>
Objective: <one sentence>
Acceptance: <checks the child runs, verbatim>
Return: <artifact shape, where it goes>
```

## Quota that looks like silence

`opencode-go/*` runs on a monthly quota and returns nothing rather than an error, so an empty result
from that family reads as exhaustion, not as a clean review. Probe the quota before trusting
silence, and keep that family in the rare slot the pool reserves for it.

## Common mistakes

| Mistake | Fix |
|---|---|
| A constraint from one job applied to every job | Name the scope per job (step 3) |
| An empty delegate response read as "no findings" | Read it as failure, retry another seat (step 6) |
| A 200-file mechanical rename sent to a model | Codemod and compiler verify it (step 1) |
