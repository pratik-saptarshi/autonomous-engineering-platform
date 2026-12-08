# Installed automation: analysis and adaptation

Baseline: 2026-12-05 (host clock). Branch: `feat/reference-implementations`.

The scripts under `~/.local/bin`, `/Volumes/Build/rust/tools` and `~/.local/state/cargo-watchdog` are the only enforcement path on this host, and their hashes are pinned. Nothing in the reference ports replaces, edits or deploys them. The separate 2026-12-06 owner-approved toolchain re-pin updated only the Cargo/rustc identity pins in the dispatcher, supervisor and launcher, plus playbook v1.3; that change is recorded in section 5 and the evidence log. This document records what was found, what was adapted into this repo, and exactly how the adapted code differs.

## 1. What was adapted, and what the adaptation is

`god_governance/` is a **check-only reference implementation** of three of the installed components:

| Module | Ports | From |
|---|---|---|
| `config.py` | host layout, thresholds, pins as data | constants hard-coded across the scripts |
| `admission.py` | preflight, environment rules, admission event | `~/.local/bin/agent-safe` |
| `dispatch_policy.py` | argument, environment, routing and category policy | `cargo-dispatcher-v2` |
| `routing.py` | target key, category fallback, mode and cache environment | `~/.local/bin/cargo-safe` (router) |

Properties that hold for all of it:

- **Check-only.** It never execs a command, never writes, never creates a directory. `python3 -m god_governance.admission` accepts only `--status`. The Rust binary does the same. Neither can start an agent, so neither is a second launcher or a bypass of the pinned one.
- **Behavior-preserving.** Same checks, same order, same messages. Every difference is listed in section 4.
- **Injectable.** Paths, pins and host reads (boot identity, `launchctl`, clock, disk, cwd) are data or probes, so negative paths run against a temp-dir fixture instead of real host files (plan `GAP-08`).
- **Pins stay out of git.** Real pins belong in `config/host.local.json` (ignored). The committed example holds placeholders and is refused at load time.

## 2. Inventory and decisions

| Script | Where | Size | State | Decision |
|---|---|---:|---|---|
| `agent-safe` | `~/.local/bin` | 281 lines | live launcher | **Adapted** (`admission.py`) |
| Dispatcher v2 | `/Volumes/Build/rust/tools/cargo-dispatcher-v2/cargo` | 505 lines | live, 2.0.0-candidate | **Adapted** (policy only: `dispatch_policy.py`) |
| `cargo-safe` router | `~/.local/bin/cargo-safe` | 165 lines, Bash | live | **Adapted** (routing decisions only: `routing.py`) |
| Supervisor v3.4.1 | `/Volumes/Build/rust/tools/cargo-supervisor-v3.4.1-runtime-candidate` | 1,491 lines | live | **Deferred.** Too large for this pass; `RuntimeExecution` is unread (`GAP-12`) |
| Watchdog v1.1.1, v1, service runner, two launchd plists | `~/.local/state/cargo-watchdog`, `~/Library/LaunchAgents` | ~17 KB + 6 KB | live monitoring | **Deferred.** Needs its own port and a fixture clock |
| `cargo-dispatcher-v2-candidate.py` | `~/Git-SCM` | 505 lines | superseded copy | **Not adapted.** Differs from live by one line (finding F1) |
| `cargo-safe`, `-v3`, `-v3.1`, `-v3.2` | `~/.local/bin` | 165, 317, 317, 155 lines | legacy supervisors | **Reference only.** v3.2 is the origin of the cache logic now in v3.4.1 |
| Supervisor v3.3 and v3.4-* candidates | `/Volumes/Build/rust/tools` | 13–39 KB | historical | **Not adapted** |
| `rust-storage-status` | `~/.local/bin` | 36 lines, Bash | read-only diagnostic | **Not adapted.** Nothing to parameterize; the runbook already documents it |
| `reclaim-artifacts-v1.py` | `/Volumes/Build/rust/tools` | 20 KB | cleanup tool | **Excluded on purpose.** It calls `shutil.rmtree` behind `--apply`. Vendoring a deleter into a repo is not an adaptation the playbook would authorize |
| `install-`, `test-`, `benchmark-cargo-safe-v3.2.*`, bundle zip | `~/Git-SCM` | 14, 43, 30 lines | v3.2 install set | **Not adapted.** The installer writes to `~/.local/bin`; superseded |
| `muse`, `uv`, `uvx`, `claude`, `codex`, `hc`, `herdr-*` | `~/.local/bin` | various | unrelated tools | **Out of scope** |

