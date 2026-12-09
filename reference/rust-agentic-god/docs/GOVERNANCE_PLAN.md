# Governance Optimization Director: plan, capabilities and acceptance criteria

Repository: `rust-agentic-GOD`
Baseline: 2026-12-05 (host clock), macOS arm64, single developer host
Status: reverse-documentation of the stack that exists today. Nothing in this repo is deployed software yet.

This document covers three things that already run on the host:

- **agent-safe**, the launcher that admits an agent session (`<home>/.local/bin/agent-safe`)
- **cargo-safe**, the managed Cargo path: dispatcher v2, router, supervisor v3.4.1, cache management, and the watchdog/observer that monitor the host
- **RG sync**, the tool that projects the AEP Resource Governor bead graph into a GitHub Projects V2 board (`aep-resource-governor-roadmap/tracking/sync_github.py`)

## 0. How to read this

Each capability breaks down in one direction:

`Plan → Capability → Feature → Function → Task → Outcome → Acceptance criterion`

| Prefix | Meaning | Example |
|---|---|---|
| `CAP-nn` | capability | `CAP-01` |
| `F-nn.m` | feature of a capability | `F-01.2` |
| `FN-nn.m.x` | function (code unit or behaviour that implements the feature) | `FN-01.2.a` |
| `T-nn.m.k` | task | `T-01.2.1` |
| `O-nn.m` | outcome | `O-01.2` |
| `AC-nn.m.k` | acceptance criterion | `AC-01.2.1` |
| `GAP-nn` | known gap or risk (section 5) | `GAP-01` |

Basis tags say how a statement was established. Statements are limited to what the tag supports.

| Tag | Meaning |
|---|---|
| `[SRC]` | read directly from the live source file during this documentation pass |
| `[DOC]` | stated in the playbook, runbook or SYNC.md, not independently re-read here |
| `[OBS]` | observed live on the host during this pass or the sync run |

Task status: `DONE` (exists and was observed), `VERIFY` (exists, no direct test evidence yet), `PLAN` (not built).

Acceptance criteria are written as Given / When / Then with a verification method. Criteria marked `PASS` were observed on 2026-12-05. Criteria marked `UNTESTED` have no evidence in this pass, and the reason is given. No criterion is marked `PASS` on the strength of a code read alone.

## 1. Plan

### 1.1 Objective

Give one authoritative, testable description of how agents are admitted to the host, how Rust work is routed and supervised, and how roadmap state is mirrored to GitHub. The long-term aim is a single Governance Optimization Director that owns these controls. Today they are four Python/Bash scripts, two launchd services and one sync tool with policy duplicated across them.

### 1.2 Scope

In scope: the three components above, the evidence they produce, and the pins that bind them together.

Out of scope for this plan:

- turning the stack into a security sandbox (the playbook states it is cooperative and advisory)
- the AEP product implementation (the playbook says to keep that a separate gated effort)
- editing the playbook, the pins, the launcher or the supervisor. Those need owner approval each time.

### 1.3 Principles carried over from the playbook `[DOC]`

1. Fail closed. A rejected check is a blocked operation, never a prompt to retry through an ungoverned path.
2. One supervised Cargo workload at a time, at most four compiler jobs, offline and locked, no compiler cache by default.
3. Evidence over assertion. Each managed execution leaves an intent, a journal and a terminal receipt.
4. Preserve. No deletion, cleanup or pin change without scoped authorization.
5. Report nonzero exits and limitations as they are.

### 1.4 Phases

| Phase | Goal | Exit gate |
|---|---|---|
| P0 | Baseline and document what exists (this file) | Each capability has features, tasks and acceptance criteria with a basis tag |
| P1 | Reconcile drift and close documentation gaps (`GAP-01`, `GAP-02`) | Pins agree in all four places, with owner approval |
| P2 | Add test seams and fix operational defects (`GAP-05`, `GAP-08`) | Negative-path criteria can run without touching real host files |
| P3 | Consolidate into one codebase (owner-approved Rust reference port; not deployed) | Rust reference port builds/tests through the governed chain and its live `--status` matches `agent-safe`; deployment remains a separate decision |

## 2. Capability map

| ID | Capability | Component | Language and size | Basis |
|---|---|---|---|---|
| CAP-01 | Governed agent admission | `<home>/.local/bin/agent-safe` | Python, 281 lines | SRC, OBS |
| CAP-02 | Cargo policy dispatch | `cargo-dispatcher-v2/cargo` (2.0.0-candidate) | Python, 505 lines | SRC |
| CAP-03 | Workspace routing and target isolation | `<home>/.local/bin/cargo-safe` (router) | Bash, 165 lines | SRC |
| CAP-04 | Supervised execution and evidence | `cargo-supervisor-v3.4.1-runtime-candidate` | Python, 1,491 lines | SRC (partial), OBS |
| CAP-05 | Managed compiler cache | sccache management in the supervisor; `cargo-safe-v3.2` lineage | Python | SRC |
| CAP-06 | Host health monitoring | watchdog v1.1.1, observer, launchd services | Python | SRC (outline), DOC, OBS |
| CAP-07 | RG sync to GitHub Projects V2 | `sync_github.py` and the bead package | Python, stdlib only | DOC, OBS |
| CAP-08 | Integrity and change control | pins, manifests, playbook, runbook | cross-cutting | SRC, OBS |

Call chain for a Rust command `[SRC]`:

```text
agent-safe → dispatcher v2 → supervisor v3.4.1 → cargo-safe router → pinned Homebrew cargo
                                      ↘ intent / journal / receipt        ↘ <build-volume>/rust/targets/<category>/<key>
watchdog + observer (independent, observation-only) → heartbeat.json / observer.json → read by agent-safe
```

