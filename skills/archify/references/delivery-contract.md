# Delivery contract

The ordinary path is one command: run `finalize` on a complete first candidate and repair from its compact receipt. The lock, provenance, path, browser, and evidence mechanics behind it live in the detail files at the end.

## Failed finalize and candidate repair

`finalize` stops at the first non-passing gate. Use compact stdout or `evidence.summaryReceipt`; read its full sidecar only when the summary lacks evidence needed for a coherent repair, or when complete audit evidence was explicitly requested. A receipt with four artifact checks is basic validation, not showcase acceptance: require all nine checks, zero composition errors, and zero warnings. Fix `meta.quality_profile` and schema errors before geometry. A dense full-schema ERD may keep `standard` for its first complete-field pass: require zero structural errors, no edge-through-node failures, complete field rows, and a readable grouped grid, and record composition warnings instead of spending unbounded time on them.

For a validation failure, edit the existing JSON in the connected neighborhood named by diagnostics before rerunning a command. Preserve requested semantics, meaningful labels, source evidence, and fixed or agreed topology. Several routes sharing nodes call for one placement repair; read [Architecture layout repair](architecture-layout-repair.md) for that case. Reflow a blocked main path rather than nudging unrelated labels. Keep unrelated geometry when its composition already reads clearly. Use `--layout-json` before editing only when compact evidence lacks needed measurements. Workflow v2 uses its stable compiler receipt, not solver internals, as authoring evidence.

Keep the best candidate that cleared route checks before a viewport repair. If that repair introduces new route collisions, restore the measured layout and address its remaining canvas or text constraint.

After the edit, rerun the complete `finalize` command with `--quality showcase` and, for repository-backed work, `--repo-root <repo-root>`. If the output path already has browser evidence from another candidate, use a fresh `--out-dir <output-stem>.review-<revision>` for both the new `finalize` and any `visual-check`. Omit an earlier `--candidate-sha256` after editing because it binds the previous candidate. Compare diagnostics by code, subject, stage, and evidence, never by declining error count alone. Track the repair limit per persistent issue, using that code, subject, stage, and evidence: a newly exposed issue starts its own repair sequence. If an issue survives two focused repairs, inspect measured geometry or the relevant contract; after one evidence-based retry, report the concrete gap.

Use standalone `validate` only for focused diagnosis, passing `--repo-root` for repository-backed work. Its passing receipt marks `candidateFrozen: true`; run `nextAction.arguments`, replacing only `<output.html>`, without editing, revalidating, or rereading the candidate. Retry later environmental or evidence failures against those frozen bytes. A measured reason to edit creates a new candidate and calls for the complete `finalize` without the old hash.

## Validate and deliver

Run `finalize` directly on a complete first candidate and after every repair edit. Its embedded validation checks the candidate before delivery.

Use final verified delivery only after the candidate is frozen. Without the finalizer, that is:

```bash
node bin/archify.mjs deliver <type> <candidate.json> <output.html> --quality showcase --json
```

Deliver reads the specification once, writes those exact bytes to a private same-directory candidate snapshot, renders that snapshot, runs the complete artifact checker, and only replaces the target after all artifact checks pass. The JSON receipt includes SHA-256 and byte counts for both `specification` and `artifact`.

For the ordinary agent handoff path, prefer the finalizer:

```bash
node bin/archify.mjs finalize <type> <candidate.json> <output.html> --quality showcase --json
```

`finalize` invokes verified `deliver` once, reuses its embedded showcase validation result, then runs strict `check --require-provenance` and `browser-check --require-provenance`. It stops at the first failed or skipped stage and preserves that stage's full receipt. Its stdout is one compact JSON object with gate statuses, bounded actionable diagnostics, artifact identity, and evidence paths. The same compact object is written atomically to `<output-stem>.finalize-summary.json`; use that file for normal failure repair. When diagnostics are truncated, `diagnosticSummary.omittedByCode` counts the unshown entries by diagnostic code without replacing their full subject and repair evidence in the full receipt. Complete stage receipts and timings remain available for auditing in `<output-stem>.finalize.json`. With `--out-dir`, both files are written there (unless an explicit `--receipt` overrides the finalize receipt path; the artifact HTML stays at the requested output path); `--receipt <path.json>` overrides the full receipt path and derives a distinct `<path>-summary.json`. Read the full receipt only when the compact summary is truncated and its shown subjects and evidence cannot identify a coherent local repair, or when complete audit evidence was explicitly requested.