## 3. Findings

Each was established by reading source and then checking against live behaviour or a recorded receipt.

**F1. The dispatcher change on Dec 5 was one line.** `~/Git-SCM/cargo-dispatcher-v2-candidate.py` hashes to the playbook's old dispatcher pin (`b44e28b6…`). A diff against the live dispatcher shows a single changed line, the supervisor pin (`6e0d2af4…` to `45c013242…`). That explained the playbook section 9 drift; the 2026-12-06 toolchain re-pin advanced the whole chain and updated the table (plan `GAP-01`, resolved).

**F2. Target directory names end in an underscore.** `basename` prints a newline and `tr -c` translates it, so `merge-pr-455` becomes `merge-pr-455_`. A recorded receipt confirms it: `targets/agents/merge-pr-455_-24880ea22ee28c1e`. `routing.py` reproduces that name exactly.

**F3. The router's target key depends on the shell's locale** (new, `GAP-13`). In UTF-8 locales, letters and decimal digits of any script are kept and every other character becomes one `_`. In the C locale, every non-ASCII byte becomes `_`. A workspace named `café` therefore maps to different targets in different sessions. ASCII names, which cover every workspace on this host today, are unaffected. The UTF-8 behaviour is specific to the macOS (BSD) `tr` the router runs on; GNU `tr` is byte-oriented, so the UTF-8 comparison test runs on macOS only and the Linux CI skips it. Both modes were checked against macOS `tr` on 16 non-ASCII samples, including characters where Python's `isalnum()` disagrees with the shell (`²`, `Ⅻ`, `①`).

**F4. A branch in the dispatcher can never run.** `classify()` rejects `~/Build/kani-rerun` and `~/Build/ns-panel` with "Protected verification workspace", but both are protected roots, so the earlier `check_boundary` always refuses them first. A test pins that behaviour (new, `GAP-14`).

**F5. The router's own category rule is shadowed.** For `~/Build/*` the dispatcher says `agents` and the router's fallback says `main`; for `ns-wt/verify-*` and `kani-*` the router says `verification` and the dispatcher refuses. The dispatcher always exports the category, so the router's rule never decides it on the governed path (refines `GAP-04`).

**F6. The launcher and dispatcher disagree on variable names.** The launcher blocks `CARGO_POLICY_ACTIVE`; the dispatcher's marker is `CARGO_POLICY_DISPATCH_ACTIVE`. The launcher also omits `CARGO` from its list. The dispatcher still refuses both later, so nothing slips through, but the defence in depth has a gap (`GAP-03`). A test pins the current behaviour so a future change is deliberate.

**F7. Pins are duplicated as literals in at least six places:** the playbook, the launcher, the dispatcher, the service runner, the watchdog and the supervisor's fingerprint check. `config.py` is a start at one source; the installed scripts still carry their own copies (`GAP-02`).

**F8. Hard-coded identity and paths.** The launcher and dispatcher assert `HOME == /Users/neo`. The Cargo location, volume UUID and sccache port are literals. That is why tests could not run against fixtures before.

## 4. Deliberate differences from the installed code

| Where | Installed | Adapted | Why |
|---|---|---|---|
| `admission` monitor record missing a field, bad timestamp | uncaught `KeyError`/`ValueError`, message is the raw exception text, exit 1 | `Monitoring unhealthy: <path>` | same decision, readable message (plan `T-01.2.2`) |
| `admission` record unreadable, symlinked, or invalid JSON | raw `OSError`/`JSONDecodeError` text, exit 1 | `Monitoring record unreadable: …` / `…is not valid JSON` | same |
| `admission` command argument | `execve`s the requested program | only `--status`; anything else prints usage and exits 2 | must not be usable as a launcher |
| `admission` exception type | `RuntimeError` | `AdmissionHold` | testable; the CLI keeps the `AGENT ADMISSION HOLD:` prefix |
| `admission` home check | fixed `/Users/neo` | `expected_home` in config, optional | fixtures need another home |
| `dispatch_policy` | one `main()` mixing host checks and decisions | `decide()` returns a decision; host checks omitted | pure and testable; the host checks stay in the installed script |
| `routing` | exports variables, creates the target, execs Cargo | returns values only | check-only |
| `routing` locale | whatever `tr` does in the caller's locale | explicit `utf8` argument, default UTF-8 | F3 |

