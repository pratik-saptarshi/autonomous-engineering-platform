# Provenance — vendored ESF reference snapshot

- **Upstream:** https://github.com/pratik-saptarshi/esf
- **True upstream:** https://github.com/mitkox/esf
- **Pinned commit:** `85a6f67` ("feat(sync): merge upstream master (v1.0.0-rc.1) into develop — staged sync S1–S4 (#29)")
- **Snapshot date:** 2026-11-28
- **License:** MIT (copyright 2026 Owain Lewis; fork by mitkox — see `docs/upstream.md`). `LICENSE` is preserved verbatim in this tree.
- **Excluded from the vendor:** `.git` (history) and `bin/` (local build output).
- **Purpose:** reference implementation for the AEP factory lane — studied and built from, not executed from here.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned upstream snapshot and regenerate `.github/vendor-esf.sha256` in the same change. Code or dependency edits made in place — including dependency-update PRs against this tree — are closed, not merged: a merged bump would leave the tree matching no upstream commit and falsify the provenance pinned above.

Note: `bin/` build output is NOT vendored. The factory binaries were built locally from the previous pin (d41535d) during the install phase (plan Task 2) and live outside the repo at `~/workspace/repos/esf/bin/` — rebuild from the new pin before executing.

## Update history

- 2026-11-28: re-vendored at `85a6f67` (fork develop head: the squash merge of fork PR #29 landing the staged sync branch; its tree `84f8681b` is identical to the sync-branch tip `d0ed49c` the snapshot was taken from). The fork line now carries the full upstream sync over the previous pin (`25e2ef8`): mitkox/esf master at `7d27f84` (v1.0.0-rc.2, including the rc.1 changes) merged in, plus the fork's eleven commits and the fork issue #20 fix at the tip (WrapProvider wired into NewRuntime so ESF_OTEL_FILE telemetry is live). Content delta vs the previous snapshot: 588 files (278 added, 107 modified, 195 deleted, 8 renamed). 620 files in manifest. Secret-scan (gitleaks, repo CI configuration): no leaks; the only credential-pattern fixture remains the allowlisted synthetic one in `internal/factory/redact_test.go`, unchanged.
- 2026-11-23: re-vendored at `25e2ef8`. Five fork commits over the previous pin (`388583d`): fork PR #4 adds the podman container provider with environment-recon selection (new `internal/sandbox/podman/` package, `templates/podman/`, `scripts/podman-e2e.sh`); fork PR #9 adds OpenTelemetry spans at the Provider/Sandbox seam (shared JSONL contract, `internal/sandbox/telemetry.go`); fork PR #12 bumps the compatibility-sensitive Go dependency group (3 updates); fork PR #16 bumps jsdom 30.1.2 → 31.0.0 in `internal/controlplane/web`; fork PR #17 bumps docker/login-action 4.6.0 → 4.8.0. Content delta vs the previous snapshot: 69 files (33 added, 28 modified, 2 deleted, 6 renamed web-dist assets). 537 files in manifest.
- 2026-11-09: re-vendored at `388583d`. One fork commit over the previous pin (`705808f`): fork PR #8 bumps filelock to 4.2.9 via litellm 1.108.3 in `uv.lock` (the targeted filelock fix from the vendored-repo maintenance queue — filelock 3.32.7 carried the high-severity alert chain). Content delta vs the previous snapshot: exactly 1 file (`uv.lock`). 506 files in manifest (unchanged count).
- 2026-10-21: re-vendored at `804fb46` (#43 — qualification-gated Harness2 improvement for OpenCode2 factory runs). 505 files in manifest (was 478). Secret-scan: same single synthetic fixture in `redact_test.go`, no new hits.
- 2026-10-26: re-vendored at `705808f`. Two upstream changes over the previous pin (`3f6430b`): fork PR #5 bumps the controlplane web dependencies (vite 8.3.4 → 8.3.5 in `internal/controlplane/web/package.json`; undici → 8.12.3 in `package-lock.json`), and fork PR #6 bumps certifi in `uv.lock` to 2026.10.23. The `uv.lock` change also repairs a provenance divergence: the previous snapshot carried certifi 2026.10.19 from AEP PR #29's in-place Dependabot merge, which matched no fork commit; the snapshot now carries the fork's 2026.10.23, an upgrade, and the tree once again matches a single upstream commit byte-for-byte. Content delta vs the previous snapshot: exactly 3 files (`internal/controlplane/web/package.json`, `internal/controlplane/web/package-lock.json`, `uv.lock`). 506 files in manifest. Secret-scan (gitleaks, repo CI configuration): no leaks; the only credential-pattern fixtures remain the allowlisted synthetic ones in `internal/factory/redact_test.go` and `internal/factory/evidence_test.go`, both unchanged.

## Secret-scan annotation (2026-10-18)

The credential-pattern grep gate flags exactly one file: `internal/factory/redact_test.go`
(`TestRedactorScrubsPatterns` — a security unit test proving captured agent output is
scrubbed before durable storage). Both hits verified as synthetic fixtures, not real
secrets: a `ghp_` token built from a sequential alphabet+digits string, and the AWS
documentation example key `AKIAIOSFODNN7EXAMPLE`. Each appears as both the `input`
and the `mustNotSee` value of its test case (self-consistent fixture), and the file
carries a `gitleaks:allow -- synthetic redaction fixture` annotation. No other files
in the vendored tree match the credential patterns.

<!-- vendor-freshness: {"branch": "develop", "decision_date": "2026-11-19", "parent": "mitkox/esf", "parent_branch": "master", "pin": "85a6f676513a238bd03ba064bc93cb3189c1dcbb", "policy": "sync-then-repin", "repo": "pratik-saptarshi/esf", "review_due": "2026-12-19", "tree": "esf"} -->

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.

- **Current state:** **sync-then-repin** — re-vendored from the fork sync branch on 2026-11-28; next freshness review 2026-12-19.
- **Owner:** the AEP maintainer (repository owner).
- **SLA:** a weekly non-gating detector opens or updates one tracking issue within 7 days of detected drift; it never auto-syncs or auto-merges.
- **Known out-of-scope drift for this lane:** `harness2` (2 behind upstream), `neurostrata` (170 behind, 604 ahead), and `craft-anything` (decision due) are reported by the detector, not fixed by the 2026-11-19 migration.
