# Provenance — vendored humanizer reference snapshot

- **Source (fork):** https://github.com/pratik-saptarshi/humanizer
- **Upstream:** https://github.com/blader/humanizer
- **Pinned commit:** `772ddef05eaca885ea74a24eb3ff56c96a200a3b` ("Merge pull request #394 from blader/release-v5.0.2") — upstream **v5.0.2**
- **Snapshot date:** 2026-12-21 (re-vendor; previous snapshot 2026-11-19 at `a32f2440`, first snapshot 2026-11-04 at `0ef9fe5`)
- **License:** MIT. The tree carries a `LICENSE` file (© 2025 Siqi Chen) and the skill frontmatter declares `license: MIT`, so reuse is permitted under the MIT terms — unlike the ub-mode snapshot, which carries no license. The working copy in `skills/humanizer/` keeps the `LICENSE` file alongside for the same reason.
- **Excluded from the vendor:** `.git` (history — the snapshot was produced with `git archive`). At this pin, upstream's own `.gitattributes` also marks `/skills` as `export-ignore` (the nested `skills/humanizer/SKILL.md` duplicate exists for GitHub CLI tree reads; ZIP/archive installs carry only the root skill), so `git archive` excludes it by upstream's own packaging decision — the root `SKILL.md` is the skill this snapshot carries.
- **Purpose:** reference snapshot of the humanizer agent skill (upstream v5.0.2) — a single-file skill (`SKILL.md`) that rewrites AI-sounding prose to remove 26 numbered writing patterns drawn from Wikipedia's "Signs of AI writing", plus its plugin packaging (`.claude-plugin/`, `.cursor-plugin/`, `agents/openai.yaml`) and a package validator (`scripts/validate-package.py`). This tree is the pristine upstream baseline. The copy AEP actually works from is `skills/humanizer/`, which carries two local amendments (a scope note and a file-mode verification rule) marked as fork version 1; the same amendments live on the fork's `feat/scope-and-file-mode-amendments` branch. Studied and diffed against, not executed from here — the same treatment as the other vendored trees.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned snapshot and regenerate `.github/vendor-humanizer.sha256` in the same change. Code or dependency edits made in place — including dependency-update PRs against this tree — are closed, not merged: a merged bump would leave the tree matching no upstream commit and falsify the provenance pinned above. Local amendments never land here; they belong on the fork and in `skills/humanizer/`.

Branch note: the fork's default branch is `develop`, while upstream's default is `main`. This snapshot is the fork `develop` head at the pinned commit, which at vendoring time is identical to upstream `main` (the fork was created 2026-11-04 from upstream `main` at `0ef9fe5`, and `develop` was created at that head with no fork-only commits).

## Secret-scan annotation (2026-11-04)

Clean. A credential-pattern grep over the pinned tree matched nothing. The tree is Markdown prose, plugin JSON manifests, issue templates, and one stdlib-only Python validator; it contains no credential-shaped values. No `.gitleaks.toml` allowlist entries were needed for this tree.

<!-- vendor-freshness: {"branch": "develop", "decision_date": "2026-12-21", "parent": "blader/humanizer", "parent_branch": "main", "pin": "772ddef05eaca885ea74a24eb3ff56c96a200a3b", "policy": "repin", "repo": "pratik-saptarshi/humanizer", "review_due": "2027-01-20", "tree": "humanizer"} -->

## Disposition (2026-12-21 re-vendor)

- Fork `develop` == upstream `blader/humanizer@main` at this pin (both verified at `772ddef0` immediately before the pin was taken). 33 commits past the previous pin: upstream releases v4.1.0 (GitHub CLI skill discovery, the agents plugin marketplace and Codex plugin), v5.0.0 (a new default rewrite format; `SKILL.md` substantially rewritten), v5.0.1 and v5.0.2, plus the en-dash numeric-range and English-only documentation fixes.
- 22 upstream files + `PROVENANCE.md`; no symlinks. The git tree at the pin has 23 files; `skills/humanizer/SKILL.md` is excluded by upstream's `export-ignore` (see the Excluded bullet above). New instruction surfaces relative to the prior snapshot — `.agents/plugins/marketplace.json`, `.codex-plugin/`, and the updated `AGENTS.md` — are retained as inert reference data under `reference/`, the same treatment as the existing `.claude-plugin/` and `.cursor-plugin/`; none sits at an active AEP path, and the working copy in `skills/humanizer/` is untouched by this re-vendor.
- Secret scan: clean — a credential-pattern grep over the snapshot matched nothing; no allowlist entries needed.

## Disposition (2026-11-19 re-vendor)

- 15 upstream files; no symlinks. New file `package.json` is part of the faithful snapshot.
- Instruction surfaces (`AGENTS.md`, `.claude-plugin/`, `.cursor-plugin/`) are retained as inert reference data under `reference/` — they are not at any active AEP path. AEP is governed by its own root `AGENTS.md`.
- Secret scan: clean; no allowlist entries needed.

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **repin** — re-vendored at the current fork head on 2026-12-21; next freshness review 2027-01-20.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.
- **Known out-of-scope drift for this lane:** `harness2` (2 behind upstream), `neurostrata` (170 behind, 604 ahead), and `craft-anything` (decision due) are reported by the detector, not fixed by the 2026-11-19 migration.
