---
name: readme-forge
description: Use when creating a README for a new repository, rewriting or refreshing an existing repository's README, auditing a README for marketing-readiness, honesty, or drift against the repo's actual state, or setting up README maintenance across a project's lifecycle.
---

# README Forge

## Overview

A README is the project's public contract: it markets the work *and* states, verifiably, what is real. Core principle: **market without overclaiming — every claim traces to something real in the repo or its adopted documents, and status is labelled, never implied.**

This is a recipe skill: a README produced with it *is* the canonical section ladder below, in order, with the honesty table present. Output that skips rungs is the wrong shape, however good the prose.

Fleet note: AEP is the canonical version-of-record for skills; this live copy takes effect immediately, and landing it in AEP is a separate sync-PR step on the owner's word.

## Principles

1. **The honesty table is mandatory.** Every README carries a status section separating **Real today / In progress / Planned (design targets) / Not authorized / Not claimed**. If a feature isn't listed as real, a reader must be able to assume it doesn't exist yet. Unbuilt features may be described — only under a Planned label.
2. **Claim traceability.** No invented features, metrics, versions, dates, users, or status. Each factual claim must trace to repo state (code, LICENSE, CI config, branches) or an adopted doc (architecture brief, roadmap, decision record). Can't trace it → label it Planned or delete it.
3. **Two audiences, one file.** An evaluator must get the pitch, status, and credibility in 60 seconds (hero, honest-status banner, design decisions, status table). A deep reader gets the full architecture, policies, and roadmap in 10 minutes. Write top-down so stopping early still leaves a true picture.
4. **A living artifact, not a one-shot file.** The README has an owner, update triggers, and a drift check (see Lifecycle). A README that was true at launch and never touched again is a defect in progress.
5. **Diagrams over paragraphs** for architecture, trust/context boundaries, and roadmap shape — rendered, not ASCII art (see Diagrams).

## Canonical structure

Required unless marked conditional. Per-section guidance is the recipe; `templates/README.template.md` is the fill-in skeleton.

| # | Section | Required? | Guidance |
| --- | --- | --- | --- |
| 1 | Hero | Required | Project name, one-line pitch (what + how + differentiator in one sentence), a tight badge row (license, status, core tech — 3–5 badges, each true), then an honest-status banner in a blockquote when the project is not yet shipped. |
| 2 | Why this exists | Required | The problem as lived today (fragmented, manual, untrustworthy), then what this project replaces it with — as outcome bullets, not feature bullets. |
| 3 | Surfaces / who it's for | Required | Table: surface or entry point × audience × what it does. One row per real audience. |
| 4 | Architecture at a glance | Required | Mermaid diagram(s) + the 2–3 sentences of prose a reader needs to read them. Deeper design links out to `docs/ARCHITECTURE.md` (see Companion brief). |
| 5 | Key design decisions | Required | Table: decision × position × why. Only positions actually adopted, including the unpopular ones — this section is the credibility engine. |
| 6 | Architecture excerpts | Conditional (an adopted brief exists) | 3–5 short quoted excerpts from the adopted brief, each labelled with its topic, + a link to the condensed brief. Never paraphrase a quote. |
| 7 | Component portfolio | Conditional (composed of upstream/parts) | Table: component × role × posture (core / pilot / deferred / excluded). Excluded items are listed with reasons — exclusions are credibility too. |
| 8 | Policies | Conditional (a policy is load-bearing: language, licensing, security, data) | State the rule, its scope, and its exception path. If the policy deliberately diverges from a guidance source, say so honestly in one note. |
| 9 | Roadmap | Required | The release/milestone shape as a Mermaid flow + tables with exit-criteria flavour. States must match the project's actual tracking — a finished item marked planned is drift (see Lifecycle). |
| 10 | Provenance / how this was designed | Conditional (a real review/design process exists) | The actual process, with its actual outcomes (reviews, audits, scores, rejections). Rejected alternatives named with reasons. Never invent a process the project didn't go through. |
| 11 | Status & honesty | Required | The mandatory table from Principle 1: Real today / In progress / Planned / Not authorized / Not claimed. End with an invitation: if the README elsewhere implies something this table denies, that's a bug — file it. |
| 12 | Getting started | Required | Real commands for real code. **Planned CLI/API goes here only under an explicit "Design target — not yet runnable" banner**, showing the planned contract shape. No install instructions for unshipped software. |
| 13 | Contributing | Required | The repo's actual conventions: where plans live, commit style, the review/merge pipeline, language or style policy for contributions. One short list, matching how the repo really works. |
| 14 | Security | Required | How to report a vulnerability in *this* project (private channel, not public issues, unless the project genuinely prefers public). Note the project's own posture only where the design states it. |
| 15 | License | Required | License name + copyright holder, linking the `LICENSE` file. Upstream components keep their own licenses — one line saying so when the project composes others. Must match the LICENSE file exactly (see drift check). |

### Companion brief: `docs/ARCHITECTURE.md`

