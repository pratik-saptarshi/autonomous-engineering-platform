# Provenance — vendored replay-core reference snapshot

- **Source:** https://github.com/pratik-saptarshi/replay-core — the repository owner's own native-Go execution-store library. It is not a fork, so the fleet's pull-forward rule (sync upstream → forward-merge the fork mirror → vendor the fork) does not apply; this tree is a direct pin from the source's own `main` branch.
- **Pinned commit:** `87f7703729b0e92e0cfec66fd169b517ae681a64` ("chore(license): add MIT LICENSE (#12)") — the tip of `main` at snapshot time, verified against the GitHub API.
- **Snapshot date:** 2026-12-08
- **License:** MIT (copyright 2026 Pratik Saptarshi — see `LICENSE`). `LICENSE` is part of the pinned tree itself: it was merged in the pinned commit (replay-core PR #12), so the snapshot does not freeze a license-less state.
- **Excluded from the vendor:** `.git` (history). The snapshot was produced by `git archive` of the pinned commit, so the source tree is otherwise complete: 151 files, ≈1.45 MB of tracked content (134 Go files, 97 of them test files), plus a conformance corpus under `testdata/`. There are no symlinks in the tree. Every file's blob hash was verified against the pinned commit's tree before this provenance was written.
- **Purpose:** reference snapshot of the execution store the AEP replay capability was built as. replay-core records a run's effects by value and replays them by digest match: canonical-JSON SHA-256 record identity, atomic intent-idempotent appends, witnesses, Cut/Slice, projection-only revert, and fail-closed settlement. AEP holds the pin in-tree for reference integrity and offline availability to its reviews, panels, and designs. Nothing in AEP imports or executes it today; the first-consumer decision (D3) is a separate, larger decision that has not been taken.

## Status of the pinned tree

Phases 0–2 are complete (source PRs #1, #2, #7, #11 merged); Phase 3 has not started. Development has been paused since the Phase 2 close on 2026-11-23; the pinned commit is the only commit since. The source has no releases and no tags, so a commit pin is the only pinning option. The source repository also has **no CI** — there is no `.github` directory; its tests run locally only — so this snapshot arrives with no CI evidence behind the pin, only the source's local gate history.

**Known source-side defect carried by the snapshot:** the snapshot's `README.md` is stale. It still states "Phase 0 (current)… no runtime exists yet", although Phases 1 and 2 have since landed. The snapshot is byte-exact and is not corrected in place; `docs/replay-core-reference.md` states the accurate status, and a source-side README fix, if the owner makes one, folds into the next re-pin.

## Known open questions frozen by this snapshot

This snapshot predates the resolution of two open items in the source repository. Both are recorded here so no reader mistakes the frozen copy for settled law:

1. **Issue #3 — identity law undecided.** Intent IDs are currently global rather than scoped to an owner path: reusing an intent ID on a different path returns the first path's receipts and never raises a conflict. The issue is an open design question — scoping intent IDs per path would change the append key and the reading of the Phase 2 contract, and it sits next to the parked question of whether record identity should remain content-addressed and path-independent. This snapshot freezes the **current** semantics: global intent IDs, path-independent record identity.
2. **Issue #8 — known settlement defect.** The settlement preflight guard can falsely refuse a valid settlement when a blocking ancestor of the write target is a symlink into an external tree. The vendored copy of the settlement package carries this defect. The tree never executes from `reference/`, so the defect cannot fire from inside AEP; it is recorded so the guard's current shape is not treated as the correct one.

## What AEP uses and what it ignores

Used: the tree as reference only — the exact code AEP's designs cite, hash-pinned and verifiable in CI, available offline to AEP's own tooling and reviews. No AEP code imports, builds, or executes any part of it.

Ignored: everything else. The snapshot is never installed, linked, built, or executed from `reference/`; nothing in it governs this repository. AEP's own `AGENTS.md` does. replay-core is an execution store, not a memory system: NeuroStrata remains the memory of record, and vendoring the two trees side by side does not blur that line.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned source snapshot and regenerate `.github/vendor-replay-core.sha256` in the same change. Code or dependency edits made in place are closed, not merged: a merged edit would leave the tree matching no source commit and falsify the provenance pinned above. `PROVENANCE.md` — this file — is the only file added to the source tree, and it is part of the manifest.

Re-pin triggers, named in advance: resolution of issue #3, a fix for issue #8, or the first release tag — whichever comes first — each calls for an immediate re-pin rather than waiting for the calendar review below.

<!-- vendor-freshness: {"branch": "main", "decision_date": "2026-12-08", "parent": null, "parent_branch": null, "pin": "87f7703", "policy": "repin", "repo": "pratik-saptarshi/replay-core", "review_due": "2027-01-07", "tree": "replay-core"} -->

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **repin** — vendored at the source's `main` tip on 2026-12-08; next freshness review 2027-01-07.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.
