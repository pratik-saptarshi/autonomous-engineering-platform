# replay-core reference

## What it is

replay-core is an execution store with Phases 0–2 complete and Phase 3 not started: a native-Go library that records a run's effects by value and replays them by digest match — canonical-JSON SHA-256 record identity, atomic intent-idempotent appends, witnesses, Cut/Slice, projection-only revert, and fail-closed settlement. It is an execution store, not a memory system: NeuroStrata remains the memory of record, and replay-core's own charter writes that boundary into its README. Where the vendored ESF tree is the execution *substrate* (it runs work), replay-core is the execution *store* (it records what the work did) — different layers, no overlap.

Vendored snapshot: [PROVENANCE.md](../reference/replay-core/PROVENANCE.md) — source `https://github.com/pratik-saptarshi/replay-core` (default branch `main`) at `87f7703729b0e92e0cfec66fd169b517ae681a64`, the tip of `main` at snapshot time (2026-12-08, MIT).

## Status

- **Phase state:** Phases 0–2 are complete (source PRs #1, #2, #7, #11 merged). Phase 3 has not started, and development has been paused since the Phase 2 close on 2026-11-23; the pinned commit (the MIT LICENSE addition) is the only commit since.
- **No releases, no CI:** the source has no release tags — a commit pin is the only pinning option — and no CI at all (no `.github` directory; its tests run locally only). The snapshot therefore carries no CI evidence behind the pin, only the source's local gate history: 97 test files against 134 Go files, plus a committed conformance corpus under `testdata/`.
- **The snapshot's README is stale.** It still states "Phase 0 (current)… no runtime exists yet", although Phases 1 and 2 have since landed. The snapshot is byte-exact and is not corrected in place; this page's opening paragraph is the accurate status, and a source-side README fix folds into the next re-pin.

### Known open questions frozen by this snapshot

The snapshot predates the resolution of two open items in the source repository, and freezes both as the copy AEP's readers will consult:

- **Issue #3 — identity law undecided.** Intent IDs are currently global rather than scoped to an owner path: reusing an intent ID on a different path returns the first path's receipts and never raises a conflict. Scoping them per path would change the append key and the reading of the Phase 2 contract, and the question sits next to the parked question of whether record identity should remain content-addressed and path-independent. The snapshot freezes the current semantics — global intent IDs, path-independent record identity — which its own author has flagged as undecided, not settled law.
- **Issue #8 — known settlement defect.** The settlement preflight guard can falsely refuse a valid settlement when a blocking ancestor of the write target is a symlink into an external tree. The vendored copy carries the defect; the tree never executes from `reference/`, so it cannot fire from inside AEP, but the guard's current shape is not the correct one and should not be cited as such.

## What AEP uses vs. ignores

**Uses** the tree as reference only: the exact code AEP's designs cite, hash-pinned and verifiable in CI, available offline to AEP's tooling, reviews, and panels. No AEP code imports, builds, or executes any part of it. Vendoring is inert by design — it does not make AEP consume replay-core, and the first-consumer decision (D3) is a separate, larger decision that remains the owner's either way.

**Ignores** the rest: the snapshot is never installed, linked, built, or executed from `reference/`; nothing in it governs this repository. AEP's own `AGENTS.md` does.

## Integrity

- `.github/vendor-replay-core.sha256` — 152 entries: the 151 snapshot files plus `PROVENANCE.md`, the only added file. The `vendor-integrity` job checks sha256, rejects unlisted files, and rejects broken symlinks; the snapshot was additionally verified file-by-file against the pinned commit's blob hashes before landing.
- No test job runs the snapshot's Go suite: the tree is inert reference, and hash integrity is the gate. (The source's own suite is local-only even in the source repository.)
- CodeQL paths-ignores `reference/**` and `docs-lint` excludes it, so the snapshot adds no scan or lint surface.

## Re-pin triggers

The provenance freshness block sets policy `repin` with a calendar review due 2027-01-07. Three events each call for an immediate re-pin rather than waiting for the calendar, whichever comes first:

- resolution of issue #3 (the identity-law question);
- a fix for issue #8 (the settlement preflight defect);
- the first release tag in the source repository.

A re-pin replaces the tree wholesale with the new pinned snapshot and regenerates the manifest in the same change; the snapshot is never edited in place.
