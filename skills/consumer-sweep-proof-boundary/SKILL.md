---
name: consumer-sweep-proof-boundary
version: 1.0.0
author: Musebot-Astro
description: >-
  Gate on the words "proven" and "verified" for toolchain, linter, and
  dependency migrations: before either word is used, (A) sweep the whole
  tree for every consumer of the removed or replaced tool — hooks, CI
  configs, scripts, docs, staged-quality gates, editor configs, not just
  package manifests; (B) actually exercise every required check the
  change itself can trigger, not only the check the commissioning ruling
  named; and (C) name the audit boundary actually swept wherever the
  claim is made. Use when a migration, upgrade, or tool replacement is
  about to be reported as proven, verified, or complete.
---

# Consumer-Sweep Proof Boundary

**Announce at start:** "I'm using the consumer-sweep-proof-boundary skill to bound this proof claim."

## When to Use

A toolchain, linter, or dependency migration — or any change that
removes or replaces a tool other things consume — is about to be
called "proven", "verified", or "complete". The claim is the trigger,
not the change: this skill runs at the moment of the claim, before the
report ships.

Do NOT use for: ordinary feature work that removes no tool; a change
whose every consumer is inside the changed files themselves; or
post-merge verification of an already-landed change (that is
post-merge-spot-check).

Evidence: two programmes shipped the same completeness miss —
an oxlint migration presented as verified on a manifest-plus-CI audit
that never swept the staged-quality hook, and a docs restoration whose
cycle exercised the check its ruling named but never the required
doc_gate the change itself triggered. Both are worked in full under
"The negative corpus" below.

## The three legs

All three legs must be on the record before the words "proven" or
"verified" attach to the migration. A leg that cannot be completed
narrows the claim; it does not get waived.

### Leg A — Consumer sweep

Enumerate every consumer of the removed or replaced tool across the
whole tree. Consumers hide in more places than the manifest:

- package manifests and lockfiles (the obvious surface — necessary,
  not sufficient)
- git hooks and staged-quality / pre-commit scripts
- CI workflow files (including composite actions and reusable
  workflows)
- build scripts, Makefiles, task runners, devcontainer and editor
  configs (`.vscode/`, `.editorconfig`, lint-staged, husky)
- test harnesses and fixtures that pin the old tool's contract
- documentation that teaches the old tool (READMEs, contributor docs)

Method: search the whole tree for the tool's name, its binary names,
its config-file names, and its package names — then read each hit and
classify it: consumer (must be migrated or dispositioned), mention
(docs/prose), or historical (archives, changelogs — leave, but note).
The sweep's hit list, with dispositions, is the Leg A record.

Per-ecosystem starting patterns:

- **Node:** search for the tool name in `package.json` (scripts,
  devDependencies, `lint-staged`, `husky`, `simple-git-hooks` blocks),
  its config files (`eslint.config.*`, `.eslintrc*`, `.oxlintrc*`),
  `.github/workflows/*.yml`, `scripts/**`, hook dirs (`.husky/`,
  `.git/hooks` shims committed to the repo), and `*.md` under the
  package. Include the tool's test harness if one pins its behaviour.
- **Rust:** search `Cargo.toml`/`Cargo.lock` for the crate, plus
  `build.rs`, `.cargo/config.toml`, `rust-toolchain*`, CI workflows,
  `Makefile`/`justfile`, and any wrapper scripts that invoke the
  binary. For a linter or formatter swap, include `rustfmt.toml` /
  `clippy.toml` and every doc that names the old tool in a command.
- **Python:** search `pyproject.toml`, `setup.cfg`, `tox.ini`,
  requirements files, pre-commit config (`.pre-commit-config.yaml` —
  a first-class consumer surface), CI workflows, and `Makefile`.
  Include formatter/linter config sections embedded in `pyproject.toml`
  itself (`[tool.ruff]`, `[tool.black]`, `[tool.mypy]`).

Adapt the list to the tool; the point is the surfaces, not the exact
strings. A sweep that only read manifests is a Leg A failure by
definition.

### Leg B — Exercised checks

