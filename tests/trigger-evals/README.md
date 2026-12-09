# Trigger-eval fixtures — paperthin skill routing contract

One JSON fixture per paperthin skill vendored in `skills/` (the
`pratik-saptarshi/paperthin` rows of `skills/README.md`). The paperthin
SKILL.md files are vendored verbatim (pin 7d5dc62), so this routing
contract lives at repo level, outside the pinned skill dirs.

Each fixture pins the skill's routing behavior:

- `skill` — the skill name; must match the fixture filename.
- `invocation` — `model` or `user`, matching the class the SKILL.md
  frontmatter declares (`disable-model-invocation: true` means `user`).
  For user-invoked skills, `should_trigger` entries are explicit
  invocations (the skill named by the human) and `should_not_trigger`
  includes the same need expressed without naming it — the model must
  not self-fire those.
- `should_trigger` — requests that should route to this skill, each
  with the `reason` it fits the skill's description.
- `should_not_trigger` — requests that should not route here, each with
  a `better_fit` (the skill that should take it, or `out of scope: …`)
  and a `reason`. A request may be one skill's `should_not_trigger` and
  another's `should_trigger` only when `better_fit` names that other
  skill — a deliberate handoff, not an ambiguity. A request may never be
  both a `should_trigger` and a `should_not_trigger` for the *same*
  skill: naming that skill in `better_fit` does not turn a contradiction
  into a handoff.

Handoffs and the invocation split: a user-invoked skill fires only when
the human names it, so no `better_fit` may hand it an unnamed request.
When an unnamed request belongs to a user-invoked skill, express that
with `out of scope:` naming the skill in the `reason` — the same shape
`hate.json` uses for its own unnamed negatives. Likewise every
`should_trigger` of a user-invoked skill names that skill. Both rules
are enforced, not just documented.

The gate is `scripts/check_skills_trigger_evals.py`, run in CI by the
`skills-routing-check` job:

    python3 scripts/check_skills_trigger_evals.py --root skills

It validates the schema, proves fixture coverage equals the paperthin
set, checks each fixture's `invocation` against its SKILL.md
frontmatter, rejects cross-skill request collisions, and holds the
model/user split in the request text itself. It never runs
a model: the fixtures are the contract, the gate proves the contract
is complete, well-formed, and internally consistent.

The fixture shape follows the trigger-eval pattern of
alexiseverage/aesthetic-frontend-skills (MIT), re-implemented here;
the `invocation` field is this repo's addition.
