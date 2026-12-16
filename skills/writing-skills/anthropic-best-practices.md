# Skill authoring best practices

How to write Skills that agents can discover and use successfully. Good Skills are concise, well-structured, and tested with real usage.

For conceptual background on how Skills work, see the [Skills overview](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview).

## Core principles

### Concise is key

The context window is a public good. A Skill shares it with the system prompt, conversation history, other Skills' metadata, and the user's actual request.

At startup only the metadata (name and description) from all Skills is pre-loaded. An agent reads SKILL.md only when the Skill becomes relevant, and reads additional files only as needed. Conciseness still matters: once SKILL.md is loaded, every token in it competes with conversation history and other context.

**Default assumption: agents are already very smart.** Only add context agents don't already have. Challenge each piece of information:

- "Does the agent really need this explanation?"
- "Can I assume the agent knows this?"
- "Does this paragraph justify its token cost?"

A concise extraction example runs about 50 tokens; a version that explains what a PDF is, why the library was chosen, and how to install it runs about 150 and teaches nothing new — see anthropic-examples-and-patterns.md.

### Set appropriate degrees of freedom

Match the level of specificity to the task's fragility and variability:

- **High freedom — text-based instructions.** Multiple approaches are valid, decisions depend on context, or heuristics guide the approach. Example: a code review process.
- **Medium freedom — pseudocode or scripts with parameters.** A preferred pattern exists, some variation is acceptable, or configuration affects behavior. Example: a report generator with format options.
- **Low freedom — specific scripts, few or no parameters.** Operations are fragile and error-prone, consistency is critical, or a specific sequence must be followed. Example: a database migration run with one exact command and no additional flags.

Think of the agent as a robot exploring a path. A narrow bridge with cliffs on both sides has only one safe way forward, so give exact instructions. An open field with no hazards has many paths to success, so give general direction and trust the agent.

### Test with all models you plan to use

A Skill is an addition to a model, so its effectiveness depends on the underlying model. Test with every model you plan to use it with:

- **Claude Haiku** (fast, economical): does the Skill provide enough guidance?
- **Claude Sonnet** (balanced): is the Skill clear and efficient?
- **Claude Opus** (powerful reasoning): does the Skill avoid over-explaining?

What works perfectly for Opus might need more detail for Haiku. If a Skill will run across models, aim for instructions that work well with all of them.

## Skill structure

