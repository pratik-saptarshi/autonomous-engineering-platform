# Provenance — vendored elephant-goldfish-model reference snapshot

- **Source (fork):** https://github.com/pratik-saptarshi/elephant-goldfish-model
- **Upstream:** https://github.com/google/elephant-goldfish-model
- **Pinned commit:** `15c1636b749f143a81c4b63d0b2ab32ef4ee7829` ("Clarify how to install EGM in ChatGPT on the web (#724)") — EGM **v0.2.0** per `plugin.json`
- **Snapshot date:** 2026-12-21 (re-vendor; previous snapshot 2026-11-19 at `70406c4d`, first snapshot 2026-11-07 at `e9e1f06a`)
- **License:** Apache-2.0 (Google). `LICENSE` is preserved verbatim in this tree.
- **Fork note:** the fork carries no fork-only commits. At this pin the fork `develop` head (`15c1636b`) is an ancestor of upstream `main`, exactly one commit behind it (upstream at `3eeb6e99` when the pin was taken — the mirror had not yet fast-forwarded); the snapshot is the fork `develop` head, per the fork-first pattern, and its content is upstream content.
- **Excluded from the vendor:** the upstream tree's docs site (`site/`), packaging scripts (`scripts/`), tests (`tests/`), adapters (`adapters/`), and per-host plugin manifests (`.claude-plugin/`, `.codex-plugin/`, `.cursor-plugin/`, `.plugin/`, `distributions/`, `assets/`, `com.github.copilot/`). The vendored subset is the content the skills read at run time: `skills/`, `agents/`, `resources/`, `docs/`, `LICENSE`, `plugin.json`. The source tree contains no symlinks in the vendored subset, so nothing else was excluded.
- **Purpose:** reference snapshot of Google's Elephant-Goldfish Model (EGM) v0.2.0 — a spec-driven development plugin: Elephant (context-holding agent drafts the spec) + Goldfish (reviewers in fresh contexts with zero history) + human approval gates. Studied and built from, not executed from here: the loadable skills live under `skills/egm-*/` as thin wrappers pointing into this tree.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned upstream snapshot and regenerate `.github/vendor-elephant-goldfish-model.sha256` in the same change. Code or dependency edits made in place are closed, not merged: a merged edit would leave the tree matching no upstream commit and falsify the provenance pinned above.

<!-- vendor-freshness: {"branch": "develop", "decision_date": "2026-12-21", "parent": "google/elephant-goldfish-model", "parent_branch": "main", "pin": "15c1636b749f143a81c4b63d0b2ab32ef4ee7829", "policy": "repin", "repo": "pratik-saptarshi/elephant-goldfish-model", "review_due": "2027-01-20", "tree": "elephant-goldfish-model"} -->

## Disposition (2026-11-19 re-vendor)

- Fork `develop` == upstream `google/elephant-goldfish-model@main` at this pin (pure mirror still true).
- Vendored subset unchanged in shape: `skills/`, `agents/`, `resources/`, `docs/`, `LICENSE`, `plugin.json` — 110 files (was 90; EGM Lite adds 20). No symlinks in subset.
- No new instruction surfaces beyond the upstream skill content already under `reference/`. Secret scan clean.

## Disposition (2026-12-21 re-vendor)

- Fork `develop` head `15c1636b` is the pin: 101 commits past the previous pin, carrying EGM v0.2.0. The fork carries no fork-only commits; upstream `main` was one commit past the fork head when the pin was taken (see the Fork note above).
- Vendored subset unchanged in shape: `skills/`, `agents/`, `resources/`, `docs/`, `LICENSE`, `plugin.json` — 130 files (was 110), 71 of them changed in the range, including the new checked-in Format Modules, the OpenCode V2 reviewer guard plugin content, and the offline review eval fixtures. No symlinks in the subset. Upstream's new top-level areas (`openai/`, `tools/`, `requirements/`, per-host plugin manifests) stay outside the vendored subset, per the standing exclusion.
- AEP's wrapper-consistency gate passes against the new bundle: `scripts/check_egm_drift.py --root skills` reports the `skills/egm-*` wrappers consistent with the bundle at this pin.
- Follow-on outside this PR: the live skills bundle under `~/workspace/custom-skills/` is refreshed by a separate live re-copy step; this re-vendor does not move it.
- Secret scan: clean — a credential-pattern grep over the subset matched nothing.

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **repin** — re-vendored at the current fork head on 2026-12-21; next freshness review 2027-01-20.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.
- **Known out-of-scope drift for this lane:** `harness2` (2 behind upstream), `neurostrata` (170 behind, 604 ahead), and `craft-anything` (decision due) are reported by the detector, not fixed by the 2026-11-19 migration.
