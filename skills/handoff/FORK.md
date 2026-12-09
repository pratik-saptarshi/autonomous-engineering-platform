# FORK — handoff

This copy is a **locally modified fork** of a third-party skill. It is not the upstream original.

- **Source origin:** mattpocock/skills — <https://github.com/mattpocock/skills> (MIT), `skills/productivity/handoff`
- **Origin version / pin:** Vendored verbatim 2026-10-16 (per AGENTS.md). Diff baseline: local clone ~/workspace/repos/mattpocock-skills at 49dd158 — SKILL.md and agents/ verified byte-identical to that pin on 2026-12-08, before the local changes below. No upstream version number (the upstream frontmatter carries none).
- **Fork version:** 1 (first marked fork version, 2026-12-08)
- **Internal marker:** `fork_of` + `fork_version: 1` in SKILL.md frontmatter.
- **License:** MIT.

## Local changes

- 2026-10-16 — Base import: vendored verbatim (unmarked) from mattpocock/skills as part of the ten-skill vendored set.
- 2026-12-08 — Fork marking added (this file + `fork_of`/`fork_version` markers in SKILL.md frontmatter); the base text was verified byte-identical to the origin pin in this step.
- 2026-12-08 — Amendment 1 (delta harvest + venue ruling): `handover` from phuryn/product-engineering @ 7c4b8e3 (MIT) was dropped at ~65% overlap with this skill and not adopted; its non-overlapping remainder was harvested instead as a "Session-state reconciliation" section at the end of SKILL.md (inherited reports treated as claims, reconcile-with-disk before writing, background-job accounting, correcting state files the disk contradicts, evidence discipline, owned open decisions, pointing to where secrets are kept without pasting values, one concrete next action, the worked-test). Pratik also ruled for handover's venue rule: the project's own HANDOVER.md convention (an existing handoff or status file updated in place; otherwise one `HANDOVER.md` at the repo root, rewritten in place) replaces the upstream save-to-`$TMPDIR` rule in the opening paragraph. Harvest record: ~/workspace/Git-SCM/research/phuryn/delta-harvest-packet-2026-12-08.html.

Bump `fork_version` and append a dated line here whenever this copy is edited locally.