### 4.1 Rust reference port

`src/` is a std-only port of the four Python modules. It has no third-party
dependencies and builds with `--offline --locked`.

| Area | Difference from the Python port | Why |
|---|---|---|
| SHA-256 | implemented in `src/sha256.rs` | no crates; needed for pin and workspace hashes |
| JSON | small reader in `src/json.rs` | monitor records and pin files are the only JSON inputs |
| Unicode | generated tables for Python `isalpha`/`isdecimal` | preserves the router's exact character class, including non-decimal numeric characters |
| Admission probes | `Probes` trait; live implementation uses `geteuid`/`getuid`, `sysctl`, `launchctl`, `df` | test seams without editing host files |
| CLI | `god-governance --status` only | check-only; it never launches the requested command |
| Toolchain | built with Homebrew Cargo/rustc 1.100.1 through the re-pinned chain | owner-approved toolchain review on 2026-12-06 |

The Rust binary is a reference implementation, not a deployed replacement. It
does not write receipts, create leases, or sit on the production path.

Nothing in the Python or Rust reference ports edits the installed scripts. The separate owner-approved toolchain re-pin on 2026-12-06 did update the dispatcher, supervisor and launcher pins, as recorded in playbook v1.3 and the evidence log.

## 5. Verification

| Check | Result |
|---|---|
| Full suite | 104 tests, 1 skipped (live), 0 failed |
| Config | 7 tests |
| Admission | 41 tests: pins (tampered, symlinked, missing), interlocks, WARNING and stale records with the 90 s, 120 s and −5 s boundaries, record ownership, mode, hard-link, size and symlink checks, service registration, approved and protected roots, 40 and 20 GiB boundaries, blocked environment rules |
| Dispatch policy | 27 tests |
| Routing | 16 tests, including the router's own shell expressions run verbatim for about 35 names in two locales |
| Receipt vector | `ns-wt/merge-pr-455` produces the exact target in a recorded terminal receipt |
| Mutation check | five deliberate breaks of a scratch copy (job ceiling, toolchain selector, heartbeat age, symlink check, protected-root direction) each failed a test; the working copy was never mutated |
| Live differential | `GOD_LIVE=1`: the port and the installed `agent-safe --status` both pass on this host |
| Rust unit suite | `agent-safe cargo test --offline --locked` | 49 tests, 0 failed |
| Rust live differential | built binary `god-governance --status` versus `agent-safe --status` | both PASS, exit 0 |
| Toolchain re-pin | Homebrew Rust 1.100.0 → 1.100.1; dispatcher, supervisor and launcher pins updated | `agent-safe cargo --version` reports 1.100.1; admission PASS |

Limits to know about:

- The live differential compares the **pass** path only. Forcing a live HOLD would mean altering the host, which the playbook forbids, so the hold paths are covered by fixtures, not by the real launcher.
- The dispatcher port is checked against the dispatcher's source, not against a run of the real dispatcher: the only entry point that exercises its argument rules also reaches the supervisor and Cargo.
- The Rust live differential is also a pass-path comparison. It does not replace the installed launcher, dispatcher, supervisor or router.
- The Python suite is 104 tests, one skipped; the Rust suite is 49 tests. The Rust live differential ran through `agent-safe` and matched the launcher on the pass path.

## 6. How to run

```sh
python3 -B -m unittest discover -s tests            # offline, about 2 seconds
GOD_LIVE=1 python3 -B -m unittest tests.test_admission.LiveDifferential   # compares with the real launcher
python3 -m god_governance.admission --status        # needs config/host.local.json with real pins
```

## 7. Next steps (not done here)

1. Port the supervisor after its `RuntimeExecution` is read in full (`GAP-12`).
2. Port the watchdog and observer with an injectable clock and disk probe.
3. Decide whether the pins should live in one place the installed scripts also read (`GAP-02`); that touches pinned files and needs owner approval.
4. Decide whether the router's locale-dependent key (`GAP-13`) is worth fixing in the installed router. It is harmless for ASCII workspace names.
5. Decide whether the Rust reference port should replace any Python component. It is not deployed; the installed chain remains authoritative.
