# Provenance — vendored avoid-ai-writing reference snapshot

- **Source (fork):** https://github.com/pratik-saptarshi/avoid-ai-writing
- **Upstream:** https://github.com/conorbronsdon/avoid-ai-writing
- **Pinned commit:** `e86e996` ("fix(fork): align README example description with detect-only opening (fork_version 4)") — the fork's `develop` head: upstream v3.39.1 at `72f2a682` plus the fork's detect-only amendments (fork_version 4; see `FORK.md` in this tree). Previous pin: `c3d88b2` (upstream v3.39.1, fork_version 3).
- **Snapshot date:** 2026-11-28 (re-vendor; first vendored 2026-11-23)
- **License:** MIT (copyright Conor Bronsdon). `LICENSE` and `NOTICE.md` are preserved verbatim in this tree. Upstream attribution (badges, homepage, npm metadata pointing at conorbronsdon/avoid-ai-writing) is kept intact.
- **Excluded from the vendor:** `.git` (history — the snapshot was produced with `git archive`). The source tree contains no symlinks, so nothing else was excluded.
- **Purpose:** detect-only prose-audit tooling for the AEP / Neuro documentation surfaces: a zero-dependency deterministic detector (54 issue types, including stylometric and AI-tool-fingerprint signals), a preservation validator, and a gate CLI (`bin/avoid-ai-writing-gate.js`) for CI use. Adopted scoped, per the 2026-11-23 skill-adoption evaluation (verdict: adopt-scoped-alongside): this tree's skill is **detect-only** — its rewrite/edit modes are disabled by the fork amendment — because the `humanizer` skill remains the default prose pass and `ste80-humanizer` the STE tool. Studied and built from, not executed from here: machine runs of the detector/gate execute from a live checkout of the fork, not from `reference/`, the same treatment as the other vendored trees.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned fork snapshot and regenerate `.github/vendor-avoid-ai-writing.sha256` in the same change. Code or dependency edits made in place — including dependency-update PRs against this tree — are closed, not merged: a merged bump would leave the tree matching no fork commit and falsify the provenance pinned above.

Branch note: the fork's default branch is `develop` (created for this vendoring, per the fork-first pattern used for the docs-mcp-server, NeuroStrata and ESF forks), while upstream's default is `main`. The fork's `main` is a pristine upstream mirror — upstream updates are pulled in there and merged forward into `develop`, where the fork's own amendments live. Every re-pin review includes a frontmatter diff check on `SKILL.md`, so an upstream description change cannot silently re-claim the rewrite triggers this fork disabled.

Re-pin record (2026-11-28): the frontmatter diff check was run against upstream `72f2a682`'s `SKILL.md` frontmatter — the only differences are the fork's deliberate detect-only `description:` and the `fork_of:` / `fork_version:` markers; `version:` matches upstream (3.39.1). The fork's test suite (`npm test`) passes on the pinned commit and the detector CLI was smoke-verified read-only (flags findings, performs no rewrite).

Re-pin record (2026-11-28, ssot drift fix): Codex review on PR #232 (P2, thread `PRRT_kwDOVM-V9869K0QF` on `.ssot-local.yaml`) flagged that the fork's `skill-description-opening` SSOT fact had drifted — SKILL.md's canonical detect-only opening ("Audit content for AI writing patterns") no longer matched the README slash-command example's quoted description ("Audit and rewrite content to remove AI writing patterns"). Validated first-hand with the fork's own checker (`ssot_check.py check --strict`: 1 drifted fact). Fixed at the fork source in commit `e86e996bd93239b21e3dd31835bae95efc6ca5cf` (fork_version 4): the README example now quotes the fork's canonical opening; SKILL.md's description and the SSOT fact are unchanged, and the generated SKILL.md copies were regenerated with the fork's sync scripts. Post-fix the checker reports all 3 facts in sync, `npm test` passes, and the detector CLI smoke remained detect-only. This re-vendor carries that pin; the tree diff against the previous pin is exactly the README example line, the `fork_version` lines in SKILL.md and its generated copies, and the FORK.md record.

<!-- vendor-freshness: {"branch": "develop", "decision_date": "2026-11-28", "parent": "conorbronsdon/avoid-ai-writing", "parent_branch": "main", "pin": "e86e996bd93239b21e3dd31835bae95efc6ca5cf", "policy": "sync-then-repin", "repo": "pratik-saptarshi/avoid-ai-writing", "review_due": "2026-12-23", "tree": "avoid-ai-writing"} -->

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **sync-then-repin** — re-vendored at the fork's `develop` head on 2026-11-28 (upstream v3.39.1 base, fork_version 4); next freshness review 2026-12-23.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.