## 3. Capabilities

### CAP-01 Governed agent admission

Component: `agent-safe`. It runs a preflight, rewrites the environment, then `execve`s the requested program. On any failure it prints `AGENT ADMISSION HOLD: <reason>` to stderr and exits 1.

#### F-01.1 Integrity preflight `[SRC]`

- FN-01.1.a `preflight()` refuses to run as root and requires the home directory to be the expected one.
- FN-01.1.b `HASHES` check: five files (dispatcher v2, supervisor v3.4.1, router, watchdog v1.1.1 script, service runner) must be regular files, not symlinks, with matching SHA-256.
- Tasks:
  - T-01.1.1 `DONE` hash check implemented.
  - T-01.1.2 `PLAN` record the launcher's own hash somewhere it verifies (it does not hash itself) — `GAP-02`.
  - T-01.1.3 `PLAN` add a test seam so a tampered fixture can be checked without editing real files — `GAP-08`.
- Outcome O-01.1: no governed session starts if a pinned component differs from its recorded hash.
- AC-01.1.1 Given the pinned files on this host, when `agent-safe --status` runs from an approved workspace, then it prints `PASS: Governed agent admission` and exits 0. **PASS** (2026-12-05, from `<workspace>/rust-agentic-GOD`, exit 0) `[OBS]`.
- AC-01.1.2 Given one pinned file differs by one byte, when admission runs, then it exits 1 with `Fingerprint mismatch: <path>`. **UNTESTED**: paths are hard-coded, and the real files must not be altered (`GAP-08`).

#### F-01.2 Interlock and monitor gating `[SRC]`

- FN-01.2.a refuses to start if `active-execution.json` or `lifecycle-hold.json` exists in `<home>/.local/state/cargo-safe`.
- FN-01.2.b `boot_identity()` reads `kern.boottime` via `sysctl`.
- FN-01.2.c `safe_json()` opens monitoring records with `O_NOFOLLOW`. They must be regular files, owned by the user, with one hard link, no group or other permissions, and at most 64 KiB.
- FN-01.2.d freshness and state: the watchdog heartbeat must be at most 90 s old and the observer record at most 120 s old, both `NORMAL`, `observation_only` true, and from the current boot.
- FN-01.2.e `launchctl print` must succeed for both monitoring service labels.
- Tasks:
  - T-01.2.1 `DONE` all of the above implemented.
  - T-01.2.2 `PLAN` make the refusal message say which condition failed beyond the file path (status and age) — `GAP-06`.
- Outcome O-01.2: admission reflects live host health, not just disk space.
- AC-01.2.1 Given both monitor records are `NORMAL` and fresh, when admission runs, then it passes. **PASS** `[OBS]`.
- AC-01.2.2 Given the heartbeat reports `WARNING`, when admission runs, then it exits 1 with `Monitoring unhealthy`. **UNTESTED** directly. The heartbeat read `WARNING` at 05:02:33Z during this pass and admission passed shortly afterwards, so the state was transient. A forced WARNING needs a fixture.

#### F-01.3 Workspace and storage admission `[SRC]`

- FN-01.3.a the current directory must sit under `<workspace>` or `<workspace>`.
- FN-01.3.b protected-root check in both directions. The workspace may not be inside a protected root, and a protected root may not be inside the workspace. That second rule is why ancestors such as `<workspace>` are refused.
- FN-01.3.c `<build-volume>` must be a mount, with at least 40 GiB free on the home volume and 20 GiB on Build.
- Tasks: T-01.3.1 `DONE`.
- Outcome O-01.3: agents start only in a concrete repository, never in a broad parent.
- AC-01.3.1 Given the current directory is `<workspace>`, when admission runs, then it exits 1 with `Protected workspace boundary`. **PASS** `[OBS]`.
- AC-01.3.2 Given a concrete repo under `<workspace>`, when admission runs, then it passes. **PASS** `[OBS]`.

#### F-01.4 Environment normalization and handoff `[SRC]`

- FN-01.4.a rejects inherited `CARGO_HOME`, `RUSTUP_HOME`, `RUSTC*`, `RUSTFLAGS*`, `RUSTC_WRAPPER`, encoded flags, `CARGO_POLICY_*` markers, any `CARGO_SAFE_*`, `CARGO_ALIAS_*`, `CARGO_TARGET_*`, and `CARGO_BUILD_*` other than `CARGO_BUILD_JOBS`.
- FN-01.4.b sets `PATH` (dispatcher directory first), `CARGO_BUILD_JOBS=4`, `CARGO_SAFE_MODE=standard`, `CARGO_SAFE_CACHE=0`, `CARGO_NET_OFFLINE=true`.
- FN-01.4.c verifies that `cargo` resolves to the dispatcher, writes an `AGENT_ADMISSION` JSON event to stderr, then `execve`s the command.
- Tasks:
  - T-01.4.1 `DONE`.
  - T-01.4.2 `PLAN` align blocked-variable names with the dispatcher — `GAP-03`.
- Outcome O-01.4: every governed child sees the same offline, four-job, cache-off Cargo.
- AC-01.4.1 Given admission passes, then stderr contains an `AGENT_ADMISSION` event naming the dispatcher, `jobs` 4, `cache` false, `offline` true. **PASS** `[OBS]`.
- AC-01.4.2 Given `RUSTFLAGS` is set in the parent, when `agent-safe` runs, then it exits 1 with `Conflicting inherited environment: RUSTFLAGS`. **UNTESTED**; the check is read in source only.

