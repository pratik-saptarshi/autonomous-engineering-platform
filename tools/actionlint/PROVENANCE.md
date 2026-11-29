# Provenance — vendored actionlint tool

- **Upstream:** <https://github.com/rhysd/actionlint>
- **Release:** `v1.7.12` (published 2026-03-30T17:49:21Z)
- **License:** MIT (Copyright (c) 2021 rhysd). `LICENSE` is preserved verbatim from the tag.
- **Purpose:** local, deterministic lint of GitHub Actions workflow files. AEP uses the pinned upstream binaries rather than a floating `reviewdog/action-actionlint` tag or an `npx`-installed tool, so the local pre-push gate and CI run the exact same linter version.
- **Excluded from the vendor:** source tree, docs, tests, and every release artifact except the two binaries this host/CI need (`darwin_arm64` for macOS developers, `linux_amd64` for GitHub Actions) plus `LICENSE.txt` and this provenance file.

## Release verification

Release tarball SHA-256 values were read from `actionlint_1.7.12_checksums.txt` and the downloads verified before extraction:

| Artifact | Tarball SHA-256 | Extracted binary SHA-256 |
| --- | --- | --- |
| `actionlint_1.7.12_darwin_arm64.tar.gz` | `aba9ced2dee8d27fecca3dc7feb1a7f9a52caefa1eb46f3271ea66b6e0e6953f` | `8db11704dc296f096216db4db65d86cd7f0ebfdf4c38453a1da276b137b88388` |
| `actionlint_1.7.12_linux_amd64.tar.gz` | `8aca8db96f1b94770f1b0d72b6dddcb1ebb8123cb3712530b08cc387b349a3d8` | `c872d6db8c6bf83a8eaa704fc93999f027d55dffbc63b8a6abdccb47df5f4cd4` |

The extracted binary checksums are recorded in `.github/actionlint-binaries.sha256` and re-verified by `scripts/actionlint.sh` on every invocation. A missing or altered binary is a hard failure — the wrapper never falls back to a tool on `PATH`.

## Failure posture (learning from recent AEP runs)

When the wrapper cannot prove that the linter is the pinned one — unsupported platform, missing manifest entry, missing binary, or checksum mismatch — it refuses rather than guessing. This follows the same reasoning as the profile-scan remediation in PR #224: a scan that cannot prove an outcome must keep the reachable case (or fail closed), never silently declare the safe result. A green local run therefore means "the pinned binary verified and all workflows linted", not merely "some actionlint exited zero".

## Updating

1. Fetch the release checksums and both tarballs; verify tarball hashes against the release file.
2. Extract `actionlint`, replace both binaries, update this provenance table and the manifest from the repository root.
3. Run `scripts/actionlint.sh --self-test` and `scripts/actionlint.sh`, then commit the binaries, manifest and provenance together.
Never edit the binaries or manifest in place without a matching release: the wrapper's checksum check is the only thing tying the local gate to a known upstream build.
