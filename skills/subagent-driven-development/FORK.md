# FORK — subagent-driven-development

This copy is a **locally modified fork** of an upstream skill. It is not the upstream original.

- **Source origin:** obra/superpowers — <https://github.com/obra/superpowers> (MIT), `skills/subagent-driven-development`
- **Origin version / pin:** Imported 2026-10-13 (per skill.yaml). Diff baseline: local clone ~/workspace/repos/superpowers at bb92a77 (release v7.0.0). No per-skill upstream version exists.
- **Fork version:** 2 (bumped 2026-12-06)
- **Internal marker:** `fork_of` + `fork_version: 1` in SKILL.md frontmatter and skill.yaml.

## Local changes

- 2026-12-06 — task-reviewer-prompt.md: Facts First section added (3–5 non-negotiable facts before any verdict/finding, with a matching Non-negotiable Facts block at the head of the Output Format), adopted from the Visualize repo's verifier design under Pratik's approved adoption batch (items 2/3). SKILL.md itself unchanged in this step.
- 2026-11-04 — Fork marking added (this file + `fork_of`/`fork_version` markers); no content change in this step.
- (pre-marking) SKILL.md: local section appended requiring AEP mechanical-verification evidence for task completion (controller-run mechanical_verify.py verify / check-receipts, receipts bound to the task worktree's HEAD; added during the AEP verifier work, Oct 2026). The .superpowers/ directory here is local runtime state, not skill content.

Bump `fork_version` and append a dated line here whenever this copy is edited locally.
