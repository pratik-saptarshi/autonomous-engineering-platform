---
name: roundtable_review
description: "Run a multi-agent adversarial review panel over code, plans, or docs with debate, claim verification, and a judge's verdict, when several independent perspectives are needed."
disable-model-invocation: true
---

# Roundtable Review

Run a multi-agent adversarial review panel over code, plans, or docs when you need several independent perspectives before a decision, not one opinion. For a single quick review, use the requesting-review skill instead.

## Set up the panel

- Classify the work first: pure code, pure plan or design, mixed content with code snippets, or documentation. The classification picks the personas and the review mode.

- Use Precise mode for code: every finding must cite a file and line number or a code snippet, and findings without concrete evidence are demoted to UNVERIFIED. Use Exhaustive mode for plans and docs: broader risk identification is allowed without line citations.

- Pick four reviewers from the registry below, matching the classification. Always include the Code Quality Auditor when the work contains any code, SQL, or config snippets.

- Gather context before launching anyone: scan the reviewed files' parent directory for docs and configs, trace imports and cross-file references, and grep for existing safety mechanisms such as guards, idempotency checks, and dry-run flags. When a finding claims something is missing, the first check is whether it already exists.

- Check git state when reviewing a branch: find how many commits behind the default branch it is and what merged since, and warn reviewers to check the default branch before claiming code is missing.

Persona registry: Correctness Hawk (bugs, logic errors, edge cases), Architecture Critic (design, coupling, extensibility), Security Auditor (vulnerabilities, injection, auth), Devil's Advocate (challenges assumptions, proposes alternatives), Feasibility Analyst (timeline and delivery realism for plans), Stakeholder Advocate (business value and user impact), Risk Assessor (failure modes, dependencies, rollout risk), Code Quality Auditor (line-by-line scrutiny of snippets), Clarity Editor (readability for docs), Technical Accuracy Reviewer (factual claims in docs), Completeness Checker (missing sections and edge cases).

- Give each persona a reasoning strategy in its brief: systematic enumeration for correctness reviewers, backward reasoning from the desired outcome for architecture and feasibility, adversarial simulation ("imagine you are an attacker") for security and risk, analogical reasoning against known failure patterns for the Devil's Advocate, and first-principles questioning for stakeholder and clarity roles.

### Variant: dossier-first idea intake

- For a non-code proposal, do not hand the panel the proposal alone. Build a first-hand evidence dossier first: verify every source claim against primary sources, and state the environment's baseline the proposal would land in.

- Seats argue against the dossier, not the pitch. The judge rules item by item — ADAPT / REJECT / ALREADY-HAVE-BETTER — in a final verdict table, and only surviving items proceed.

- Precedent: the AI-software-factory evaluation — dossier, three panel seats, judge verdict table over 6 items; only ephemeral isolation survived as ADAPT.

### Variant: output-only seat

- Add one seat that receives only the rendered or final output — the delivered document, page, or artifact exactly as its audience sees it — and never the source code, diffs, plan, or author rationale. It grades the output on its own terms: legibility, layout, prose sense, whether the artifact answers the question it exists to answer.

- Use it when the deliverable is user-facing — documents, generated pages, explainers, reports — where the defects that matter live in the rendered result, not the code behind it. Skip it for pure code with no rendered surface.

- Report its findings separately from the source-aware seats', labeled output-only, and keep the partition during debate: the seat may hear other seats' conclusions about the output, never their code-based evidence or reasoning. A defect the output-only seat catches is one every code-aware seat had the chance to rationalize away — that is the point of the seat.

- Precedent: Visualize's evidence-partitioned verifier — its Visual Design Director inspects only rendered screenshots, never the generating code ("zero code bias").

## Run independent review, then debate

- Launch all reviewers in parallel with `subagent.spawn` in a single turn, giving each the same work content, review mode, persona, and reasoning strategy. Reviewers must not see each other's output: isolation is what makes the panel an ensemble rather than one shared-context review.

- Have each reviewer write its full review to a state file under the task workspace and return only a short summary, so the orchestrator window stays usable.

- Facts first: each reviewer's state file opens with a **Non-negotiable facts** section — 3–5 facts drawn from the material under review that must hold for the work to be sound (a requirement the brief states, a behavior the code exhibits, a figure the document asserts) — written before any finding. A finding that contradicts one of the reviewer's stated facts must name the fact it falsifies. Facts come from the material, not from opinion and not from another seat's review.

- Run a private reflection round: each reviewer re-reads the source, rates confidence per finding as High, Medium, or Low, and names its most and least defensible findings.

