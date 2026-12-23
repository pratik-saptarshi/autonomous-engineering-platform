---
name: opencode
description: Use whenever a task involves OpenCode in this environment — running a model seat or second opinion through the OpenCode service, scripting inference, checking providers/models/auth, editing opencode.json, upgrading the CLI, or diagnosing a seat that seems silent, hung, or quota-blocked. Embeds every operational lesson learned here (2026-11-12 → 2026-12-12) so a first-time user succeeds without rediscovering them.
---

# OpenCode — General Operating Skill

OpenCode here is a **background service with an HTTP API**, not a CLI you prompt. Almost every failure mode below comes from treating it like one. Read the Execution Recipe before your first call; read Failure Diagnosis before concluding anything is broken.

## Topology

| Piece | Where | Notes |
| --- | --- | --- |
| CLI binary | `~/.opencode/bin/opencode` | On PATH only in login shells — in scripts and non-login shells use the full path |
| Background service | `http://127.0.0.1:49374` | The inference path. State: `~/.local/state/opencode/service.json` (pid, url, password) |
| Config | `~/.config/opencode/opencode.json` | Providers, MCP servers, skill paths. **Back it up before any edit** |
| OpenChamber | `http://127.0.0.1:3411` | Control-room UI only — never the inference path (see `opencode-bridge-routing` skill) |

