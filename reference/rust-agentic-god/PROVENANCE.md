# Provenance — vendored rust-agentic-GOD reference snapshot

## Pinned snapshot

- **Source / fork URL:** https://github.com/pratik-saptarshi/rust-agentic-GOD
- **Upstream parent:** `pratik-saptarshi/rust-agentic-GOD`, branch `main`
- **Pinned redacted commit:** `1a36d78d35d1c6b61fc71de7fdb8b6d7d19eca37`
- **Pinned redacted commit subject:** `chore(vendor): redact host-identifying detail for public AEP snapshot`
- **Snapshot date:** 2026-12-06
- **Branch carrying redaction:** `vendor/aep-redacted`, created from upstream-parent pin `3029506a3f80153136f9140117c170a4b410aaf1` (`main` `3029506…`)
- **Snapshot payload:** every tracked file at the pinned redacted commit except `.github/**`; `PROVENANCE.md` is the only locally authored file in this vendored tree.
- **Payload file count:** 56 files in this vendored tree: 55 tracked source files from the pinned commit plus this locally authored `PROVENANCE.md`; `.github/**` is excluded.

## License

MIT. The copied `LICENSE` file in this tree is verbatim from the upstream parent at `3029506a3f80153136f9140117c170a4b410aaf1`; the original copyright notice is preserved. No license text was rewritten.

## Purpose

Reference-only snapshot. Nothing in `reference/rust-agentic-god/` executes, is installed, is linked, is built, or is run. This tree is not a runtime; it is not wired into AEP; it is not a replacement for AEP Resource Governor; it is not a replacement for host `agent-safe`, `cargo-safe`, `cargo-safe` watchdog, dispatcher, supervisor, or sccache controls; it does not replace host `agent-safe` / `cargo-safe` / watchdog protections.

Nothing in `reference/rust-agentic-god/` is loaded by AEP scripts, tests, workflows, hooks, packages, or runtime configuration. The vendored `tools/plan_to_project.py`, `tools/github-activity-viz/`, Rust binaries, Python modules, tests, `god_governance/`, `src/`, and `docs/` are inert reference material inside AEP. `tools/github-activity-viz/` is never executed and no package install is performed for it.

## What transfers

- Reviewable policy shapes for agent admission, dispatcher argument checks, workspace category routing, target-key derivation, and governance documentation.
- Reference implementation ideas for hand-rolled check-only components; comparison against the upstream repository; evidence for future AEP Resource Governor work that must remain separately gated.
- The vendored `docs/GOVERNANCE_PLAN.md`, `docs/BOARD.md`, `docs/ANALYSIS_INSTALLED_SCRIPTS.md`, and other included source files remain reference text, not active instructions for this repository. AEP's own `AGENTS.md`, policies, workflows, and Resource Governor contracts govern work in AEP.

## What stays out

- AEP implementation changes in this commit are limited to vendor packaging, provenance, vendor-count checks, generated checksums, and this outside-reference documentation. No runtime, script, test, hook, workflow job, package, configuration, or policy behavior of AEP is changed to consume this snapshot.
- Host-local configuration, credentials, receipts, logs, caches, build outputs, private board data, generated live sync state, private keys, or live GitHub Projects content are not vendored.

## Explicit redaction record

Source repository `pratik-saptarshi/rust-agentic-GOD`, original upstream-parent pin `3029506a3f80153136f9140117c170a4b410aaf1` on `main`, was first copied to local branch `vendor/aep-redacted`; the redaction commit is `1a36d78d35d1c6b61fc71de7fdb8b6d7d19eca37`, produced by cherry-picking existing redaction commit `12993c170447a109e05212ef5854b01057d8da62` onto `main` after verifying the two redacted docs were byte-identical at `a61684e241e79df13c99e95c1b96f4488ca71880`. Original, unredacted content remains upstream at `https://github.com/pratik-saptarshi/rust-agentic-GOD`; the originals for substitutions live upstream, not in this tree. No redaction mapping is committed; the working mapping record is kept outside any repository.

