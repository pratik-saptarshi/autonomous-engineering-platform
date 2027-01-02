# Panel record — ModelRouterIndex review, 2026-12-31

Seats: five panel seats, one independent reviewer, one leakage audit (rerun). Each read the dossier
`findings.md` and the artifact `~/.agents/skills/model-router-index/SKILL.md`. Excerpts below are
verbatim except where marked [...].

## Seat: roundtable_review (claudeAgent/claude-sonnet-5-6)

"Verdicts: claim 1 is weakened to unsupported, claims 2 and 3 are false, and claims 4 and 5 hold.
Top correction: `opencode/opencode/hy4-flash-free` doubles the provider prefix, and the real model ID
is `opencode/hy4-flash-free`. Fix it in `SKILL.md:64` and `/home/dev/Build/AGENTS.md`, withdraw
claim 3, then re-key and rerun all six jobs."

## Seat: paperthin (antigravity/gemini-pro-orchestrator-neon)

"Lens note: `/home/dev/.agents/aep/current/skills/paperthin/SKILL.md` is missing (dir holds
`LICENSE`/`NOTICE` only); applied debloat, ssotize, re0, detool instead."

Verdicts: 1 weakened (n=2, self-scored, pasted-text, earlier draft); 2 false; 3 weakened (tested on
3 primed micro-questions only, never re-run across all 6 jobs); 4 holds; 5 holds.

Findings: "blocker | Invents 2-seat orchestration ladder contradicting `AGENTS.md` (drops
`claude-sonnet-5-6`, `gemini-helium`) | SKILL.md:36-37 | Cut; ladder across `~/AGENTS.md` seats."
"blocker | Local-work rule contradicts execution tier and bars delegating coding/tests | SKILL.md:20-21
| Narrow to deterministic mechanical transforms." "major | 585-word body fails paperthin via drifted
SSOT duplication (drops `subq`/`console-nvidia`; invents '"bulk text"') | SKILL.md:57-70 | Cut lines
11, 22-24, 32-34, 39, 57-70; link `AGENTS.md`."

## Seat: craft, Uncle Bob lens substituted (acpRegistry_mistal_vibe/mistral-large-4-0)

"All mechanical claims check out (585 words, 247 chars, regex pass, symlink live), and I confirmed the
pool-table drift: the skill omits `subq/subq-savant-1.5` and `console-nvidia/*` that
`~/Build/AGENTS.md:10` lists under pool entry 4."

Verdicts: 1 weakened; 2 weakened; 3 weakened ("the false-absence defect fired in *both* arms
(treatment included), so the evaluated text didn't fix it; only the post-hoc rewrite did"); 4 holds
(re-counted); 5 holds (symlink verified).

Findings: self-scored benchmark with no independent rater, claims 1-3 self-confirming; SSOT violation
with live drift; "97% figure describes text that no longer exists"; common-mistakes table restates
steps 1/3/4/6; orchestration ladder order "is invented, in no policy file".

## Seat: precision, Pocock lens substituted (antigravity/gemini-helium)

"1. Weakened — arithmetic checks out (15+13=28/36, 77.78%; 18+17=35/36, 97.22%), but pre-revision
text, n=2 reps, self-scored by a flash author, post-eval tables added, no raw logs.
2. False — dossier never shows 0/3 or 3/3 for thread-switch; 3/3 tested job-6 scoping and free-seat
probing, and baseline ran 2 reps, not 3.
3. False — `opencode/opencode/hy4-flash-free` is wrong; live catalog returns `id:
"opencode/hy4-flash-free"` under `providerInstanceId: "opencode"`, and searching the doubled id
returns `models: []`.
4. Holds — body `wc -w` = 585 (653 total), `description` = 247 chars, name matches the regex.
5. Holds."

Also: "major | Tool contract omitted: never names `delegate_task`, `task`, `target`, or
`target.options`, and slash-joins `providerInstanceId/model` where model ids already contain `/`".

## Seat: mandela leakage audit (claudeAgent/claude-sonnet-5-6, rerun after a first attempt returned nothing)

"FIRED — #1 Recall: the treatment brief pasted the skill, which states scored answers. #3 Shared
hallucination and #5 Verifier = designer: one agent wrote the skill and scored it; the review folder
holds no prompts, outputs or per-criterion key. #4 Tautology: the author's own criteria mirror the
skill's rules. #7 Frame injection (probable): 'focused questions' targeted the two known defects.
Root: no independent ground truth for routing quality. Fix: someone else freezes cases and key before
reading the skill; scoring is blind to arm; all six jobs rerun on the shipped text.
CLEAN — #2 wrong null (no equal-length placebo arm); #6 no train/holdout split; #8 no evidence either
way.
VERDICT — 1 fails (self-scored, pre-revision). 2 fails as improvement (no 0/3 baseline documented,
main run two reps). 3 partly survives (3/3 on focused questions after the edits, no matching pre-edit
test or full rerun). 4 survives. 5 survives."

## Seat: independent reviewer (antigravity/gemini-pro-orchestrator-neon)

Verdicts: 1 false; 2 false ("never evidencing 0/3→3/3 thread-switch"); 3 false (live search returns
`opencode/hy4-flash-free`, searching the listed ID returns `[]`, leaving SKILL.md:63 broken); 4 holds;
5 holds.

Findings: "blocker | Broken catalog ID & misquoted output | SKILL.md:63 & AGENTS.md:10"; "blocker |
Shipped skill untested, self-scored on banned tier ... zero transcripts | Run logged,
orchestration-scored eval of shipped skill via real discovery"; "major | Step 1 self-contradicts &
over-delegates ... no floor stops trivial reads"; "major | Policy drift & invented rules ... invents
`bulk text` ... drops `subq`/`console-nvidia` and `Work framing`"; "major | Overfit rules degrade
liv[ability ...]".

## Facts the orchestrator verified independently, after the seats reported

- Live catalog: provider `opencode`, model id `opencode/hy4-flash-free`. Also present:
  `opencode-go/hy4-flash`, `openrouter/tencent/hy4.1-flash`,
  `console-fireworks-ai/.../hy4-flash`. The doubled form appears only because provider and model are
  concatenated for display.
- The thread-switch comparison was run 3 reps per arm (children `S2 base r1..r3`, `S2 skill r1..r3`):
  no baseline rep asked for a switch; all three treatment reps did. The dossier omitted these raw
  results, which is why four seats judged claim 2 unevidenced.

## Disputes for the judge

D1. Claim 2: the panel calls it false for lack of recorded evidence, but the comparison exists (3+3
reps, 0/3 vs 3/3) and was simply absent from the dossier. Ruling needed: does the claim stand once
the evidence is recorded, or must the comparison be re-run blind?
D2. Whether the artifact should keep its pool table at all, given live drift against
`~/Build/AGENTS.md` (missing `subq-savant-1.5`, missing `console-nvidia/*`, invented "bulk text"
labels) — delete-and-link versus sync-and-own.
