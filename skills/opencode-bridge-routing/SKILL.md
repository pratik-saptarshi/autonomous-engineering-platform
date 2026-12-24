---
name: opencode-bridge-routing
description: Use when a task needs an independent model seat, a second opinion, or bulk drafting/research offloaded from the main agent to the local OpenCode–OpenChamber setup, or when the OpenCode service or the OpenChamber bridge appears down, unreachable, or quota-blocked
---

# OpenCode Bridge Routing

## Overview

The seat is the local OpenCode background service. OpenChamber is its control room, not the inference path. All scripted work goes through the service API — `opencode run` hangs in this VM (blocked on I/O, ~0 CPU) and is never the route.

## Topology

| Piece | Where | Check |
| --- | --- | --- |
| OpenCode service | `http://127.0.0.1:49374`; state in `~/.local/state/opencode/service.json` (pid, url, password) | `opencode api GET /api/model` |
| OpenChamber | `http://127.0.0.1:3411`; install `~/workspace/repo-evals/openchamber-live/` | `GET /health` → `openCodeRunning`, `isOpenCodeReady` |
| Config | `~/.config/opencode/opencode.json` (providers `opencode-go`, `openference`, `openrouter-free`, `numes`) | back up before any edit |

OpenChamber binds 127.0.0.1 only. Its UI password sits in `.ui-password` (chmod 600) in the install dir — read it at call time, never copy it into a file, skill, or chat. A signed-in OpenChamber session is full machine access.

## Bring-Up Ladder

Run the steps in order; stop at the first one that restores a verified catalog.

1. **Probe.** Read the pid from `service.json` and call `opencode api GET /api/model`. A populated catalog means the seat is up — proceed to routing.
2. **Wake.** The service does not survive VM restarts. Any `opencode api` call wakes it (use the read-only `opencode api GET /api/session`). Wait ~30–45 s before judging the catalog: custom providers cold-load late, and an early empty catalog is a lag, not a failure.
3. **Verify.** Fetch `GET /api/model` again and count models per `providerID`. Expected shape: `opencode-go`, `opencode`, plus each configured custom provider with exactly its configured models. A custom provider showing the vendor's full catalog means the config used a built-in provider id — stop and fix the id (see Common Mistakes).
4. **OpenChamber (only when the user wants the control room or session visibility).** `GET http://127.0.0.1:3411/health`. If down, relaunch with `cd ~/workspace/repo-evals/openchamber-live && ./run.sh`, then re-check `/health` for `openCodeRunning: true` and `isOpenCodeReady: true`. Pure inference seats skip this step — the service API is sufficient.

## Routing

| Task | Route | Rule |
| --- | --- | --- |
| Independent architecture / technical research seat (different family) | OpenCode Go free models | Verify the current free set live first — the Go free catalog churns; never trust a remembered list |
| Bulk drafting, summarization, first-pass work | `openrouter-free` free set, or `numes` `:free` set | Zero-priced ids only, read live from the provider's catalog |
| Openference free models | `openference` provider | Only when the account balance gate is cleared (free models 402 below a $1 balance) — check before promising the seat |
| Free route quota-blocked (429 / FreeUsageLimitError) | One fallback attempt on `opencode-go` / `deepseek-v4.1-flash` | Label it in every report as the Go subscription route with the free route quota-blocked. Never present it as a free activation |