### CAP-02 Cargo policy dispatch

Component: dispatcher v2 (`2.0.0-candidate`, "advisory execution policy, not a security sandbox"). It sits first on `PATH` as `cargo`.

#### F-02.1 Command allow-list `[SRC]`

- FN-02.1.a managed commands are `build`, `check`, `test`, `metadata`, `fetch`. Aliases `b`, `c`, `t` map to the first three.
- FN-02.1.b `--version`, `-V`, `--list`, `--help`, `-h`, bare `help`, `help <managed>` and a restricted `locate-project` pass through to real Cargo.
- FN-02.1.c `--policy-inspect` resolves routing and prints the policy without compiling.
- Tasks: T-02.1.1 `DONE`.
- Outcome O-02.1: only reviewed Cargo subcommands run through the governed path. `fmt`, `clippy`, `clean`, `install` and custom subcommands are refused `[DOC]`.
- AC-02.1.1 Given `cargo clippy`, then the dispatcher exits 1 with `Unsupported managed command: clippy`. **UNTESTED** this pass.

#### F-02.2 Argument policy `[SRC]`

- FN-02.2.a rejects `--target-dir`, `--manifest-path`, `--config`, `--build-dir`, `--root`, `--out-dir`, `--artifact-dir`, `--build-plan`, `--unit-graph`, `--target`, `+toolchain`, `-Z…`, and combined short flags except `-jN`.
- FN-02.2.b allows at most one job argument, in the range 1 to 4. `--` is accepted only for `test`.
- Tasks: T-02.2.1 `DONE`.
- Outcome O-02.2: the caller cannot redirect output, change toolchains or raise the job ceiling.
- AC-02.2.1 Given `cargo build --jobs 8`, then rejected with `Compiler jobs must be 1–4`. **UNTESTED** this pass; the playbook cites a 241-check historical regression for earlier versions `[DOC]`.

#### F-02.3 Identity and environment verification `[SRC]`

- FN-02.3.a the real Cargo must resolve to the expected Homebrew Cellar path and match a pinned SHA-256.
- FN-02.3.b the router and supervisor are hash-checked, twice (before and just before `execve`).
- FN-02.3.c the Build volume must report the pinned APFS UUID, the expected mount point, and a device different from Data.
- FN-02.3.d conflicting environment variables are rejected, and `CARGO_HOME` / `RUSTUP_HOME` are rejected even when empty.
- FN-02.3.e nested invocation is rejected through two marker variables.
- FN-02.3.f unresolved recovery state (`active-execution.json`, `lifecycle-hold.json`) blocks execution.
- Tasks: T-02.3.1 `DONE`; T-02.3.2 `PLAN` re-pin procedure for toolchain upgrades must be written down, since a Cargo upgrade deliberately breaks this check.
- Outcome O-02.3: the dispatcher refuses to run on a changed toolchain, wrong volume or tampered supervisor.
- AC-02.3.1 Given the supervisor and router hashes in the dispatcher match disk, then the check passes. **PASS** `[OBS]`: dispatcher pins `<component-hash>` and `<component-hash>` equal the live files.

#### F-02.4 Classification and handoff `[SRC]`

- FN-02.4.a `classify()` returns `main` for ordinary workspaces and `agents` for `<workspace>/ns-wt/*`, `<workspace>/.remediation/*` and `<workspace>/*`. Protected roots, and `ns-wt/kani-*` and `ns-wt/verify-*`, are rejected as needing a separate workflow.
- FN-02.4.b emits a `CARGO_POLICY` JSON line (version, command, workspace, category, jobs, mode, cache, supervisor) and `execve`s the supervisor under `/opt/homebrew/bin/python3`.
- Tasks: T-02.4.1 `DONE`.
- Outcome O-02.4: each workspace is assigned a category before any compile starts.
- AC-02.4.1 Given a workspace under `<workspace>/ns-wt/kani-x`, then the dispatcher exits 1 with `Dedicated verification workflow required`. **UNTESTED** this pass.

### CAP-03 Workspace routing and target isolation

Component: `cargo-safe` router (Bash). Pinned hash `<component-hash>` in the playbook, the launcher and the dispatcher.

#### F-03.1 Volume and capacity preflight `[SRC]`

- FN-03.1.a confirms `<build-volume>` is a mount via `df`, and requires 40 GiB free on Data and 20 GiB on Build.
- Tasks: T-03.1.1 `DONE`.
- Outcome O-03.1: no write starts to a missing or full build volume.
- AC-03.1.1 Given Build is mounted with <free> GiB free, then the preflight passes. **PASS** `[OBS]` (Build showed <free> GiB available).

#### F-03.2 Deterministic target key `[SRC]`

- FN-03.2.a workspace root comes from `cargo locate-project --workspace`.
- FN-03.2.b target is `<build-volume>/rust/targets/<category>/<sanitized-basename>-<first 16 hex of sha256(workspace path)>`. `CARGO_TARGET_DIR` and `CARGO_BUILD_BUILD_DIR` are both set to it.
- Tasks: T-03.2.1 `DONE`; T-03.2.2 `PLAN` add a test that two workspaces with the same basename get different keys.
- Outcome O-03.2: each workspace owns an isolated, reproducible build directory, and no repo-local `target` is created.
- AC-03.2.1 Given the receipt of a recent run, then the target path is under `targets/<category>/` and ends in a 16-hex key. **PASS** `[OBS]`: execution `<execution-id>` used `targets/agents/merge-pr-455_-<workspace-hash>`.
- AC-03.2.2 Given two checkouts named `app` in different directories, then their targets differ. **UNTESTED**.

