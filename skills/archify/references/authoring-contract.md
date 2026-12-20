# Authoring contract

Read this reference only after the Fast authoring path calls for more detail. The schemas and examples remain authoritative. Mode, geometry, language and repository detail that a session rarely needs lives in the detail files listed at the end; this document keeps the rules that change an authoring or repair decision.

## Composition repair

When correcting an authored overview's abstraction, map every affected role, relationship direction, protocol, boundary, condition, and source reference to its surviving node or relationship before regrouping. A startup citation does not prove a message protocol. Preserve each claim's inspected evidence. Keep user-supplied or agreed topology fixed; fewer routes alone do not justify merging. A boundary around one node requires an explicit isolation fact and must not merely repeat its label.

## Label repair

When a relationship label collides, move the label, adjust the route or spacing, then shorten the wording while preserving meaning. Omit wording only when both endpoints fully imply it and it conveys no protocol, action, direction, synchronous or asynchronous behavior, or cross-boundary mechanism. Spacing means clear gap rather than center distance; measured mask width takes precedence. The first-draft gap budget is in [Layout and routing](authoring-defaults.md#layout-and-routing).

For a disproportionate sublabel, keep its exact role or protocol concise and place the supplementary fact in a note or card. Preserve every required responsibility, protocol, and boundary fact. Use the first-draft node-width budget in [Layout and routing](authoring-defaults.md#layout-and-routing).

## Schema lookup

Read both the mode schema and `schemas/common.schema.json`. The mode schemas use `$ref`, so the common file is where shared enums live.

- `componentType`: `frontend`, `backend`, `database`, `cloud`, `security`, `messagebus`, `external`
- Entity-relationship documents use `entities` and `relationships`; `key` accepts `pk`, `fk`, or `uk`, and `fromCardinality`/`toCardinality` accept `one` or `many`.
- `variant`: `default`, `emphasis`, `security`, `dashed`
- Relationship IDs use the shared identifier pattern and must be unique in their collection.

Do not invent fields. Before writing any new field, enum, or constrained text, read its schema definition, including common `$ref` targets. In particular, check boundary kinds, repository identity, and source-reference shapes. An example demonstrates structure; it does not enumerate every valid value. Author fresh IDs, wording, facts, and layout.

## Workflow layout contracts

Use schema v2 for new workflows and keep schema v1 when an existing source must retain fixed geometry. In both versions, `col` stays in `0..5` and semantic edge labels are never deleted as a spacing repair. Do not change only `schema_version` when absolute coordinates exist. Migration, the layout receipt, the complete normative invariants, and the stacked-stage lane pattern are in [Mode placement detail](authoring-contract-modes.md) and the workflow renderer's [layout contracts](../renderers/workflow/README.md#layout-contracts).

## Legend contract

Omit `meta.legend` for the truthful default: `auto` lists only semantic kinds present in typed IR. Use `mode: "all"` for a renderer reference or `mode: "hidden"` to remove the full legend; `hidden` cannot be overridden. Under `entries`, only keys listed by the selected mode schema are valid; each key accepts `label`, `visible`, or both. `visible: true` may show an unused supported convention, while `visible: false` hides it.

A label override changes reader wording only. Never infer a kind from prose or use the legend to compensate for missing nodes, states, messages, or flows. Adding `meta.legend` makes the presentation intentional and strict: if its resolved labels cannot fit the authored viewBox, shorten or hide them, or widen the viewBox using the emitted diagnostic. Long labels are measured and wrap into deterministic rows, and automatic Architecture and ERD canvases grow so the default legend stays in the generated content; fixed-viewBox and legacy cases are in [Mode placement detail](authoring-contract-modes.md).

## Language consistency

Choose one primary authored language. An explicit user choice wins; otherwise use the language of the request, or the conversation's dominant language when the request itself is language-neutral. Separately choose the Viewer locale. Always write the matching `meta.locale` as a well-formed language tag: `"en"` for English, `"zh-CN"` for Simplified Chinese, `"es"` for Spanish, or any other tag for another language. The renderer consumes the authored locale without inferring language from diagram strings. Documents that omit it remain valid and default to English.

`meta.locale` controls only renderer-owned reader surfaces and never translates authored content; apply the primary language separately to titles, subtitles, node and relationship copy, boundaries, lanes, groups, legend label overrides, and cards. Bundled Viewer catalogs — `en`, `zh-CN`, `zh-TW`, `es`, `ko`, and `ar`, enrolled in `locales/manifest.json` — are selected by `meta.locale` alone. For other languages, supply `meta.translations` (each message resolves: valid override → bundled catalog → English). If you cannot supply translations for a requested language, keep every authored string in that language, omit `meta.locale`, and tell the user the fixed Viewer UI and `<html lang>` remain English and the artifact is not fully localized.

Keep exact product names, code identifiers, commands, protocols, API paths, and environment names intact. Those terms may remain English inside localized copy, but surrounding explanatory prose must still use the selected language.

Full catalog, translation and fallback rules: [Language and locale detail](authoring-contract-i18n.md).

## Visual preset default

Omit `meta.visual_preset` by default. The renderer then opens the diagram in `classic` for both light and dark color modes. Color mode and visual preset are independent viewer state: switching Light / Dark must preserve the current preset. Author `signal-flow`, `blueprint`, or `editorial` only when the user explicitly requests that visual style.

## Engineering profile default

Omit `meta.engineering_profile` for an ordinary system architecture. Region, cluster, and security boundary wording do not by themselves enable an engineering profile. Enable `deployment-ownership` only when the user explicitly asks for a production deployment topology, ownership handoff, or fail-closed deployment review and the source facts are known. Once enabled, do not remove the engineering profile merely to pass validation; repair the authored facts or report the diagnostics truthfully.

## Title hierarchy

Use one concise title and let the diagram carry the explanation. Omit `meta.subtitle` by default, and never use it to restate the title, nodes, edges, or cards. Include one short supporting line only when the user explicitly asks for a subtitle; an omitted or blank subtitle must not leave an empty visual row in the generated viewer.

## Executable geometry rules

Generate one responsive artifact, preserving the authored SVG/viewBox, proportions, semantic geometry, and normal document flow; viewport fitting does not authorize alternate topology or smaller typography. The load-bearing rules:

- A side is a direction contract: the first and final route segment must be perpendicular and outward/inward in the named direction.
- Automatic Port Spread is a default renderer behavior for architecture, workflow, and data-flow diagrams, with a 16px corner gutter; it does not apply to sequence messages, single relationships, or explicit `via`, `channelX`, `channelY`, `labelAt`, or non-`auto` routes.
- An edge crossing an unrelated opaque node is always a hard failure, independent of quality profile.
- Relationship labels are semantic data. Preserve every meaningful label; deleting one is not a spacing repair. If a relationship starts unlabeled because its endpoints fully imply it, explain why the wording is redundant; that is a semantic authoring choice, not a spacing repair.

Anchor and port mechanics, showcase route rhythm and compactness thresholds, the explicit `via` alignment table and worked example, label mask arithmetic, and layout-evidence rules: [Geometry, spacing and repair evidence](authoring-contract-geometry.md).

## Repair order

1. Fix missing/invalid `meta.quality_profile` and schema errors.
2. Fix node overlap or out-of-range placement.
3. Fix edge-through-node and endpoint-direction errors.
4. Fix crossings, ambiguous corridors, border runs, excessive detours, and route rhythm.
5. Fix label-to-node, label-to-label, then label-to-route clearance.
6. Fix labels that leave the canvas: move the label with `labelAt`/`labelDx`/`labelDy`/`labelSegment`, or widen `meta.viewBox`. Suggested `labelDx`/`labelDy` values replace the authored field; they are not added to it.

After every edit, rerun the complete `finalize` as the delivery contract requires; use `validate` only for focused diagnosis between finalize runs. Consume `diagnostics[]` by stable `code`, exact `subject`, measured `evidence`, and `supportedFixes`. If the diagnostic gives `labelAt`, use that point instead of estimating another offset. Compare diagnostics by code, subject, and stage instead of total count alone.

## Mode placement

Choose overview or mechanism detail using [Composition and meaning](authoring-defaults.md#composition-and-meaning). The summary below is the decision each mode turns on; full first-draft shapes, numeric limits and renderer mechanics are in [Mode placement detail](authoring-contract-modes.md).

### Architecture

Use one obvious primary reading path, which may step across meaningful rows when the requested topology needs room. Group only real ownership, trust, process, or deployment boundaries; boundaries do not replace relationships. Grid placement is preferred when the schema supports it; keep external actors outside the system boundary when that is factually true, and place a boundary's members as one compact cluster so the padded frame swallows no non-member.

### Workflow

Lanes express responsibility or phase; columns `0..5` express logical progression. Start new workflows on `readable-v2` and keep the happy path monotonic, preserving semantic edge labels, with retries and exception returns routed outside the main lane corridor.

### Workflow viewport repair

When `viewer/viewport-overflow` includes `workflowLanes`, inspect the tallest rendered frames and match them to source lanes with `validate workflow <source.json> --layout-json` before changing the source. Where ownership and explicit geometry permit, redistribute steps across logical columns and meaningful lanes; if ownership or absolute pins prevent reflow, report that constraint instead of merging lanes or moving pins automatically. Full procedure: [Mode placement detail](authoring-contract-modes.md#workflow-viewport-repair).

### Sequence

Participants are ordered by conversation role; messages own their vertical order. Use return/async/security variants for meaning, not decoration; sequence does not use Automatic Port Spread, and self-messages are unsupported. Omit `meta.viewBox` so automatic height fits the timeline and legend.

### Dataflow

Stages express transformation or custody; rows separate parallel streams. Declare `stages[]`, place every node with integer `stage` and `row` (not `pos`/`size`), and give every flow in `flows[]` a `from`, a `to`, and a concise non-empty data-contract or movement label. Omit `meta.viewBox` to fit the canvas to all stages and nodes.

### ERD

Treat a schema ERD as a table catalogue as well as a relationship map: include every physical column with its source SQL type, state every key role a column carries (`key` takes a role or a list such as `["pk", "fk"]`, with real `references`), and never let cards replace a field list. Classify tables into functional domains in `tag`, place each domain's members in one solid rectangle of `row`/`col` cells, and state both cardinalities of every relationship. A schema with more than 8 tables or 50 fields starts at `standard` quality.

### Tree

A tree answers "how is this decomposed?": one root, every other node naming exactly one `parent`, links meaning containment only — never calls, data movement, or cross-branch dependencies. Use `layout.direction: "down"` for a shallow, balanced breakdown and `"right"` for a deep or leaf-heavy tree such as a repository layout.

### Class

A class diagram explains the contracts inside one module: each type states its `kind`, the members shown are the ones the question needs, and each relationship's `kind` owns its notation and direction (`from` -> `to`). Types use the `row`/`col` grid with supertypes above subtypes; fields go in `attributes[]` and operations in `methods[]`.

### Timeline

A timeline answers "when did what happen, and how far apart?". Every event needs an ISO 8601 `at` with an explicit `Z` or `±HH:MM` offset, its visible text is `title`, and `meta.evidence` is required — `observed` only for recorded events, otherwise `illustrative`. Never fill gaps with events the input does not contain.

### Waterfall

A waterfall answers "where did the time go?" for one request, job, or agent run. Bar position and length come only from each span's `start` and `end` or `duration` in `meta.unit`; `meta.evidence` is `measured` only for recorded timing, otherwise `illustrative`. Never infer a duration from code structure, and never present estimated numbers as measured.

### Lifecycle

Schema v3 is the only lifecycle contract. `mainPath` lists the happy path (at most about six states) and every consecutive pair needs a transition; the renderer owns all geometry — there are no lanes, columns, sizes, or routing controls. Keep transition labels short, pick each state's `type` by what the reader should notice, and give a recoverable failure a real transition back to an active state: a card saying "retry" is not topology.

## Repository evidence

When the diagram must reflect real code, inspect repository entrypoints, runtime boundaries, storage, transports, and deployment configuration before authoring. Record only evidence you actually verified. Never infer runtime causality from file proximity or naming alone.

Declare `meta.repository.url` and one full 40-character `revision`, attach `sources` to the mode's node collection, and pass `--repo-root <path>` to the first `finalize`; every mode verifies `meta.repository` and node `sources` the same way, reading blobs at the pinned commit. Provider link shapes, self-managed and internal forges, and `link_mode: "local-only"`: [Repository evidence detail](authoring-contract-repository.md).

## Hand-placed fallback

Use only when no renderer can run. Start from `assets/template.html`, keep semantic CSS classes, preserve the inline SVG/accessibility structure, and run the delivery visual checklist. Never introduce inline literal colors that break dark/light parity.

## Node icons

For domain-specific diagrams, set an optional `icon` on architecture components, workflow/dataflow nodes, sequence participants, or lifecycle states. Choose `calendar`, `clock`, `person`, `briefcase`, `flag`, or `moon` for everyday concepts; the complete catalog (including existing technical and lifecycle symbols) is `common.schema.json#/$defs/nodeIcon`. Use `icon: "none"` to hide the corner symbol. Omitting `icon` keeps the type-based default; lifecycle `start`, `active`, and `neutral` states default to no symbol. These inline SVG symbols are renderer-owned and export with the diagram; URLs and raw SVG are not accepted.

Icon selection changes only the corner symbol. The node's type still determines color and semantic grouping; brand marks remain independent. For a holiday workflow, pair `type: "backend", icon: "calendar"` with `meta.legend.entries.backend.label: "假期"`, and use `icon: "briefcase"` plus an appropriate legend label for make-up work. Keep the node label meaningful: icons are decorative and are hidden from assistive technology.

See [holiday planning](../examples/holiday-planning.workflow.json) for a complete workflow example.

## Detail Files

- `references/authoring-contract-geometry.md` — anchor, side and port-spread mechanics; showcase route rhythm and compactness thresholds; the explicit `via` alignment table and worked example; label mask arithmetic and automatic label placement; `--layout-json` repair evidence and bounds repairs. Open it with `muse.read` when a diagnostic names a route, port, label or bounds problem, or before authoring an explicit `via` route.
- `references/authoring-contract-i18n.md` — what `meta.locale` controls, bundled-catalog matching, the `meta.translations` resolution order and placeholder rules, the `i18n/invalid-translation` and `i18n/translation-coverage` diagnostics, and the no-catalog fallback. Open it with `muse.read` when authoring a non-English or bilingual diagram, supplying `meta.translations`, or repairing an `i18n/*` diagnostic.
- `references/authoring-contract-modes.md` — full placement rules and first-draft shapes for every mode: Architecture boundaries, Workflow lane geometry and the full viewport-repair procedure, Sequence, Dataflow, ERD domain/port/cardinality rules, Tree, Class, Timeline, Waterfall, and Lifecycle layout and Mermaid conversion. Open it with `muse.read` when a mode's shape, placement, or mode-specific diagnostic needs more than the summary above.
- `references/authoring-contract-repository.md` — repository verification mechanics (`--repo-root`, pinned-revision blob reads, replacement-ref handling), web link-mode provider rules for GitHub/Gitee/GitLab with examples, and the full `link_mode: "local-only"` address-matching rules. Open it with `muse.read` when a diagram uses `meta.repository` or node `sources` with a non-GitHub forge, a self-managed host, or local-only links.
