---
name: three-way-reconciliation
description: Use when a sync between a live tree and its canonical repo finds genuine two-sided divergence — both sides carry unique content and neither may win by copy — to reconcile the two sides per file with a published loss ledger.
---

# Three-Way Reconciliation with a Loss Ledger

> Installed live 2026-12-21 from pattern-mining candidate A26, approved by Pratik in the Pattern mining lane.

## Rule

When both sides carry unique content, direction-copying destroys one side; reconciliation is per file and proved by census, not asserted; a reconciliation without a published loss ledger is an assertion, not a reconciliation.

## Procedure

1. Run the drift census first (`live-canonical-drift-census`) and isolate the genuinely two-sided files — files only one side changed are not this skill's problem.
2. Per two-sided file, census both versions' content units (hunks/lines) and test coverage: does one side's restructure already contain the other side's content?
3. Take the covering version where coverage is proved; where neither side covers, perform a true merge of the two versions.
4. Publish a loss ledger with the reconciliation: every content unit not carried over, and why it is not substantive; a ledger of zero losses is stated as zero, not omitted.
5. Judgement calls that land on neither side (the exactly-one-line shape from PR #278) are documented in the PR body, named as judgement calls.
6. The reconciled result, with its loss ledger, goes through the normal deliberate-PR route — never the daily/automated sync.

## Boundary

- `live-canonical-drift-census` (A15) classifies drift direction and governs ruled-direction copies — this skill begins where that census ends in two-sided divergence, the case A15's copy procedure cannot settle.
- The daily skill-sync's blocked/excluded states (TB-3) are the sync's own machinery — this skill is the deliberate reconciliation the owner commissions out of that queue.

## Evidence

- 2026-12-09, Eng — AEP skill-sync (daily sync blocked on 4 repo-ahead files; owner ruled "reconcile in a deliberate PR"; PR #278 proved live contained every #164 hunk verbatim, one documented neither-side line; independent review CLEAN; merged).
- 2026-12-16, Eng — AEP skill-sync (3 newcomer files with 43/51/81 live-unique lines; per-file censuses proved live covers repo for all 3; merged result = live version; loss ledgers recorded 0 substantive losses; carried in PR #300).
