# Cutover note: M1 state compatibility

**This note authorizes no deployment.** It records what the M1 candidate does with
state written by the running release, the checks to run before switching, and the
decisions the owner still has to make. Nothing here starts, stops or reconfigures a
job, and no live state was read while writing it.

The running deployment and this candidate share the same state directory names:
`state_index.json`, `tripwire_state.json`, `census_receipt.json` and
`pr_lock/*.meta.json`. The checks below use `STATE_DIR` for that directory; substitute
the actual path only in the environment where the check runs.

## Measured starting point

At the M1 review the coordinator measured, read-only: 87 rows in the state index, none
carrying `revision`, `lease_id`, `lease_holder_pid` or a non-zero `fencing_token`, and
an empty `pr_lock` directory. Re-run the checks below before cutover; this measurement is a
snapshot, not current truth.

## Preflight (read-only, before stopping the old release)

1. **No legacy lock sidecars.** Any `*.meta.json` in `pr_lock` is crash evidence:

   ```sh
   find "$STATE_DIR/pr_lock" -maxdepth 1 -name '*.meta.json' -print
   ```

   Expect no output. If there is output, see "Legacy lock sidecar" below; do not
   cut over until each one is decided.

2. **No row-level lease fields.**

   ```sh
   python3 - "$STATE_DIR/state_index.json" <<'PY'
   import json, sys
   fields = ("worker_lease", "lease_holder", "lease_holder_pid", "lease_expires_at")
   for key, row in sorted(json.load(open(sys.argv[1]))["prs"].items()):
       present = [f for f in fields if row.get(f) is not None]
       if present:
           print(key, present)
   PY
   ```

   Expect no output. If there is output, see "Row-level lease fields" below.

3. **Single writer, old jobs drained.** Stop and unload the old release's scheduled
   jobs first, and confirm no old writer is still running. Then:

   ```sh
   find "$STATE_DIR" "$STATE_DIR/pr_lock" -maxdepth 1 -name '*.lock' -exec lsof {} +
   find "$STATE_DIR" -maxdepth 1 -name 'job_*.meta.json'
   ```

   Both must print nothing. Read the output, not the exit status. `.lock` files
   themselves may remain; they carry no authority. Do not remove a lock held by a
   process, and do not delete sidecars as part of this check.

4. **Index still parses and rows are well formed.** The new reader needs the §8
   required fields and an integer `fencing_token` on every row. Run from the candidate's
   repository root:

   ```sh
   PYTHONDONTWRITEBYTECODE=1 python3 - "$STATE_DIR/state_index.json" <<'PY'
   import json, sys
   from pr_review_loop.storage import StateIndex
   for key, row in sorted(json.load(open(sys.argv[1]))["prs"].items()):
       try:
           StateIndex._validate_row(row)
       except Exception as error:
           print(key, error)
       if type(row.get("fencing_token")) is not int:
           print(key, "invalid fencing_token")
   PY
   ```

   Expect no output. A row listed here cannot be written by the new release.

## Legacy lock sidecar (`pr_lock/*.meta.json`)

Verified against this candidate:

- The row is treated as `ambiguous` as soon as the sidecar exists, regardless of the
  row's contents.
- `grant_lease` refuses with `StateValidationError: invalid or stale grant request`.
- Reconcile (`reap_expired_lease`) defers every hour with `reason: ambiguous` and
  `owner_alert: true`, appending `LEASE_DEFERRED` to the ledger.
- The sidecar is never unlinked: ordinary mutex acquire/release leaves it intact.
- `prune` skips the row.

**Owner decision required.** L1 forbids the code from deleting worker evidence, and no
clearance command exists. For each affected PR the owner must inspect the sidecar,
confirm no worker still owns it, and decide to clear it (an explicit owner action on
the file) or keep the PR held. Until then the PR is permanently ambiguous with only
hourly deferral noise. Cutover should not proceed with undecided sidecars.

## Row-level lease fields (`lease_holder`, `lease_holder_pid`, `lease_expires_at`, `worker_lease`)

Verified against this candidate for a row with legacy lease fields:

- `_lease_status` reports `ambiguous`; reconcile defers hourly with `owner_alert`.
- `owner_unpark`, `apply_head_change` and `update_pr({"loop_state": ...})` raise
  `StateValidationError: ... worker grant is protected`.
- `promote_case_watch` succeeds only with `attempt_count` 0 and a row in `QUEUED`,
  `IN REVIEW` or `QUARANTINED`: it sets `case_watch`, clears `parked_since` and
  `awaiting_owner_reason`, and leaves the loop state and the lease fields, so the row
  stays ambiguous. It raises `worker grant is protected` for `AWAITING_AUTHOR`,
  `AWAITING_OWNER` and `STALE` rows, because it would move them to `QUEUED`, and for any
  `attempt_count` above 0, because it would reset that count.

