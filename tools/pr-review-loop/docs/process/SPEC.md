# Review loop candidate · M0/M1 acceptance specification

Scope is the isolated Python candidate only. REMEDIATION.md M1 supersedes the v2.2 killing rule in §3.1. Preserve default deny, the two-attempt cap, the 30-minute heartbeat deadline, four-hour maximum, hourly barriers and no external writes. M2–M4 remain gated separately. No test may touch production state, use live network or signal an unrelated PID.

## Evaluation protocol

Observe each new behavior failing for the intended reason on the preceding implementation. Use deterministic interleavings, real temporary files and locks, fake clock and API boundaries. Capture test name, red failure and green outcome in the task report. Run python3 -B -m unittest discover -s tests -v after each task. A clean suite is necessary but insufficient. Require independent specification and quality review.

## Task 1 — F-03. Separate worker leases from PR exclusion and recover safely

* L1. Ordinary mutex users never write or unlink worker evidence. Grant a unique UUID bound to PR, pin, token and holder. Grant, heartbeat and release must reject mismatched identity. Preserve crash evidence on uncertain legacy records. Test ordinary lock and intent reconciliation after worker crash.
* L2. Remove signal-based recovery and update the old test demanding termination. Stored PID reuse, ambiguous ownership, missing identity or a busy lock must produce no signals, no blocking, no PR changes and an observable defer/owner alert. Require nonblocking mutex acquisition, recheck lease identity, token, grant, pin, heartbeat and expiry after acquiring and before mutation. Test renewal and takeover between observation and lock acquisition. Reconcile must not hang before attempting recovery.
* L3. One confirmed expired generation fences once, rejects late writes, increments once and queues. Replaying is inert. Two distinct expiries at the same pin park for owner. Test maximum runtime despite recent heartbeat. Replace any real kill-based fixture with deterministic lease evidence.
* L4. For reconciliation snapshot intents under PR then intent lock, release before API read, reacquire in order and compare versions before recording a discrepancy. Test changed intent during unlocked read and preserve unchanged-intent reporting. No unrelated schedule, admission or publication changes.

## Task 2 — F-13. Merge only current writer-owned fields

* S1. Use Task 1's non-worker PR exclusion, then index lock. After API work, compare original generation, head, token and relevant state under lock. Never issue remote reads under these locks. Reject stale writes as incomplete, without publishing complete evidence, losing warnings or marking vanished on incomplete census. Include same-head stale generation, head change, lease renewal, busy lock and distinct PR updates.
* S2. Replace census and validation whole-index saves with field ownership patches or an atomic conditional merge. Preserve independent verdicts, leases, owner holds, identity, concurrent insertions and unrelated PR updates. A substantive new head must still invalidate an obsolete verdict. Test census over a concurrent verdict, delayed validation across lease renewal and new census, partial census with absent PRs and existing lock evidence. Audit scope prune and all direct save callers including initialization. Keep callbacks free of network I/O and avoid nested lock acquisition. No Stage 2 worker or G-1 redesign.

* S3. Generic index writes cannot replace worker grants or roll back fencing tokens, with or without an expected token. Test stale upsert, generic grant deletion and token rollback. Seed malformed legacy fixtures using test-only temporary disk writes. Do not weaken any Task 1 check. Stage tripwire effects until the state commit succeeds. A failed snapshot must not emit a false clearance.

## Task 3 — F-05. Tripwire evidence completeness

* T1. Fetch all review-thread IDs, resolution booleans and pageInfo by cursor per PR. Demand a stable census head on every page, consistent total, unique IDs, terminal count match and bounded cursor progress. Test thread 101 unresolved, multiple PRs, duplicate ID/cursor, changed head, malformed page and a complete empty population.
* T2. Absent or partial GraphQL, required REST failure, persistent disagreement, missing required evidence and pagination failure mean explicit UNKNOWN for affected evidence, incomplete validation receipt/history and no false clearance. Retain known hazards and previous warnings, surface newly proven hazards even on partial data. Distinguish a legitimate nullable value from missing fields. Test prior flag plus missing node, page-two failure, REST failure, new danger and subsequent complete clearance. Maintain deduplication and current census barrier. Update fixtures to model real response shape. Respect Task 2 generation checks. Do not change publication or G-1 code.
* T3. Check observable artifacts too. Tracker currently coerces missing thread evidence to 0. For UNKNOWN evidence make uncertainty visible in the generated workbook and JSON without hiding known alerts. Test actual workbook round-trip, partial GraphQL envelope with errors and usable positive evidence, and stale retry head mismatch. Keep unrelated API consumers strict. Never assume a budget denial means unarmed.
