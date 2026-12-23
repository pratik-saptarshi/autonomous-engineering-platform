# Authoring contract — language and locale detail

Detail for [Language consistency](authoring-contract.md#language-consistency) in the authoring contract. Open when authoring a non-English or bilingual diagram, supplying `meta.translations`, or repairing an `i18n/*` diagnostic.

## What `meta.locale` controls

`meta.locale` controls only renderer-owned reader surfaces: `<html lang>`, the document-title suffix, default SVG description and focus labels, default legend labels, and fixed Viewer controls, statuses, accessibility names, and errors. It never translates authored content. Apply the primary language separately to titles, subtitles, node and relationship copy, boundaries, lanes, groups, legend label overrides, and cards.

A bilingual diagram still chooses one primary locale for the Viewer; follow an explicit primary-language request, then prompt order or conversation dominance.

Renderer-owned default legend labels follow `meta.locale`; author a `meta.legend.entries.*.label` override only when the diagram needs different domain wording, and keep that authored override in the primary language.

## Bundled catalogs

Bundled Viewer catalogs are enrolled in `locales/manifest.json`: currently `en`, `zh-CN`, `zh-TW`, `es`, `ko`, and `ar`. For these, `meta.locale` alone selects the full catalog. Tags match case-insensitively (`zh-cn` selects `zh-CN`), but region and script variants are distinct: `zh-Hant`, `es-MX`, or `ko-KR` select no bundled catalog.

## `meta.translations`

`meta.translations` is an optional per-key override: an object mapping the renderer's canonical message keys (`locales/en.json`, or `catalogKeys()` in `renderers/shared/i18n.mjs`) to translated strings whose `{placeholder}` tokens match the English source exactly. Each message resolves as: valid `meta.translations` value → the selected bundled catalog → English.

- For a bundled locale, supply only the keys whose wording the diagram needs to change; the rest of the language is kept. Omitting the field or supplying `{}` means no override.
- For a language without a bundled catalog, supply the catalog here.
- Reuse suitable translations from `examples/locales/` or a previously reviewed catalog, translate missing keys, and use the English source to check keys and placeholders.

An unknown key or a value with mismatched placeholders is rejected and keeps the lower-priority message; it is reported as `i18n/invalid-translation` on stderr and as a warning in the `validate --json`, `deliver`, and `finalize` receipt `diagnostics[]`. Keys that still resolve to English in a non-English locale are reported as `i18n/translation-coverage`, with the missing keys and their English source text; add exactly those keys to repair the gap. Coverage describes the final resolved catalog, not the size of the override.

## Fallback when no catalog can be supplied

For a requested language you cannot supply `meta.translations` for, do not write a `meta.locale` with no bundled catalog and no translations. Keep every reader-facing authored string in the requested language, omit `meta.locale` so the renderer safely uses English, and explicitly tell the user that fixed Viewer UI and `<html lang>` remain English and the artifact is not fully localized. The fallback applies only to renderer-owned surfaces; it never permits authored copy to fall back to English.

Do not silently substitute `zh-CN` for another language or Chinese locale, and do not machine-translate `meta.translations` values without disclosing that they are unreviewed.