#### F-03.3 Build modes `[SRC]`

- FN-03.3.a `standard` keeps normal profile and incremental behaviour. `optimized` sets debug info to `line-tables-only` and turns incremental off.
- FN-03.3.b cache stays off unless `CARGO_SAFE_CACHE=1` (see CAP-05).
- Tasks: T-03.3.1 `DONE`. Note that `agent-safe` pins `standard` and `0`, so `optimized` is only reachable through a separately reviewed profile `[DOC]`.
- Outcome O-03.3: performance variations are explicit, never implicit.
- AC-03.3.1 Given `agent-safe`, then mode is `standard` and cache is `0` in the child environment. **PASS** `[OBS]` (admission event shows `cache: false`).

#### F-03.4 Inspect mode and override rejection `[SRC]`

- FN-03.4.a `--inspect` prints the preflight (workspace, category, target, mode, cache) and exits without compiling or creating the target.
- FN-03.4.b the router also rejects `--target-dir`, `--manifest-path`, `--config`.
- Tasks: T-03.4.1 `DONE`.
- Outcome O-03.4: routing can be audited without side effects.
- AC-03.4.1 Given `cargo --policy-inspect` in a governed Cargo workspace, then it prints a `CARGO_POLICY` line and creates no target directory. **UNTESTED** this pass; the new repo has no `Cargo.toml`.

### CAP-04 Supervised execution and evidence

Component: supervisor v3.4.1 (hash `<component-hash>` as of 2026-12-05).

#### F-04.1 Admission and single-workload lock `[SRC]`

- FN-04.1.a checks the Build volume UUID and mount, absence of an unresolved intent or hold, and capacity of at least 40 GiB Data and 20 GiB Build.
- FN-04.1.b raises the file-descriptor soft limit to at least 16,384 when it is lower.
- FN-04.1.c takes a non-blocking exclusive `flock` on `build.lock` through `checked_lock`, which verifies the lock file's identity. A second build fails with `Another managed build is active` (older v3.2 wording; v3.4.1 uses its own lock check).
- Tasks: T-04.1.1 `DONE`; T-04.1.2 `VERIFY` concurrent-start rejection with two real builds.
- Outcome O-04.1: at most one supervised workload runs.
- AC-04.1.1 Given an idle host, then `--guard-status` prints volume identity, free GiB, thresholds 40/20 and 30/10, descriptor minimum 16,384 and concurrency 1. **UNTESTED** this pass.

#### F-04.2 Configuration and binary integrity `[SRC outline]`

- FN-04.2.a `verify_dependencies`, `verify_binary_fingerprints`, `verify_native_profile`.
- FN-04.2.b `validate_config_environment`, `discover_configs`, `configuration_snapshot`, `verify_configuration`: Cargo config files are discovered, snapshotted and re-checked, and a count is printed (`Configuration files admitted: N`).
- Tasks: T-04.2.1 `DONE` (not read line by line; see `GAP-12`).
- Outcome O-04.2: a config change between admission and execution is detected.
- AC-04.2.1 Given a managed run, then stderr shows the admitted-config count. **UNTESTED** this pass.

#### F-04.3 Process-group lifecycle `[SRC]`

- FN-04.3.a the workload starts in its own session. The supervisor polls every 2 s, re-checks the Build filesystem identity, and aborts under the emergency thresholds (30 GiB Data, 10 GiB Build).
- FN-04.3.b SIGINT/SIGTERM are captured and mapped to exit `128+signal`; the group gets TERM, then KILL after a grace period.
- FN-04.3.c lifecycle states: `NOT_STARTED`, `ACTIVE`, `INTERRUPTED`, `WATCHDOG_ABORT`, `PARENT_AND_GROUP_COMPLETE`, `SURVIVING_DESCENDANTS`, `UNRESOLVED_PROCESS_GROUP`. Surviving descendants force exit 70 and write `lifecycle-hold.json`.
- Tasks: T-04.3.1 `DONE`; T-04.3.2 `VERIFY` fault-injection results exist from earlier validation `[DOC]` but were not re-run.
- Outcome O-04.3: no workload outlives its supervisor unnoticed.
- AC-04.3.1 Given a run that completed cleanly, then the terminal receipt shows `PARENT_AND_GROUP_COMPLETE` with `recovery_required`, `journal_failure` and `runtime_integrity_violation` all false. **PASS** `[OBS]` (execution `<execution-id>`).

#### F-04.4 Transactional evidence `[DOC]`, receipt `[OBS]`

- FN-04.4.a records: `active-execution.json` (in flight), `completed-<ID>.json` (archived intent), `terminal-<ID>.json` (receipt), `<build-volume>/rust/logs/execution-<ID>.jsonl` (journal).
- FN-04.4.b committed journal sequence: `EXECUTION_INTENT`, `PROCESS_STARTED`, `EXECUTION_COMPLETE`. `RuntimeExecution` (lines 1107–1450) implements it. That class was not read line by line in this pass.
- Tasks: T-04.4.1 `DONE`; T-04.4.2 `PLAN` read and document `RuntimeExecution` fully (`GAP-12`).
- Outcome O-04.4: every governed execution can be audited after the fact. A nonzero compiler exit is a valid committed record, not a missing one.
- AC-04.4.1 Given execution `<execution-id>`, then its receipt names workspace `ns-wt/merge-pr-455`, supervisor exit 101, lifecycle `PARENT_AND_GROUP_COMPLETE`, minimum free Data <free> GiB and Build <free> GiB. **PASS** `[OBS]`. This is a reconciled failure (exit 101), not a successful build.
- AC-04.4.2 Given the same ID, then the journal holds exactly the three expected events. **UNTESTED** here; not read in this pass.