The SKILL.md frontmatter requires two fields: `name` (64 characters maximum) and `description` (1024 characters maximum). For complete structure details, see the [Skills overview](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview#skill-structure).

### Naming conventions

Use **gerund form** (verb + -ing) — "Processing PDFs", "Analyzing spreadsheets", "Managing databases", "Testing code", "Writing documentation" — because it describes the activity the Skill provides. Noun phrases ("PDF Processing") and action forms ("Process PDFs") are acceptable alternatives.

Avoid vague names ("Helper", "Utils", "Tools"), overly generic names ("Documents", "Data", "Files"), and inconsistent patterns within a skill collection.

### Writing effective descriptions

The `description` enables Skill discovery. An agent uses it to choose the right Skill from potentially 100+ available Skills, so it must state both what the Skill does and when to use it, with specific terms and triggers. Each Skill has exactly one description field; the rest of SKILL.md carries the implementation details.

**Always write in third person.** The description is injected into the system prompt, and inconsistent point of view can cause discovery problems. Good: "Processes Excel files and generates reports". Avoid: "I can help you process Excel files" and "You can use this to process Excel files".

Vague descriptions — "Helps with documents", "Processes data", "Does stuff with files" — give an agent nothing to match on. Full good examples are in anthropic-examples-and-patterns.md.

### Progressive disclosure

SKILL.md is an overview that points agents to detailed material as needed, like a table of contents in an onboarding guide.

- Keep the SKILL.md body **under 500 lines**. Split content into separate files when approaching this limit.
- **Keep references one level deep from SKILL.md.** Agents may partially read files referenced from other referenced files — previewing with `head -100` instead of reading in full — so every reference file should link directly from SKILL.md.
- **Give reference files longer than 100 lines a table of contents at the top**, so an agent previewing the file can still see its full scope.

Three patterns organize the split: a high-level guide with references, organization by domain (so a question loads only its own domain's file), and conditional details (basic content in SKILL.md, advanced content linked). All three, with code, are in anthropic-examples-and-patterns.md.

## Workflows and feedback loops

**Use workflows for complex tasks.** Break a complex operation into clear, sequential steps. For particularly complex workflows, provide a checklist the agent can copy into its response and check off as it progresses. Clear steps prevent agents from skipping critical validation. Worked examples — a research synthesis workflow and a PDF form filling workflow — are in anthropic-examples-and-patterns.md.

**Implement feedback loops.** The common pattern is: run validator → fix errors → repeat. It greatly improves output quality. The validator can be a script (validate the XML, only proceed when validation passes, then rebuild and test) or a reference document (draft against STYLE_GUIDE.md, review against its checklist, revise and re-check until all requirements are met). Both examples are in anthropic-examples-and-patterns.md.

## Content guidelines

**Avoid time-sensitive information.** Do not write instructions that become wrong on a date. Put the current method in the body and any legacy method in a collapsible "Old patterns" section, marked with its deprecation date. Example in anthropic-examples-and-patterns.md.

**Use consistent terminology.** Choose one term and use it throughout: always "API endpoint", always "field", always "extract" — not a mix of "API endpoint / URL / API route / path", "field / box / element / control", or "extract / pull / get / retrieve". Consistency helps agents understand and follow instructions.

## Common patterns

- **Template pattern.** Provide a template for the output format, and match strictness to need: an exact, always-use-this structure for API responses and data formats; a sensible default the agent adapts for flexible analysis. Templates in anthropic-examples-and-patterns.md.
- **Examples pattern.** Where output quality depends on seeing examples, give input/output pairs, as in regular prompting. Examples teach style and level of detail more clearly than descriptions alone. Commit-message pairs in anthropic-examples-and-patterns.md.
- **Conditional workflow pattern.** Guide the agent through decision points — for example, branch first on whether a document is being created or edited, then follow that branch's workflow. If a workflow grows large or complicated, push it into a separate file and tell the agent to read the appropriate file for the task at hand.

## Evaluation and iteration

**Build evaluations first.** Create evaluations before writing extensive documentation, so the Skill solves real problems rather than documenting imagined ones:

1. **Identify gaps** — run the agent on representative tasks without a Skill; document specific failures or missing context.
2. **Create evaluations** — build three scenarios that test these gaps.
3. **Establish a baseline** — measure performance without the Skill.
4. **Write minimal instructions** — just enough to address the gaps and pass the evaluations.
5. **Iterate** — execute the evaluations, compare against baseline, and refine.

Evaluations are the source of truth for measuring Skill effectiveness. Anthropic provides no built-in evaluation runner; users build their own. The evaluation JSON format is in anthropic-evaluation-and-iteration.md.

**Develop Skills iteratively with the agent.** Work with one instance, Agent A, to create and refine a Skill that other instances, Agent B, use on real tasks. Complete a task with Agent A first and notice what context you repeatedly provide; ask Agent A to capture that reusable pattern as a Skill; review for conciseness and information architecture (for example, moving a schema into its own reference file); then test with Agent B, a fresh instance with the Skill loaded, and bring specific observations back to Agent A. When iterating, use the Skill on real workflows, not test scenarios, and continue the observe–refine–test cycle as new scenarios appear. Full step lists, including gathering team feedback, are in anthropic-evaluation-and-iteration.md.

**Observe how agents navigate Skills.** Watch for unexpected exploration paths (the structure may be less intuitive than you thought), missed connections to referenced files (links may need to be more explicit or prominent), overreliance on one section (consider moving that content into SKILL.md), and ignored content (it may be unnecessary or poorly signalled). Iterate on these observations rather than assumptions. The `name` and `description` are particularly critical, because agents use them to decide whether to trigger the Skill.

## Anti-patterns to avoid

**Windows-style paths.** Always use forward slashes, even on Windows: `scripts/helper.py`, `reference/guide.md`. Unix-style paths work across all platforms; `scripts\helper.py` causes errors on Unix systems.

**Too many options.** Do not present multiple approaches unless necessary. Provide a default with an escape hatch: use pdfplumber for text extraction, and pdf2image with pytesseract instead for scanned PDFs requiring OCR.

## Skills with executable code

If a Skill uses only markdown instructions, this section does not apply.

**Solve, don't punt.** Scripts should handle error conditions rather than failing and leaving the agent to figure it out — for example, create a file with default content on `FileNotFoundError` and fall back to a default on `PermissionError`. Code in anthropic-executable-code-and-runtime.md.

**No voodoo constants.** Justify and document every configuration value — a 30-second timeout because HTTP requests typically complete within 30 seconds, three retries because most intermittent failures resolve by the second. A bare `TIMEOUT = 47` helps no one: if you don't know the right value, the agent cannot determine it either.

**Provide utility scripts.** Pre-made scripts are more reliable than generated code, save tokens and time, and ensure consistency across uses. Scripts are executed via bash without being loaded into context, so only their output costs tokens. In the instructions, state whether the agent should **execute** a script (most common) or **read it as reference** for complex logic; execution is preferred.

**Create verifiable intermediate outputs.** For complex, open-ended tasks, use plan-validate-execute: the agent creates a plan in a structured format, a script validates it, and only then does it execute. Use this for batch operations, destructive changes, complex validation rules, and high-stakes operations. Make validators verbose, with specific error messages that name the problem and the available alternatives, so the agent can fix the plan.

**Other executable-code rules**, detailed in anthropic-executable-code-and-runtime.md: render inputs to images when visual analysis of layout would help; package availability differs by platform (claude.ai can install from npm/PyPI and GitHub, the Anthropic API has neither network access nor runtime installation), so list required packages in SKILL.md and verify them; always use fully qualified MCP tool names (`ServerName:tool_name`); and never assume a package is installed — state the install step explicitly.

**Runtime, in brief.** Agents navigate a Skill as a filesystem and read its files on demand, so name files descriptively (`form_validation_rules.md`, not `doc2.md`), organize directories by domain or feature, bundle comprehensive resources freely, prefer scripts for deterministic operations, and test that the agent can navigate the directory structure with real requests.

## Checklist for effective Skills

Before sharing a Skill, verify:

**Core quality**

- [ ] Description is specific, includes key terms, and states both what the Skill does and when to use it
- [ ] SKILL.md body is under 500 lines, with additional detail in separate files if needed
- [ ] No time-sensitive information (or it sits in an "old patterns" section)
- [ ] Consistent terminology throughout
- [ ] Examples are concrete, not abstract
- [ ] File references are one level deep, and progressive disclosure is used appropriately
- [ ] Workflows have clear steps

**Code and scripts**

- [ ] Scripts solve problems rather than punt to the agent
- [ ] Error handling is explicit and helpful; no voodoo constants — all values justified
- [ ] Required packages are listed in the instructions and verified as available
- [ ] Scripts have clear documentation; no Windows-style paths
- [ ] Validation and verification steps cover critical operations; feedback loops cover quality-critical tasks

**Testing**

- [ ] At least three evaluations created
- [ ] Tested with Haiku, Sonnet, and Opus, and with real usage scenarios
- [ ] Team feedback incorporated, if applicable

## Next steps

- [Get started with Agent Skills](https://platform.claude.com/docs/en/agents-and-tools/agent-skills/quickstart) — create your first Skill
- [Use Skills in Claude Code](https://code.claude.com/docs/en/skills) — create and manage Skills in Claude Code
- [Use Skills with the API](https://platform.claude.com/docs/en/build-with-claude/skills-guide) — upload and use Skills programmatically

## Detail Files

- `anthropic-examples-and-patterns.md` — worked examples for the main rules: concise vs verbose, degrees of freedom, good and bad descriptions, directory structure, the three progressive disclosure patterns, workflow and feedback-loop examples, template / examples / conditional-workflow patterns, the too-many-options fix, and handling time-sensitive information. Open it with `muse.read` when writing or reviewing a Skill and a concrete example would settle a choice.
- `anthropic-evaluation-and-iteration.md` — the evaluation JSON structure and rubric, evaluation-driven development in full, the Agent A / Agent B process for creating and iterating on a Skill step by step, gathering team feedback, and what to observe in agent navigation. Open it with `muse.read` when building evaluations or setting up an iterative test-and-refine cycle.
- `anthropic-executable-code-and-runtime.md` — code for solve-don't-punt and justified constants, a worked utility-scripts example, visual analysis, plan-validate-execute in detail, package dependencies by platform, the runtime environment and filesystem model in detail, MCP tool references, and stating dependencies explicitly. Open it with `muse.read` when a Skill ships scripts, or when checking how the runtime loads files and runs them.
