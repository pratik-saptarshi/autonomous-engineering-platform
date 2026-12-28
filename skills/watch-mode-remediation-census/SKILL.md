---
name: watch-mode-remediation-census
description: Use when a portfolio of open PRs nobody is actively driving needs recurring oversight — to run census waves that judge each PR clean / pending / not_clean on its exact current head, record findings unresolved, and make no fixes until the owner assigns fix mode for a named PR.
---

# Watch-Mode Remediation Census

> Installed live 2026-12-28 from pattern-mining candidate A32, approved by Pratik in the Pattern mining lane.
> TB-26 (2026-12-28 Track B) is folded into this skill: its verdict-lifecycle and watch/fix-mode clauses are the two sections below. TB-26 does not land separately in `pr-review-loop`.

## Rule

For a portfolio of open PRs nobody is actively driving, run recurring census waves in strict watch mode — judge every PR on its exact current head, record findings unresolved, and make no fixes. A reviewer's absence is never a pass, head movement resets the verdict, and a finding leaves watch mode only when the owner explicitly assigns fix mode for that PR, naming it. Each wave report names what is waiting on the owner's word.

## Procedure

1. Carry the state — open the wave state file the operating lane keeps, or start one; per PR it records repo, number, last judged head, verdict, mode, the wave the PR was first seen (its age-in-watch), and its standing findings; baselines carry wave-to-wave, closed PRs are dropped with the drop recorded, new PRs are added with their addition wave.
2. Census on exact heads — for each PR, verify the current head first (`headRefOid` against the branch ref; a lagging ref is waited out, never judged).
3. Judge — each PR gets exactly one verdict on its current head: `clean` / `pending` / `not_clean`, under the verdict-lifecycle rules in the next section (including its `PROVISIONAL-CLEAN` state); head movement since the last wave resets the verdict to unjudged, which reports as `pending` until re-judged.
4. Record findings — new findings are recorded unresolved, with severity and pointer; no fixes are made, no remediation is posted, no fix branches are opened for any PR in watch mode.
5. Report the wave — counts by verdict, drops and additions, verdict reversals (per the lifecycle section), age-in-watch for every PR carrying unresolved findings, and the explicit list of findings waiting on the owner's fix mode word.

## Verdict lifecycle

- A verdict is recorded as `PROVISIONAL-CLEAN` — not `clean` — until reviewer presence on the exact head is verified (the expected reviewers actually reviewed that head; a no-show is a recorded gap, never a pass); only then does it become `clean`.
- Every verdict change is logged as an append-only reversal entry naming the PR, the prior verdict, the new verdict, the head, and the presence evidence; a prior wave's verdict is never edited in place.
- Head movement always reopens the verdict (per Procedure step 3), in either direction — the wave-36 shape: #290 clean→pending on a head move, #307 pending→clean once presence on its unchanged head was confirmed.

## Mode state

- Every PR in the census carries an explicit `mode: watch | fix` field in the state file, default `watch`.
- The transition to `fix` happens only on the owner's word naming that PR, and the assignment and its date are recorded in the state file.
- A PR in `fix` mode is remediated under `pr-review-loop` / `feature-pr-pipeline`, outside this skill, and its wave line reports the handoff rather than a verdict.
- Its age-in-watch — waves since the PR entered the census with its findings unresolved — is reported for every watch-mode PR in every wave report, so a parked finding's age is never invisible (the #318 shape: a P2 parked across waves 34–36, still awaiting the word).

## Boundary

- `pr-review-loop` is per-PR and comment-driven, and it remediates — A32 is the portfolio census whose defining rule is the opposite: watch, judge, record, never fix; when the owner assigns fix mode for a PR, that PR hands off to `pr-review-loop` and the pipeline, outside this skill. TB-26's verdict-lifecycle and watch/fix-mode clauses live in this skill, not in `pr-review-loop`.
- `post-merge-verification` (A20) re-verifies findings on *merged* PRs against main — A32 covers open PRs only, and a PR that merges leaves the census (its survivors become A20's).
- The single-PR monitor-mode pattern (A16, proposed 2026-12-07) watches one maintainer-active PR for stalls — A32 is the multi-PR portfolio form with a persistent state file.
- `merging-gated-prs` owns merge authorization — a fix-mode transition resembles a gate, but A32 never merges and never authorizes; it records the owner's word and reports age-in-watch until the word comes.

## Evidence

- Wave 33, 2026-12-22 — 25 PRs, all watch, 0 fixes, state advanced 32→33.
- Wave 34, 2026-12-23 — 19 PRs, 0 fixes, dropped 8 closed AEP PRs, added #323/#324, judges clean 3 / pending 8 / not_clean 8, new P2s on #290 and #318 held watch-only.
- Wave 35, 2026-12-24 — 18 PRs, no fixes, clean 3 / pending 8 / not_clean 7, #307's clean reversed to pending (Codex had not reviewed that exact head).
- Wave 36, 2026-12-25 — 20 PRs, no fixes, clean 3 / pending 7 / not_clean 10, added #328 and NeuroStrata #234, #318's VectorIndex.ts directApi P2 still unresolved, awaiting the owner's fix-mode word.