#### F-04.5 Target containment `[SRC outline]`

- FN-04.5.a `contained()`, `ensure_managed_target()`, `directory_identity()`: managed paths must be absolute, resolved, under the Build root and on the Build device.
- Tasks: T-04.5.1 `DONE`.
- Outcome O-04.5: no managed output lands outside the build volume.
- AC-04.5.1 Given the receipt in AC-04.4.1, then the target is under `<build-volume>/rust/targets`. **PASS** `[OBS]`.

### CAP-05 Managed compiler cache

Component: cache logic in the supervisor, with its origin in `cargo-safe-v3.2` (155 lines, installed 2026-11-26). Cache is off by default and not exposed through `agent-safe` `[DOC]`.

#### F-05.1 Explicit opt-in `[SRC]`

- FN-05.1.a `CARGO_SAFE_CACHE=1` makes the router use sccache (`/opt/homebrew/bin/sccache`) with `SCCACHE_DIR=<build-volume>/rust/cache/sccache`, a 10 GiB size and incremental compilation off.
- Tasks: T-05.1.1 `DONE`.
- Outcome O-05.1: cache use is deliberate and visible in the preflight output.
- AC-05.1.1 Given no variable set, then `Cache: 0` in the preflight. **PASS** `[OBS]` through the admission event.

#### F-05.2 Daemon provenance `[SRC]`

- FN-05.2.a `daemon_identity()` finds the listener on port 4226 with `lsof`, requires the process executable to equal the pinned sccache path, and records PID and start time.
- FN-05.2.b `--cache-init` refuses to start when another `sccache` process exists. It never stops an unknown daemon.
- FN-05.2.c the identity is stored atomically in `cache-state.json` with mode 0600.
- Tasks: T-05.2.1 `DONE`; T-05.2.2 `VERIFY` behaviour on macOS was flagged as unvalidated in the original install notes (endpoint and `lsof`/`ps` behaviour).
- Outcome O-05.2: the cache is only used when its daemon is the one this stack started.
- AC-05.2.1 Given an initialized cache, when the daemon is replaced, then `cache_ready` fails with `Unknown or replaced cache daemon`. **UNTESTED**.

#### F-05.3 Benchmarking `[DOC]`

- FN-05.3.a `benchmark-cargo-safe-v3.2.sh` compares warm workflows; it does not measure clean compiler speed.
- Tasks: T-05.3.1 `VERIFY` whether the install and benchmark steps from the original v3.2 task were completed. This pass did not re-check. The playbook forbids claiming cache benefit without hit/miss data.
- Outcome O-05.3: any performance claim carries toolchain, workload, jobs, cache state, time and storage.
- AC-05.3.1 Given a benchmark report, then it records cold, warm, incremental and cache-hit runs separately. **UNTESTED**.

### CAP-06 Host health monitoring

Components: watchdog v1.1.1 (boot-aware, observation-only), heartbeat observer, launchd services `com.local.cargo-watchdog` (about 30 s) and `com.local.cargo-watchdog-heartbeat` (about 60 s) `[DOC]`.

#### F-06.1 Capacity and growth classification `[DOC]`

- FN-06.1.a thresholds for Data and Build: preferred reserve 80/30 GiB, admission minimum 40/20, emergency 30/10. Below preferred is WARNING, below admission ELEVATED, below emergency CRITICAL.
- FN-06.1.b growth warning at 10 GiB/h and critical at 25 GiB/h over at least 300 s of same-boot samples. Too few samples yields null growth, not zero.
- Tasks: T-06.1.1 `DONE`.
- Outcome O-06.1: slow and fast disk consumption are both visible before admission fails.
- AC-06.1.1 Given the latest observation record, then it contains `capacity_status`, `free_gib`, `growth_gib_per_hour`, `memory`, `mount`, `processes`, `recovery` and `status`. **PASS** `[OBS]` (keys read from `observations.jsonl`).

#### F-06.2 Heartbeat and observer records `[OBS]`

- FN-06.2.a `heartbeat.json` (v1.1.1) carries boot, status, `observation_only`, PID, history sample count (12 at read time).
- FN-06.2.b `observer.json` is a separate record the launcher also requires.
- Tasks: T-06.2.1 `DONE`; T-06.2.2 `PLAN` explain WARNING (`GAP-06`).
- Outcome O-06.2: the launcher has two independent health signals.
- AC-06.2.1 Given the services run, then both records are fresh and `observation_only` is true. **PASS** `[OBS]`.
- AC-06.2.2 Given a heartbeat `WARNING`, then the cause is recoverable from the records. **FAIL** `[OBS]`: the heartbeat read `WARNING` while the last observation line read `NORMAL` and carried no reason. Tracked as `GAP-06`.

#### F-06.3 Recovery and process observation `[DOC]`

- FN-06.3.a `observe_recovery` reports unresolved intents, lifecycle holds and unattributed `cargo`/`rustc` processes. It never kills anything.
- Tasks: T-06.3.1 `DONE`.
- Outcome O-06.3: suspicious processes are reported to a person.
- AC-06.3.1 Given `active-execution.json` and `lifecycle-hold.json` are absent, then the recovery section reports no interlock. **PASS** `[OBS]`: neither file exists.

#### F-06.4 Alerting `[DOC]`

- FN-06.4.a alerts go to the macOS system logger with a 900 s reminder; JSONL telemetry is capped at 16 MiB across four generations.
- Tasks: T-06.4.1 `DONE`; T-06.4.2 `PLAN` user-visible notifications (not implemented).
- Outcome O-06.4: alerts are retrievable with `log show`.
- AC-06.4.1 Given a past alert, then `log show` with the playbook predicate returns it. **UNTESTED** here.