Only these two upstream files were changed for redaction:

1. `docs/GOVERNANCE_PLAN.md`
2. `docs/BOARD.md`

No other source files were sanitized or rewritten. Deterministic substitutions only; structure, section order, line counts, acceptance/function/capability/gap IDs (`AC-`, `FN-`, `CAP-`, `GAP-`, and related `F-`, `T-`, `O-` IDs), PASS / FAIL / UNTESTED evidence labels, analysis, criteria, and conclusions were preserved. Redaction categories:

- **Host paths:** personal home paths, `~` / `~/...`, `~/Git-SCM`, `~/Build`, `~/.local`, `~/.cargo`, `~/.kani`, `~/.rustup`, `~/.rustup-localkani`, `/Users/neo`, `/Volumes/Build`, and workspace/build locations → `<home>`, `<workspace>`, `<build-volume>`, or `<workspace>/...`, `<home>/...`, `<build-volume>/...`, preserving relative meaning.
- **Execution / receipt IDs:** full and truncated run, receipt, execution, test, or evidence IDs, including `9a50743e…`, `9a50743e68…`, and similar hex IDs → `<execution-id>`.
- **Component file hashes:** full and truncated SHA-256 component, supervisor, router, dispatcher, launcher, playbook, source, or pinned binary hashes, including `45c013…`, `a44ad8…`, `fa1265a…`, `49f762f0…`, and similar values → `<component-hash>`.
- **Workspace hash fragments:** generated target-key / workspace-path hash suffixes → `<workspace-hash>`.
- **Free-disk figures:** host-specific free / available disk measurements such as `201.3 GiB`, `41.3 GiB`, `41 GiB`, `203 GiB` → `<free> GiB`; policy thresholds (40/20, 30/10, 80/30, etc.) are unchanged.
- **Project / user numeric IDs:** numeric GitHub Projects V2 project or user project numbers, `user project 4`, `user project 5`, `project 4`, `project 5`, `--project <n>`, `gh project field-create <n>`, `gh project link <n>` numeric IDs → `<project number>`.
- **Board titles:** private board titles, including `Governance Optimization Director — Plan`, `NeuroStrata — Roadmap`, and private project title examples → `<private project title>`. The `PROJECT_AMBIGUOUS` explanation is retained: two title matches stop because the tool finds boards by exact title; titles are not identity, but duplicate titles create ambiguity. Board titles that are not private-board-identifying (including `AEP Resource Governor V2`) are not rewritten.
- **Launchd labels:** no launchd label specifics were removed because they are generic host service names, not host-identifying secrets; `com.local.cargo-watchdog` and `com.local.cargo-watchdog-heartbeat` remain readable.

This vendored tree was produced with `git archive` from the pinned redacted commit, excluding only `.github/**`. It does not contain `config/host.local.json`, real pins, generated `sync-state.json`, `~/.local/state/god-plan-sync`, receipts, logs, `target/`, `__pycache__`, `.ruff_cache`, `.pytest_cache`, `.mypy_cache`, `*.pyc`, `*.pyo`, `.DS_Store`, or any `.git` directory.

## Full exclusion list

- `.github/**` — owner CI; AEP owns CI. No owner workflows are vendored. The only AEP CI edit in this branch changes an existing vendor-freshness step label count; it does not vendor `.github` content from the source repository.
- `config/host.local.json` — git-ignored local real pins; not tracked at pin, not read, not copied. Only `config/host.example.json` with placeholders is vendored.
- `tools/github-activity-viz/` is included as inert reference; generated exports, caches, package installs, `node_modules`, and build outputs are not vendored. The tracked upstream `tools/github-activity-viz/exports/.gitkeep` placeholder is preserved; `tools/github-activity-viz` is never executed.
- Build caches and generated artifacts — `.git`, `target`, `target/`, `__pycache__`, `*.pyc`, `*.pyo`, `.ruff_cache`, `.pytest_cache`, `.mypy_cache`, `sccache`, `.sccache`, `dist`, `build`, `node_modules`, `.DS_Store`, generated reports, journals, receipts, logs, checksums scratch files, temporary worktrees, and test temporary directories are not vendored. `.github/vendor-rust-agentic-god.sha256` in AEP is a generated checksum manifest for this snapshot, not a build cache.
- No `.github/**` source-repository CI, CodeQL, Dependabot, CODEOWNERS, issue template, release workflow, or owner automation is included.

