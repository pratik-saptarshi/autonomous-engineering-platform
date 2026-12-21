# Provenance — vendored harness-profiler reference snapshot

- **Upstream:** https://github.com/afurmanov/harness-profiler
- **Pinned commit:** `29fb180dca086bbdac351d8c2c9fa0b3e40fbf29` ("Leave out the cached share when a branch spent no tokens") — one commit past the `14cec565` "Release 0.4.0" commit; `package.json` still publishes `harness-profiler` **v0.4.0** at this pin
- **Snapshot date:** 2026-12-21 (re-vendor; previous snapshot 2026-11-28 at `14cec565`)
- **License:** MIT (copyright 2026 Aleksandr Furmanov — see `LICENSE`). `LICENSE` is preserved verbatim at the tree root and again at `plugin/LICENSE`; both are part of the pinned upstream tree.
- **Excluded from the vendor:** `.git` (history). The snapshot was produced from GitHub's tarball API with `--strip-components=1`, so the upstream tree is otherwise complete: 86 files, 21 of them Markdown, 3.8 MB on disk. There are no symlinks in the tree.
- **Purpose:** reference snapshot of a session profiler for Claude Code / Codex agent harnesses: a hook-based recorder plus a renderer that turns recorded calls into a call tree (contexts nested by subagent/skill, timings, token spend). AEP consumes the pin's own record builder, serializer, masker and renderers from `plugin/libexec/hp.js` to profile opencode sessions; it does not execute the upstream Claude Code hook install path.

## What AEP uses and what it ignores

Used (imported as a library by the Phase B translator and the `profile-tree` wrapper): `plugin/libexec/hp.js` exports `buildRecord`, `buildEventRecord`, `serialize`, `mask`, `contextsOf`, `renderTree`, `renderHtml`, `buildForest`, `spentTokens`, and `contextSpend`. The record format (`v: 2`), the 4096-byte line budget, and the renderer's context-nesting rules are taken from this pin, not reimplemented. The v0.4.0 pin was checked against the previous pin (v0.2.2) before this re-vendor: every export AEP consumes is present with an identical signature, and the pin only *adds* exports (`sessionSummary`, `branchSummary`, `renderBranchTree`, `renderBranchHtml`) that AEP does not yet consume.

Ignored: `.claude-plugin/` and `plugin/hooks/hooks.json` (Claude Code plugin-marketplace wiring), `plugin/skills/show-profile/` (Claude Code skill wrapper), and `e2e/` (playwright screenshot run — the vendored unit suite is run without playwright, and no npm dependency is installed). The snapshot is never installed, linked, or executed from `reference/`; nothing in it governs this repository. AEP's own `AGENTS.md` does.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned upstream tarball and regenerate `.github/vendor-harness-profiler.sha256` in the same change. Code or dependency edits made in place are closed, not merged: a merged edit would leave the tree matching no upstream commit and falsify the provenance pinned above. `PROVENANCE.md` — this file — is the only file added to the upstream tree, and it is part of the manifest.

## Secret-scan annotation (2026-11-28)

Secret scan: gitleaks v8.24.3 with the default rules — the same engine and version the repo CI security job installs — over the working tree (`gitleaks detect --source . --no-git`). **This snapshot is not claimed leak-free.** The pin ships two synthetic fixtures in the unit tests for its own masker, both in `test/capture.test.js`, and both are **allowlisted by path** in `.gitleaks.toml`:

1. `test/capture.test.js:155` — `curl-auth-header`: a fake bearer value (12 alphabetic characters) used as *input* to `mask()` to assert it redacts to `[redacted]`.
2. `test/capture.test.js:160` — `generic-api-key`: a fake `token=` value (12 characters) in a `tool_response` used to assert the record's `result` is masked.

Neither is a credential; both exist to prove the masker works. No other file in the snapshot is allowlisted, and no credential files exist in the tree. The `test/capture.test.js` file also contains a fake PAT-shaped string in the same masking test; gitleaks v8.24.3's default rules do not flag that line, so the two findings above are the complete set. The 2026-11-28 re-scan of this v0.4.0 snapshot found exactly these same two findings, at the same file and lines — the fixtures did not move or change, no new findings appeared, and the `.gitleaks.toml` allowlist is unchanged.

<!-- vendor-freshness: {"branch": "main", "decision_date": "2026-12-21", "parent": null, "parent_branch": null, "pin": "29fb180", "policy": "repin", "repo": "afurmanov/harness-profiler", "review_due": "2027-01-20", "tree": "harness-profiler"} -->

## Disposition (2026-12-21 re-vendor)

- Upstream `main` head `29fb180d` is the pin: one commit past the previous pin (`14cec565`, "Release 0.4.0"). Content delta vs the previous snapshot: 4 files — `plugin/libexec/hp.js` (one line in `renderBranchTree`: the "of tokens cached" label is omitted when a branch spent no tokens and `cachedShare` is undefined), `plugin/libexec/branch.html` and `e2e/branch/output/branch.html` (regenerated render output), and `test/branch.test.js` (regression test). File set unchanged: 86 upstream files + `PROVENANCE.md`, no symlinks.
- Pin-compatibility check (the check used at the 0.4.0 pin): the `module.exports` list of `plugin/libexec/hp.js` is byte-identical between `14cec565` and `29fb180d` — every export AEP consumes (`buildRecord`, `buildEventRecord`, `serialize`, `mask`, `contextsOf`, `renderTree`, `renderHtml`, `buildForest`, `spentTokens`, `contextSpend`) is present with an identical signature, and no export was added or removed.
- Secret scan: the commit does not touch `test/capture.test.js`, so the two allowlisted synthetic fixtures recorded in the 2026-11-28 annotation above are unchanged at the same file and lines; no new files enter the tree, and no new allowlist entries are needed.

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **repin** — re-vendored at the current upstream head on 2026-12-21; next freshness review 2027-01-20.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.
- **Known out-of-scope drift for this lane:** `harness2` (2 behind upstream), `neurostrata` (170 behind, 604 ahead), and `craft-anything` (decision due) are reported by the detector, not fixed by the 2026-11-19 migration.