Hard rules: never register or call a paid OpenRouter model (free-only is the user's standing rule for that setup; sole exception: the dedicated provider `openrouter-paid`, which carries exactly two paid models, `mistralai/mistral-5-flash` and `mistralai/mistral-5-nano`); never use the provider id `openrouter` in config; never send sensitive or confidential code to free routes — they run on third-party providers.

## Execution Recipe

```text
POST /api/session            {"model": {"id": "<model>", "providerID": "<provider>"}}
POST /api/session/<id>/prompt  {"text": "<prompt>"}
GET  /api/session/<id>/message   (poll until the assistant message completes)
```

Set the model at session creation. A `model` field in the prompt body is silently ignored and the session falls back to its default model. Assistant messages carry `"type": "assistant"` with a `content` array — match on that, not `"role"`. Report the finish reason and cost from the completed message as the activation evidence.

## Unavailable-Model Diagnostic

The user's rule (2026-12-20): models often appear unavailable because the harness is unhealthy — so unavailability signals trigger a harness diagnostic automatically, before any model verdict is recorded.

**Triggers** (any one fires the diagnostic): a `provider.no-route` / "model unavailable" error; a prompt failure; a completion with no assistant text; repeated activation failures on one route; or several unrelated models failing in the same window (a cluster is a harness signature, not a provider coincidence).

**Steps, in order:**

1. Run the bridge kit's diagnostic: `python3 <bridge-kit>/harness_check.py --model <provider>/<model>` — read-only, probes the service over HTTP without waking it, checks the service pid's state, the live catalog, and OpenChamber `/health`. If the service is not answering, also run `~/workspace/repo-evals/openchamber-live/liveness.sh`.
2. `harness_unhealthy` (service down, wedged in D state, or unresponsive): the failure is a **harness NO-SHOW**, not a model verdict. Work the Bring-Up Ladder; a wedged (D-state) process that the wake route cannot revive is killed and re-woken. Then re-run the one failed seat once on the healthy harness and record both attempts.
3. `provider_side_likely` (service answering, model present in catalog) or `catalog_missing` (service answering, model absent after the cold-load wait): the harness is cleared — classify the failure provider-side (quota, no-route, churn) with the sampled session error as evidence.
4. Report which layer failed. Never record a model as unavailable on evidence gathered while the harness was unhealthy.

The script and the automatic trigger on prompt failures belong to an external bridge-kit version that provides `harness_check.py`; the repo copy in `tools/openchamber-bridge/` provides neither, so its dispatches run no harness diagnostic. Where the kit provides the script, a dispatch's verdict lands in the dispatch result and ledger as `harness_diagnostic`. Seat-style work through the typed client runs the check manually per this section.

**Fallback when the script is absent:** check harness health manually before any model verdict — is the service answering (`opencode api GET /api/model`), is the model present in the live catalog, and does OpenChamber `GET /health` report `openCodeRunning` and `isOpenCodeReady`? Do not record a model as unavailable unless that check was done.

## Failure Honesty

- A seat that fails to activate is a **NO-SHOW with its reason** (service down, empty catalog, quota, billing gate). Absence is never a pass, and a fallback activation is never relabelled as the route that failed.
- If bring-up fails after the ladder, report which step failed and what was observed. Do not retry around a quota or billing gate, and do not top up or purchase anything to clear one — that is the user's call.

## Fail-Fast Route Abandonment

The Unavailable-Model Diagnostic (2026-12-20) takes precedence here: a
down service or route, or a silent or failed seat, gets the harness
diagnostic FIRST, before any route is abandoned.

- **harness_unhealthy:** repair the harness via the Bring-Up Ladder, then
  re-run that one seat exactly once on the healthy harness. Record both
  attempts (the failed one and the re-run) in the report.
- **Abandon** when a seat route repeatedly fails its gate (activation
  failures, silent completions with no assistant text) on a healthy
  harness, or when the single re-run after a harness repair fails: the
  main agent fills the seat and the substitution is recorded in the report
  as a NO-SHOW.
- **Ladder cannot restore the harness:** make no further attempts and do
  not poll; fill the seat locally and record a harness NO-SHOW. Never
  record a model verdict from a harness failure.
- Unchanged: a quota or billing gate still abandons the route and is never
  retried around. Do not poll a dead route and do not schedule future
  re-checks or retries to revive it. Resuming an abandoned route requires
  a fresh explicit instruction naming it; the route coming back on its own
  does not resume its use.

**Supersedes (2026-12-23):** for harness failures only, this supersedes
the 2026-12-12 lane rule below ("stop using OpenCode when it is down, do
not wait"). A healthy-harness failure, a quota or billing gate and polling
still follow it: abandon, do not wait, do not schedule re-checks.

Origin: HackerRank Orchestrate lane, 2026-12-12 — the owner superseded
the lane rule: stop using OpenCode when it is down, do not wait, do not
schedule future actions; the scheduled re-checks were cancelled. The
upstream panel lane's standing practice fills a failed bridge seat
locally and records the substitution.

## Common Mistakes

- Using `opencode run` for scripted work — it hangs in this VM; the service API is the only route.
- Checking custom providers with the `opencode models` CLI — it lists only built-in providers. Use the service's `GET /api/model` and `GET /api/provider`.
- Concluding a provider failed to load during the cold-load window — wait and re-fetch.
- Killing the OpenCode service pid to stop OpenChamber — OpenChamber stops via its own CLI (`cli.js stop -p 3411`); the service stays up.
- Treating a missing `service.json` as corruption — it simply means the service is down; wake it.

## Provenance

Facts verified live 2026-11-15 through 2026-12-12 in the AI subscriptions lane: service wake behaviour, the 2.4.2+ session API shape, provider-id catalog merging, OpenChamber external-attach health, and the quota-fallback labelling rule (adopted 2026-12-12 in the upstream panel lane). The AEP bridge runbook (`docs/2026-11-20-openchamber-bridge-runbook.html`, §10) carries the operator setup record.
