# Browser evidence and static SVG path checks

Detail for [Delivery contract](delivery-contract.md). Open when diagnosing a `browser-check` failure, a browser startup failure, an overflow ruling, or a static `check` SVG path diagnostic.

## How finalize runs the browser gate

`finalize` discovers and starts private Chrome only after delivery and strict checking pass. Failed input, repository-evidence, delivery, or artifact checks therefore do not launch a browser. It loads the artifact only after current provenance is verified. The browser gate retains every viewport, theme, and stability check; the browser closes at completion or a browser-stage failure. Its full stage receipt records `execution: "in-process"` and the equivalent standalone `command` for replay. Chrome startup no longer overlaps the earlier stages, so successful runs may take slightly longer. This avoids unnecessary startup on invalid candidates; it does not fix host sandbox restrictions on Chrome startup or relax a browser gate.

`browser-check` and `visual-check` both inspect the exact delivered HTML without modifying or rerendering it.

## Browser discovery

The zero-dependency command uses Chrome/Chromium (or Microsoft Edge) through the DevTools pipe. `ARCHIFY_CHROME` is authoritative when set, including an invalid path: Archify does not silently fall back to another browser. Automatic Windows discovery checks every Chrome/Chromium install location and PATH command first, then Edge under `%ProgramFiles(x86)%`, `%ProgramFiles%`, and `%LocalAppData%`, followed by `msedge` on PATH. On macOS and Linux, discovery also checks Chrome/Chromium first, then the Edge application bundle (macOS) and `microsoft-edge`/`microsoft-edge-stable` on PATH.

## What browser-check measures

It measures light-theme containment at 1440×900, 1600×1000, 1920×1080, and 2048×1320, and verifies the requested light theme at all four viewports, the dark theme at both endpoints, and READ/Still runtime states. A requested theme that resolves to a different theme fails with measured evidence. It creates one `<output-stem>.browser-check.json` receipt and no screenshots or contact sheet. Pass `--out-dir <dir>` to place the receipt in a separate evidence directory. The receipt binds the artifact SHA-256 and byte count, identifies `evidenceKind: "automated-browser"`, and reports `visualReview: "not-requested"`.

A provenance failure exits before browser inspection and persists a failed browser-check receipt bound to the attempted artifact. If the failure receipt cannot be written, the diagnostic names that incomplete evidence.

`browser-check` applies the same private-snapshot, identity, ownership, and no-clobber rules as `visual-check` to its single JSON receipt. Its namespace is separate from `visual-check`, so a browser-only rerun cannot remove capture evidence. See [Visual evidence](delivery-visual-evidence.md).

## Overflow contract

Horizontal overflow always fails. Normal document-level vertical scrolling is accepted only with a renderer-declared contract and measured readable text. Automatic canvases declare `data-reader-fit="intrinsic-height"` (height fitting) or `data-reader-fit="width-first"` (Sequence and Waterfall reading width); their adaptive Reader must reach its readable width and expose `data-reader-overflow="authored"`. Architecture with an explicit `meta.viewBox` instead declares `data-diagram-type="architecture"` and `data-reader-fit="authored-height"`: its SVG coordinates, aspect ratio and existing Reader width behavior stay unchanged. Its full SVG must remain inside the diagram panel without internal scrolling or clipping, and the document must permit vertical scrolling. The receipt records `verticalScrollAccepted: true` and `overflowDisposition: "readable-vertical-scroll"`. Missing or unknown declarations, explicit viewBoxes in other modes, unreadable text, horizontal overflow, clipping and Viewer chrome collisions remain failures. Do not add an internal diagram scroller or hide overflow.

## Windows startup relaunches

On Windows, Chrome/Edge startup relaunches can lose the inherited DevTools pipe before any response arrives. Archify removes a standalone `__COMPAT_LAYER=DetectorsAppHealth` from the browser child's environment only (case-insensitive name and value); the parent environment, unknown layers, combined layers, and privilege-related compatibility settings are unchanged. This targets the reported non-elevated Git Bash app-health case, not every AppCompat mode. Elevated-shell relaunches remain unsupported: rerun from a non-elevated PowerShell opened normally, outside an elevated or compatibility-mode parent. Archify does not suppress browser de-elevation or disable the sandbox as a relaunch workaround. A zero-response startup diagnostic suggests this remedy without claiming that elevation or AppCompat caused every pipe failure.

## Static check: SVG path analysis

Static `check` uses the same SVG path analysis for inspected relationships and structural frames. It supports `M/L/H/V/Q/Z`, their lowercase relative forms, repeated parameters, and finite numbers. Each `M` starts an independent subpath; `Z` closes only the current subpath. Separate subpaths never create connecting segments that are absent from the drawing. Straight segments separated by a non-collinear `Q` also remain separate in route analysis; curve sample points do not become micro-segments in straight-route budgets or rhythm checks. Segment lengths and stretch are measured per continuous piece, while actual bends are summed per relationship. A relationship exceeding a budget is counted once, and internal piece boundaries do not receive the short shared-trunk exception reserved for semantic endpoints.

This is not a promise of full SVG command support: `A/C/S/T` produce `artifact/svg-path-unsupported`; missing parameters, invalid numbers, and other syntax errors produce `artifact/svg-path-malformed`. The checker exits non-zero instead of skipping a bad path or waiting indefinitely. Path failures append a `svg_path_data` check; normal valid artifacts retain the existing nine checks. Diagnostics carry the inspected `pathIndex`, `role`, available relationship/frame `id`, parsing `tokenOffset`, available `command`, and `reason` so the generating source can be located and repaired. `pathIndex` is one-based; `tokenOffset` is a zero-based UTF-16 offset in `d` after numeric character references are decoded. Apparent tags in comments, CDATA, and attribute text are ignored. Passing static path checks does not establish browser or perceptual visual acceptance.
