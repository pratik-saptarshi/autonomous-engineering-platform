# {{Project Name}}

<!-- markdownlint-disable-next-line MD001 -->
### {{One-line pitch: what it is + how it works + the differentiator, in one sentence.}}

<!-- Badge row: 3–5 badges, every one factually true (license, status, core tech).
     A badge is a claim — if it isn't verifiable from the repo, don't ship it. -->
![License](https://img.shields.io/badge/license-{{LICENSE}}-blue)
![Status](https://img.shields.io/badge/status-{{STATUS}}-orange)

<!-- Honest-status banner: REQUIRED while the project is not yet shipped. Remove only when
     the status table below lists shipped, runnable software as "Real today". -->
> **Honest status, up front:** {{design-stage / pre-alpha / pilot-only — what is real,
> what is not, and what is not authorized.}} Everything marked *planned* is a design
> target, not a shipped feature — see [Status & honesty](#status--honesty).

---

## Why this exists

<!-- The problem as lived today, then what this project replaces it with.
     Outcome bullets, not feature bullets. -->

## {{Surfaces / Who it's for}}

<!-- One row per real audience or entry point. -->

| Surface | Who it's for | What it does |
| --- | --- | --- |
| {{…}} | {{…}} | {{…}} |

## Architecture at a glance

<!-- Logical architecture diagram. Deferred components: dashed/grey, so the diagram
     itself carries status. Keep node labels short; use <br/> for line breaks. -->

```mermaid
flowchart TD
    A["{{Input / surface}}"] --> B["{{Core}}"]
    B --> C[("{{Store / output}}")]
```

{{Two or three sentences a reader needs to read the diagram. Deeper design:
link the condensed brief, e.g. `docs/ARCHITECTURE.md`, when one exists.}}

<!-- CONDITIONAL — the project has a trust boundary: add a trust-zones Mermaid diagram
     (subgraph per zone, edges labelled with what may cross). -->

## Key design decisions

<!-- Only positions actually adopted. This section is the credibility engine. -->

| Decision | Position | Why |
| --- | --- | --- |
| {{…}} | {{…}} | {{…}} |

<!-- CONDITIONAL — an adopted architecture/design brief exists:
## Excerpts from the adopted brief

> **On {{topic}}** — "{{verbatim quote}}"

*Full brief: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) (condensed).*
Never paraphrase inside quote marks. -->

<!-- CONDITIONAL — the project composes upstream components:
## Component portfolio

| Component | Role | Posture |
|---|---|---|
| {{…}} | {{…}} | {{Core / Pilot / Deferred / Excluded + reason}} |
-->

<!-- CONDITIONAL — a policy is load-bearing (language, licensing, security, data):
## {{Policy name}} policy

{{The rule, its scope, its exception path. If it deliberately diverges from a
guidance source, one honest note saying so.}}
-->

## Roadmap

<!-- States must match actual tracking. A finished item marked planned is drift. -->

```mermaid
flowchart LR
    R0["{{R0 · name}}"] --> R1["{{R1 · name}}"]
```

| Release / Milestone | Outcome | Exit criteria (flavour) |
| --- | --- | --- |
| {{…}} | {{…}} | {{…}} |

<!-- CONDITIONAL — a real design/review process exists:
## How this was designed

{{The actual process and its actual outcomes — reviews, audits, scores, and the
alternatives rejected, with reasons. Never invent a process.}}
-->

## Status & honesty

<!-- MANDATORY. Fill this in BEFORE writing feature prose anywhere above. -->

| | |
| --- | --- |
| **Real today** | {{…}} |
| **In progress** | {{…}} |
| **Planned (design targets)** | {{…}} |
| **Not authorized** | {{…}} |
| **Not claimed** | {{…}} |

If a feature isn't listed as real today, assume it doesn't exist yet — and if you
find a place where this README implies otherwise, that's a bug; please file it.

## Getting started

<!-- Real commands for real code only. For a planned CLI/API, keep the banner: -->

> ⚠️ **Design target — not yet runnable.** The invocations below are the planned
> contract; they describe the shape that will ship, not commands that work today.

```bash
# {{planned command}} (planned)
{{…}}
```

## Contributing

<!-- The repo's ACTUAL conventions: where plans live, commit style, review/merge
     pipeline, any language/style policy for contributions. Match practice, not wishes. -->

## Security

<!-- How to report a vulnerability in THIS project: private channel by default.
     The project's own security posture only where the design states it. -->

## License

{{License name}} — Copyright (c) {{year}} **{{holder}}**. See [`LICENSE`](LICENSE).

<!-- When the project composes upstream components: one line noting they keep
     their own licenses. This section MUST match the LICENSE file exactly. -->
