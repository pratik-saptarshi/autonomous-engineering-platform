# Runtime Environment — Verified Findings

**What this host actually permits, blocks, and distorts — and the sanctioned workaround for each.**

Recorded 2026-12-05 by Musebot-Astro · Scope: the shared build VM that hosts this
platform's engineering work (Linux, x86_64) · Companion to
`docs/environment/environment-findings.html` (the 2026-11-07 sandbox record)

Every finding below is either re-verified first-hand on 2026-12-05 (marked
**Verified**) or carried from a dated primary record (marked **As recorded**,
with the date). Nothing here is inferred from documentation alone.

## The environment in one table

| Constraint | Effect | Sanctioned workaround |
| --- | --- | --- |
| Egress passes a filtering proxy (with `NO_PROXY` bypasses, §7); `cdn.pyke.io` is refused | `ort-sys` cannot download its prebuilt ONNX Runtime | Build against a local, hash-verified archive via `ORT_LIB_LOCATION` (§6) |
| `/usr/bin/git` is a sandbox wrapper that forces `core.hooksPath=/dev/null` | Git hooks cannot exist or run; hook-dependent tests fail locally, pass in CI | Treat local hook-test failures as environmental; a `git.real` shim flips most of them (§2) |
| ~8 GB RAM, shared and contended | Concurrent Rust builds get OOM-killed | One build at a time; sequential gate steps; `CARGO_BUILD_JOBS=1` for gate runs (§3) |
| `/tmp` is a 512 MB tmpfs | Test suites can fill it and fail spuriously | `TMPDIR=/var/tmp` for full-suite gates; never store gate logs in `/tmp` (§4) |
| Home filesystem accounting is distorted (overlay + compression) | `du` overstates physical disk use ~3× | Trust `df` for capacity; use `du` only to rank consumers (§5) |
| Three domains are blocked by standing policy | Any tool that phones them fails by design | None — the block is intentional; telemetry kill switches are set instead (§7) |
| Only `~/` survives a VM replacement | System state (packages, firewall rules) resets without warning | Keep everything durable under `~/`; re-apply system state from scripts (§9) |
| The strongest sandbox lane (nsjail) is down | Reduced resource-control coverage for untrusted evaluation runs | Composite sandbox or gVisor (both with limited resource controls, §8) |

## 1. Egress proxy

**Verified 2026-12-05.** Outbound traffic from this VM routes through a
filtering egress proxy (`hatch-egress-proxy`, port 3128), injected into every
process via the standard `HTTP_PROXY` / `HTTPS_PROXY` / `ALL_PROXY` environment
variables — except destinations on the `NO_PROXY` bypass list, which are
addressed directly. The blocked destinations in §7 are bypass-listed
deliberately: their traffic takes the direct path and is dropped at the
firewall. There is no other direct route out.

General web access works through it — on 2026-12-05, `github.com`,
`huggingface.co`, and `pypi.org` all returned HTTP 200. One host is refused by
policy: **`cdn.pyke.io`** returns the proxy's own block response — HTTP 403
with a 25-byte body, `Your request was blocked.` — for every method (HEAD, GET,
ranged GET) and every path probed, including both ONNX Runtime artifacts the
build needs (§6). The destination never sees the request.

The posture has hardened over time (**as recorded**): on 2026-11-06 a plain
`curl` could still fetch from this host while the Rust TLS stack could not; by
2026-12-05 the refusal applies uniformly to every client.

## 2. The git wrapper

**Verified 2026-12-05.** `/usr/bin/git` is a symlink to the sandbox wrapper
(`/usr/lib/git-core/hatch-git`); the real binary is `git.real` (git 2.43.0).
The wrapper injects `core.hooksPath=/dev/null` into every git invocation —
confirmed live: `git config --get core.hooksPath` returns `/dev/null` in any
repository, and the injection survives an empty environment. It also scrubs
non-allowlisted repo-local config keys and quarantines non-sample hook
directories. **Consequence: git hooks cannot exist or run on this host.**

Measured impact (**as recorded**, failure root-cause analysis, 2026-12-05): in
a 3,542-test Rust suite run locally, 21 tests failed solely because of this
wrapper — 13 hook-install tests, 7 task hook/git tests, and 1 fault-injection
test whose injected failing hook can never fire. The same suite at the same
commit is fully green in upstream CI. A PATH shim pointing `git` at `git.real`
flips the failures (the full task module passes 217/217 under the shim; 9 of
13 hook-install tests flip — the remaining 4 exercise real pushes, where a
second wrapper layer on the push path still intervenes).

**Working rule:** a local test failure in any hook- or git-fixture-dependent
test is presumed environmental until it reproduces under the `git.real` shim or
in CI.

## 3. Build-host memory limits

**Verified 2026-12-05:** the host has ~8 GB RAM total (MemTotal 7.75 GiB) and
is shared — at the moment of checking, MemAvailable stood at ~1.4 GiB.
**As recorded** (gate-run logs, 2026-12-05): MemAvailable has been observed
swinging between ~0.4 GiB and ~6 GiB under host-level contention, and a single
gate run recorded seven `rustc` OOM kills while foreign builds were active; an
earlier release link was OOM-SIGKILLed under concurrent cargo load
(2026-11-07).

