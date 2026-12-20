# Visual evidence, layout recommendations, and preview

Detail for [Delivery contract](delivery-contract.md). Open when running or diagnosing `visual-check`, acting on a layout or sequence-width recommendation, resolving evidence ownership conflicts, or using the live preview.

## Layout recommendations in the compact receipt

A compact `visualReviewRecommendation` retains positive crossover and route-detour metrics from the strict check so the author can apply the review escalation without reading the full receipt. Its `affectedRoutes` identifies crossing pairs and detours (up to eight of each, with a truncation flag); the full strict-check `composition.routeReview` retains all affected relationships. Use these IDs to trace the routes in the captured default viewport. Detours may include `directCorridorBlockers`, identifying nodes between aligned endpoints. These are geometric review clues, not new validation failures or inferred main-path semantics.

For a measured automatic Architecture with a large unused leading area, the compact receipt may include `layoutReviewRecommendation`. Its `composition.leadingSpace` evidence accounts for nodes, boundary titles, routes and labels. Check whether that space is intentional; if not, reposition the connected scene while preserving meaning and user-fixed geometry, then finalize again. This suggestion changes no gate or exit status and requires no screenshot. A fixed canvas or uncertain measurement receives no suggestion.

## Sequence width review

A passing `finalize` may report `layoutReviewRecommendation.action: "inspect-sequence-width"`. Its `evidence` measures the fixed participant columns' unused right-hand space after accounting for message labels, notes and segment titles. This advice adds no warning, failure, screenshot requirement or automatic geometry change.

Sequence canvases with omitted `meta.column_fit` use `spread`, whether or not `meta.viewBox` is supplied. An authored viewBox remains authoritative; infeasible participant capacity fails without silently enlarging it. Explicit `meta.column_fit: "fixed"` preserves historical fixed columns. For a candidate whose fixed-column width suggestion remains, first check whether the fixed geometry is intentional. Only when a change to that geometry is authorized, save the candidate, set only `meta.column_fit` to `"spread"`, and rerun the complete `finalize` once with `--out-dir <folder>/width-review`. Keep participant order, messages and their y positions, labels, notes, sources and canvas dimensions. If that attempt fails, restore the candidate and finalize it with `--out-dir <folder>/width-restore`; report the remaining layout suggestion rather than iterating. Preserve intentional fixed geometry and disclose the suggestion when a change is not authorized. To retain historical fixed coordinates for an older omitted-fit input, set `meta.column_fit: "fixed"` explicitly. This review is about horizontal composition; a passing receipt still does not claim perceptual approval.

## Locale warnings

A passing `validate --json`, `deliver`, or `finalize` receipt may carry `diagnostics[]` entries with `severity: "warning"` for Viewer locale fallbacks (`i18n/*`). They fail no gate. When the artifact should be fully localized, repair the listed keys from their `evidence` and rerun `finalize`.

## What visual-check produces

`visual-check` performs the same automated browser measurements as `browser-check`, captures light/dark screenshots at 1440×900 and 2048×1320, and writes four viewport PNG sidecars, one relative-path HTML contact sheet, and one JSON receipt. `--out-dir <dir>` moves all of these sidecars together. Open the HTML contact sheet in a browser or inspect the viewport PNGs with an image reader. Its receipt reports `visualReview: "pending"` because captures do not themselves make a perceptual judgment. `--summary` returns compact JSON with all diagnostics and absolute paths to the complete receipt, contact sheet, and every screenshot; `--json` retains the full receipt output for existing consumers. Both modes run the same checks and keep the same exit status. If cleanup fails after publication, the summary retains the final failure diagnostics and `publication` recovery details; the linked receipt records the earlier committed evidence.

## Evidence ownership

The receipt, contact sheet, and four PNGs form one owned evidence set. Before capture, `visual-check` freezes every requested directory entry, its canonical write slot and physical parent, and the target's absent/file state, type, device/inode identity, and mode. Hard-linked evidence targets are not safe write targets. All candidate files are created exclusively inside one random, private staging directory beneath the physical evidence directory; the receipt is published last. Each staged candidate must have exactly one hard-link name before publication. The no-clobber publish link temporarily gives the staged and final names a link count of two; unlinking the verified staged name must leave the final entry with a link count of one. An unexpected external hard link fails closed and its alias is never removed.

