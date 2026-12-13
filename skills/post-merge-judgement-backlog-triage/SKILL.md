---
name: post-merge-judgement-backlog-triage
version: 1.0.0
author: pratik-saptarshi
description: >-
  Triage the Standing PR Review Loop's post-merge judgement backlog: PRs
  that merged before the loop judged them. Keep a per-PR backlog record,
  re-check every finding at the merged tree by validate-on-main, disposition
  each finding as discharged, moot, or surviving, and convert only the
  surviving findings to follow-up issues through the outgoing-text gate.
  Use when a PR has merged unjudged — by maintainer merge, parallel-hand
  merge, or auto-merge — and its findings still need judgement against
  main, or when a commissioned post-merge run works the backlog down.
---

# Post-Merge Judgement Backlog Triage

**Announce at start:** "I'm using the post-merge-judgement-backlog-triage skill to work the post-merge judgement backlog."

## When to Use

The trigger is the merged-unjudged state: a PR merged before the Standing PR Review Loop judged it. The merge route does not matter — a maintainer merging on their own timetable, a parallel hand merging work this lane did not see land, or auto-merge firing on a green moment all produce the same debt. The PR is closed and its code is on main, but its findings were never dispositioned, so nobody can say whether they were fixed, overtaken, or are live on main right now.

This skill is the fleet backlog programme the loop's post-merge runs follow: runs 3–5 (2026-12-09) established its shape — run 3 filed 18 follow-up issues (#673–#690, including P1 #682) after validate-on-main; run 4 was the first full autonomous Stage 4 exercise (11 texts posted, byte-verified). The backlog is a standing quantity, not an incident: it grew from 34 (2026-12-12) to 48 (2026-12-13, after #782 merged unjudged), and run 6 is still uncommissioned — an uncommissioned run works nothing down, so the record must stay accurate while it waits.

Do NOT use for: a single just-merged PR's gate battery — that is `post-merge-spot-check`, which runs behavioural tests and spot checks against one merged PR's base at its pinned head. This skill starts where that battery leaves off, at fleet scale and over findings, not gates. Do NOT use for a re-review of open PRs — that is `pr-fleet-review`, and an open PR's findings belong to its own review cycle, not to this backlog. The verdict and disposition vocabulary here draws on `product-pr-workflow` (its Stage 2 taxonomy); do not invent local verdict terms.

## The Backlog Record

The record is the programme's source of truth. One entry per merged-unjudged PR, carrying at least:

- the PR number;
- the merged head — the head SHA as merged, pinned, not "latest";
- the judging state — unjudged, in judgement, or fully dispositioned, with the run that changed it.

Every count this programme reports comes from the record: the backlog count is counted from the record, never estimated from memory, from a tracker, or from how the queue feels. When a PR merges unjudged, add its entry at once, even if no run is commissioned to judge it yet — an unrecorded merged-unjudged PR is invisible to every later run. When every finding of a PR reaches a disposition below, mark its judging state fully dispositioned; it leaves the backlog count only then.

## Validate-on-Main

No finding is dispositioned from its pre-merge evidence. The PR's diff is gone; what matters is the code as it stands on main now.

1. **Pin current main.** Record the main head the validation runs against. Every re-check in the run cites that pin, so a later reader can tell exactly which tree each disposition describes.
2. **Re-check each finding at the merged tree.** For every finding the pre-merge review raised — or would have raised, for a PR nobody reviewed at all — go to the finding's code at the pinned main and verify its state first-hand. The merged tree differs from the reviewed diff in three evidenced ways: the author may have fixed the finding in a responsive push before merging, a later change may have removed or rewritten the code the finding was about, or the finding may stand exactly as raised.
3. **Disposition only what the re-check shows.** A finding whose code cannot be located at the pin is not discharged by default — locate where it went first; only a re-check that establishes the code's current state supports a disposition.

## Dispositions

Every finding ends in exactly one of three dispositions:

- **Discharged** — the re-check at main shows the defect is gone because it was fixed: the author's responsive fix landed before the merge, or a later change corrected the code. The record names the fixing change.
- **Moot** — the re-check shows the code the finding was about no longer exists or no longer carries the defect's premise: the area was rewritten, removed, or superseded, so the finding has nothing left to attach to. The record names the change that mooted it.
- **Surviving** — the re-check confirms the finding's defect is present at the pinned main, unchanged in substance. Only surviving findings convert to follow-up issues.

Discharged and moot findings are recorded, never filed. Their record entry — finding, disposition, and the evidence at the pin — is their complete closure; filing an issue for a defect that is not on main would send a maintainer after code that does not carry it. The #669/#671 conversion (2026-12-10) is the worked example: it closed 10 of 13 findings via the authors' responsive fixes and dispositioned the rest on main — most of a backlog PR's findings end recorded, not filed, and that is the programme working, not findings being lost.

## Converting Surviving Findings to Issues

A surviving finding converts to a follow-up issue. Conversion is a publication act, and it passes both gates before anything is filed:

1. **Fresh-validator gate.** An independent validator who took no part in the judgement re-checks the surviving set against the pinned main: each finding's code is where the record says it is, each disposition matches its evidence, and no discharged or moot finding has leaked into the filing set.
2. **Outgoing-text gate.** Every issue text passes the outgoing-text gate before filing. The filing mechanics — one issue per surviving finding, or surviving findings grouped by theme where a theme genuinely binds them — follow `filing-validated-issues`; the gate and the validator are not optional extras on top of it.

File one issue per surviving finding, or group by theme per the filing precedent. The precedent is PR #664: judged MERGE WITH FIXES, then merged by the maintainer minutes later, and its conversion found all 8 code findings surviving on main and filed them. Eight of eight surviving is the other end of the range from #669/#671 — the conversion files what the re-check confirms, whether that is everything or almost nothing, and the count is an outcome of validate-on-main, never a target set before it.

A surviving P1 is filed, not silently carried. Severity does not soften at conversion time: a P1 that survives on main becomes its issue in the same run that confirms it, flagged at its real severity — run 3's filings included P1 #682 on exactly this rule.

## Stop Conditions

- A finding cannot be re-checked at the pinned main — its code cannot be located and its fate cannot be established. Stop that PR's judgement there and record the gap; do not guess a disposition to complete the row.
- The fresh validator disagrees with a disposition. The finding returns to validate-on-main at a fresh pin; it is not filed, and not recorded as closed, on the disputed evidence.
- The outgoing-text gate fails an issue text. The filing waits for the text to pass; the finding stays surviving in the record meanwhile — a gate failure delays the issue, it does not downgrade the finding.
- The backlog count would be reported from anything other than the record — an estimate, a stale tracker figure, a remembered number. Stop and count the record first.
- The run is not commissioned. Record new merged-unjudged PRs as they land, but work no backlog down and file nothing until a run is commissioned — run 6 is still uncommissioned, and an uncommissioned backlog is reported as it stands, not quietly triaged.