### CAP-07 RG sync to GitHub Projects V2

Component: `sync_github.py` (about 3,960 lines, stdlib only) and the bead package in `aep-resource-governor-roadmap/tracking`. The canonical graph is authoritative; GitHub is a projection `[DOC]`.

#### F-07.1 Canonical graph build and lint `[DOC]`, tests `[OBS]`

- FN-07.1.a `build_beads.py` produces `beads.json`, `.jsonl`, `.csv`, `beads-import.json` and `github-items.json` (521 nodes).
- FN-07.1.b `lint_beads.py` checks the graph; `validate.sh` is the single entry point.
- Tasks: T-07.1.1 `DONE`.
- Outcome O-07.1: one validated graph feeds both Beads import and the GitHub projection.
- AC-07.1.1 Given the package, then `test_beads.py` passes. **PASS** `[OBS]`: 45 of 45.
- AC-07.1.2 Given the package, then `test_sync_github.py` passes without network. **PASS** `[OBS]`: 65 of 65.

#### F-07.2 Dry-run-first planning `[OBS]`

- FN-07.2.a `plan` and `apply` (without `--apply`) compute operations and write nothing. `--apply` is required for any mutation. Offline read models are accepted for `plan` and `verify` only.
- FN-07.2.b default projection is 505 of 521 nodes (16 artifacts excluded). `--include-artifacts`, `--exclude-node-types` and `--item-ceiling` adjust it.
- Tasks: T-07.2.1 `DONE`.
- Outcome O-07.2: an operator sees exact counts before any write.
- AC-07.2.1 Given the live account, then `plan` reports desired 505, included 505, excluded 16. **PASS** `[OBS]`.

#### F-07.3 Project identity and adoption safety `[DOC]`, adoption `[OBS]`

- FN-07.3.a an existing project is reused only with the README marker `aep-rg-v2:project-marker` or `--adopt-existing`. Otherwise `PROJECT_NOT_ADOPTED`. Two title matches give `PROJECT_AMBIGUOUS`; none gives `PROJECT_NOT_FOUND`. Creation needs `--create-project`. The tool never renames or deletes a project, field or issue.
- Tasks:
  - T-07.3.1 `DONE`.
  - T-07.3.2 `PLAN` decide the Project title. The live board is titled `<private project title>` while its content is the AEP bead graph, and the default title is `AEP Resource Governor V2`.
  - T-07.3.3 `PLAN` decide the linked repository. Default is `autonomous-engineering-platform`; the board is linked to the `NeuroStrata` fork.
- Outcome O-07.3: a title match alone can never cause an unrelated project to be written to.
- AC-07.3.1 Given project <project number> adopted explicitly, then `verify` reports `PROJECT_IDENTITY ... marker=True`. **PASS** `[OBS]`.

#### F-07.4 Schema and item writes `[DOC]`, run `[OBS]`

- FN-07.4.a eight custom fields: `Stage`, `Level`, `Bead State`, `Ruling`, `Bead ID`, `Matrix Version`, `Sync Key`, `Source Row`. The built-in `Status` is never touched.
- FN-07.4.b items are draft items; no repository issues are created. Identity is carried three ways (`Sync Key` field, `Bead ID` field, body marker) and each body holds one machine block (with content hash) and one generated block.
- FN-07.4.c writes use aliased GraphQL batches: create 10, field update 40 (`FIELD_BATCH`), body 10. A rate-limit probe runs before any mutation and a create is never blindly retried.
- Tasks:
  - T-07.4.1 `DONE`.
  - T-07.4.2 `PLAN` make `FIELD_BATCH` configurable and back off on HTTP 502 (`GAP-05`). The source is reviewed code, so the change needs re-review.
- Outcome O-07.4: 505 items with all managed fields land without duplicates.
- AC-07.4.1 Given project <project number> after the run, then it holds 505 managed items and 8 managed fields. **PASS** `[OBS]`.
- AC-07.4.2 Given the first `apply` with `FIELD_BATCH=40`, then it completes. **FAIL** `[OBS]`: 41 errors (HTTP 502), 4,015 field updates left. A resume with the batch set to 8 at runtime (source untouched) completed 3,990 operations with 0 errors. The source hash `<component-hash>` was unchanged before and after.

#### F-07.5 Journal, resume and rollback `[DOC]`

- FN-07.5.a an atomic `sync-state.json` journals every operation with before/after values. Resume is `plan` then `apply --apply`; finished items become no-ops.
- FN-07.5.b `rollback` is inverse-order and journal-driven: it archives only draft items created by the selected run, restores field values and bodies, reports `IRREVERSIBLE` for project, field, link and marker operations, and returns `ALREADY_ROLLED_BACK` on a repeat.
- Tasks: T-07.5.1 `DONE`; T-07.5.2 `VERIFY` rollback has never run against the live board. The documented canary was skipped by owner decision (`GAP-10`).
- Outcome O-07.5: a partial run is resumable and a bad run is reversible except for structure.
- AC-07.5.1 Given a failed `apply`, then a second `plan` lists only the remaining operations. **PASS** `[OBS]`: 4,015 `update_field`, nothing to create.
- AC-07.5.2 Given a journaled run, then `rollback --apply` archives its drafts. **UNTESTED** live.

#### F-07.6 Verification `[OBS]`