Chrome inspects one identity- and content-checked copy of the captured artifact in a private local temporary directory, so browser file loading does not depend on UNC or long-path support. The six publication candidates remain on the evidence volume. Both temporary directories are cleaned without recursively deleting unknown contents; retained entries include their recovery locations.

Immediately before committing anything, `visual-check` re-resolves and verifies the complete six-path set. An absent-path claimant, existing-path replacement, symbolic-link or dangling-link retarget, parent-topology change, hard link, or indeterminate identity fails closed with `viewer/evidence-path-conflict`. The claimant and every other final evidence path remain untouched. Cleanup removes only this run's staged or published entries after rechecking their captured identities; a changed or unknown entry is preserved.

An existing visual evidence set is replaceable only when a regular `visual-check` receipt proves ownership of the same artifact and evidence directory, and its exact sidecar manifest matches every existing contact-sheet or PNG byte count and SHA-256 digest. A missing, malformed, unknown, mismatched, or incomplete ownership record never authorizes deletion. Failed and skipped runs retire prior screenshots/contact sheets only as part of the same verified transaction when that ownership proof succeeds; otherwise they preserve all unknown evidence and report `viewer/evidence-path-conflict`.

This rule also applies when Chrome is unavailable or provenance fails before browser inspection: neither path may blindly delete stale-looking evidence. A verified owned set may be recoverably retired before publishing a skipped or failed receipt; unowned evidence remains intact. These outcomes do not invalidate an already successful deterministic delivery and do not turn a perceptual visual review into passed or failed. Retry an environmental failure through the supported command in a browser-capable execution context when practical. Keep the packaged transport unchanged unless the failure reproduces through that seam in a capable environment.

## New candidate at an existing output path

The evidence directory is not an archive of the HTML. Copying the HTML there alone does not rebind receipt paths or provenance. If a historical snapshot is needed, preserve the candidate and artifact separately before overwriting them; do not assume copied receipts validate a relocated artifact.

Keep the requested HTML path stable. Use a new revision directory for each changed candidate, and retain the same directory for retries of unchanged bytes. For a diagram without repository evidence, omit `--repo-root`. Let the commands create their output directory. A prior validation failure that produced no HTML or browser evidence needs no new directory. Never remove unknown evidence to make a retry pass.

## Perceptual review measurement

For the default standalone desktop viewer, measure 1440×900, 1600×1000, 1920×1080, and 2048×1320. Require `document.documentElement.scrollWidth <= window.innerWidth` at every checked size. Prefer `scrollHeight <= window.innerHeight`; accept page-level vertical scrolling only through the Reader-declared readable exception in [Browser evidence and static SVG path checks](delivery-browser-and-static-checks.md). At the largest checked viewport, inspect the rendered composition for a conspicuous empty lower band: the main panel and necessary conclusion cards should use the available height as a balanced whole, not collapse into a shallow strip. For unexpected overflow, repair the authored composition by removing only genuinely redundant content or compacting spacing before shrinking nodes, labels, or the main panel. Do not hide overflow, clip content, introduce an internal diagram scroller, or reduce node/label typography to make the measurement pass. Narrow/mobile containment may retain vertical page scrolling.

## Last-Good Live Preview

For an active desktop authoring loop only:

```bash
node bin/archify.mjs preview <type> <input>.json <output>.html --quality showcase
```

Preview watches one explicit input on loopback, binds each stable digest to a private snapshot, and advances only after the existing verified delivery pipeline passes. Invalid, half-written, deleted, or superseded input leaves the previous verified revision on screen and on disk. Identical bytes do not rebuild or reload.

The preview runtime ships inside the zero-dependency Skill ZIP and must work without `node_modules`.

Never start it by default. Do not use it for CI, unattended agents, remote sharing, or mobile use. `--no-open` is only for a user who will open the printed local URL or for loop testing. Stop it with Ctrl-C before handoff. The first Ctrl-C drains the active delivery without publishing it; a second Ctrl-C forces shutdown of both delivery processes and HTTP connections, including incomplete requests. Shutdown preserves the last verified artifact and removes only staging files whose ownership can be verified. If delivery is interrupted before its receipt reaches Preview, unconfirmed files and recovery material may remain in the private staging directory; shutdown does not recursively delete unknown contents. Server state, port, source path, diagnostics, error text, and reload tokens must never enter the generated artifact or any export.
