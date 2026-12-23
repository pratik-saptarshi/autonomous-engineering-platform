---
name: governance-rule-census
description: Census standing rules into a classified citation-stub index and a searchable store, holding contested and sourceless rules out of both. Use when standing rules are scattered across AGENTS.md, MEMORY.md, skills and lane notes, before any index or store of them is built or extended.
---

# Governance Rule Census

> Installed live 2026-12-21 from pattern-mining candidate A25, approved by Pratik in the Pattern mining lane.

## Rule

A census of standing rules is finished only when it can
name the items it could not settle: a census that cannot
name its contested items and its sourceless gaps has not
finished, however many rules it has collected. Contested
wordings and gaps are held out of every store — they are
named in the census output so a reader can see exactly
what was withheld and why, but they are not published
and they are not inscribed, because publishing or
inscribing a wording whose text is still in dispute, or
a claim that has no source text at all, would give that
wording the authority of a settled rule it has not
earned. Only index-ready rules are published, and only
as citation stubs — a pointer to the source plus a short
operative statement, never full text — so the published
index sends a reader back to the governing source
instead of becoming a second, competing source of its
own. Files stay the pointer layer, and NeuroStrata is
the searchable store: the census keeps those two roles
separate, with the files carrying the pointers and the
store carrying the searchable entries, and neither role
is allowed to stand in for the other.

## Procedure

1. Enumerate every governing source — AGENTS.md,
   MEMORY.md, skill files, and lane notes — and extract
   candidate rules from each one. The enumeration comes
   first and is complete before extraction begins, so a
   rule is never missed because its source was never
   looked at, and no source is skipped because its rules
   were expected to duplicate another source's.
2. Assign each rule a permanent ID. IDs are never
   reused: an ID retired with a superseded, withdrawn,
   or held-out rule stays retired, so a citation to an
   ID can never come to point at a different rule later.
3. Record one census row per rule using the companion
   census-row template. One row per rule, with no rule
   carried only in prose around the rows, keeps the
   census countable and makes every later count a count
   of rows rather than a count of mentions.
   (template: `census-row-template.md` in this skill's directory)
4. Classify each rule as exactly one of `index-ready`,
   `pending-stability`, or `contested`. A rule takes one
   class and only one: a rule whose wording is still
   settling is `pending-stability`, a rule whose wording
   is disputed is `contested`, and only a rule that is
   neither is `index-ready`.
5. Hold out every `contested` rule and every sourceless
   gap — a rule-shaped claim with no source text, the
   FM-1 shape — from publication and inscription alike,
   named in the census output. The hold-out is named,
   not silent: each withheld item appears in the output
   as withheld, so the absence of a rule from the index
   and the store is a recorded decision, not an omission
   a later reader has to guess at.
6. Publish the `index-ready` set as a citation-stub
   index. Only that set is published, and only in stub
   form — pointer plus short operative statement — so
   the index never carries the full text of a rule and
   never carries a rule whose class is anything other
   than `index-ready`.
7. Inscribe the non-contested set into NeuroStrata per
   the `neurostrata_memory` lesson-entry gate,
   dedupe-search first and verify retrievable after.
   Inscription follows the gate rather than bypassing
   it, and an entry that cannot be retrieved afterwards
   is not counted as inscribed.
8. Report counts by class from the census rows
   themselves, never from a hand summary. The rows are
   the record: if a reported count and a count of the
   rows disagree, the rows are what is corrected
   against, and the summary is what is wrong.

## Boundary

- `census-to-standing-check` converts a *defect class in
  code* into a machine-checked standing check — this
  census’s objects are standing rules and its output is
  an index plus a store, not a check. The two share the
  word census and nothing else: one enumerates sites of
  a defect in code and leaves a check behind, the other
  enumerates rules across governing texts and leaves an
  index and a store behind.
- `neurostrata_memory` governs what is worth remembering
  and the inscription gate — this skill supplies the
  census, classification, and hold-out discipline that
  decides *which* rules reach that gate. Rules arrive at
  the gate already classified and already filtered, so
  the gate is never asked to decide the census questions
  — contested or not, sourced or not — on its own.
- The rule-admission test (D1′) decides whether a
  candidate rule may be admitted at all — this skill
  runs after admission questions are settled and does
  not admit rules. A rule that has not passed admission
  is not this census’s to promote, and a rule this census
  classifies has already had its admission settled
  elsewhere.

## Evidence

- 2026-12-19, Eng — AEP: the panel KILLed the v1
  full-text register; D1′ and D2′ were adopted.
- 2026-12-20, Eng — AEP: census of 106 rules — 5
  index-ready (DEL-1, MRG-5/6, GOV-38/39), 3 contested
  (MRG-2, REV-5, DEL-2), and 98 pending-stability, plus
  the FM-1 gap; PR #308 merged; 103 entries inscribed
  into the NeuroStrata `aep` namespace, 107 with the
  older queue, with 0 duplicates and 0 failures, verified
  retrievable; the contested 3 and FM-1 were held out.
- 2026-12-21, Eng — AEP: the open-ontologies deep dive
  corrected the record — GOVERNANCE.md carries only the
  5 entries, and the census lives lane-side in
  `census-rows.json`; the B-A index-integrity test was
  accepted for the next tranche PR.

The demonstrating evidence for this skill is the Eng — AEP governance execution of 2026-12-19 – 2026-12-21; the pattern-mining report that surfaced the candidate is not cited as evidence, per the rule-admission test (D1′).
