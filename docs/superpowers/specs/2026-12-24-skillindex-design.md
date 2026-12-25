# skillindex design

Date: 2026-12-24. Status: draft for owner review. Nothing here is implemented
except the evals in section 8.

## 1. Purpose

`skillindex` is how an agent, a repository or another owner discovers, picks and
loads AEP skills. One catalog serves three interfaces: a skill, a command-line
tool and an MCP server.

Out of scope for the first version: a hosted HTTP service, automatic updates,
model-based ranking, and installing skills into forks.

It replaces the `aep-catalog` skill. It reuses the build and verify code now in
`autonomous-security-platform` (ASP), which later consumes it from here.

References:

- [MCP Skills extension](https://github.com/modelcontextprotocol/ext-skills):
  the reference for serving skills over MCP (section 7).
- [Agent Skills specification](https://agentskills.io/specification): the skill
  folder and frontmatter format.

## 2. Layout

| Path | Content |
| --- | --- |
| `cmd/skillindex`, `internal/skillindex` | Go, standard library where possible, `CGO_ENABLED=0` |
| `scripts/aep-skills-tiers.json` | The one registry |
| `catalog/index.json` | Generated and committed |
| `skills/skillindex/SKILL.md` | The skill: CLI first, catalog URL as fallback |
| `tests/skillindex-evals/cases.json` | Recommendation evals |

Targets: darwin, linux and windows on amd64 and arm64.

### Skill frontmatter

`skills/skillindex/SKILL.md` (written in M4) starts with:

```yaml
---
name: skillindex
description: "Use when no installed skill clearly fits the task, or before briefing a subagent: find, compare and load AEP skills with tier and context-cost advice."
license: MIT
compatibility: "Uses the skillindex binary when present; otherwise reads the published catalog by URL, which needs network access."
metadata:
  mcp-skills-extension: "https://github.com/modelcontextprotocol/ext-skills"
---
```

The reference sits under `metadata` because the Agent Skills specification
provides it for extra string properties and defines no reference field. The key
does not use the `io.modelcontextprotocol/` prefix, which the MCP extension
reserves. The skill body repeats the link under a "References" heading, so an
agent that reads only the body still finds it.

## 3. Registry

Each entry keeps `tier`, `note` and `include`, which the installer reads, and
gains `priority`, `phases`, `roles`, `flags` and optionally `requires`.

| `tier` | Availability name | Meaning |
| --- | --- | --- |
| A | `installed` | Linked into every agent |
| R | `on-request` | Portable |
| B | `gated` | Some of its steps need authorization under the host playbook |
| C | `host-bound` | Needs particular files, services or layout |

| Field | Values |
| --- | --- |
| `priority` | `core`, `common`, `situational`, `reference`, `withheld` |
| `phases` | intake, spec, plan, build, review, integrate, release, supply, ops, writing |
| `roles` | pl, im, rv, rl, sec, ops |
| `flags` | `owner_gated`, `defer_asp`, `needs_env`, `scripts_withheld`, `copyleft`, `python` |

Migration: take `priority`, `phases`, `roles` and `flags` from ASP's
`routing.tsv` (commit `61ea25a`). Every one of its 142 rows matches a registry
entry. These 9 registry entries have no row and need values in M1:
`aep-catalog`, `dependabot-batch-freeze-and-shadow-coordination`,
`governance-rule-census`, `measure-first`, `opencode`,
`opencode-bridge-routing`, `post-merge-judgement-backlog-triage`,
`post-merge-verification`, `three-way-reconciliation`.

ASP's `reference` rows are a ruling about ASP, not about every consumer. For
example `archify` is `reference` there and `installed` here. The AEP registry
does not treat `reference` as never-recommend; ASP applies it as an overlay.

## 4. Catalog

`catalog/index.json` carries `schema`, the source commit, and one entry per
skill: `id`, `description`, `availability`, `priority`, `phases`, `roles`,
`flags`, `requires`, `est_tokens` (bytes divided by 4), and `files` with `path`,
`size` and `sha256` for each.

Output is byte-identical for the same input on every platform. Digests cover raw
bytes, so `.gitattributes` pins `eol=lf` on skill files. `verify` fails on a
stale catalog, a digest mismatch, a path that leaves the skill folder, a
symlink, or a disallowed license.

## 5. Command line

```text
skillindex list | search <text> | show <id>
skillindex recommend --task TEXT [--phase P] [--role R] [--budget N] [--host FILE]
skillindex build | verify
skillindex install | sync | uninstall
skillindex doctor
skillindex serve --stdio | --http
```

Every command accepts `--json`. Exit codes: 0 success, 1 failure, 2 usage.

`recommend --json` returns:

```json
{
  "no_match": false,
  "results": [
    {
      "id": "systematic-debugging",
      "load_mode": "load",
      "est_tokens": 3284,
      "reason": "build phase, implementer, core",
      "gates": [],
      "uri": "skill://systematic-debugging/SKILL.md",
      "digest": "sha256:<64 hex>"
    }
  ]
}
```

## 6. Recommendation

Deterministic, with no network or model call.

1. Exclude `withheld` skills. Exclude `host-bound` skills whose `requires` the
   host does not meet.
2. Score on phase and role match, priority and word match against the
   description and an optional per-skill list of example requests.
3. Return at most 4 skills and at most 12,000 estimated tokens read into
   context. `--budget` may raise this to 6 and 20,000.
4. Set `load_mode`:
   - `ask-owner` for `owner_gated` skills.
   - `delegate` for skills over 6,000 tokens, when the host has subagents.
   - `partial` for those skills otherwise: read the first 150 lines.
   - `load` for everything else.
5. A `gated` skill keeps its normal `load_mode` and lists its restriction in
   `gates`. Reading a skill is allowed; the gated actions still need
   authorization. Treating `gated` as `ask-owner` would stop the agent before
   using `test-driven-development` or `writing-plans`.
6. Below the score threshold, return `no_match` and no results.

## 7. MCP server

The reference is the MCP Skills extension,
[`modelcontextprotocol/ext-skills`](https://github.com/modelcontextprotocol/ext-skills),
read at commit `1556add` (`specification/beta/skills.mdx`, base protocol
`2026-07-28`, stage Beta; SEP-2640 is Final). The vendored schema in
`schema/beta/schema.json` is pinned by that commit.

- Declares `capabilities.extensions["io.modelcontextprotocol/skills"]` and
  `resources`. `directoryRead` stays false in the first version.
- Implements `skills/list`, `skills/get` and `resources/read`.
- Each entry has `uri`, the frontmatter verbatim, and `resources`: every file
  with `uri`, `digest` and `size`. Results carry `resultType: "complete"`,
  `ttlMs` and `cacheScope`.
- `skills/list` returns only `installed` skills and `skillindex`, to keep client
  context small. The specification allows a partial listing and requires
  `skills/get` to answer for every served skill, listed or not.
- `recommend` is also a tool, and server `instructions` point to it.
- Classification data goes in entry `_meta` under
  `io.github.pratik-saptarshi.skillindex/`, never in the frontmatter or the
  reserved `io.modelcontextprotocol.skills/` prefix.
- Unknown URIs return `-32602`. A skill file added or changed means a new digest.
- HTTP binds `127.0.0.1`, checks `Origin` and sends no wildcard CORS header.

There is no `skill://index.json` view. The extension does not define one, and
`hemanth/skills-over-mcp`, which does, is no longer the reference.

Trust: skill text is untrusted instruction text. Consumers pin a commit and
digest; a digest match is consistency, not proof of trust. Loading a skill
grants no permission, and repository and host rules override it.

### Conformance blockers in the library

Found in the `develop` tree at `16e8120`; all must be fixed in M1.

- 15 skills have underscores in `name`, which Agent Skills naming rules do not
  allow: `agent_operations`, `ci_gate_polling`, `code_explorer`,
  `delegate_code_review`, `direct_drive_execution`,
  `merge_integration_verification`, `neurogenesis_teams`, `neurostrata_memory`,
  `plan_review_integrator`, `ralph_loop`, `reverse_engineering`,
  `roundtable_review`, `self_test_gym`, `shape_assumption_audit`,
  `skill_ingestion_gate`. The URI must end in the frontmatter `name`, so an
  alias is not enough; they need renaming. Renaming `plan_review_integrator`
  collides with the existing `plan-review-integrator`.
- `archify` is 17,768,436 bytes in 208 files. The limit per skill is 16 MiB.

Renames change skill ids, so the registry and the eval cases change with them.

## 8. Acceptance evals

`scripts/check_skillindex_evals.py` scores any command that implements
`recommend`. On the held-out split:

| Measure | Bar |
| --- | --- |
| A case's forbidden skill returned | 0 |
| `withheld` or `aep-catalog` returned | 0 |
| `owner_gated` skill without `ask-owner` | 0 |
| Budget exceeded | 0 |
| Two runs differ | 0 |
| Recall of expected skills | at least 0.85 |
| Share of results that are expected or acceptable | at least 0.5 |
| Correct "no suitable skill" | at least 0.8 |

The set has 62 cases, 33 held out. Limits:

- One author wrote the tasks and labels, and saw the descriptions while doing
  it. The held-out split is not blind. A second labeler should review it.
- Tasks may not name the skill they expect; validation enforces this.
- The `--baseline` word-overlap ranker scores 0.27 recall on held-out, so
  matching words alone does not pass.
- Tune on `dev` only. A held-out case changes only when its label is wrong.

The eval harness has unit tests in CI. Scoring is not in CI until `recommend`
exists.

## 9. Implementation support

From the extension's implementations list, which is self-reported, and the
versions installed on the development host on 2026-12-24.

| Client | Listed support | Installed |
| --- | --- | --- |
| Claude Code | Beta since 2.1.331 | 2.1.358 |
| OpenCode | Since 2.4.2 behind `mcp_skills`; on by default from 2.6.0 | 2.5.1, needs the flag |
| VS Code | Beta, on by default from 1.147 | not checked |
| Codex | Planned | 0.180.0, use the CLI |
| Antigravity | Requested; local folders only | not checked |
| Gemini CLI, T3 Code | Not listed | not checked |

So the CLI and the skill folder remain the path for part of the fleet.

The official Go SDK has the extension merged but unreleased
([go-sdk#1238](https://github.com/modelcontextprotocol/go-sdk/pull/1238)).
Until a release, register the two methods as custom handlers. `mcpkit` and
`mcpskills` are Go examples.

Still open in M0:

- Spike: a custom-handler server on the released Go SDK, loaded by Claude Code.
- Run the server scenarios of
  [`modelcontextprotocol/conformance`](https://github.com/modelcontextprotocol/conformance)
  against that spike. Passing them is an M3 exit condition.
- Confirm which skill folders and MCP config files each client reads.

## 10. Questions for the owner

- Rename the 15 underscore skills, and merge or re-title
  `plan_review_integrator`? Assumed: yes, in M1. Trim `archify` below 16 MiB
  rather than exclude it.
- Keep `aep-catalog` until `skillindex` ships, or remove it in M1? Assumed:
  keep it until M4.
- Are ASP's priorities right for every consumer? Assumed: yes as a starting
  point, except `reference`.
