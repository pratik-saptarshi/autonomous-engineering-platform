# Skills frontmatter reconciliation

Status: in progress
Date: 2026-12-12
Repo: `pratik-saptarshi/autonomous-engineering-platform`

## Problem

23 skill directories under `skills/` carry `SKILL.md` with no YAML
frontmatter. Git history shows they were authored that way (the first commit
that added them already starts with `# Title`), and 22 are in the skills sync
scope. 21 carry `skill.yaml` metadata with `include_in_prompt: false`.

Frontmatter-based harnesses (OpenCode, Claude Code) discover skills only from
`SKILL.md` frontmatter, so these real, tracked skills are invisible by name.
`paperthin` and `paperthin-attribution` are excluded for a different and
correct reason: they contain no `SKILL.md` (license/attribution only).

## Spec

Every legacy `skills/<name>/SKILL.md` must declare:

```yaml
---
name: <name>            # exactly the directory name
description: "..."      # non-empty, one line
disable-model-invocation: true   # when include_in_prompt is false
---
```

Rules:

1. `name` equals the directory name.
2. `description` is non-empty and single-line.
3. When `skill.yaml` exists, its `name` equals the frontmatter `name`, and
   `disable-model-invocation: true` is present iff `include_in_prompt: false`.
4. Body content is unchanged below the inserted frontmatter.
5. The skills manifest is regenerated with
   `scripts/check_skills_manifest.py --root skills --write`.
6. Scope membership is unchanged.
7. `paperthin` and `paperthin-attribution` remain non-skills.

## Eval

`scripts/tests/test_skills_frontmatter.py`:

- Every legacy skill parses frontmatter.
- `name` matches the directory.
- `description` is non-empty and single-line.
- `skill.yaml` name and `include_in_prompt` agree with frontmatter.
- The only SKILL.md-less directories are the two paperthin dirs.

Red baseline: the 23 legacy skills fail the frontmatter test. Green: all pass.

## Acceptance

- New unittest passes.
- `check_skills_manifest.py --check` passes.
- Installer `plan` against the branch selects 142 skills (119 + 23), 0
  collisions, with 2 paperthin dirs excluded.
- Installer `apply` + `verify` in a scratch root passes.

## Non-goals

- Rewriting skill bodies.
- Adding `SKILL.md` to license/attribution directories.
- Changing scope membership.
- Backfilling the live tree, which is not on this host. The mirror caveat is
  recorded in the PR.