Enumerate every required check the change itself can trigger, and
actually run each one — locally where the check runs locally, or by
pushing to CI and reading the result where it does not. Verifying only
the check the commissioning ruling named is the failure this leg
exists to prevent.

Enumeration method:

1. List the branch's required status checks from branch protection /
   rulesets on the target branch.
2. Map the change's touched paths against workflow triggers
   (`on.push.paths`, `on.pull_request.paths`, job-level conditions) —
   every workflow the diff can trigger is in scope, named or not.
3. Add repo-local gates the change touches (doc gates, manifest
   checks, staged-quality harnesses) even when they also run inside a
   broader CI job.
4. For each enumerated check: record exercised (with result) or not
   exercisable here (with the reason and where it will be exercised).
   A check masked by a test double — a harness that fabricates the
   tool under test — does not count as exercised; say so explicitly.

### Leg C — Boundary naming

Any report, PR body, or message that calls the migration "proven" or
"verified" names the audit boundary actually swept, in the same
sentence or its immediate context: which surfaces Leg A covered, which
checks Leg B exercised. "Verified" with no boundary named is an
unbounded claim and fails this leg regardless of the work done.

Acceptable form: "Verified — consumer sweep covered manifests, the
staged-quality hook and its harness, CI workflows, and the web-ui
README; checks exercised: staged-quality, doc_gate, build."
Unacceptable form: "Migration proven, all checks pass."

## The negative corpus

### Counterexample 1 — oxlint migration (NeuroStrata fork PR #182, 2026-12-03/04)

The migration build at `478ad5d2` was presented as verified: parity
0/0 against the ESLint baseline, a mutation proof, independent
verification PASS. The audit boundary was package.json surfaces plus
CI. It never swept `scripts/check-staged-quality.sh`, whose lines
238–245 still required and executed
`web-ui/node_modules/.bin/eslint` — a binary the migration removed —
so the pre-commit staged-quality hook would have rejected web-ui
TypeScript commits after a clean install. Codex (P1) and Sourcery
(High) found it on the PR. CI's staged-quality leg had passed only
because its test harness fabricates a fake eslint; the remediation
sweep also found the harness itself (`scripts/test-staged-quality.sh`)
pinning the old eslint contract, and the web-ui README still teaching
ESLint. Leg A would have caught the hook and the harness before the
claim; Leg B's masking rule would have voided the CI leg as evidence.
The fixes landed in-cycle and PR #182 merged at `ee673f32`; the
completeness claim is what failed, and this skill is its repair.

### Counterexample 2 — restored documents (NeuroStrata fork PR #186, 2026-12-05)

The PR restored five documents to the fork tree. The batch that
produced the PR verified the release-references check — the check its
ruling named — but never exercised doc_gate, a required check the
change itself triggered. The shipped head failed doc_gate with exactly four
violations: unclassified root files `docs/recall.md` and
`docs/COGNITIVE_ARCHITECTURE.md`, the unclassified `docs/designs`
directory, and a maintainer machine path (`/tmp/opencode`) inside the
restored findings document — alongside 14 review threads on the PR.
Leg B's enumeration (required checks × touched paths) puts doc_gate
on the list whether or not any ruling names it; Leg A would have
flagged the restored docs as unclassified consumers of the manifest
surface before shipping. The remediation record is
`~/.superpowers/sdd/2026-12-05-pr186-remediation/ledger.md`.

## Boundary with neighbouring skills

- **factchk** verifies factual claims against external sources. This
  skill verifies a completeness claim against the repository itself —
  the consumers and checks inside the tree.
- **scrubbing-public-tree** prepares a tree for public viewing
  (identity strings, machine paths, process artefacts). It cleans;
  it does not gate a proof claim.
- **post-merge-spot-check** verifies a merged change after landing.
  This skill runs before the claim, while the claim can still be
  narrowed.

## Stop conditions

Stop and narrow the claim when: a Leg A surface cannot be searched
(no tree access, generated tree unavailable); a Leg B check cannot be
exercised anywhere before the report must ship; or a consumer is found
whose migration is a separate commission. In each case the report
states the boundary that was actually covered.
