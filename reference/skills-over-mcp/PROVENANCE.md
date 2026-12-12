# Provenance — vendored skills-over-mcp reference snapshot

- **Source (fork):** https://github.com/pratik-saptarshi/skills-over-mcp
- **Upstream:** https://github.com/hemanth/skills-over-mcp
- **Pinned commit:** `107b697` ("fix(deps): clear remaining dependency-review highs in lockfile")
- **Snapshot date:** 2026-12-11 (first vendor); repinned 2026-12-12
- **License:** MIT (copyright Hemanth.HM). `LICENSE` is preserved verbatim in this tree. The license was read from the tree itself, not from the GitHub API. The adoption evaluation of 2026-12-11 graded the pre-deposit tree FAIL on license (no LICENSE text in-tree, only the README's "MIT © Hemanth.HM" claim); the owner deposited the full MIT LICENSE text at `602af09`, and the re-grade is PASS.
- **Excluded from the vendor:** `.git` (history). The snapshot tree was assembled through the GitHub git-data API from blobs whose hashes were each verified against the pinned commit's tree before this provenance was written, so the snapshot is byte-identical to the pinned commit's tree: 21 source files, ≈696 KB of tracked content. The source tree contains no symlinks and no `node_modules`, so nothing else was excluded.
- **Purpose:** reference snapshot of skills-over-mcp — an experimental implementation of the SEP-2640 "Skills over MCP" pattern: agent skills served as standard MCP resources under a `skill://` URI scheme, with a digest-bearing discovery index (`skill://index.json`) and two-step list/read lazy loading, implemented as a TypeScript/Node MCP server (Streamable HTTP and stdio) plus a Cloudflare Worker copy of the same surface. AEP holds the pin in-tree as design reference for the skills-over-MCP pattern only. The adoption evaluation of this candidate for AEP (2026-12-11) returned REJECT for adoption — AEP's skills distribution stays the git-versioned `skills/` tree behind the skills manifest — and the owner ruled this reference-only disposition instead. Nothing in this snapshot is installed, linked, or run, and it is not a distribution channel: it is not wired into the skills ingestion or manifest path (the skills manifest's scope, `.github/skills-sync-scope.txt`, covers only the repo `skills/` tree; reference trees are integrity-pinned by the vendor manifests instead).

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned source snapshot and regenerate `.github/vendor-skills-over-mcp.sha256` in the same change. Code or dependency edits made in place — including dependency-update PRs against this tree — are closed, not merged: a merged edit would leave the tree matching no source commit and falsify the provenance pinned above. `PROVENANCE.md` — this file — is the only file added to the source tree, and it is part of the manifest.

This pin (2026-12-12, `107b697`) is two fork commits past `602af09`: the fork-first fixes for the dependency-review failures on the AEP vendoring PR, in two waves. The first (`049fe16`) answered the failure the CI run reported: the pin taken on 2026-12-11 carried cross-spawn 7.0.6 in its lockfile, inside the vulnerable ranges of GHSA-ghv9-86vm-4v8m (critical), GHSA-m6qr-m48x-3xhh and GHSA-w3gc-668g-rf8f (both high), all published 2026-12-01/04, after the pin was taken; `npm update cross-spawn` took it to 7.1.2, the latest inside the `@modelcontextprotocol/sdk` `^7.0.5` range. The second (`107b697`) cleared the rest of the high/critical set the dependency-graph compare enumerates for this lockfile — the check surfaces one wave at a time as its snapshot settles, so the full set was taken from the compare API rather than from successive CI runs: proxy-addr 2.0.7 → 2.0.8 (GHSA-jqcg-44mw-7w3h, critical), `@modelcontextprotocol/sdk` 1.29.0 → 1.32.2 (four highs, first patched 1.32.0), body-parser 2.3.0 → 2.4.0, fast-uri 3.1.3 → 3.1.9, ip-address 10.2.0 → 10.7.7, zod 4.4.3 → 4.6.7 — 8 lock entries changed, all upgrades, no downgrades, with `body-parser/content-type` and `qs` moving as knock-ons inside their ranges. Both waves are lockfile-only, `package.json` untouched, and the content delta vs the previous snapshot is exactly `package-lock.json`.

<!-- vendor-freshness: {"branch": "main", "decision_date": "2026-12-12", "parent": "hemanth/skills-over-mcp", "parent_branch": "main", "pin": "107b6976756038459d036dd40d7a1f8f13fa1deb", "policy": "repin", "repo": "pratik-saptarshi/skills-over-mcp", "review_due": "2027-01-11", "tree": "skills-over-mcp"} -->

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **repin** — vendored at the fork's `main` tip on 2026-12-11; repinned to the fork's `main` tip on 2026-12-12; next freshness review 2027-01-11.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.

## Disposition (2026-12-11 first vendor)

- Fork `main` head `602af09` is the pin: one commit past the evaluation pin `b9e2575`, carrying only the owner's MIT LICENSE deposit. 21 source files + `PROVENANCE.md`; every file's blob hash was verified against the pinned commit's tree before the snapshot was assembled.
- Secret scan: clean (high-signal credential patterns, grep over the tree); no allowlist entries needed.
- No AEP code imports, builds, or executes any part of this tree; the skills manifest and the ingestion path are untouched by this change.

## Disposition (2026-12-12 re-vendor)

- Fork `main` head `107b697` is the pin: two fork commits past `602af09`, the fork-first dependency-review remediation recorded above. 21 source files + `PROVENANCE.md`; content delta vs the previous snapshot is exactly one file (`package-lock.json`).
- Dependency check: at this pin the dependency-graph compare for the vendoring PR enumerates no high or critical advisories in the snapshot's lockfile — cross-spawn 7.1.2, proxy-addr 2.0.8, `@modelcontextprotocol/sdk` 1.32.2, body-parser 2.4.0, fast-uri 3.1.9, ip-address 10.7.7 and zod 4.6.7 each sit at or past the first patched version of every high/critical advisory that touched them. Moderate and low advisories remain in the tree (hono, `@hono/node-server`, `qs` at the previous pin) — below the check's fail threshold and left for a future re-vendor, as with the other reference trees.
- Secret scan: clean (the delta is a single lockfile; the rest of the tree is byte-identical to the previous snapshot).