The compact receipt reports `visualReview: "not-requested"`; the automated gate does not create images or require a perceptual reviewer. A compact `visualReviewRecommendation` retains positive crossover and route-detour metrics from the strict check so the author can apply the review escalation below without reading the full receipt. A recommendation does not change the machine exit code or claim that review happened. For a blocked main path or several tangled routes, follow [Architecture layout repair](architecture-layout-repair.md) and reflow the connected scene before tuning individual sides or labels. Preserve every semantic fact; retain unrelated positions only when their surrounding composition is already accepted.

A passing finalizer receipt is sufficient evidence for all four gates. Merely naming the gates or requiring each one to pass does not require replaying their standalone commands. Replay an individual command only when the request explicitly requires separate executions or focused failure diagnosis needs it. The individual commands remain authoritative and backward compatible. Use them directly for focused diagnosis, recovery, or when only one gate is required. A finalize failure does not relax any gate and does not turn a preserved older artifact into a current successful delivery.

CLI HTML output paths must end in `.html`, including after symbolic-link resolution. Compare receipt paths must end in `.json`. A type mismatch fails before writing with `output/cli-extension` or `output/cli-resolved-extension`.

Artifacts with no sidecar, journal, or lock remain supported for backward compatibility and for the lower-level `render` command. Their checker receipts report `provenance: "unknown"`; use `--require-provenance` to turn that state into a non-zero failure when the workflow requires a successfully delivered artifact:

```bash
node bin/archify.mjs check <output.html> --require-provenance
node bin/archify.mjs browser-check <output.html> --json --require-provenance
```

## Locks, journals, and provenance — the rules that change what you do

Deliveries to the same physical output directory run serially under one directory-wide lock. Run them one at a time; one attempt must finish or be recovered before another begins. `deliver` creates a pending journal before rendering and removes it only after the HTML/sidecar pair commit completes, so a failure or interruption may leave a journal. The journal is a safety barrier: `check`, `browser-check`, and `visual-check` fail closed when any directory entry exists at the journal or lock path, including an unreadable file, symlink, or dangling symlink. An existing lock is never recovered automatically, and a stale lock is removed only by the explicit procedure in the lock detail file.

Run strict `check` after `deliver` exits zero. Run `browser-check` or optional `visual-check` only after that strict check exits zero. A failed marker, recovery journal, or delivery lock makes every checker fail before accepting the preserved HTML; report the diagnostics and complete a successful recovery delivery before collecting new browser evidence.

The full lock-state table, ownership rules, no-clobber publication and interrupted-publication recovery, pair-commit semantics, and provenance sidecar requirements are in [Delivery lock, provenance, and publication recovery](delivery-lock-provenance-recovery.md).

## Output paths

Authored `meta.output` and explicit CLI output paths follow different, non-interchangeable contracts, and `validate` checks the authored output even when it does not publish to that path. The full rules — portable POSIX-relative authored paths, native CLI paths, the Windows forms that fail closed, and the workflow v1-to-v2 migration exception — are in [Output path contracts](delivery-output-paths.md).

## The four separate claims

The delivery interface exposes four separate claims:

1. `deliver` proves deterministic artifact checks and byte identity.
2. `browser-check` collects required automated browser evidence from the exact artifact without capturing images.
3. `visual-check` optionally adds artifact-bound screenshots and a contact sheet.
4. Perceptual visual review records a human or image-capable reviewer's judgment.

Passing one claim never implies the others. Never claim that the deterministic receipt includes browser or perceptual review evidence.

## Automated browser evidence