## Specific component notes

- **`src/sha256.rs`:** hand-rolled SHA-256 implementation in dependency-free Rust; included as reference source, not invoked by AEP. `Cargo.toml` declares no third-party dependencies; `Cargo.lock` is vendored but no Cargo command is run for this snapshot.
- **`src/json.rs`:** hand-rolled small JSON reader for monitor records and pin files in the check-only reference port; included as reference source, not linked into AEP.
- **`src/unicode_tables.rs`:** generated Unicode tables for Python `isalpha` / `isdecimal` router character classes; the generator is not in the repository. The tables are vendored verbatim and must not be hand-edited inside this reference tree.
- **`tools/plan_to_project.py`:** standard-library-only `gh` CLI sync tool for projecting `docs/GOVERNANCE_PLAN.md` onto GitHub Projects V2 draft items. It has write capability: `apply` creates missing draft items and updates fields only when `--apply` is passed; without `--apply`, `apply` is a dry run; `plan` and `verify` are read-only except `plan --offline` parses locally. It can create draft items and set field values; it never renames or deletes a project, field, or item. It needs the GitHub `project` token scope. It is **never executed** for this vendoring and was not run against any live or offline board; no `GOD_LIVE`, `gh`, cargo, or `agent-safe` invocation was used.
- **`tools/github-activity-viz/`:** reusable account & repository GitHub activity exporter and HTML dashboard reference tree. It is inert reference only; it is **never executed**, no package install is performed, no `pip install`, `pip install -e .`, `gh-activity`, `PYTHONPATH=src python3 -m gh_activity`, or package build is run, and no generated exports or caches are created. The tracked `exports/.gitkeep` placeholder and source docs such as upstream installation instructions are reference content, not authorization to install or run.
- **No MSRV or `rust-toolchain`:** the vendored `Cargo.toml` declares no `rust-version`, no MSRV, and no `rust-toolchain` / `rust-toolchain.toml` file. Nothing claims a verified minimum Rust version.
- **Check-only nature:** `god_governance/` must not exec a command, write to the host, or accept a command to run. The Rust reference port does not start an agent, exec Cargo, write receipts, create leases, or sit on any production path.

## Update history