**Owner decision required.** "Ambiguous is terminal until owner action" is the rule.
The generic write protection above means the owner cannot clear these fields through
the normal API; clearing them is an explicit out-of-band owner action (or a future
owner-approved command). Do not cut over with rows in this state unless the owner has
decided to hold those PRs.

## P3-1: census on a leased row (fixed)

When census sees a new head on a row holding a worker lease it now patches only
census-owned fields instead of rejecting the whole generation. Census returns
`COMPLETE`, the head is updated and validation proceeds.

Fields a census write may change on a leased row: `repo`, `pr_number`, `title`,
`url`, `author`, `head_sha`, `base_ref`, `draft`, `created_at`, `updated_at`,
`coverage_tier`, `auto_merge_armed`, `auto_merge_method`, `patch_id`,
`base_tree_sha`, `verdict` and `clean_rounds`. `queue_priority` is recomputed.
A leased row is never closed or marked vanished by census, even when it is absent
from the census page.

A REST item whose `head.sha` is missing, null or empty is never written as a row
value. That repository's enumeration is incomplete: the census receipt is `PARTIAL`,
every row in it keeps its existing head and lease bytes, and nothing in it is marked
vanished (P3-b).

What census does not change: `worker_lease`, `lease_holder`, `lease_holder_pid`,
`lease_expires_at`, `fencing_token`, `attempt_count`, `attempt_pin`, `state`,
`vanished_at` and `loop_state`. On a substantive head change `verdict` is cleared
and `clean_rounds` reset to 0, because both belonged to the old head. `loop_state`
stays `IN REVIEW` so the grant's identity is untouched.

Consequence: the lease pin now differs from the row. When the grant is otherwise
internally consistent (valid v4 UUID, matching repo, number, fencing token, holder
and expiry, sane timestamps), `_lease_status` reports `superseded`, not
`ambiguous`. The obsolete worker's heartbeat, release, re-grant and stale-snapshot
writes are rejected, and so are generic writes to lease, fence, pin and state fields.
Generic writes that set `verdict`, `clean_rounds`, `last_judged_pin` or
`last_clean_round_pin` to a new non-cleared value are also rejected, with or without
a matching fencing token; clearing them (`None`/`0`) remains allowed (P3-a).

The slot is held until the grant's normal expiry or four-hour maximum runtime, with
no immediate takeover, signalling or owner alert. Reconcile then fences the grant
once: it clears the lease, increments `fencing_token`, sets `loop_state` to
`QUEUED`, resets `attempt_count` to 0 and `attempt_pin` to the new pin, and clears
`verdict` and `clean_rounds`. The superseded attempt is not charged against the new
pin. A replay is inert and late writes stay rejected. Two superseded rows therefore
free both in-flight slots at expiry.

Any other mismatch remains `ambiguous` and terminal until owner action: a bad UUID,
a repo/number/token/holder mismatch, a legacy sidecar or `lease_holder_pid`, or bad
timestamps. A well-formed pin-only difference cannot be told apart from a tampered
pin with the stored data; it is treated as superseded for expiry recovery only,
never as worker authority (fail-closed).

## P3-4: first-hour receipt without `census_generation` (D-01)

The owner ruled D-01: accept and document the legacy receipt written by the old
release, on the understanding that it happens only once, at cutover.

A `census_receipt.json` without `census_generation` is accepted only when its
`hour_slot` equals the validating hour and the state directory has not already
consumed the grace. A successful run writes
`legacy_census_receipt_consumed.json` only after its validation receipt is durable;
every later run with a generation-less
receipt returns `WAITING_ON_CENSUS` with `legacy_receipt_already_consumed`, and a
receipt from another hour returns `WAITING_ON_CENSUS` with
`legacy_receipt_hour_slot`, including with `--allow-stale-hour`. A failed or
partial census cannot reopen the grace because its receipt has a non-`COMPLETE`
status or a different hour.

Verified by `tests/test_legacy_compat.py`: the cutover-hour receipt is accepted
with `census_generation: None`; a later hour and a second run in the same hour are
both refused; and a failed `validate_receipt.json` write leaves the grace usable
for a same-hour retry.

## Single-writer requirement

Run one release writer during and after the switch. An old release writes whole-index
saves, so it can erase `worker_lease`, `fencing_token` and `revision`, and its
recovery path acts on stored PIDs. This candidate cannot defend against a co-running
old process. Drain old writers first (see preflight 3).

## Out of scope

No deployment, push, job change or state edit is authorized by this note. M2–M4
remain separately gated.