`finalize` runs the required browser gate against the exact trusted HTML without rerendering or modifying it. For focused diagnosis, the equivalent standalone command is:

```bash
node bin/archify.mjs browser-check <output.html> --json --require-provenance
```

`browser_evidence` in the handoff records only the outcome of this automated command:

- `passed` maps from exit 0 and receipt `status: "pass"` after every required measurement completes and passes.
- `failed` maps from exit 1 and receipt `status: "fail"` when the inspection finds a defect, the command fails, or a runtime error leaves the evidence incomplete.
- `skipped` maps only from exit 2 and receipt `status: "skipped"` when no supported browser is available and the inspection does not run.

Runtime failures leave incomplete evidence and must not be normalized to `skipped`. They do not invalidate an already successful deterministic delivery. Retry an environmental failure in a browser-capable execution context when practical. Keep the packaged transport unchanged unless the failure reproduces through that seam in a capable environment.

Horizontal overflow always fails; vertical scrolling is accepted only under the renderer-declared Reader contract. Browser discovery, viewports and themes, the overflow contract, Windows startup relaunches, and static `check` SVG path analysis are in [Browser evidence and static SVG path checks](delivery-browser-and-static-checks.md).

## A new candidate at an existing output path

Browser evidence belongs to exact artifact bytes. After editing a candidate whose previous HTML already has browser evidence, choose a fresh evidence directory before running the next `finalize`; this preserves the old receipts and captures without an avoidable ownership-conflict retry. `--out-dir` relocates the new browser-check receipt and, by default, the finalize receipt and summary. An explicit `--receipt` overrides the finalize receipt path; its summary follows that path. Successful delivery still rewrites the requested HTML and its sibling `*.delivery.json`. Earlier browser or visual evidence remains bound to its original artifact bytes and must not be treated as evidence for changed HTML:

```bash
node bin/archify.mjs finalize architecture candidate.json diagram.html --quality showcase --repo-root <root> --out-dir diagram.review-2 --json
node bin/archify.mjs visual-check diagram.html --out-dir diagram.review-2 --summary --require-provenance
```

## Optional capture evidence

`visual-check` remains backward compatible for a requested or escalated perceptual review:

```bash
node bin/archify.mjs visual-check <output.html> --summary --require-provenance
```

`--summary` returns compact JSON with all diagnostics and absolute paths to the complete receipt, contact sheet, and every screenshot. For a chosen visual review, inspect the relevant captures; capture success is not perceptual approval. `--json` retains the full receipt output for existing consumers. Both modes run the same checks and keep the same exit status.

What it captures, the evidence-set ownership rules, layout and sequence-width recommendations, locale warnings, and the live preview are in [Visual evidence, layout recommendations, and preview](delivery-visual-evidence.md).

## Optional opening

Add `--open` only when the user wants an immediate local preview. It runs after the verified pair commit has completed, its recovery journal has been removed, and the delivery lock has been released successfully. It uses one argument-array OS opener with a five-second bound on macOS and Linux, and a fifteen-second bound for PowerShell startup on Windows. The receipt records `open.status`; failed or unavailable launch attempts also include normalized `open.failure` details. Keep it off for CI, unattended agents, and non-interactive environments. Failure or unsupported opening does not invalidate delivery; its status proves only whether the local opener invocation succeeded.

## Last-Good Live Preview

For an active desktop authoring loop only, `preview` watches one explicit input on loopback and advances only after the verified delivery pipeline passes, leaving the previous verified revision on screen and on disk for invalid or superseded input. Never start it by default, and do not use it for CI, unattended agents, remote sharing, or mobile use. Full command and shutdown rules are in [Visual evidence, layout recommendations, and preview](delivery-visual-evidence.md).

## Perceptual review

The automated path ends with the deterministic browser gate and reports `visual_review: not_requested`. Ordinary generation does not require screenshots or an image-reading step, including newly authored or repositioned Architecture. Perceptual review is optional; use it for an explicit request or a concrete visual investigation. Possible reasons include:

- the compact finalizer includes `visualReviewRecommendation` for crossings or detours (advisory, not a delivery gate);
- the user explicitly requests an aesthetic or visual review;
- a template, renderer, or Viewer change needs visual regression evidence;
- a novel layout or browser diagnostic leaves low confidence;
- the run is selected for sampled audit or dogfood.

For an escalation, run `visual-check` on the current finalized artifact, inspect its contact sheet with a capable image reader or human, and check both endpoint themes, the default READ view, line crossings/corridors, label masks, node/card fit, focus/search/passport closure, and export cleanliness. This review is supplementary and never changes `browser_evidence`. An unconstrained browser glance can support perceptual review only.

In a diagnostic or structured handoff, report one truthful optional-review status:

- `visual_review: not_requested` — no review trigger applies; this is not a visual acceptance claim.
- `visual_review: passed` — only after inspecting the rendered artifact.
- `visual_review: skipped (image reader unavailable)` — a requested or triggered review could not run.
- `visual_review: failed` — with the concrete visible defect.

For an escalated review, use `correction_rounds: 0`, `correction_rounds: 1`, or `correction_rounds: 2`; never exceed two focused correction rounds. When review is not requested, use `correction_rounds: 0`. Never report `visual_review: passed` without inspecting the artifact. If perceptual review changes the candidate, rerun `finalize` because the previous specification and artifact receipts are no longer current.

## Handoff receipt

For a requested diagnostic or structured handoff, derive the following details from the existing receipts. Ordinary user-facing replies follow [Output](../SKILL.md#output); this checklist is not a default chat response.

```text
diagram_type: <actual diagram type>
output: /absolute/path/to/file.html
specification_sha256: <receipt value>
artifact_sha256: <receipt value>
validation: <actual quality profile, check counts, errors, and warnings>
browser_evidence: passed|failed|skipped
visual_review: not_requested|passed|skipped (image reader unavailable)|failed
correction_rounds: 0|1|2
```

Derive `browser_evidence` only from the latest artifact-bound `browser-check` receipt, normally the stage embedded by `finalize`. Record optional capture or manual browser work separately with its artifact binding, viewport/theme scope, and observations; never use it or `visual_review` to overwrite the automated status.

Opening, preview status, Share Cards, and other viewer exports are not validation claims.

## Detail Files

- [Architecture layout repair](architecture-layout-repair.md) — placement repair for blocked main paths and routes sharing nodes. Open it with `muse.read` when a repair involves a blocked main path or several tangled routes.
- [Delivery lock, provenance, and publication recovery](delivery-lock-provenance-recovery.md) — error classification, metadata paths, the directory and legacy lock protocol and stale-lock recovery, no-clobber publication and `recover-output.mjs`, journal and pair-commit semantics, and provenance sidecar rules. Open it with `muse.read` when a delivery is blocked by a lock, journal, or provenance state, or publication was interrupted.
- [Output path contracts](delivery-output-paths.md) — authored `meta.output` versus native CLI path rules, extension checks, and the workflow migration exception. Open it with `muse.read` when a candidate fails on an output path or extension.
- [Browser evidence and static SVG path checks](delivery-browser-and-static-checks.md) — how finalize runs the browser gate, browser discovery, viewports and themes, the overflow contract, Windows startup relaunches, and static SVG path analysis. Open it with `muse.read` when diagnosing a browser-check, startup, overflow, or SVG path failure.
- [Visual evidence, layout recommendations, and preview](delivery-visual-evidence.md) — `visual-check` captures and evidence ownership, layout and sequence-width recommendations, locale warnings, evidence-directory rules, perceptual measurement, and the Last-Good Live Preview. Open it with `muse.read` when running `visual-check`, acting on a layout recommendation, resolving an evidence conflict, or using preview.
- [Recovering a failed comparison](delivery-compare-recovery.md) — `compare` pair-commit rollback and the `delta/commit-rollback-failed` recovery procedure. Open it with `muse.read` when a compare run fails during commit.
