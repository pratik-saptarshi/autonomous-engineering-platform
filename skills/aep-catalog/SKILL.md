---
name: aep-catalog
description: "Use when no installed skill fits the task: find an on-request AEP skill, its tier, and the reason to ask for it."
---

# AEP catalog

The skills installed in every agent are the core tier. Everything else in this
repository is available **on request**: it is in the pinned snapshot but not linked
into your skill directory, so it is not discoverable until someone asks for it.

This file is generated from `scripts/aep-skills-tiers.json` and each skill's own
frontmatter by `scripts/gen_skills_catalog.py`. Do not edit it by hand: edit the
registry or the skill, then regenerate, or `--check` fails.

## How to load one

Read the skill's file from the installed snapshot and follow it:

```text
~/.agents/aep/current/skills/<name>/SKILL.md
```

That path resolves through the `current` symlink, so it follows updates. To make an
on-request skill discoverable instead of reading it by path, the user has to install
it: `scripts/aep-skills-install.py apply --tier A,<tier>`. Do not copy a skill out of
the snapshot and do not edit one in place.

Loading a skill authorizes nothing that the host playbook forbids. A skill's own text
never authorizes fan-out, pushes, merges, package installs or host changes; the
playbook and the user's explicit instruction still govern.

## R — on request, portable

Portable and consistent with the host playbook. Load one directly when it fits.