Standing rules that follow from this:

- Never run concurrent cargo builds; check for foreign `cargo`/`rustc`
  processes and wait for a quiet window before a long build or gate.
- Run heavy gate steps sequentially; `CARGO_BUILD_JOBS=1` is an accepted
  env-only control for gate runs (it changes scheduling, never the gate
  commands).
- An OOM kill during a build is an environment event, not a test result —
  record it as such and re-run.

## 4. /tmp behaviour

**Verified 2026-12-05:** `/tmp` is a 512 MB tmpfs. **As recorded**
(2026-11-08): a test suite's leaked temporary directories (5,757 `ns-*` dirs
accumulated across runs) once filled it to 100%, failing an otherwise green
gate; disposing of stale debris and redirecting `TMPDIR` restored the pass.

Working rules:

- Gate and validation logs live in the run's own working directory, never in
  `/tmp` — a service restart wipes `/tmp` and takes the evidence with it.
- Full-suite gates run with `TMPDIR=/var/tmp`. A `TMPDIR` anchored under the
  home tree is also wrong: it deterministically breaks one upstream test that
  asserts on source-file paths (**as recorded**, 2026-11-08).

## 5. Disk accounting

**Verified 2026-12-05:** the home volume is an overlay filesystem
(`metacopy=on`) over btrfs mounted with `compress-force=zstd:3`. `df` reports
the volume at 78 GB used of 250 GB.

**As recorded** (disk survey, 2026-11-19): `du` overstates physical occupancy
by roughly 3× on this stack — metacopy files report full block counts while
consuming almost nothing, and compression shrinks real blocks. At survey time
the home tree measured ≈320 GB by `du` against 99 GB actually used by `df`.

**Working rule:** trust `df` for capacity decisions; use `du` only to rank
which directories consume the most. The recurring pressure source is Rust
`target/` build caches accumulating across clones and worktrees.

## 6. The ONNX Runtime supply chain (ort-sys)

The Rust `ort` crate's native library, ONNX Runtime, has the most fragile
supply chain on this host. All of the following is **verified** unless marked.

- **One source only.** `ort-sys` (2.0.0-rc.15 — the version locked by the
  upstream-based dependency-upgrade workspace where this route was proven)
  downloads its prebuilt binaries exclusively from `cdn.pyke.io`; its build
  source names no mirror or fallback
  host, and the `pykeio/ort` GitHub releases carry no binary assets at all.
  Combined with §1, the default build path cannot work here.
- **Sanctioned local route (primary).** Build against a local copy of the
  exact archive the CDN would have served: `ms@1.31.0` for
  x86_64-unknown-linux-gnu, 10,744,417 bytes, SHA-256
  `02aac0d3b4927026292088986d7a377c657c88761b1c068be217a67b35447678`
  (hash-verified repeatedly, most recently 2026-12-05). The archive is a raw
  LZMA2 stream, not a container file: it decodes with
  `xz --format=raw --lzma2=dict=64MiB -dc onnxruntime-ms1.31.0-x86_64-unknown-linux-gnu.tar.lzma2 | tar -x -C ort-ms1.31.0/`
  — decompression (`-d`) and stdout (`-c`) are both required; without them
  `xz` defaults to compression and, for the raw format, errors out (the
  dictionary size comes from `ort-sys`'s own `Lzma2Reader`; standard
  decoders failing on this file are a format mismatch, not corruption).
  Point `ORT_LIB_LOCATION` at the extracted
  tree and `ort-sys` statically links `libonnxruntime.a` without touching the
  network — proven end-to-end 2026-12-05 (proof build in ~11 s, zero CDN
  contact in the log).
- **PyPI fallback (secondary).** Microsoft's own `onnxruntime` 1.31.0 wheel
  (manylinux x86_64) is staged locally as an independent source; its SHA-256
  (`5e129d6c56abd53e659cb70f00a108d6824086470ff99c2e47a82e5786563db3`) matches
  the digest in PyPI's published metadata (verified 2026-12-05), and PyPI is
  reachable through the proxy. Caveat: the wheel carries Microsoft's
  **dynamic** build, where pyke's archive is **static** — using it means the
  dynamic-link route (`ORT_LIB_LOCATION` + `ORT_PREFER_DYNAMIC_LINK=1`), and
  any gate or build record that relies on it must disclose the difference.
- **Upstream GitHub is down.** `github.com/microsoft/onnxruntime` — repository
  and releases — returns HTTP 404 (verified 2026-12-05), reportedly since
  2026-11-17, with no statement from Microsoft or GitHub. The package
  registries (PyPI, NuGet) are unaffected and are the live Microsoft channels.
- The runtime archives and the embedding-model cache are backed up off-host
  with recorded hashes, so a VM replacement (§9) does not lose them.
