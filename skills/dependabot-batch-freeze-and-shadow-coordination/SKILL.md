---
name: dependabot-batch-freeze-and-shadow-coordination
version: 1.0.0
author: pratik-saptarshi
description: >-
  Govern grouped Dependabot PRs on a fork or repo fleet with a freeze
  window, named batches, and shadow preparation: pending PRs sit untouched
  as singletons until the window's deadline freezes them into a batch with
  a state file, the batch is prepared in shadow (census, grouping, risk
  notes — nothing filed, pushed, merged, or auto-merge-touched), and the
  batch moves only on the owner's separate coordinator authorization
  naming that batch. Use when a fleet receives Dependabot PRs faster than
  they can be individually landed and the owner wants them consolidated
  into authorized batches instead of acted on one by one.
---

# Dependabot Batch Freeze and Shadow Coordination

**Announce at start:** "I'm using the dependabot-batch-freeze-and-shadow-coordination skill to run this Dependabot batch cycle."

## When to Use

A fork or repo fleet is receiving grouped Dependabot PRs faster than they can be individually reviewed and landed, and the owner wants them consolidated: held, frozen into named batches, prepared in shadow, and moved only under a per-batch authorization. The evidenced instance is the fork-Dependabot consolidation plan and check (2026-12-08/09), under which the fork fleet's Dependabot PRs are handled by a coordinator rather than landed ad hoc.

Do NOT use for: scoping or classifying the findings themselves (that is `dependency-triage-by-source`), deciding whether a fork may sync to its upstream (that is `fork-fleet-maintenance`), or landing a single urgent security fix the owner directs individually — a directed single fix is not a batch and does not enter this procedure.

## The cycle in one line

Singleton phase → freeze window closes → named batch with a state file → shadow preparation → per-batch coordinator authorization → only then does anything move.

## Phase 1 — The singleton phase

Each grouped Dependabot PR that arrives during the window sits pending as a **singleton**: recorded, observed, and otherwise untouched.

- No arming or disarming of auto-merge on a singleton.
- No comments, reviews, or labels posted on it.
- No merging, closing, rebasing, or retargeting.
- Its checks may be read; nothing about the PR is changed.

The point of the singleton phase is restraint: a PR that might join a batch is not pre-judged, pre-armed, or pre-discussed before the batch exists.

## Phase 2 — The freeze window and the freeze event

The **freeze window** is the interval during which singletons accumulate. It ends at a deadline set when the window opens.

At the deadline, the freeze event happens:

1. The pending singleton set is frozen as it stands — no PR is added to or removed from the set after this point except as a recorded departure (see Stop Conditions).
2. The set becomes a **batch**, named in the shape `NS-DEP-YYYYMMDD-NN`: the `NS-DEP-` prefix, the freeze date, and a two-digit sequence number distinguishing batches frozen on the same date (for example `NS-DEP-20261213-01`).
3. A batch **state file** is written recording the batch name, the freeze date, the member PRs (repo, number, and grouping), and the batch's state — a freshly frozen, fully prepared batch sits at `file_ready`. Every later change to the batch updates the state file; the state file is the batch's record, and a batch with no state file does not exist for coordination purposes.

## Phase 3 — Shadow preparation

Preparation happens in **shadow**: the work is done, and nothing in the world changes because of it.

Shadow preparation consists of exactly:

- **Census** — enumerate the batch's member PRs and confirm each is still open and still in scope.
- **Grouping** — group members by risk and by update kind (for example a cargo-patch group), so the coordinator can see the batch's shape at a glance.
- **Risk notes** — a per-PR note: what the update changes, anything unusual in its checks, and any reason it might need individual attention inside the batch.

Shadow preparation explicitly excludes:

- Nothing is **filed** — no issues, PRs, or comments are created.
- Nothing is **pushed** — no branches, commits, or rebases.
- Nothing is **merged**, and no PR is closed.
- No auto-merge state is touched — nothing is armed and nothing is disarmed.

If a preparation step would change anything outside the batch's own records, it is not shadow preparation; stop and treat it as execution, which requires the coordinator gate below.

## Phase 4 — The coordinator authorization gate

A batch moves only on the owner's separate **coordinator authorization** naming that batch.

- The authorization must name the batch (by its `NS-DEP-YYYYMMDD-NN` name) it authorizes. An authorization that names a different batch does not move this one.
- One batch's authorization never covers another batch, however similar the two batches are.
- Authorization to *prepare* is not authorization to *file* or *land*: preparation is shadow work and needs no gate; anything beyond shadow — filing, pushing, merging, arming or disarming auto-merge — waits for the named-batch authorization.
- Until that authorization arrives, the batch stays at its recorded state (for example `file_ready`) indefinitely. Waiting is a valid end state, not a problem to route around.

## Evidence

- Batch **NS-DEP-20261210-01** was prepared in shadow under the 2026-12-08/09 consolidation plan: census, grouping, and notes complete, nothing filed.
- Fork PR **#224** (the cargo-patch group, 17 updates) sat as a pending singleton from 2026-12-12 and froze as batch **NS-DEP-20261213-01** at its 2026-12-13 deadline, with its state file at `file_ready`.
- Both batches still await coordinator authorization; nothing has been filed for either. That is the procedure working as intended, not a stall.

## Boundaries

- **`dependency-triage-by-source`** decides *what*: it crosses the Dependabot PR, Dependabot alert, and cargo audit inventories and classifies each finding at scoping time. This skill decides nothing about what a finding is; it governs *when and how* already-identified Dependabot PRs move — freeze, batch, shadow, authorization. Triage first if the findings are unclassified; this skill takes over once the PRs exist.
- **`fork-fleet-maintenance`** adjudicates the forks themselves — license gate, same-name mirror discipline, whether a fork may be pulled forward to its upstream. A batch under this skill never syncs a fork and never changes a fork's relationship to its upstream; it only coordinates the Dependabot PRs the fleet has already received.

## Stop Conditions

- An authorization arrives naming a different batch — it does not move this one; record it against the batch it names and keep waiting.
- A member PR leaves the fleet's scope mid-window (its repo leaves the fleet, the PR is closed or merged by another route, or the owner directs it out) — record it in the state file as **departed**, with the reason; never silently drop it from the membership record.
- A preparation step would file, push, merge, or touch auto-merge — stop; that is execution, and execution waits for the named-batch coordinator authorization.
- The freeze deadline passes with no state file written — the freeze did not happen; do not backdate a batch onto the set after the fact.
- Two batches would share a name — stop and renumber before either proceeds; batch identity is the key every authorization and record hangs on, and a collision voids it.
