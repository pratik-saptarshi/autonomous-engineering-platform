# rustc memory guard on macOS

`scripts/rustc-memory-guard.sh` (NeuroStrata) is a `RUSTC_WRAPPER` that limits concurrent rustc memory use with `flock` slots. It fails closed when `flock` is missing, which on macOS is every host.

## What breaks on macOS

- No `flock` binary: `ERROR: flock is required but unavailable; failing closed`.
- With `flock` and bash 5 installed it still stops at `setsid: command not found`, because macOS does not ship `setsid` either.
- On `/bin/bash` 3.2 (the macOS default) it stops earlier at `exec {fd}>`, a syntax bash 3.2 does not support: `exec: {fd}: not found`. A `flock` on `PATH` does not change that.

So installing `flock` alone does not make the guard work on macOS.

## Fix

`rustc-guard-darwin/neurostrata-rustc-memory-guard-darwin.patch` is the unmodified `git format-patch` output of the NeuroStrata change. The Darwin check now runs ahead of the `flock` check, and the script passes straight through to `rustc` there. The patch also adds tests: 14 run, 9 pass, 0 fail, 5 skipped on macOS. The 5 skipped semaphore tests need Linux CI.

Apply it in a NeuroStrata checkout with `git am` or `git apply`.

## Caveat

If the build tool already sets `RUSTC_WRAPPER` to an empty string, that overrides `build.rustc-wrapper` from `.cargo/config.toml` (measured with a throwaway crate: the wrapper ran 4 times with the variable unset and 0 times with it empty). In that case the guard script is not invoked at all.

## Supervisor config approvals (reference)

Reference material for a local cargo supervisor that gates `.cargo/config.toml` files. Everything under `supervisor-scoped-approval/` is sanitized: host paths, workspace names and the fingerprints of the local toolchain are `{{TOKENS}}`. Nothing there is runnable until rendered for a host.

## Why it is needed

A supervisor that rejects any config containing `rustc-wrapper` unless that exact path, content hash and workspace were approved ("Build configuration requires review") blocks governed runs before the guard script is ever reached. The empty `RUSTC_WRAPPER` caveat above applies to the same setup.

## Contents

| Path | What it is |
| --- | --- |
| `supervisor-scoped-approval/step1-guard-semantics/` | Per-entry `semantics` (`lld` default, new `guard`), type-strict comparison, first `guard` approval. 32 regression cases, written first. |
| `supervisor-scoped-approval/step2-pr899-entry/` | One more `guard` entry for a second workspace with the same config bytes. 35 cases; the new-approval cases failed on the old file first. |
| `render.py`, `host.example.json` | Fill the tokens from your own host file to regenerate the working files. |

Each step has `supervisor.diff`, `test_scoped_config.py <supervisor-file>`, `baseline_approvals.json` and `install.py` (stages and tests by default; `--install` backs up and replaces the live chain).

## Rendering

```sh
cp host.example.json my-host.json     # fill in every value
python3 render.py my-host.json /tmp/rendered
```

Tokens: `{{HOME}}`, `{{TOOLS_DIR}}`, `{{PROTECTED_RUST_ROOT}}`, `{{WORK_DIR}}`, `{{WT_FIX}}`, `{{WT_TARGET}}`, `{{WT_TARGET_PARENT}}`, `{{TARGET_NAME}}`, `{{BASELINE_WS_nn}}` (existing approved workspaces) and `{{PIN_nn}}` (sha256 of the local supervisor, dispatcher, launcher and policy file, old and new). The two sha256 values left in the clear are hashes of the public NeuroStrata `.cargo/config.toml`.

## Pin cascade

supervisor hash → dispatcher pin and launcher pin → dispatcher hash → launcher pin → launcher hash → policy document. Never update a pin merely to silence a mismatch.

## Caveats

- Approvals are path-scoped; another workspace with the same config needs its own entry, or a separate decision to approve by content hash.
- The installers are evidence and a template, not portable tools.
