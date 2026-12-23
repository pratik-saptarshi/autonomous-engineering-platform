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
