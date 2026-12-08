# Provenance — vendored OpenChamber reference snapshot

- **Source (fork):** https://github.com/pratik-saptarshi/openchamber
- **Upstream:** https://github.com/openchamber/openchamber
- **Pinned commit:** `1c088021165e025bddc9ba6fee9aa19de67127da` ("release v2.8.1")
- **Snapshot date:** 2026-11-28 (re-vendor; first snapshot 2026-11-19 at the v2.7.3 pin `cf18602cc77146f35e26e103dbee1ab8e218b663`)
- **License:** MIT (copyright 2025 Bohdan Triapitsyn). `LICENSE` is preserved verbatim in this tree. The license was read from the tree itself, not from the GitHub API.
- **Excluded from the vendor:** `.git` (history — the snapshot was produced with `git archive`). Nothing else: at this pin the tree is preserved complete, including its media and bundled assets (Electron icon catalogs, documentation images, the ghostty font and wasm under `packages/ui/src/lib/ghostty/`). The one exclusion carried at the previous pin is moot here — see the push-protection record below. The source tree contains 24 symlinks, all under `.claude/skills/` and all pointing at `../../.agents/skills/` inside the tree; they are preserved as symlinks, and — following the `reference/esf` precedent — symlinks are not listed in the sha256 manifest, which covers the tree's 10,411 regular files plus this file (CI additionally verifies that every symlink in the tree resolves).
- **Purpose:** reference snapshot of OpenChamber 2.8.1 (version per its root `package.json`) — a multi-surface workspace (desktop / web-PWA / VS Code / mobile) layered over OpenCode: it spawns or attaches to an `opencode serve` instance and reverse-proxies its HTTP/SSE API to the UI. Studied and built from, not executed from here: nothing in this snapshot is installed, linked, or run. The live trial in this environment runs the published npm package (`@openchamber/web@2.8.1`) in external-attach mode against the OpenCode background service, paired with OpenCode v2.4.2 — see the OpenChamber section of `docs/runbook.md` — never from `reference/`, the same treatment as the other vendored trees.

## Updating this snapshot

This tree changes only by re-vendoring: replace it wholesale with a new pinned upstream snapshot and regenerate `.github/vendor-openchamber.sha256` in the same change. Code or dependency edits made in place — including dependency-update PRs against this tree — are closed, not merged: a merged bump would leave the tree matching no upstream commit and falsify the provenance pinned above.

Branch note: the fork's default branch is `main`, the same as upstream's. The fork was created on 2026-11-19 as a pristine mirror and carries no local changes. On 2026-11-28 the fork's `main` was fast-forwarded to upstream `main` (`c3032207bd4c0582c39a42e066844a31bd76cdc5`); the pin above is upstream's own v2.8.1 release commit and is an ancestor of the fork's `main`.

## Secret-scan annotation (2026-11-28)

A supplementary credential-pattern grep (GitHub/AWS token shapes, private-key headers, `sk-` keys) over the full pinned tree found hits in 3 files, all upstream-authored test/fixture material preserved byte-exact as part of the faithful snapshot: `packages/web/server/lib/git/credential-resolver.test.js`, `packages/web/server/lib/github/media.test.js`, and an embedded key-shaped block in `packages/web/server/lib/spaces/places/escape-suite.ts`. No credential material is introduced by this vendoring, which was produced mechanically with `git archive`. If the repo CI security scan (gitleaks) flags fixture files in this tree, the remedy is an allowlist entry for the flagged path — the treatment the previous pin's fixtures received — not an edit to the tree.

**Gitleaks outcome at this pin (2026-11-28, this re-vendor's CI):** the scan flagged exactly one finding — `packages/web/server/lib/openchamber-control/secret-run.test.js:218`, the literal fixture string `tok-unsaved-1` in a test asserting the token never reaches the logs. Verified by hand as a non-credential and allowlisted in the repo's `.gitleaks.toml` in the same change; the tree itself is untouched.

**Gitleaks outcome at the previous pin (2026-11-20, PR #181 CI):** the scan flagged 20 findings in 13 files, each verified by hand as a non-credential (synthetic test fixtures, a CocoaPods spec checksum, a UI-password character set, upstream's shipped Firebase client config, and a public OAuth client **ID** mislabeled by a rule). All 13 paths were allowlisted in the repo's `.gitleaks.toml`; the tree itself was untouched.

**Push-protection record (2026-11-19) — exclusion moot at this pin:** at the v2.7.3 pin, `packages/web/server/lib/quota/providers/google/oauth.ts` carried upstream's built-in Google OAuth client ID and client secret values, GitHub Push Protection rejected the first push (GH013), and the repository owner directed that the file be **excluded** from the snapshot rather than edited. At the v2.8.1 pin upstream has removed that file — the whole `packages/web/server/lib/quota/providers/google/` directory is absent and a tree-wide search finds zero `GOCSPX` occurrences — so no exclusion is needed and none is applied. Should a future pin reintroduce credential values in shipped source, the same owner-directed exclusion treatment applies: exclude and declare it here, never edit the tree.

<!-- vendor-freshness: {"branch": "main", "decision_date": "2026-11-28", "parent": "openchamber/openchamber", "parent_branch": "main", "pin": "1c088021165e025bddc9ba6fee9aa19de67127da", "policy": "keep", "repo": "pratik-saptarshi/openchamber", "review_due": "2026-12-28", "tree": "openchamber"} -->

## Freshness

This file is the single source of truth for this tree's pin. The one-line `vendor-freshness` block above is machine-readable and is parsed by `scripts/vendor_graph.py` and `scripts/vendor_freshness.py`. Every re-vendor updates the block's `pin` in the same PR.
