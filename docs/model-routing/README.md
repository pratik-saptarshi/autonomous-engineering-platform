# Model routing policy

Which model seat runs which kind of work in the local development environment.

**Scope:** local development only. These rules belong to this platform repository. NeuroStrata is
out of scope: do not copy or sync them there.

[`role-models.json`](role-models.json) is the machine-readable copy of the policy (version 3). The
live file is `~/.config/t3code/role-models.json`; where this page and that file disagree, the file
wins. The `model-router-index` skill in `skills/` turns the policy into a routing decision, and
[`research.md`](research.md) records how it was tested.

## Two tiers

Work splits into deciding and doing.

**Orchestration** covers planning, independent review, adjudicating delegated findings and choosing
what to delegate. It runs on one of these seats (provider / model):

- `acpRegistry_mistal_vibe` / `mistral-large-4-0`
- `claudeAgent` / `claude-sonnet-5-6`
- `antigravity` / `gemini-pro-orchestrator-neon` or `gemini-helium`

A thread running a flash-tier model says so once, names the seat it would use and asks the human to
switch. An agent cannot move its own thread to another model.

**Execution** is everything else. The pool, in order:

1. `acpRegistry_mistal_vibe` / `mistral-5-0-flash`
2. `acpRegistry_mistal_vibe` / `deepseek-v4-1-flash-1017`
3. `opencode` / `opendesign/deepseek-v4.1-flash-eco-1214`
4. `opencode` / `opendesign/deepseek-v4.1-flash-1214`
5. `opencode` / `vercel/deepseek/deepseek-v4.1-flash-1214`

`acpRegistry_mistal_vibe` is the provider id as the catalog spells it.

| Other seats | Rule |
|---|---|
| `opencode` / `opencode-go/iceman-contributor-free` | Rare, free |
| `opencode` / `opencode-go/hy4-flash` | Quota unverified. By hand only, never in the automatic retry order |
| subQ `savant`, Nvidia, console Nvidia | Under investigation. Added only after owner approval |

A paid model outside these lists needs owner approval. `opencode-go/*` returns nothing once its
monthly quota is gone.

## Role bindings

| Role | Provider / model |
|---|---|
| `design` | `acpRegistry_mistal_vibe` / `mistral-5-0-flash` |
| `implementation` | `acpRegistry_mistal_vibe` / `mistral-5-0-flash` |
| `research` | `acpRegistry_mistal_vibe` / `deepseek-v4-1-flash-1017` |
| `test` | `opencode` / `opendesign/deepseek-v4.1-flash-eco-1214` |
| `general` | `opencode` / `vercel/deepseek/deepseek-v4.1-flash-1214` |
| `review` | `claudeAgent` / `claude-sonnet-5-6` |
| no role | `acpRegistry_mistal_vibe` / `mistral-5-0-flash` |

An unroled delegation never spends an orchestration seat.

## Delegating

- A change that a compiler, test or codemod fully verifies (a rename, a codemod, a checksum sweep
  run by the repository's own script) is local work. It needs no seat and no brief; the verification
  output is the report.
- A brief carries the context the child cannot infer (paths, prior findings, what is ruled out), one
  objective, and acceptance criteria the child can check itself. Point at files instead of pasting
  them.
- If an earlier attempt failed or came back empty, say so in the brief.
- On quota, authentication, timeout or an empty result, retry on another seat of the same tier and
  carry the partial artifact forward. An empty result is a failure.
- Agree the spec and acceptance checks before code, write the failing check before the fix, and
  treat a passing check as the only evidence that the work is done.

## Enforcement

The policy file is an agent convention: T3 Code does not read it. A local `model-routing` plugin,
not part of this repository, exposes it as tools (`route_for_role`, `check_delegation`,
`record_delegation`) with a hook that rejects a role and target mismatch before delegation. Without
the plugin, agents read the file directly.