- Run up to three debate rounds in parallel batches, each reviewer seeing the others' feedback plus unresolved points. Stop early when all disputes are minor or stylistic, and never run more than three rounds.

- After each round, summarize what resolved, what is still disputed with short source excerpts, and what is newly discovered. If a reviewer's claim cannot be traced to a source location, tag it as source not cited.

- Watch for sycophancy: if more than half of position changes move toward the majority without new evidence, say so in the next round's prompt.

- Finish with a blind final: each reviewer independently gives a score, its top three points, and a one-line verdict without seeing the others'.

- Relay owner corrections mid-flight: when the owner corrects a load-bearing fact while a panel is running, relay the correction to the coordinator the same turn — do not let the panel finish on the old basis. Have the affected items re-judged on the corrected basis, and record the supersession in the process log.

- Precedents: the subscriptions/API-access correction relayed mid-flight to the AI-software-factory panel, with item 5 re-judged three-way; the AEP+NeuroStrata targeting refinement relayed the same turn.

## Verify claims before the judge

- Run a completeness audit with one dedicated subagent that hunts only for what the whole panel missed: overlooked details, edge cases, constants, and especially temporal scope errors. When a claim excludes a time period, count every instance in the full date range and verify each one is handled.

- Verify every citation: check each reviewer claim against the source and label it VERIFIED, INACCURATE, MISATTRIBUTED, HALLUCINATED, or UNVERIFIABLE.

- Verify severity by reading the actual code behind every P0 and P1: classify each as an existing defect in current code or a plan risk that only materializes if the plan is implemented. P0 requires an existing defect, and a plan risk is at most P1. Downgrade anything overstated.

- Label every surviving finding with an epistemic label: VERIFIED, CONSENSUS, SINGLE-SOURCE, UNVERIFIED, or DISPUTED. A VERIFIED HIGH outranks a SINGLE-SOURCE CRITICAL.

- For disputes that survive debate, dispatch one verification subagent per dispute point with a budget matched to the claim: a quick grep-level check for simple facts, multi-file tracing for logic disputes, and web research only for claims depending on external domain knowledge.

- Rate the diagnosis's premises separately from the fix: list each load-bearing premise behind the diagnosis and grade it SOUND or THIN (facts confirmed but framing overstated). Correct a THIN premise on the record even when the fix itself verifies and nothing blocks — a verified fix does not validate an overstated story.

- Precedent: dap PR #212 — all four premises graded THIN, including the "ingests untrusted PDFs" urgency framing, which the evidence did not support: pdfcpu is a test-only, CI-policy-enforced dependency. The fix verified correct; the story was corrected.

## Deliver the verdict and report

- Let a final judge subagent arbitrate everything, including the verification results. The judge must reference the verification tables and the seats' non-negotiable facts lists when ruling on disagreements: the facts lists are the falsification basis, and a ruling that overturns a finding must say which stated fact it rests on.

- Re-verify any P0 or P1 the judge itself introduces against ground truth before it lands in the report.

- Write two files in the task workspace: a markdown report with the verdict, findings by severity with epistemic labels, action items, and dissent notes, plus a process log with the per-phase summaries for auditability.

- Present the verdict and the top findings to the user with the evidence attached. Never present a unanimous panel as infallible: shared-model bias means all reviewers can be wrong the same way.

- Issue a post-judge addendum when later verification refutes the judge's inputs: if post-judge verification refutes inputs the judge consumed (e.g. verdicts built on coordinator reconstructions — cited CI runs that don't exist, a function claimed present with zero grep hits), issue a dated ADDENDUM superseding exactly those verdicts, banner the report, and mark pre-addendum artefacts (HTML) as not-sole-source. The verdict form otherwise stands; superseded items become blockers/findings through the normal intake.

- Precedent: the PR #120 panel — a Phase 14 addendum superseded four Phase 13 verdicts: T2/T4 to VR_PARTIAL, the T5 no-bypass claim to VR_REFUTED (`restore_backup` does not exist in the tree), and T8 to VR_REFUTED; T5 became blocker B9.

## Available connectors

- [GitHub](/opt/hatch/connectors/github/CONNECTOR.md) for reviewing pull requests and diffs.

- Use `muse.connector_search` to find other connectors and `muse.skill_search` to find related skills.

- If nothing here fits, look on the web for a maintained API or MCP server and set it up with [Custom Connectors and MCPs](/opt/muse/skills/custom-connector-setup/SKILL.md), or build a custom connector.