- **2026-12-06:** initial reference-only vendor snapshot in AEP on branch `feat/reference-rust-agentic-god`, branch point `origin/develop`; AEP branch is local only and unmerged to `main`.
- **2026-12-06:** upstream-parent pin `a61684e241e79df13c99e95c1b96f4488ca71880`; local `vendor/aep-redacted` commit `12993c170447a109e05212ef5854b01057d8da62`; only `docs/GOVERNANCE_PLAN.md` and `docs/BOARD.md` were changed for host-identifying redaction; `.github/**`, `config/host.local.json`, caches, and other exclusions above were not copied.
- **2026-12-06:** re-pinned from `feat/rust-port` (deleted) to `main` `3029506a3f80153136f9140117c170a4b410aaf1`, added `tools/github-activity-viz/`; `feat/rust-port` was merged and deleted. `feat/rust-port` was merged (squash-merged Rust port #5) and `main` `3029506` contains the whole Rust port plus `tools/github-activity-viz/`. Source `vendor/aep-redacted` was reset from `origin/main`, redaction commit `12993c170447a109e05212ef5854b01057d8da62` was cherry-picked, and current source pin is `1a36d78d35d1c6b61fc71de7fdb8b6d7d19eca37`. `tools/github-activity-viz` is inert reference (never executed, no package install).
- **Branch state:** `vendor/aep-redacted` on the source repo and `feat/reference-rust-agentic-god` in AEP; `vendor/aep-redacted` is not merged to `main`; no merge, PR-ready change, review-thread resolution, or comment action is performed.
- **Policy:** `sync-then-repin`. Future updates re-vendor wholesale from a newly reviewed source pin, recreate redaction on `vendor/aep-redacted`, re-check exclusions, re-run secret scans and vendor gates, and regenerate `.github/vendor-rust-agentic-god.sha256`; edit nothing inside `reference/rust-agentic-god/` in place. Freshness review due **2026-12-20**; decision date **2026-12-06**.
- **Vendor count:** AEP strict vendor count was bumped 15 → 16 for this added tree; unrelated counts were not changed.

## Secret-scan annotation

**Scan date:** 2026-12-06. **Scanner:** repo-pinned workflow checks were not needed; `gitleaks` is installed. `gitleaks detect` was run as `gitleaks detect --source . --no-git --no-banner --no-color --redact --report-format json --report-path /tmp/god-gitleaks-pre2.json`, scoped to `reference/rust-agentic-god/` only. **Result: PASS — no leaks found.** No secret material is committed; gitleaks output was redacted.

Supplemental keyword scan (stdlib recursive scan of this tree; checks `ghp_`, `github_pat_`, `AKIA`, `BEGIN PRIVATE KEY`, `BEGIN OPENSSH PRIVATE KEY`, `BEGIN RSA PRIVATE KEY`, `/Users/neo`, `receipt`, `host.local`; private-key checks were also run for common private-key block markers):

- **No credential-shaped values.** `AKIA`, `ghp_`, `github_pat_`, private-key markers, tokens, or secrets are not present. `ghp_` and `github_pat_` occurrences in `tools/plan_to_project.py`, `tests/test_plan_to_project.py`, and this annotation are regex-prefix literals or scan keywords, not credentials. `AKIA` here is a scan keyword, not an AWS access key ID.
- **`/Users/neo`:** no occurrences in `docs/GOVERNANCE_PLAN.md`, `docs/BOARD.md`, or `PROVENANCE.md` outside this annotation. Pre-existing tracked hits remain in `docs/ANALYSIS_INSTALLED_SCRIPTS.md`, `src/routing.rs`, and `tests/test_routing.py`; nothing was edited inside `reference/` after generation, and only `docs/GOVERNANCE_PLAN.md` + `docs/BOARD.md` were in the approved redaction scope. Hits in `PROVENANCE.md` are redaction-record wording, not discovered host secrets. This finding is called out for human review rather than silently claiming a fully `/Users/neo`-free tree.
- **`receipt`:** word-level hits are ordinary receipt terminology, receipt-ID redaction placeholders (`<execution-id>`), receipt evidence discussion, or this annotation; no receipt artifact, receipt file, receipt ID, terminal receipt, journal, or log is vendored. Receipt-ID shaped values (`9a50743e…`, 32-hex / 64-hex IDs, `terminal-…`, execution IDs) are masked in the two redacted docs; other tracked source at pin was not rewritten.
- **`host.local`:** only name references in policy/config documentation and source checks, plus this annotation; **`config/host.local.json` is absent** and was not read or copied. Only `config/host.example.json` placeholders are vendored. `.gitignore` retains the `config/host.local.json` exclusion inside the vendored source.
- **Conditional fallback:** since `gitleaks` was available, no replacement grep-only secret scan was required; a supplemental keyword scan was run anyway.

**Final checksum scan after checksum generation** is run after `.github/vendor-rust-agentic-god.sha256` exists in AEP; no files inside `reference/rust-agentic-god/` are edited after checksum generation.

<!-- vendor-freshness: {"tree":"rust-agentic-god","pin":"1a36d78d35d1c6b61fc71de7fdb8b6d7d19eca37","repo":"pratik-saptarshi/rust-agentic-GOD","branch":"vendor/aep-redacted","parent":"pratik-saptarshi/rust-agentic-GOD","parent_branch":"main","policy":"sync-then-repin","decision_date":"2026-12-06","review_due":"2026-12-20"} -->
