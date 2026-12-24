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

## 2. Layout

| Path | Content |
| --- | --- |
| `cmd/skillindex`, `internal/skillindex` | Go, standard library where possible, `CGO_ENABLED=0` |
| `scripts/aep-skills-tiers.json` | The one registry |
| `catalog/index.json` | Generated and committed |
| `skills/skillindex/SKILL.md` | The skill: CLI first, catalog URL as fallback |
| `tests/skillindex-evals/cases.json` | Recommendation evals |

Targets: darwin, linux and windows on amd64 and arm64.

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

- Declares `capabilities.extensions["io.modelcontextprotocol/skills"]` and
  `resources`.
- Implements `skills/list` and `skills/get` as in SEP-2640, plus
  `resources/read` for every listed file.
- Serves `skill://index.json` as a compatibility view, following
  `hemanth/skills-over-mcp`.
- Lists only `installed` skills and `skillindex` by default, to keep client
  context small. Others are reached through a `recommend` tool and `skills/get`.
- HTTP binds `127.0.0.1`, checks `Origin` and sends no wildcard CORS header.

Trust: skill text is untrusted instruction text. Consumers pin a commit and
digest. Loading a skill grants no permission, and repository and host rules
override it.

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

## 9. Still open in M0

- Spike: can the Go MCP SDK serve `skills/list` and `skills/get`, and may a
  client `get` a skill that was not listed?
- Client check: what Claude Code, Codex, OpenCode, Gemini CLI, T3 Code and
  VS Code each load (skill folders, MCP config, skills extension).

## 10. Questions for the owner

- Keep `aep-catalog` until `skillindex` ships, or remove it in M1? Assumed:
  keep it until M4.
- Are ASP's priorities right for every consumer? Assumed: yes as a starting
  point, except `reference`.
