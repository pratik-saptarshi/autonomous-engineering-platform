# Provenance — vendored security-audit-skill reference snapshot

- **Source (fork):** https://github.com/pratik-saptarshi/security-audit-skill
- **Upstream:** https://github.com/cloudflare/security-audit-skill
- **Pinned commit:** `ff8913ca900023b4b50b7d0db54fb9c321d7d29f` ("Ship the sparse-checkout fixture inside the skill so copy-installed tests pass (#246)")
- **Snapshot date:** 2026-12-21 (re-vendor; previous snapshot 2026-10-26 at `c1c8a8c1`)
- **License:** MIT (copyright 2025-2026 Cloudflare, Inc.). `LICENSE` is preserved verbatim in this tree.
- **Excluded from the vendor:** `.git` (history — the snapshot was produced with `git archive`).
- **Purpose:** reference snapshot of Cloudflare's security-audit agent skill — the single-repo skill that seeded Cloudflare's vulnerability discovery harness. It runs a six-phase audit (reconnaissance, coverage-led hunting, candidate validation, structured findings against `report-schema.json`, independent record verification, target-neutral reporting) with per-surface topic guides and two Node validators (`validate-coverage-ledger.cjs`, `validate-findings.cjs`) whose tests ship in the tree. At the 2026-12-21 pin the upstream tree has grown well past the original single skill: it also carries the multi-harness runner tooling the audit runs under (agent/critic drivers, plan-units and target-files helpers, privacy-registry checks), a benchmark corpus (`bench/`), and container definitions (`containers/`). Studied and built from, not executed from here — with one bounded exception wired into this repo's CI: the vendor-integrity job runs the two validators' own test suites from the snapshot, the same treatment as the other vendored trees' CI-run suites.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned upstream snapshot and regenerate `.github/vendor-security-audit-skill.sha256` in the same change. Code or dependency edits made in place — including dependency-update PRs against this tree — are closed, not merged: a merged bump would leave the tree matching no upstream commit and falsify the provenance pinned above.

Branch note: the fork's default branch is `develop`, while upstream's default is `main`. This snapshot is the fork `develop` head at the pinned commit, which at vendoring time is identical to upstream `main` (the fork was synced to upstream immediately before the pin was taken).

## Secret-scan annotation (2026-10-26)

Clean. A credential-pattern grep over the pinned tree matched nothing, and a gitleaks scan of the tree (~323 KB) reported no leaks. The skill's prose discusses credentials, tokens, and attack classes extensively — that is its subject matter — but it contains no credential-shaped values, fixtures included. No `.gitleaks.toml` allowlist entries were needed for this tree.

<!-- vendor-freshness: {"branch": "develop", "decision_date": "2026-12-21", "parent": "cloudflare/security-audit-skill", "parent_branch": "main", "pin": "ff8913c", "policy": "repin", "repo": "pratik-saptarshi/security-audit-skill", "review_due": "2027-01-20", "tree": "security-audit-skill"} -->

## Disposition (2026-12-21 re-vendor)

- Fork `develop` == upstream `cloudflare/security-audit-skill@main` at this pin (both verified at `ff8913ca` immediately before the pin was taken). 88 commits past the previous pin. The upstream project expanded from the original 22-file single-skill tree to 637 upstream files (~5.4 MB): the six-phase skill itself (`skills/security-audit/`, with both validators heavily extended), the runner/harness tooling, `bench/` (audit-variant benchmark cases), `containers/`, and upstream's own `.github/`. No symlinks; the tree contains no `package.json` and no install lifecycle scripts.
- The two validator suites AEP's CI runs from this snapshot pass on the new pin (run locally under Node 24 before the PR): `validate-findings.test.cjs` 62/62 and `validate-coverage-ledger.test.cjs` 64/64.
- Secret scan: clean — a credential-pattern grep over the snapshot matched nothing; the tree's prose and fixtures discuss credentials and attack classes as subject matter, as before, but carry no credential-shaped values. No `.gitleaks.toml` allowlist entries were needed.

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **repin** — re-vendored at the current fork head on 2026-12-21; next freshness review 2027-01-20.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.
- **Known out-of-scope drift for this lane:** `harness2` (2 behind upstream), `neurostrata` (170 behind, 604 ahead), and `craft-anything` (decision due) are reported by the detector, not fixed by the 2026-11-19 migration.