- FN-07.6.a `verify` is read-only and checks: source integrity, project identity, field schema, coverage, uniqueness, matrix version, field values, body markers, edge parity, blocked parity, hygiene, exclusions.
- Tasks: T-07.6.1 `DONE`.
- Outcome O-07.6: the board can be proven equal to the graph at any time.
- AC-07.6.1 Given project <project number>, then `verify` passes every check. **PASS** `[OBS]`: 12 of 12, including 505/505 coverage and 1,804 typed edges in bodies.

Exit codes: 0 success, 1 usage/graph error, 2 partial or failed verification, 3 authorization, 4 capability or pagination ceiling, 5 conflict or drift, 6 rate limit, 7 state not writable or locked `[DOC]`.

### CAP-08 Integrity and change control

#### F-08.1 Pin baseline and drift detection `[SRC]`, `[OBS]`

Pins live in four places: playbook section 9, the launcher `HASHES`, the dispatcher `HASHES`, and the supervisor fingerprint check.

Live hashes after the 2026-12-06 toolchain re-pin:

| Component | SHA-256 (live) | Matches playbook v1.3 section 9 |
|---|---|---|
| `agent-safe` | `<component-hash>` | yes |
| dispatcher v2 | `<component-hash>` | yes |
| supervisor v3.4.1 | `<component-hash>` | yes |
| router `cargo-safe` | `<component-hash>` | yes |

The 2026-12-06 change reviewed Homebrew Rust 1.100.1, updated the
dispatcher/supervisor/launcher identity pins in one chain, and updated playbook
section 9. The router was unchanged. The previous Dec 3 manifest remains the
record for the earlier supervisor change.

- Tasks:
  - T-08.1.1 `DONE` owner-approved update of playbook section 9 (`GAP-01`).
  - T-08.1.2 `PLAN` single source for pins (`GAP-02`).
- Outcome O-08.1: one answer to "what is the approved hash of X".
- AC-08.1.1 Given the playbook table, then it equals the live hashes of its four rows. **PASS** `[OBS]` after the 2026-12-06 re-pin.
- AC-08.1.2 Given the launcher's pins, then they equal the live files. **PASS** `[OBS]` (admission passes).

#### F-08.2 Scoped change records `[OBS]`

- FN-08.2.a a change directory holds before/after hash manifests and `.bak` copies of replaced files.
- Tasks: T-08.2.1 `DONE`; T-08.2.2 `PLAN` give each change record a short written reason and approver. The manifests record hashes, not why.
- Outcome O-08.2: any pin change can be traced and reverted.
- AC-08.2.1 Given a pin change, then a before/after manifest and backups exist. **PASS** `[OBS]`.

#### F-08.3 Policy distribution `[OBS]`

- FN-08.3.a the user's global instruction file points every agent session to the playbook. The playbook and runbook each have a `.sha256` companion.
- Tasks: T-08.3.1 `DONE`.
- Outcome O-08.3: the policy an agent reads is the one that was approved.
- AC-08.3.1 Given the playbook, then its checksum equals its `.sha256` file. **PASS** `[OBS]` (`<component-hash>`, version 1.3).

#### F-08.4 Protected roots and retention `[DOC]`

- FN-08.4.a protected roots include `<workspace>/ladybug-rust-pr47`, `<workspace>/kani-rerun`, `<workspace>/ns-panel`, `<home>/.cargo`, `<home>/.kani`, `<home>/.rustup`, `<home>/.rustup-localkani`. No deletion without an exact-path manifest and authorization.
- Tasks: T-08.4.1 `DONE`.
- Outcome O-08.4: no cleanup removes evidence or toolchains.
- AC-08.4.1 Given a workspace that contains a protected root, then admission refuses it. **PASS** `[OBS]` (`<workspace>` refused).

## 4. Traceability summary

| Capability | Features | Criteria | PASS | FAIL | UNTESTED |
|---|---:|---:|---:|---:|---:|
| CAP-01 | 4 | 8 | 5 | 0 | 3 |
| CAP-02 | 4 | 4 | 1 | 0 | 3 |
| CAP-03 | 4 | 5 | 3 | 0 | 2 |
| CAP-04 | 5 | 6 | 3 | 0 | 3 |
| CAP-05 | 3 | 3 | 1 | 0 | 2 |
| CAP-06 | 4 | 5 | 3 | 1 | 1 |
| CAP-07 | 6 | 9 | 7 | 1 | 1 |
| CAP-08 | 4 | 5 | 5 | 0 | 0 |
| Total | 34 | 45 | 28 | 2 | 15 |

Counts were produced by a script that tallies the `AC-` lines in this file by their bold status marker. Re-run the count whenever a criterion changes. The two FAIL results are `AC-06.2.2` and `AC-07.4.2`.

## 5. Known gaps and risks

