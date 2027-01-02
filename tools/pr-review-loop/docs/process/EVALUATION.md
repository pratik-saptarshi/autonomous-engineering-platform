# v2.3 candidate evidence

## M0 intake

The baseline is the root commit f54af98. BASELINE.sha256 covers all 23 imported files. The state schema is in storage.py. No runtime data or credentials were imported. The reference HTML and operational scripts are historical inputs. Do not execute the launchd installer in this repository. It points at the protected runtime.

The investigator checked every ID at that revision. The following dispositions distinguish controlled observations from policy counterexamples. M1 eval IDs refer to SPEC.md. The remaining milestones require separate decisions under REMEDIATION.md.

| ID | Priority | Evidence at baseline and expected decision |
| --- | --- | --- |
| F-01 | P1 | verify_stage1_g1.py 150–171. Temporary seven-hour history with one reconciliation and no validation passed. Must reject. |
| F-02 | P1 | Same checker 105–130. Empty workbook population and one open indexed PR passed. Must reject. |
| F-03 | P1 | storage.py 309–345, 527–591. Lock acquisition replaces lease evidence. Old test demands killing a child by PID. L1–L4 supersede that behavior. |
| F-04 | P1 | HTML 106, 131, 231. One clean unchanged pin cannot reach a second round under admission. Require a bounded confirmation exception. |
| F-05 | P1 | stage1.py 186, 403–407. Only thread 101 unresolved implies a false clear. T1–T2 require completeness. |
| F-06 | P2 | verify_stage1_g1.py 187–204. Status-only created a report in an empty temporary report location. Require zero writes. |
| F-07 | P2 | stage1.py 86, 594–608. Dropping a synthetic final event then regenerating local mirrors passed local verification. An independently retained head rejected that same ledger. |
| F-08 | P2 | HTML 147–159. A silent author on a tracker-only park cannot enter publication. Require migration with provenance. |
| F-09 | P2 | HTML 228–229. Ten dispositions cannot be obtained under a zero-publication policy. Require owner decision on pilot. |
| F-10 | P2 | HTML 227. Late Sunday pending work can escape a premature measurement. Require a cohort maturity rule. |
| F-11 | P3 | HTML 49 vs 239. A 21st repository exposes contradictory scope. Require the fixed list. |
| F-12 | P3 | HTML 61, 236 vs tracker.py 500–526. Local-only refresh cannot establish cloud sync. State local contract. |
| F-13 | P1 | census.py 171–176, 269–285, stage1.py 508. A stale snapshot can overwrite a concurrent lease or verdict. S1–S2 require guarded field ownership. |

The four temporary-state observations (F-01, F-02, F-06, F-07) used an offline one-repository fixture, one indexed PR, synthetic COMPLETE hours 11–17 on December 9, one successful reconciliation at hour 17, and a genesis ledger. For F-07 the separate head followed a synthetic TEST append. No live ledger was altered. F-04 and F-08 through F-12 are policy checks, not runtime test passes.

## Acceptance boundaries

Baseline suite passed 13 tests including the obsolete signal expectation. An M1 suite pass alone cannot attest G-1. Stage 2 remains on hold. No persistent service changes, external writes or deployment are part of this evaluation.
