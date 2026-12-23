# Provenance — vendored open-factory-spec reference snapshot

- **Source:** https://github.com/pratik-saptarshi/open-factory-spec
- **Pinned commit:** `a2e08ab586c0c962b19a74cec89781c8bd6f88fa` ("Adopt Open Factory Spec naming, refine README & component guides, and link examples (#1)", 2026-12-10)
- **Snapshot date:** 2026-12-14
- **License:** MIT (Copyright © 2026 Warp). `LICENSE` is preserved verbatim in this tree. The license was read from the tree itself, not from the GitHub API, and was graded PASS against this repository's accepted set (MIT / Apache-2.0 / CC0) in the adoption evaluation of 2026-12-14.
- **Excluded from the vendor:** `.git` (history — the snapshot was produced with `git archive` at the pinned commit). The tree is otherwise preserved complete: all 25 tracked files at the pin (the spec, its docs and images, and the JSON schemas), with no symlinks. `PROVENANCE.md` is the only locally authored file in this tree; the manifest covers the 25 snapshot files plus this file (26 entries).

## Status — REFERENCE ONLY, non-normative

This tree is a **reference snapshot only**. It is non-normative: it does not govern workflow in this repository, and nothing in it is installed, linked, executed, or wired into AEP's machinery. In particular:

- It does **not** override or relax the Verified Remediation Cycle, the independent review panels and supreme judge, or the SkillSpector skill-ingestion gate. Any route around those gates is rejected regardless of what the spec's text suggests.
- The spec's **Blueprint execution semantics are not adopted** — no `factory.yaml`, no factory layout, and no second registry is introduced. AEP's own `AGENTS.md`, skills manifest and checker, sync-scope file, and CI gates remain the source of truth for how work here is organized and verified.
- The adoption basis is the repository owner's ruling of 2026-12-14: AEP is a reference architecture, and the absence of a current use-case does not restrict adopting a standard as reference behavior. The adoption evaluation (2026-12-14) graded the stronger forms (VENDOR as governing standard, FORK, ADOPT-AS-TOOL, FLEET-ONLY) as rejected at this pin — the tree carries no code, validator, or conformance suite — and REFERENCE-ONLY as the viable form. The evaluation's four bounded ADAPT mechanisms (the SPEC §5 cross-file invariant catalogue as a checklist genre, SHA-pinned benchmark tasks, the secret-names-only formulation, and the scorer label-spread rule) remain separately available and are not landed by this snapshot.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned snapshot and regenerate `.github/vendor-open-factory-spec.sha256` in the same change. Code or content edits made in place are closed, not merged: an edited tree would match no upstream commit and falsify the provenance pinned above.

## Secret-scan annotation (2026-12-14)

Per the pre-commit secret scan gate in `skills/scrubbing-public-tree/SKILL.md`, the full candidate tree was scanned with gitleaks 8.24.3 (the version CI pins) before this snapshot was committed — once with this repository's `.gitleaks.toml` and once with the raw rule set, so no allowlist could mask a finding. Both runs: **no leaks found** (0 findings over the whole tree). No finding required a disposition, no file was excluded on scan grounds, and no `.gitleaks.toml` allowlist entry was added for this tree.

<!-- vendor-freshness: {"branch": "main", "decision_date": "2026-12-14", "parent": "pratik-saptarshi/open-factory-spec", "parent_branch": "main", "pin": "a2e08ab586c0c962b19a74cec89781c8bd6f88fa", "policy": "keep", "repo": "pratik-saptarshi/open-factory-spec", "review_due": "2027-01-14", "tree": "open-factory-spec"} -->

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.
