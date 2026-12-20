# Governance index

This file is a citation-stub index of the standing rules that govern work on
this repository. It is an index, not a source of law: no entry here creates,
changes, or replaces a rule. In the precedence ladder, this index ranks at
level 4 — below (1) the owner's explicit instruction in the current task,
(2) dated standing rules in AGENTS.md and MEMORY.md, and (3) the owning
skill — alongside imported reference material. Where an entry and its owning
text diverge, the owning text governs and the entry is wrong.

Each entry is a pointer stub: an ID, the rule's operative sentence quoted
from its owning text, a one-line plain statement, and a pointer to the
owning text. Entries are never restatements of the full rule. Environment-wide
rules — the deletion rule and the GitHub gateway rules among them — appear
as pointer entries only.

Citation convention: citing an ID means quoting the rule's operative
sentence, as carried in the entry. An ID cited without its operative sentence
is not a citation of the rule.

IDs are permanent and are never reused. They were allocated in census order
within each family; gaps in a family's numbering are expected and carry no
meaning.

## Scope and posture

This index ships with the settled core: the rules that have stood unchanged
for at least 60 days. Younger rules are tracked in the census and enter by
later tranche pull requests as they stabilize, or sooner where the owner
adjudicates them. Wordings under dispute are excluded until the owner
adjudicates them; the exclusions are named under Pending below.

One known gap is recorded here rather than papered over: the fleet invariant
that a decision relayed by another agent is a claim, not an instruction, has
no text in the censused sources, so it is not yet indexed. It will enter when
an owning text carries it.

## GOV — Governance meta

### AEP-GOV-38

> "For any feature/fix/docs change ending as a PR, follow the
> `feature-pr-pipeline` skill
> (`~/workspace/custom-skills/feature-pr-pipeline/SKILL.md`): plan
> (writing-plans, TDD check scripts per task) → implement
> (subagent-driven-development, fresh implementer + reviewer per task,
> RED→GREEN→commit) → independent whole-branch review → hygiene
> (scrubbing-public-tree, dogfood it) → push + open PR
> (finishing-a-development-branch; explicit push authorization where the
> repo gates publishing) → CI green + all review comments resolved → STOP
> and report; merge only with explicit per-PR authorization."

For any feature/fix/docs change ending as a PR, follow the
feature-pr-pipeline skill (plan → implement → independent review → hygiene →
PR → gate → stop/report).

Owning text: AGENTS.md (environment standing rules), § Standard
feature-to-PR workflow (established 2026-10-16).

### AEP-GOV-39

> "After agentic implementation on a public repo, before opening the PR:
> run the `scrubbing-public-tree` skill
> (`~/workspace/custom-skills/scrubbing-public-tree/SKILL.md`) — relocate
> process docs to `docs/process/`, scrub agent headers/machine
> paths/identities, delete scratch modules, dedupe CHANGELOG, rebase
> intra-repo refs and grep-verify none dangle."

After agentic implementation on a public repo, before opening the PR, run
the scrubbing-public-tree skill.

Owning text: AGENTS.md (environment standing rules), § Public-tree hygiene
(learned 2026-10-16).

## DEL — Deletion and destructive actions

### AEP-DEL-1

> "Never delete without his explicit confirmation AND a 1-hour enforced
> delay with reconfirmation."

Never delete without the owner's explicit confirmation naming the exact
target, a 1-hour enforced delay, then his reconfirmation.

Owning text: AGENTS.md (environment standing rules), § Deletion rule
(2026-10-19); also MEMORY.md, § How to work. This is an environment-wide
rule: the entry is a pointer only, and the owning texts carry the full rule
(confirmation flow, scope, and the reconfirmation discipline).

## MRG — Merges

### AEP-MRG-5

> "Before squash-merging, verify the merge preview actually contains the
> expected commits — a merge on a stale head silently drops newer pushes."

Before squash-merging, verify the merge preview actually contains the
expected commits — a PR's headRefOid can lag the pushed branch ref.

Owning text: AGENTS.md (environment standing rules), § GitHub PR sync
(learned 2026-10-14).

### AEP-MRG-6

> "Before merging a PR, check reviews/comments — not just CI. A Codex
> comment can land seconds before the merge."

Before merging a PR, check reviews/comments — not just CI.

Owning text: AGENTS.md (environment standing rules), § GitHub PR sync
(learned 2026-10-14).

## Pending

Named here so the gaps are visible; nothing in this section is indexed or
adjudicated.

- Contested wordings, excluded until the owner adjudicates them:
  AEP-DEL-2 (per-action approval vs an outright bar on rewriting shared
  history), AEP-MRG-2 (explicit per-PR merge tap vs conditional delegation),
  AEP-REV-5 (four vs five finding dispositions).
- The relayed-decision invariant described under Scope and posture: no
  owning text in the censused sources, so no ID has been allocated.
- Pending stability: 98 further rules are tracked in the census and enter by
  tranche pull requests as they pass 60 days unchanged or are adjudicated.

## Amendment ledger

Initial allocation, recorded at this file's creation (2026-12-20), in census
order within each family: GOV 1–39, BRN 1–7, GHG 1–7, DEL 1–3, MRG 1–8,
REV 1–17, VAL 1–6, PNL 1–19. An entry dropped after allocation retires
here; its ID is never reused.

### Retired

None yet.

### Deleted

None yet.

### Moved

None yet.

## Attribution

The machinery of this file — the citation-stub index form, the amendment
ledger shape, and the admission-test lineage referenced by the governance
rules — is adapted from systemfsoftware/constitution (Apache-2.0). That
credit applies to the machinery in every section of this file, and to
nothing else: the rule corpus indexed here is this repository's own, drawn
from its own standing texts, and carries no third-party attribution.
