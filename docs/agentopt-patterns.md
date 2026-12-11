# AgentOpt patterns in AEP

## Purpose and provenance

This document records the guidance adopted from the 2026-12-07 evaluation of
Microsoft's AgentOpt series (SkillOpt, SkillOpt-Sleep, FreeHand, EvalOpt,
SkillLens, Resource2Skill, EnvOpt). Of the seven projects, two contributed
guidance: FreeHand (harness patterns, Part 1) and EvalOpt (gate design,
Part 2). FreeHand's verdict was ADAPT, pattern-only; EvalOpt and the other
five projects were REJECT / reference-only, with EvalOpt's gate design
recorded as borrowings. No code from any of the seven is adopted — the
FreeHand runtime and the EvalOpt package are not used. The patterns below
are adapted to this platform's surfaces, not copied.

## Part 1 — Harness patterns (from FreeHand)

### P1: Per-turn meter line

After every turn, a lane appends one line to its own context: turn number,
current context size, tokens used (with cached share), cost so far, and
elapsed time. The line is a self-awareness signal the lane itself can act on
— a lane that can see its spend and context pressure can pace itself and
flag a runaway loop early. It needs no runtime support and works on any
model tier, which is why it is the first pattern adopted here.

### P2: Prescription scales with the routed model tier

Keep harness prompts descriptive and minimal; procedure belongs in skills,
not in the harness prompt. Apply this conditionally. Prescriptive scaffolding
is a crutch for weaker models and a constraint only at the frontier, and
FreeHand's own reported results reverse at lower tiers — with lower-tier
models, first-party harnesses beat it. So: shrink prescriptive prompting as
the routed model tier rises. Do not strip scaffolding from lanes on lower
tiers on the strength of frontier-tier evidence.

### P4: Model-set timeouts inside hard bounds; long jobs detached

A lane may set a per-command timeout, but only inside hard bounds the
harness sets — in FreeHand's implementation, 1–86400 seconds per call with a
120-second default. The bound is part of the pattern, not an afterthought:
the model chooses inside limits it cannot widen. Long-running work starts
detached and is polled through its log; a lane does not hold a turn open
waiting on a job.

### P6: Subprocess environment policy with secret scrubbing

Shell-running lanes run under a declared environment policy: variables
matching secret patterns (`*KEY*`, `*SECRET*`, `*TOKEN*`) are scrubbed from
subprocess environments by default, and a variable is passed through only
when the lane's task explicitly requires it. This states, as a rule a lane
can be given verbatim, the credential discipline this platform already
practises.

## Part 2 — Gate-design reference (from EvalOpt)

Any local gate that selects among candidate artefacts — skills, prompts,
evaluator rules — by scoring them against held-out data answers to this
reference. It is adapted from EvalOpt's FIT/CHECK/CONFIRM design, verified in
that project's code during the evaluation.

### The three-split discipline

- **FIT** is the only split anything is fitted on. It is fully adaptive: the
  proposer may iterate against it freely. Nothing is ever selected on FIT.
- **CHECK** gates each proposed change within an iteration, and separates
  two questions. Implementation: does the change actually do what it claims?
  A blind second reader — who sees both outputs but not which was chosen —
  re-reads the cited examples, and the change must move at least `min_moved`
  (default 5%) of the direction's CHECK pairs. Effectiveness: on the cases
  the change actually changed, is it better than worse, with no significant
  harm outside its target class?
  A change that fails implementation cannot be kept for score movement it
  did not cause.
- **CONFIRM** is the held-out selection set, touched only at selection
  events, when a candidate is compared against the incumbent best and
  replaces it only on a win. The proposer receives the outcome and the
  retained best score — never case-level CONFIRM records.

Splits are input-disjoint by construction: partition by input identity
under a fixed rule implemented in code, never by convention or by hand.

### The yardstick

A local validation gate is asked four questions:

- **Y1.** Is the selection set input-disjoint from the fitting set by
  construction — a rule in code — not by convention?
- **Y2.** Is fitting confined to the fitting split, with the selection set
  touched only at discrete selection events?
- **Y3.** Is repeated selection on the same set priced (α-spending or an
  equivalent), or is the bar flat however many candidates are tried?
- **Y4.** Does the proposer see case-level selection-set records, or only
  outcomes?

### Repeated selection is priced — and the caveat that travels with it

Under α-spending, the k-th selection made on the same CONFIRM set must
clear z ≥ Φ⁻¹(1 − α_c/[k(k+1)]), where α_c derives from the base
threshold. The schedule is summable: since 1/[k(k+1)] = 1/k − 1/(k+1),
the allocations telescope, and the spend over the first n selections
totals α_c(1 − 1/(n+1)) — at most α_c however many selections are made.
The first selection is allocated α_c/2. Each successive selection faces
a higher bar, which converts reuse of one held-out set from silent
multiple-comparison inflation into an explicitly priced budget.

The caveat, recorded during the evaluation as divergence D-EO1: in
EvalOpt's own code this correction is a default, not an invariant. A
`--no-spend` switch disables it, after which every selection faces the flat
base threshold; and the cross-run selection counter is an operator-declared
value, not enforced state. A local implementation must therefore keep the
correction on — no opt-out — and keep the selection counter in enforced
state. Without those two properties, the pricing is only as honest as the
operator.

Three limits stay on the record. CONFIRM is still one reused set: a spending
budget, not a fresh holdout per selection. Splits drawn from one label pool
share that pool's biases, however cleanly they are partitioned. And the
judge and the proposing agent default to the same model, so the gate's
independence runs from the search — not from the label pool or the judge.

### Independent rerun of pilot results

Recommendation: a pilot result obtained on this managed VM should be
corroborated by an independent rerun of the same frozen registration on an
unmanaged VM, or another machine with a more flexible management/runtime
posture, under the same protocol and the same pass bars. A PASS here
certifies the mechanism in this environment; the rerun tests whether the
result is environment-bound. A FAIL here that is plausibly attributable to
managed-runtime constraints — resource ceilings, sandboxing, egress
posture — should be re-measured there before the question is treated as
closed. This is a recommendation, not a requirement or a condition on any
verdict.