| ID | Gap | Severity | Evidence | Next step |
|---|---|---|---|---|
| GAP-01 | Playbook section 9 hashes for `agent-safe`, dispatcher and supervisor were stale | resolved 2026-12-06 (documentation drift, not tampering) | toolchain re-pin review and playbook v1.3 | closed; keep future changes in the same chain |
| GAP-02 | `agent-safe` is not in its own hash list, and pins are duplicated in four places | medium | `HASHES` in source | single pin source plus a record for the launcher |
| GAP-03 | Launcher blocks `CARGO_POLICY_ACTIVE`; the dispatcher's marker is `CARGO_POLICY_DISPATCH_ACTIVE`. The launcher also omits `CARGO` from its list | low (the dispatcher still rejects both) | both sources | align names |
| GAP-04 | The router's `verification` category is only reachable through `CARGO_SAFE_CATEGORY`, which the launcher and dispatcher block. The dispatcher also says `agents` for `<workspace>/*` where the router's own fallback says `main`; the dispatcher always exports the category, so the router rule never decides it | low, informational | both sources; `tests/test_routing.py` | confirm intent or remove |
| GAP-05 | `FIELD_BATCH = 40` draws HTTP 502 from GitHub; no flag to change it | medium (operational) | failed apply, then success at 8 | configurable batch size and backoff, with review |
| GAP-06 | Heartbeat showed `WARNING` with no recorded reason; the latest observation line was `NORMAL` | low to medium | `heartbeat.json`, `observations.jsonl` | investigate and include the reason in the record |
| GAP-07 | Governance is cooperative and can be bypassed by raw paths, other shells and non-Cargo workloads | accepted | playbook section 10 | none; keep stated |
| GAP-08 | Paths and hashes are hard-coded, so negative-path criteria cannot run without touching real files | medium (partly mitigated: `god_governance/` is a check-only port with injectable paths, pins and probes; the installed scripts are unchanged) | source; `docs/ANALYSIS_INSTALLED_SCRIPTS.md` | decide whether the installed scripts get the same seams |
| GAP-09 | T3 Code integration is unvalidated, and its tool shell is not governed by default | medium | playbook section 3.2 and the user's global instructions | use an externally launched governed session for Rust |
| GAP-10 | The sync canary was skipped by owner decision; rollback has never run live | accepted, with residual risk | this session | run a canary before any re-sync that changes structure |
| GAP-11 | Production path still carries "candidate" version labels | low | file names and `VERSION` | decide when to drop the label |
| GAP-12 | `RuntimeExecution` (supervisor lines 1107–1450) and config-handling functions were outlined, not read in full | documentation limit | this pass | read and document |
| GAP-13 | The router's target key depends on the calling shell's locale: UTF-8 keeps letters and digits of any script, the C locale turns every non-ASCII byte into `_`. One non-ASCII workspace name can map to two target directories. ASCII names are unaffected | low | `tests/test_routing.py` against macOS `tr` in both locales | decide whether to pin the locale in the router |
| GAP-14 | The dispatcher's "Protected verification workspace" branch is unreachable: both roots it names are protected, so the earlier boundary check always refuses them | low, informational | `tests/test_dispatch_policy.py` | remove the branch or give the roots a path through |

## 6. Open decisions for the owner

1. Repository visibility. The repo was created private because this document names host paths and component hashes.
2. P3 (a single Rust implementation of the director) was owner-approved on 2026-12-06. The current result is a check-only Rust reference port of admission, dispatch policy, routing and config; it is not deployed and does not replace the installed chain.
3. The Project title and linked repository for the live sync board (`T-07.3.2`, `T-07.3.3`).
4. Playbook section 9 was updated to v1.3 on 2026-12-06 as part of the toolchain re-pin; future pin changes follow the same review-and-backup path.

## 7. Evidence log (this pass)

| What | Command or source | Result |
|---|---|---|
| Admission from the new repo | `<home>/.local/bin/agent-safe --status` in `<workspace>/rust-agentic-GOD` | `PASS: Governed agent admission`, exit 0 |
| Admission from the ancestor | same, in `<workspace>` | `AGENT ADMISSION HOLD: Protected workspace boundary`, exit 1 |
| Live hashes | `shasum -a 256` on four components | see F-08.1 |
| Playbook checksum | `.sha256` vs computed | equal (`<component-hash>`, version 1.3) |
| Latest receipt | `<home>/.local/state/cargo-safe/terminal-<execution-id>.json` | exit 101, reconciled, flags false |
| Monitors | `heartbeat.json`, `observer.json`, `observations.jsonl` | heartbeat `WARNING` (transient), observer `NORMAL`, last observation `NORMAL` |
| Disk | `df -h` | Data <free> GiB free, Build <free> GiB free |
| Interlocks | `ls` on the two marker files | both absent |
| Sync tests | `python3 -B -m unittest` | 65 of 65 and 45 of 45 |
| Sync verify | `sync_github.py verify` on project <project number> | PASS, 12 of 12 |

Reference implementation pass (branch `feat/reference-implementations`, details in `docs/ANALYSIS_INSTALLED_SCRIPTS.md`):

| What | Command or source | Result |
|---|---|---|
| Unit tests | `python3 -B -m unittest discover -s tests` | 104 tests, 1 skipped (live), 0 failed |
| Live differential | `GOD_LIVE=1`, port versus the real `agent-safe --status` | both PASS |
| Mutation check | five breaks on a scratch copy | all caught |
| Dispatcher candidate versus live | `diff` | one line, the supervisor pin |

No Cargo build or test was run in the original Python port pass. The Rust reference pass below is separate.

Rust reference pass (branch `feat/rust-port`, 2026-12-06):

| What | Command or source | Result |
|---|---|---|
| Toolchain review | Homebrew Rust 1.100.1 official bottle; Cargo/rustc hashes recorded | accepted, point release fixes an Iterator regression |
| Toolchain re-pin | dispatcher, supervisor and launcher pins advanced | `agent-safe cargo --version` → `cargo 1.100.1` |
| Admission | `agent-safe --status` after re-pin | PASS, exit 0 |
| Rust unit tests | `agent-safe cargo test --offline --locked` | 49 tests, 0 failed; execution `<execution-id>` |
| Rust build | `agent-safe cargo build --offline --locked` | exit 0; execution `<execution-id>` |
| Live differential | `god-governance --status` vs `agent-safe --status` | both PASS, exit 0 |
| Python suite | `python3 -B -m unittest discover -s tests` | 104 tests, 1 skipped, 0 failed |
