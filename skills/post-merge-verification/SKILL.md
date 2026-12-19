---
name: post-merge-verification
description: Re-verify a merged PR's unfixed panel or review findings against current main, classify each one, and file the survivors as issues. Use when a PR merges with panel findings still standing, when a post-merge verification batch is run over a set of merged PRs, or when an already-filed post-merge issue needs reconciling against main.
---

# Post-Merge Verification & Survivor Filing

> Installed live 2026-12-16 from pattern-mining candidate A20 (panel verdict BUILD, 2026-12-14 evaluation), approved by Pratik in the Pattern mining lane.

## Rule

Merging does not close a panel's findings. A finding that was never fixed is not resolved by the merge that carried it — it is inherited by main, and it stays live until someone checks it against the merged tree. Every merged PR with standing findings therefore enters this program: each unfixed finding is re-verified against current main — never against the merged branch's head — classified, and either filed, reconciled, or recorded as closed with its evidence. Verification against anything other than the merged tree produces artifacts, not findings: a residual diffed against the pre-merge head can look alive when main never carried it.

## Procedure

1. Build the batch: list the merged PRs in scope and every finding their panels left unfixed at merge time (from the panel records, not from memory). Record the main SHA the batch is verified against.
2. Re-verify each finding against current main, first-hand: read the code at the cited location on main and reproduce or refute the finding there. Findings are checked against main even when the merged branch's head is still available — the head is not the merged tree.
3. Classify each finding in exactly one state: FIXED (the defect is gone on main — cite the fixing commit or the code as it now reads), SURVIVES (the defect is present on main — cite the evidence), MOOT (the code or feature the finding attached to no longer exists), ELECTION (the finding stands or falls on an owner decision, not on code state), or UNVERIFIABLE (the claim cannot be checked against main — say why).
4. File the survivors. P1s are filed individually. P2/P3 survivors are filed as validator-gated consolidated issues with per-PR tables whose columns are Finding | Severity | Evidence on main | Impact. Filing mechanics — evidence gates, draft shape, validation before submission — belong to `filing-validated-issues` and the batch-filing rules in its TB-15 amendment; this program supplies the verified survivor set, not the filing craft.
5. Reconcile before and after filing: check the already-filed issues covering this scope first (a survivor already filed is linked, not re-filed), and close or correct any filed issue whose findings this batch shows FIXED or MOOT, with the main-tree evidence cited on the issue.
6. Report the batch: PRs covered, findings checked, the count in each classification state, issues filed or reconciled, and the main SHA. A batch with unverified findings is reported as partial, never rounded up to complete.

## Boundary

- `pr-review-loop` owns the pre-merge loop — census, validation, disposition, and verdict posting on the PR itself. Its "Posting a verdict" section hands a merged PR's standing findings to this program; nothing here re-opens the pre-merge record.
- `filing-validated-issues` owns the mechanics of filing an issue well. This program decides *what* gets filed after a merge — the verified survivor set and its classification — and composes that skill for the filing step rather than restating it.
- `dual-verification` governs whether to trust one delegated verdict. This is the standing program over many merged PRs and batches; individual delegated verifications inside a batch still follow it, and finding-level claims are validated per `review-comment-validation` before classification.

## Evidence

- Upstream NeuroStrata lane, directive 2026-12-09: the owner directed post-merge verification as a standing program. First run, on main @09dcad8c, checked ~187 findings across PRs #566, #594–#602, #607, #608, and #612, and filed 8 P1 issues, #617–#624.
- Batch 2, 2026-12-09: consolidated issue #632 carried 190 findings in 15 per-PR tables; PR #613's survivors were filed individually as #634–#646. Batch 3: 313 findings, 265 classified SURVIVES, filed as #672 after a validator rejected the first draft.
- Batch 4, 2026-12-11: a 3-day census covered 70 merged PRs and ~1,500 findings; 656 survivors were filed as #746 after a validator caught a severity miscount. Four batches re-verified roughly 2,400 findings against main in total.
- PR #821, 2026-12-15: merged with standing findings; survivors were re-validated on main and filed as issue #822 — the hardlink P2 classified FIXED, the TOCTOU P2 SURVIVES, the rollback P2 narrowed.
- The counter-case, 2026-12-07: one residual appeared to survive only because it was diffed against the pre-merge head; checked against the merged tree it was an artifact and was correctly not filed — the reason step 2 pins verification to main.