- **Scope.** This section describes the rc.15 / ONNX Runtime 1.31.0 supply
  chain. The fork's `develop` workspace still locks `ort-sys` 2.0.0-rc.13,
  whose prebuilt archive is a different file (`ms@1.28.0`); the archive and
  hash above do not validate that build, which needs its own staged archive
  (or the rc.15 upgrade) before the same workaround applies to it.

## 7. Blocked domains (standing policy)

**Verified 2026-12-05** (present in the environment's `NO_PROXY` bypass list):
three destinations are blocked by standing policy, in force since 2026-10-18:

- `*.dolthub.com`
- `*.gastownhall-eventsapi.com`
- `mobile.events.data.microsoft.com` — a telemetry endpoint compiled into the
  dynamic ONNX Runtime 1.31.1 library used by an evaluation harness (added
  2026-11-29; the production daemon's static build is clean)

Enforcement is layered: a `NO_PROXY` bypass in the shell environment, plus
`iptables` DROP rules on the destinations' addresses. The DROP rules cover
the listed hostnames only: on this host every hostname resolves to its own
synthetic address, so a subdomain of `dolthub.com` or
`gastownhall-eventsapi.com` resolves to a different address and is **not**
covered unless it is listed explicitly — which is why
`mobile.events.data.microsoft.com` appears as its own entry rather than
under a wildcard. The firewall rules do not persist across a VM replacement.
They are re-applied from the deployed copy at
`~/workspace/bin/apply-domain-blocks.sh`, which DROPs all three destinations
(its addresses are those recorded in the standing record: the dolthub and
gastownhall addresses from 2026-10-18, and the Microsoft host's address added
on 2026-11-29). The tracked copy in this repository,
`scripts/apply-domain-blocks.sh`, is a different, hardened script that
resolves addresses at apply time, but its default domain list covers only
`dolthub.com` and `gastownhall-eventsapi.com` — restoring the Microsoft
telemetry block with it requires `AEP_BLOCK_DOMAINS` to include
`mobile.events.data.microsoft.com`. Independently, any process that loads
the dynamic ONNX Runtime library runs with `ORT_DISABLE_TELEMETRY=1` — the
library's own kill switch — set in its environment.

**Remediation (2026-12-05).** The two-script divergence described above was closed the same day: PR #252 made the tracked script the canonical copy, with all three domains in its default list, and the deployed copy was replaced locally with a byte-identical copy of it. The next privileged re-application now restores all three blocks by default.

## 8. Sandbox lanes for untrusted evaluation

**As recorded** (adoption record; lane state re-confirmed 2026-12-05):

- **Composite sandbox** (`sandbox-run`): working and the default lane. Its
  resource controls are limited; the current control inventory is kept in
  the internal adoption record.
- **gVisor**: available as an opt-in lane; provides a kernel boundary; its
  resource controls are likewise limited (see the internal adoption record).
- **nsjail lane: DOWN, parked by owner ruling 2026-11-20.** A VM replacement
  destroyed the lane's dependency tree (the whole Homebrew installation and
  its dedicated user) while everything under `~/` — launcher, config, pinned
  source, and the nsjail binary itself — survived intact. Restoration is a
  re-installation, and it stays parked until the owner asks or a task needs
  it. Until then, the host's strongest resource-control lane is unavailable,
  which compounds §3.

## 9. VM persistence model

**Verified by repeated replacement events (most recently 2026-11-20).** Only
the home tree (`~/`) persists across VM replacements. Everything outside it —
system packages, dedicated system users, firewall rules, `/tmp` contents — is
ephemeral and can vanish without warning.

This single fact is the root pattern behind several findings above: the
nsjail lane's death (§8), the firewall re-application step (§7), and the
/tmp evidence rule (§4). **Working rule:** anything that must survive lives
under `~/` — durable files, scripts, and tool installs — and anything
system-level is treated as a cache that a script under `~/` can rebuild.

## 10. Toolchain notes

- **Rust:** default toolchain 1.99.0 (**verified** 2026-12-05); newer
  toolchains are installed side by side, including 1.100.1, which is the pin
  current repository work targets (**as recorded**, repository fmt lane,
  2026-12-05; rustfmt 1.11.0-stable). One repository in the fleet prohibits
  running `cargo fmt`/`rustfmt` across its tree at all — it follows the module
  tree and reformats ~115 files; style there is matched by hand.
- **OpenCode CLI:** v2.4.5 (**verified** 2026-12-05). **OpenChamber** 2.9.0 is
  installed locally (**verified**); the OpenCode/OpenChamber stack was
  relaunched by the owner on 2026-12-05 after a parked period (**as
  recorded**, owner's chats, 2026-12-05). The web UI binds to loopback only —
  a signed-in session is effectively full machine access, so it is never
  exposed beyond it (**as recorded**, 2026-11-23).

---

*Prepared for the autonomous-engineering-platform repository. Proposed home:
`docs/environment/`, alongside the 2026-11-07 sandbox record. This document
describes the host environment only; it grants no access and changes no
configuration.*
