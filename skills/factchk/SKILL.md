---
name: factchk
description: "Verify reality-grounded claims against external sources in both directions before they ship — could the 'absurd' be real, could the 'obvious' be false or long-established? Use whenever an artifact, or the sentence you are about to write, asserts something as plausible, realistic, absurd, novel, or impossible from intuition rather than a checked source; before relying on a factual claim in prose, a design rationale, a research claim, or a plan. Fires on metacognitive doubt — when you can't actually know, verify instead of trusting the feeling. Scans read-only, then fixes the clear errors or flags the judgment calls; leaves deliberate fiction alone."
---

Check what's asserted as real against reality — in both directions — before it ships.

## Goal

The author's "plausible / absurd / novel" is the least reliable line in any artifact. Human priors fail **both ways** — they exclude the real (desert frogs exist) and normalize the impossible (weightless crates). `factchk` scans claims presented as reality-grounded, verifies each against external sources in both directions, and fixes or flags. Its scope is a claim about *the world* — whether what's asserted as real is real — not the soundness of a validation or the survival of a whole plan.

## Workflow

1. Scan for **reality-grounded assertions** — anything leaning on "this is plausible / realistic / absurd / novel / impossible because X," including the claim you are *about to write*, not only those already on the page.
2. Verify each against **external sources** (web search, open references) in **both directions**: could the "absurd" be real? could the "obvious" or "novel" be false or long-established? If you cannot reach a source, **flag — never assert from intuition**.
3. **Fix or flag:** a mechanically-clear error (a wrong date, a misattributed source, a falsified number) → correct it with a cited source; a judgment call (a contested or interpretive claim) → surface it, don't silently rewrite.
4. Report each claim, its verdict, the source, and — for a failed claim — which direction it failed.

## Rules

- Target claims asserted **as reality-grounded**, never deliberate fiction ("in our world, boxes float" is a declared choice). When it is unclear whether a claim is an in-world choice or a real-world assertion, **flag, don't fix** — the hardest call in the skill.
- Flagging only the unrealistic catches half the errors.
- The trigger is **metacognition, not knowledge**: you can't know every domain, so the moment you are about to assert a checkable fact from a feeling, verify it instead of trusting the feeling.
- A pass that finds nothing changes nothing.

## Evidence labelling (research / eval deliverables)

A pass that ships inside a research or evaluation deliverable also declares how much evidence the deliverable's own claims rest on — in a form a checker can reject, not as authorial assertion. Every claim set (a section, or the whole deliverable when it carries one claim set) opens with a fenced block, fields in exactly this order:

    ```evidence
    level: inspected
    sources_inspected: 12
    ```

- **level** — `inspected`: the claims are directly supported by sources actually opened and read. `derived`: the claims follow from inspected material by computation or inference, but no inspected source states them directly. `asserted`: the claims rest on a single source, search snippets, or authorial assertion — labelled as such, never silently upgraded.
- **sources_inspected** — the count of unique sources actually opened and read for this claim set. Search-result snippets, duplicates, and second-hand summaries of a source do not count.
- **limitations** — one line naming the concrete gap (the uninspected primary source, the snippet-only coverage, the single-source dependence). Required by the floors below; omitted otherwise.

Cross-field floors — a label that violates one is a failed claim, fixed or flagged like any other:

1. **Top-level floor:** `level: inspected` requires `sources_inspected >= 3`. Below the floor the level is `derived` or `asserted`, however confident the prose sounds. The count is necessary, not sufficient — a claim no inspected source supports is never `inspected` at any count.
2. **Limitations above the floor:** at or above the floor, a level below `inspected` requires a non-empty, specific `limitations` line. A bare downgrade with no named gap is invalid — a count never cures a coverage gap, so the gap gets named.

The block is the deliverable's durable evidence record: it lives in the artifact itself, so a later audit reads the claim set's strength from the artifact rather than from the author's say-so. This section is the convention only — a validator that enforces the floors mechanically is the follow-on, not part of the pass.

## Verification

Before finishing: every verdict traces to a citable external source, not a reworded prior intuition — and the report reads as fixes-vs-flags, not restated intuitions. In a research or eval deliverable, every claim set also carries its evidence block with the floors satisfied.