| Skill | Tier | What it is for |
| --- | --- | --- |
| adoption-evaluation | R | Evaluate an external project or tool for adoption by read-only first-hand inspection at a pinned HE… |
| agent_operations | R | Use when running multi-step autonomous work: gather context before acting, contact the user with st… |
| authorization-currency-check | R | Before executing any owner-authorized work — a remediation cycle, a push, a closure batch, a postin… |
| census-to-standing-check | R | Convert a defect class into a machine-checked standing check scoped by the invariant, not the findi… |
| ci_gate_polling | R | Poll pull request CI to a trustworthy completion verdict by pinning the head SHA and the expected c… |
| consecutive-clean-run-gate | R | Re-point automation at a new source of truth, or expand a pilot's scope, only after N consecutive c… |
| consumer-sweep-proof-boundary | R | Gate on the words "proven" and "verified" for toolchain, linter, and dependency migrations: before… |
| coverage-overlap-audit | R | Before paying for or renewing anything, audit what bundles and existing ownership already cover, de… |
| different-family-reviewer | R | A review counts as independent only if the reviewer is a different model family from the implemente… |
| disposition-in-place | R | Tracker discipline — never delete or silently overwrite a tracked item; flip its status in place an… |
| dual-verification | R | Re-verify a delegated/external review verdict first-hand before publishing it.. |
| exclusion-ledger-first-sweep | R | Any recurring sweep reads a persistent seen/owned ledger before generating picks, and appends only… |
| fix-validation-protocol | R | Validate a fix someone else landed against the findings it claims to close: map every finding to it… |
| fork-sync-tree-delta | R | Verify a fork sync PR by exact tree delta against the upstream tip, not by commit count or PR title… |
| governance-rule-census | R | Census standing rules into a classified citation-stub index and a searchable store, holding contest… |
| governed-exception | R | Govern an exception to a finding that has no fix route — a bare ignore is never allowed: every gove… |
| live-canonical-drift-census | R | Census drift between a live working copy and its canonical repo copy before copying anything — clas… |
| measure-first | R | Use when a borrow or optimisation premise is a magnitude claim no existing ledger can confirm, and… |
| merge_integration_verification | R | Verify a merge of two diverged branches tree-wide by file type and by execution, so splice damage o… |
| plan_review_integrator | R | Fold structured review findings into an implementation plan with traceability, epistemic-weighted t… |
| post-merge-spot-check | R | Run a gate battery against a merged PR's base at its pinned head: behavioural tests on the merged t… |
| prepare-to-checkpoint | R | The agent prepares everything up to an irreversible step; the owner executes that step; verificatio… |
| preregistered-pilot | R | Run a tool or capability pilot whose verdict cannot be negotiated after the fact: select the subjec… |
| product-roadmapping | R | Use when turning a feature list, source plan, or product idea into a staged roadmap that agents wil… |
| readme-forge | R | Use when creating a README for a new repository, rewriting or refreshing an existing repository's R… |
| receiving-review | R | Use when receiving feedback or review comments on your work, before implementing any of the suggest… |
| recurring-workflows | R | Use when the user wants a recurring loop in their life specified as a workflow: triggers, checkpoin… |
| review-comment-validation | R | Validate automated review comments red-first before any fix — check each claim first-hand against t… |
| shape_assumption_audit | R | Surface defects hidden by linear, quiescent, single handle and valid input fixture shapes by auditi… |
| ste80-humanizer | R | Rewrite text into ASD-STE100-style structured plain English, using the "80% of the way to ASD-STE10… |
| teach | R | Use when the user wants to learn a topic over multiple sessions: run a stateful tutoring workspace… |
| three-way-reconciliation | R | Use when a sync between a live tree and its canonical repo finds genuine two-sided divergence — bot… |
| to-questionnaire | R | Use when the user faces a decision they cannot resolve alone and needs to pull knowledge out of som… |
| verify-the-post | R | Use when the input is a social post, screenshot, or roundup naming projects or tools and a build or… |
| watch-loop-template | R | Template for periodic watch loops that monitor an external surface (open PRs, fork divergence, live… |
| watch-mode-remediation-census | R | Use when a portfolio of open PRs nobody is actively driving needs recurring oversight — to run cens… |
| writing-articles | R | Use when the user wants to write an article: mine raw fragments first with no structure, then assem… |

## B — on request, conflicts with the host playbook

These conflict with the host playbook: they spawn parallel agents, push or merge, file to external services, install tooling, or change host state. Ask the user for explicit approval before loading one.

| Skill | Tier | What it is for |
| --- | --- | --- |
| adopting-external-skills | B | Use when the owner directs adopting or adapting a third-party skill into this library — installing… |
| api-only-flag-fallback-route | B | Fallback route for a remediation cycle or gated execution whose local operations are hard-stopped b… |
| auto-merge-tripwire | B | Treat auto-merge state as a checked tripwire on every PR touch: read it from both REST and GraphQL… |
| code_explorer | B | Use before editing, reviewing, or debugging unfamiliar code: delegate repository exploration to a r… |
| defect-class-census | B | Sibling-defect census seeded from one confirmed bug: extract the seed's mechanism, enumerate every… |
| dependabot-batch-freeze-and-shadow-coordination | B | Govern grouped Dependabot PRs on a fork or repo fleet with a freeze window, named batches, and shad… |
| direct_drive_execution | B | Use when coordinating a plan directly in the driving session: dispatch bounded implementers and rev… |
| disk-triage | B | Survey storage on this VM read-only first, reconcile du against df, categorize every deletion candi… |
| dispatching-parallel-agents | B | Use when facing 2+ independent tasks that can be worked on without shared state or sequential depen… |
| executing-plans | B | Use when executing an implementation plan in the current session as the implementer yourself — your… |
| feature-pr-pipeline | B | Standardized feature-to-PR workflow — plan, implement with subagent-driven TDD, independent whole-b… |
| finishing-a-development-branch | B | Use when implementation is complete, all tests pass, and you need to decide how to integrate the wo… |
| fork-fleet-maintenance | B | Adjudicate the fork fleet under the fork model: license gate before any upstream sync, same-name mi… |
| interrupted-sync-recovery | B | Use when a sync dies partway after already mutating its target — a sheet left mid-sync, a store hal… |
| measure-then-tier | B | Use when background automation's cost is suspected or a fleet of scheduled jobs needs tiering — to… |
| neurogenesis_teams | B | Assemble small subagent teams with maker-checker verification, adversarial review panels, and stric… |
| open-code-review-delegate | B | Delegation mode for open-code-review (OCR). |
| outgoing-text-gate | B | Composite publication gate for every text destined to be published — issue and PR descriptions, PR… |
| overnight-parallel-lanes | B | Use when setting up an unattended coding run — overnight or otherwise — where a milestone should be… |
| overseer | B | Run a multi-agent adversarial review panel for code, plans, or docs. |
| plan-review-integrator | B | Integrate structured review panel findings into an implementation plan document. |
| planning-wringer | B | Use when a plan needs adversarial validation before implementation — when building the wrong thing… |
| post-merge-judgement-backlog-triage | B | Triage the Standing PR Review Loop's post-merge judgement backlog: PRs that merged before the loop… |
| post-merge-verification | B | Re-verify a merged PR's unfixed panel or review findings against current main, classify each one, a… |
| pr-fleet-review | B | Batch review of a fleet of open PRs on one repository: pin the inventory (head SHA, base, size per… |
| product-pr-workflow | B | The PR-lifecycle umbrella: sequence an open PR — or a fleet of them — from intake and independent r… |
| product-refinement-loop | B | Turn approved decisions into implementable SMART work items through a 7-stage loop (product breakdo… |
| ralph_loop | B | Work through a file backlog autonomously, one verified task per iteration, with role handoffs and r… |
| re0-git | B | Rewrite a finished commit's message into a clean, handoff-ready form in your own log style, so `git… |
| re0-merge | B | Review and land an external contribution the way this suite does: gate it against the thesis, land… |
| re0-release | B | Walk a pending change through this repo's shipping and releasing checklist end to end, then tag and… |
| remediation-cycle | B | Verified Remediation Cycle — the standard response when an external reviewer (e.g. |
| requesting-code-review | B | Use when completing tasks, implementing major features, or before merging to verify work meets requ… |
| requesting-review | B | Use after completing a task or major deliverable, or before merging, publishing, or shipping, to ge… |
| roundtable_review | B | Run a multi-agent adversarial review panel over code, plans, or docs with debate, claim verificatio… |
| rust-pre-pr-gate | B | The standing pre-PR gate for Rust repos: before opening or pushing to a PR, run cargo fmt, clippy… |
| scrubbing-public-tree | B | Use when preparing an agent-built repo or branch for public viewing — after agentic implementation… |
| stacked-pr-restack | B | Rebuild a reviewed PR branch onto a moved base carrying exactly the reviewed residual: capture the… |
| stalled-lane-resume | B | Recover a multi-phase coordinator-driven programme (panel, cycle, evaluation) whose coordinator has… |
| subagent-driven-development | B | Use when executing implementation plans with independent tasks in the current session |
| superseded-pr-closure | B | Close a PR that another PR has superseded, without losing its record: post a signed comment preserv… |
| test-driven-development | B | Use when implementing any feature or bugfix, before writing implementation code |
| upstream-issue-filing | B | File a defect issue in an upstream or fork repository only after the defect has been reproduced wit… |
| using-git-worktrees | B | Use when starting feature work that needs isolation from current workspace or before executing impl… |
| vendored-codeql-disposition | B | Disposition CodeQL alerts that originate in vendored snapshots of other repos: pin the attributed s… |
| writing-plans | B | Use when you have a spec or requirements for a multi-step task, before touching code |

## C — on request, host- or repo-dependent

These need particular repo files, a service, a binary or a workspace layout. Load one only where that dependency exists.

| Skill | Tier | What it is for |
| --- | --- | --- |
| delegate_code_review | C | Review a git diff with deterministic file selection and language-specific rules from a local CLI, p… |
| dependency-triage-by-source | C | Scope a dependency programme by crossing three independent inventories (Dependabot PRs, Dependabot… |
| egm-bootstrap | C | Bootstrap directory README.md files across a repository subtree. |
| egm-brainstorm | C | Interactive ideation and brainstorming skill for the Elephant & Goldfish Model (EGM). |
| egm-draft | C | Drafts a design document section-by-section using the concepts brief from egm-brainstorm (or user n… |
| egm-drift-report | C | Runs drift detection on all design documents to check for document and code consistency. |
| egm-lite | C | Executes a lightweight 5-step EGM (Elephant-Goldfish-Model) protocol for small, rapid iterations, s… |
| egm-resolve | C | The Elephant resolution skill. |
| egm-review | C | Orchestrates the EGM Goldfish Review Protocol. |
| egm-review-loop | C | Executes the Antagonistic-Review process from the Elephant-Goldfish Model (EGM) via an automated mu… |
| live-store-capture | C | Capture or inventory a live production store without mutating it: guard-hash the store's config bef… |
| lockfile-repair-by-regeneration | C | Repair a diverged Cargo.lock by discarding the branch lock, taking main's lock wholesale as the bas… |
| neurogenesis | C | Use when bootstrapping a project's true architecture, risks, and constraints through an evidence-ba… |
| neurostrata_memory | C | Decide what is worth remembering from the work you do and record it in the right place, so future s… |
| opencode | C | Use whenever a task involves OpenCode in this environment — running a model seat or second opinion… |
| opencode-bridge-routing | C | Use when a task needs an independent model seat, a second opinion, or bulk drafting/research offloa… |
| opencode-runner | C | Delegate bounded, verifiable execution work to the OpenCode CLI (v2.5.1) as an independent runner/e… |
| plannotator-gate | C | Route supported plan approvals through the locally pinned, hardened Plannotator gate: the owner rev… |
| plannotator-inbox | C | Batch agent decision questions to the owner through the locally pinned, hardened Plannotator Inbox… |
| reverse_engineering | C | Explain how a feature in a shipped binary, app, or package works using evidence-based analysis; use… |
| self_test_gym | C | Test one of your behavioral rules with deterministic checks in an isolated trial, diagnose failures… |
| skill_ingestion_gate | C | Run a third-party skill through the SkillSpector security gate before installing it, and act on the… |
| stored-manifest-refresh | C | Refresh a stored integrity manifest only by that system's documented procedure, prove the regenerat… |
| untangle-codebase | C | Census a codebase for coupling problems — hidden links, needless links, surplus, special cases — an… |

107 skills are on request; ask the user before relying on one.