Current versions (verify live, don't trust this line): OpenCode **2.5.1** (upgraded 2026-12-09), OpenChamber 2.9.1. The v1 line still receives patches, so GitHub's "latest release" endpoint points at v1 — list releases and filter `v2.*` for the real v2 latest. Upgrade within v2 with `opencode upgrade`; v1→v2 needs `opencode upgrade --major`. Upgrades happen only at the user's direction.

## The One Rule That Matters Most

**Never use `opencode run` for scripted work in this VM.** It hangs — blocked on I/O, ~0 CPU, produces zero output indefinitely (verified repeatedly, up to 300 s). All scripted inference goes through the service API. Interactive human use of the CLI is unaffected.

## Execution Recipe (service API)

**Preferred scripted route — the typed client.** For any scripted seat, use the bridge kit's client (`~/workspace/goals/autonomous-code-defense-factory/hidden_files/openchamber-bridge/opencode_client.py`; repo copy: `tools/openchamber-bridge/` in AEP). It encodes every trap in this skill — model at creation, `{"data": ...}` unwrapping, `type`/`content` extraction, cold-load waits, quota classification — so callers cannot re-derive them:

```bash
# One-shot seat (create + prompt + wait + print the reply):
python3 <kit>/opencode_client.py seat --model <provider>/<model> --prompt "<brief>"
# exit 0 = reply on stdout · exit 3 = quota (labelled) · exit 1 = other failure
```

As a library it offers `create_session`, `send_prompt`, `wait_for_completion` (an idle outcome with no assistant text returns `completed_no_text` — never treat it as success), `list_models` (waits out cold-load), and `final_assistant_text`. The bridge dispatcher and the quota probe both run on it. The manual recipe below remains the documented fallback — and the contract the client implements — for when the client itself is unavailable or being debugged.

Drive the service with the CLI's api command. **The JSON body goes in `--data`, never as a positional argument.**

```bash
OC=$HOME/.opencode/bin/opencode
# 1. Create the session WITH the model — this is the only place the model is set
#    (the create response carries the session id as a top-level "id" field)
$OC api POST /api/session --data '{"model": {"id": "<model>", "providerID": "<provider>"}}'
# 2. Send the prompt (text only)
$OC api POST /api/session/<id>/prompt --data '{"text": "<full brief>"}'
# 3. Poll for the reply
$OC api GET /api/session/<id>/message
```

### Response shape — the trap that reads a working route as dead

Getting either of these wrong makes a healthy seat look silent. Both mistakes were made and misreported on 2026-12-12 before being caught by re-reading the raw session:

1. **The message list is wrapped:** the reply JSON is `{"data": [ ...messages ]}`, *not* a bare list. Unwrap `.data` first.
2. **Assistant messages are matched on `type`/`content`, never `role`/`parts`:** an assistant message carries `"type": "assistant"` and a `"content"` array of parts. The answer is the concatenation of parts with `"type": "text"`. Reasoning parts may come first and carry empty text — skip them, don't conclude the reply is empty.

A seat is complete when the session shows an idle/completed outcome **and** an assistant message with non-empty text exists. Typical latency is tens of seconds (a verified review seat answered in ~16 s); allow up to **10 minutes** of polling before calling a seat failed. A `model` field in the *prompt* body is silently ignored (pre-2.4.2 shape) — the session then runs its default model without telling you.

Sessions persist across service restarts and VM replacements; session history is not lost when the service stops.

## Service Lifecycle

- The service does **not** survive VM/process restarts. Any `opencode api` call wakes it — use a read-only call (`GET /api/session`) to wake without side effects.
- A missing `service.json` means the service is down, **not** corruption. Wake it.
- After a wake, **custom providers cold-load late**: an empty or partial catalog in the first ~30–45 s is lag, not failure. Wait, then re-fetch before concluding anything.
- Do not kill the service pid to stop OpenChamber; OpenChamber stops via its own CLI and the service stays up.

## Providers, Models, Catalogs

Configured providers (in `opencode.json`): built-ins `opencode` and `opencode-go`, plus custom `openrouter-free`, `numes`, `openference`, and `openrouter-paid` (added 2026-12-19 at the user's direction — carries exactly two paid models, `mistralai/mistral-5-flash` and `mistralai/mistral-5-nano`, the sole exception to the OpenRouter free-only rule; both are bridge-scoped, and observed first-token latency was ~200 s on day one).

- **Catalog truth lives in the service:** `GET /api/model` and `GET /api/provider` (same wrapped shape: `{"data": [...]}`; model entries carry `id` and `providerID` fields — filter on those). The `opencode models` CLI lists **only built-in providers' models** — custom providers are invisible there. Never judge a custom provider by the CLI list.
- **Free catalogs churn.** Routes appear, rotate, and vanish (the free set has turned over completely more than once). Derive the live catalog at every use; never work from a remembered list.
- **BANNED MODELS (the user's standing rule, 2026-12-13 — never use for any work, panels or otherwise):** `google/gemma-4-31b-it:free` and `recursive/flint-v1.1:free` (provider `openrouter-free`). Across many panel seats both repeatedly completed sessions with zero assistant text (`completed_no_text`, 0 chars) while sibling routes through the identical path delivered normally. Filter them out of any catalog-derived selection. (An investigation into why they return no text was routed to the OpenCode–OpenChamber lane on 2026-12-13; the ban stands regardless of its outcome until the user lifts it.)
- **Provider-id trap:** never name a custom provider with a built-in id (e.g. `openrouter`). The config then merges the vendor's *full* catalog into the service and the free-only discipline is lost. Custom ids here are `openrouter-free`, `numes`, `openference`, `openrouter-paid`.
- A custom provider's `apiKey` in config may be an `hsurr:` surrogate — the egress proxy swaps it for the real key on registered hosts. That is by design, not a broken key.
- Sessions inherit the config's MCP servers and skill registry. Expect large input-token counts (~19k) from the tool surface, and startup latency from slow MCP servers (a down NeuroStrata daemon costs ~34 s on connect; rea ~7.5 s). This is ambient cost, not a seat failure.

### Standing routing rules (the user's, not defaults)

- **OpenRouter: free models only.** Never register or call a paid OpenRouter model — sole exception: the dedicated provider `openrouter-paid`, which carries exactly two paid models, `mistralai/mistral-5-flash` and `mistralai/mistral-5-nano` (added 2026-12-19 at the user's direction).
- **Openference free models 402 below a $1 account balance** — check the gate before promising the seat; never top up to clear it (the user's call).
- **Quota fallback:** when a free route fails specifically with a quota error (HTTP 429 / `FreeUsageLimitError`), make **one** fallback attempt on `opencode-go` / `deepseek-v4.1-flash`. Label it in every report as the Go subscription route with the free route quota-blocked — never present it as a free activation. Non-quota failures do not trigger the fallback.
- **Never send sensitive or confidential code to free routes** — they run on third-party providers.
- Auth state: `opencode auth list`. OpenCode Go is connected. New sign-ins happen only at the user's direction, through the secure flow — never improvise credential entry.

## Failure Diagnosis

**Harness first (the user's rule, 2026-12-20).** Models often *appear* unavailable when the harness — the OpenCode service or its OpenChamber attach — is unhealthy or down. Before reporting any model or route as unavailable, no-route, silent, or flaky, run the harness diagnostic: the bridge kit's `harness_check.py --model <provider>/<model>` (read-only; it probes the service over HTTP without waking it, checks the service pid's state, the live catalog, and OpenChamber `/health`), plus `~/workspace/repo-evals/openchamber-live/liveness.sh` when the service is not answering. The script and the automatic trigger belong to an external bridge-kit version; the repo copy in `tools/openchamber-bridge/` provides neither, so when `harness_check.py` is absent check harness health manually per the fallback in the `opencode-bridge-routing` skill. A failure observed while the diagnostic says `harness_unhealthy` is a harness NO-SHOW, never a model verdict: repair the harness (bring-up ladder), then re-check. Only a failure that survives a healthy harness — verdict `provider_side_likely` or `catalog_missing` — may be classified as provider-side, and then only with the sampled session error as evidence. Where the kit provides the script, bridge dispatches run this diagnostic automatically on prompt failures and failed outcomes and record it as `harness_diagnostic` in the result and ledger. A cluster of unrelated models failing at once is a harness signature, not a coincidence of providers.

Work this table before reporting any seat or route as broken:

| Symptom | Likely cause | Check |
| --- | --- | --- |
| "No reply" after minutes of polling | **Your parser** — bare-list assumption or `role`/`parts` matching | Re-read the raw session messages; unwrap `.data`, match `type`/`content` |
| Session created, reply genuinely absent after 10 min | Seat stalled or provider no-route | Session outcome field; try one different model before declaring the route down |
| Empty model catalog | Cold-load lag, or service just woke | Wait 30–45 s, re-fetch `GET /api/model` |
| Custom provider missing from `opencode models` | Expected — CLI lists built-ins only | `GET /api/model` / `GET /api/provider` |
| HTTP 429 / FreeUsageLimitError | Free-route quota exhausted | One Go fallback attempt, labelled; no retry loops |
| HTTP 402 (openference) | Balance below the $1 free-model gate | Report the gate; do not top up |
| Everything hangs, ~0 CPU | Someone used `opencode run` | Kill it; use the service API |
| Session runs the wrong model | Model was put in the prompt body | Set it at session creation |
| `service.json` missing | Service is down | Any `opencode api` call wakes it |

**Honesty rule:** a seat that fails to activate is a NO-SHOW *with its reason* — never a pass, never silently dropped, and a fallback activation is never relabelled as the route that failed. Before reporting a route failure, produce the evidence: the raw session state or the exact error. A failure claim about this stack made from a client-side script is a claim about the script first.

## Seat Pattern (panels, second opinions, bulk work)

- One session per seat; dispatch independent seats in parallel; each seat gets the same context pack and brief, and does not see other seats' output.
- Vary models across seats where the live catalog allows — model diversity *is* the independence.
- Save each seat's raw output to a file before synthesizing; name the model and route used in every report.
- The seat supplements judgment, it doesn't replace verification: seat findings are claims to verify first-hand, exactly like any reviewer's.

## First-Time Checklist

1. Full-path binary; service awake (`GET /api/session`); waited out cold-load.
2. Live catalog read from `GET /api/model`; model chosen from what is *actually there now*.
3. Session created with the model in the creation body; prompt sent as `{"text": ...}` via `--data`.
4. Polling unwraps `.data` and matches `type: "assistant"` + `content` text parts; 10-minute window.
5. Result reported with model, route, and finish evidence — or a NO-SHOW with the diagnosed reason.

## Related

- `opencode-bridge-routing` skill — the focused routing playbook (bring-up ladder, OpenChamber health, routing table).
- AEP bridge runbook: `docs/2026-11-20-openchamber-bridge-runbook.html` in the AEP repo (operator setup record).
