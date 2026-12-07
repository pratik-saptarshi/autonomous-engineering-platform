# rust-agentic-GOD reference

## What it is

`reference/rust-agentic-god/` is a reference-only vendored snapshot of `rust-agentic-GOD`, a check-only governance reference port. It preserves a pinned, redacted view of:

- admission checks (`agent-safe` admission logic, restricted-environment checks, protected roots, monitoring gates, and workspace/storage admission shape)
- dispatch policy (managed Cargo command allow-list, argument rejection, environment conflict checks, classification, category routing, and policy shape)
- routing (workspace category selection, target-key derivation, mode/cache environment decisions, protected-root checks, and deterministic target isolation shape)
- configuration (pin placeholders, layout, thresholds, blocked environment rules, and example host configuration only)
- dependency-free reference implementations: nine Rust `src/*.rs` files, five `god_governance/*.py` modules, hand-rolled SHA-256, hand-rolled JSON, generated Unicode tables, and five Python tests, including `tests/test_plan_to_project.py`
- `tools/plan_to_project.py`, a dry-run-first GitHub Projects V2 sync tool that can create draft items and update fields only with explicit `--apply`, needs GitHub `project` scope, and is never executed here
- `tools/github-activity-viz/`, a reusable account & repository GitHub activity exporter and HTML dashboard; inert reference, never executed, no package install, no generated exports or caches
- upstream `README.md`, `AGENTS.md`, `LICENSE`, `Cargo.toml`, `Cargo.lock`, `.gitignore`, `docs/`, and `config/host.example.json` included by the vendoring rules, subject to exclusions below
- `docs/GOVERNANCE_PLAN.md`, `docs/BOARD.md`, and `docs/ANALYSIS_INSTALLED_SCRIPTS.md`, as reference analysis only, with host-sensitive redactions applied to `docs/GOVERNANCE_PLAN.md` + `docs/BOARD.md`

Source / fork: `https://github.com/pratik-saptarshi/rust-agentic-GOD`. Upstream parent: `pratik-saptarshi/rust-agentic-GOD`, branch `main`. Pinned redacted commit: `1a36d78d35d1c6b61fc71de7fdb8b6d7d19eca37` (`chore(vendor): redact host-identifying detail for public AEP snapshot`), created from upstream-parent pin `3029506a3f80153136f9140117c170a4b410aaf1`. Re-pinned from `feat/rust-port` (merged and deleted) to `main` `3029506…`; added `tools/github-activity-viz/`. Snapshot date: 2026-12-06. License: MIT; `reference/rust-agentic-god/LICENSE` is verbatim. Full details: [PROVENANCE.md](../reference/rust-agentic-god/PROVENANCE.md).

## What transfers

- Reviewable policy shapes and implementation patterns for agent admission, dispatcher policy, workspace routing, target isolation, governance documentation, and check-only reference ports.
- Specific notes for comparison with AEP Resource Governor work: deterministic admission, single-workload limits, offline locked Cargo policy, job ceilings, protected-root checks, environment scrubbing, evidence requirements, watchdog/monitoring concepts, and dry-run-first board sync design.
- Hand-rolled `src/sha256.rs`, hand-rolled `src/json.rs`, generated `src/unicode_tables.rs` (generator not in repo), and dependency-free `Cargo.toml` / `Cargo.lock` are inspectable reference material.
- The snapshot may inform future proposals; any runtime adoption, generated-code regeneration, pin change, or policy change must be separately reviewed, tested, and approved in AEP.

## What stays out

- **`.github/**`** — source-repository owner CI; AEP owns CI. No source CI workflows, CodeQL, Dependabot, CODEOWNERS, or owner automation is vendored. AEP's existing `.github` workflows remain AEP-owned; this branch only adjusts an existing vendor-count label and adds generated checksums.
- **`config/host.local.json`** — real local pins; not tracked at pin, not read, not copied. Only `config/host.example.json` placeholders are vendored. No `.github` source `.github` payload, host-local pins, credentials, secrets, receipts, logs, private boards, live GitHub Projects content, or host evidence is included.
- **Build caches / generated artifacts** — `.git`, `target`, `__pycache__`, `*.pyc`, `*.pyo`, `.ruff_cache`, `.pytest_cache`, `.mypy_cache`, `sccache`, `dist`, `build`, `node_modules`, `.DS_Store`, generated sync state, generated reports, journals, test temporary directories, and scratch files. `.github/vendor-rust-agentic-god.sha256` in AEP is a checksum manifest for integrity checking, not a build cache.
- **Runtime adoption** — no AEP runtime dependency, package import, script invocation, hook, workflow job, agent, Cargo execution, `agent-safe`, `cargo-safe`, watchdog, sccache, `GOD_LIVE`, `gh` board sync, `tools/plan_to_project.py`, `tools/github-activity-viz/`, package install, generated exports, or caches are wired up. `tools/github-activity-viz` is inert reference, never executed, and no package install is performed.
- **No MSRV / toolchain pin** — no `rust-version`, MSRV, `rust-toolchain`, or `rust-toolchain.toml` is declared; nothing claims a verified minimum Rust version.

## Redaction note

AEP is public. A separate commit on `vendor/aep-redacted` was created outside this reference tree and pushed to `origin`; it was not merged. Only `docs/GOVERNANCE_PLAN.md` and `docs/BOARD.md` were changed for redaction; no other vendored source files were sanitized or rewritten. Deterministic replacements removed or masked host paths (`~`, `~/...`, `/Users/neo`, `/Volumes/Build`, workspace roots, home/build-volume locations), execution / receipt IDs, component file hashes, truncated hex IDs, generated workspace hash fragments, host-specific free-disk figures, numeric GitHub project / user project IDs, private board titles, and other host-identifying detail. Policy thresholds, structure, IDs (`AC-`, `FN-`, `CAP-`, `GAP-`, `F-`, `T-`, `O-`, `CAP-nn`, etc.), PASS / FAIL / UNTESTED evidence labels, analysis, criteria, and conclusions are preserved. `PROJECT_AMBIGUOUS` is retained.

Originals live upstream at `pratik-saptarshi/rust-agentic-GOD`, original upstream-parent pin `3029506a3f80153136f9140117c170a4b410aaf1` on `main`, not in this tree. No redaction mapping is committed; the working map is kept outside any repository.

**Secret scan:** `gitleaks detect` scoped to `reference/rust-agentic-god/`, no-git, redacted output — no leaks found. Supplemental keyword checks for `ghp_`, `github_pat_`, `AKIA`, private-key markers, `/Users/neo`, `receipt`, `host.local`, and `host.local.json` found no credential-shaped values or vendored `config/host.local.json`. Word-level hits are scan keywords, regex prefix literals, ordinary receipt terminology, or pre-existing `/Users/neo` references in other tracked source; see PROVENANCE. Findings are reported, not silently patched inside `reference/`.

## Nothing executes from `reference/rust-agentic-god/`

Nothing executes from `reference/rust-agentic-god/`. This tree is not installed, not linked, not built, not tested by AEP, not on `PATH`, not on runtime `PYTHONPATH`, not on Rust linkage, not a plugin, not a hook, not a workflow input, and not a runtime. It is not a replacement for AEP Resource Governor, host `agent-safe`, `cargo-safe`, dispatcher, supervisor, watchdog, sccache, or `cargo-safe` routing. Re-vendor wholesale under `sync-then-repin`; do not edit files inside `reference/rust-agentic-god/` in place. Regenerate `.github/vendor-rust-agentic-god.sha256` in the same change when a future re-vendor is approved.
