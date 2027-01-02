---
name: live-canonical-drift-census
description: Census drift between a live working copy and its canonical repo copy before copying anything — classify each delta by direction (live-ahead, repo-ahead, stale-pin), re-anchor in the ruled direction only from a backup, and verify byte-identical afterward. Use whenever a tree exists in two places (live skill/bundle/runtime vs its canonical repo) and one side was updated, or a sync is blocked on an unexpected file.
---

# Live-vs-Canonical Drift Census

> Installed live 2026-12-01 from pattern-mining candidate A15, approved by Pratik in the Pattern mining lane.

## Rule

Wherever a live working copy and a canonical repo copy of the same tree exist, drift is assumed until a manifest/hash census proves otherwise. A repo-side update does not move the live copy; a live-side edit is a draft until it lands canonically. Never copy in either direction before the census classifies every delta by direction — the wrong-direction copy destroys the newer side.

## Procedure

1. Census both trees with the tree's own manifest/hash tooling (or a full hash listing where none exists). The census records, per file, content hash, file mode, and symlink target where applicable — content alone can call different trees identical. Produce the delta list: identical, live-ahead, repo-ahead, stale-pin (live copy pinned to an older canonical version).
2. Classify each delta by direction and record the classification where the sync is tracked (e.g. an SV-numbered item), with the evidence for the direction call (commit, pin, timestamps).
3. Direction is the owner's ruling when it is not mechanically obvious — present the classified census and take the ruling; do not infer it from which side you happen to be working on.
4. Back up the losing side before any copy. Immediately before copying, re-verify the source tree against the census: if either tree changed since the census, stop and re-census — a copy made on a stale ruling overwrites newer edits. Then copy in the ruled direction only. A copy interrupted mid-way leaves the destination in a declared mixed state: it is not used or built on until a fresh census and the step-5 verification have run.
5. Verify afterward: manifest/hash check passes and the two trees are identical in the copied scope — content, modes, and symlink targets. Report the verified counts, not "synced". Report the verified counts, not "synced".

   A census that did not run is neither clean nor blocked. If the census
   cannot execute — a gate fires, a source is missing, the run stops before
   the census completes — the outcome is UNVERIFIED: report it as
   unverified, name the steps that never ran, and carry the last verified
   date forward as the freshness baseline, never today's date. An
   unverified outcome is never summarised, aggregated, or indexed as clean
   (the census found no drift) or as blocked (the census ran and copying
   was withheld).
   The same outcome applies after the census completes: if the run stops
   during copying or before step 5's verification completes, the outcome is
   UNVERIFIED (partial copy / verification incomplete). The destination stays
   in step 4's mixed state — not used, built on, summarised, aggregated, or
   indexed — until a fresh census and a completed verification succeed.
   Baseline updates are monotonic: an unverified report carries forward the
   latest verified date known at write time, not the date current when its
   run started, and never replaces a newer run's recorded state. If no census
   has ever verified, report the freshness baseline as none — no verified
   date yet — never today's date or the interrupted run's date.

6. A drift count moving against its recorded baseline is surfaced as an owner decision item — never silently re-baselined to make the count look clean.

   A partial count from an UNVERIFIED run is not a drift count for this step:
   it is not compared against the baseline and is not surfaced as an owner
   decision item until a complete census verifies it.

## Boundary

- `fork-sync-tree-delta` verifies a *git fork's* sync against an upstream tip by tree delta. This skill covers the live-vs-canonical pair (working copy vs the repo that versions it), where there is no upstream and the hazard is copying the wrong way.
- `census-to-standing-check` censuses *defect classes in code*. This census's objects are file-tree deltas and pins, and its output is a direction ruling, not a standing check.

## Evidence

- EGM bundle, 2026-11-25: the repo was re-vendored to pin 70406c4d (111 files) while the live bundle stayed at e9e1f06a (91 files) — nothing automated caught it. Refresh at the owner's tap: backup, git-archive replace, 111/111 sha256 verified.
- wizard/template.sh, 2026-11-26/27: a skill sync blocked on one repo-ahead file; classified REPO-AHEAD (SV-012), owner ruled pull-repo→live (SV-013); executed with backup, byte-identical result, manifest 434 entries OK.
- ghg runtime, 2026-11-29: the live runtime worktree was fast-forwarded to the canonical develop tip at the owner's direction after a drift check showed it behind — the runtime does not follow the repo on its own.