Link one when the design needs more room than a README should carry. **README gets:** pitch, decisions table, one diagram, excerpts, status. **ARCHITECTURE.md gets:** the principles table (principle × forbidden pattern), full component/state-ownership/gate tables, numeric bounds, lifecycle details (keys, retention, freshness), and tracked residuals/open items. Rule: the README must be true standing alone; the brief is depth, never the place a load-bearing caveat hides. State in the brief which document governs on disagreement.

## Diagrams

Minimum Mermaid set, all of which must render on GitHub:

1. **Logical architecture** (`flowchart TD/LR`): surfaces → producers/inputs → core → stores/authorities → outputs. Deferred components styled dashed/grey so the diagram itself carries status.
2. **Trust / context zones** (conditional — the project has a trust boundary): subgraphs per zone, edges labelled with what may cross ("artifacts only").
3. **Roadmap flow** (`flowchart LR`): releases/milestones in dependency order, exit-gate phrasing in the node labels.

Rules: fenced ```` ```mermaid ```` blocks only; node labels short (break with `<br/>`, never raw newlines); no external image files for diagrams that Mermaid can draw; a diagram must not show a component the text calls excluded, or hide one the text calls core — diagram/text disagreement is drift.

## Workflow

1. **Census the repo first** (never interview from ignorance): languages and proportions, LICENSE file (exact license + holder), default branch and branch model, existing docs and plans, CI workflows, releases/tags, roadmap or tracking state. Record facts; they populate sections 1, 8, 9, 13, 15.
2. **Interview the owner only for what the repo can't answer:** the one-line pitch, the primary audience, non-goals / "not claimed" items, and any status only they can authorize. Everything else comes from evidence.
3. **Draft from the template**, top-down. Fill the honesty table *before* writing feature prose — it disciplines everything above it.
4. **Verify every claim against the census** (see drift check). Quotes checked character-for-character against the adopted doc they cite.
5. **Ship via the repo's normal PR process** (feature→PR pipeline where the repo uses one): branch, Conventional Commit (`docs:` / `docs(readme):`), review, merge on the owner's word. New-repo READMEs ride the initial commit.

## Lifecycle maintenance

**Update triggers** — a README change is part of the same PR (or an immediate follow-up) whenever: a release/milestone merges or its status changes; a design decision is adopted, superseded, or reversed; a component is added, deferred, or retired; the license, default branch, or getting-started contract changes; the status table's Real/Planned boundary moves.

**Drift check** (run on trigger, and on a freshness cadence — at each release gate, or quarterly for quiet repos):

- [ ] License in README == LICENSE file (name, holder, year).
- [ ] Default branch, branch model, and contributing conventions == repo settings and practice.
- [ ] Version numbers, roadmap states, and milestone labels == releases/tags/tracking.
- [ ] Every "real today" claim == code/artifacts actually in the repo; every shipped CLI command in Getting Started actually runs.
- [ ] Diagrams == components and statuses in the text; excluded/deferred styling still accurate.
- [ ] Badges == facts (a status badge is a claim).
- [ ] Companion brief and README agree; the governing-doc note is present.

Any mismatch: the repo state wins, the README is fixed in the same pass — never edit reality's description to match a stale README by deleting the finding.

**Recording changes:** Conventional Commits; where the repo's rule is that plans ship with their PR, a README change driven by a plan change travels in that plan's PR.

## Anti-patterns

| Anti-pattern | Why it fails |
| --- | --- |
| Badge spam (10+ shields, vanity metrics) | Each badge is a claim; spam destroys the credibility the true ones build. |
| Feature list for unbuilt features, unlabelled | The single most common overclaim. Planned items live under Planned / design-target labels, or not at all. |
| Roadmap table frozen at launch | States rot silently; the drift check exists because this always happens. |
| README license ≠ LICENSE file | Instant credibility loss, and a legal ambiguity. Caught by the drift check. |
| Diagram contradicts text (excluded component drawn as core) | Readers believe pictures. Treat as drift, fix in the same pass. |
| Honest but shapeless (status notes, no pitch/decisions/diagrams) | The opposite failure: a README nobody can evaluate in 60 seconds markets nothing. The ladder is the fix — follow the recipe. |
| "Planned to be MIT" when LICENSE already says MIT | Status hedging against a fact in the repo. Census first; state facts as facts. |

## Pre-ship checklist

- [ ] Ladder complete: all Required sections present, Conditional ones present or consciously absent.
- [ ] Honesty table present; every feature claim carries a status consistent with it.
- [ ] Honest-status banner present if not yet shipped.
- [ ] ≥1 Mermaid diagram renders (architecture; trust + roadmap where applicable) and agrees with the text.
- [ ] Every factual claim traced to census evidence or an adopted doc; quotes verbatim.
- [ ] Getting Started: real commands run, or the design-target banner is on.
- [ ] License section == LICENSE file; contributing == actual repo conventions.
- [ ] Drift check run once, clean, before the PR opens.
