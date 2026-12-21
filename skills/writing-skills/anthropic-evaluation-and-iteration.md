# Anthropic best practices — evaluation and iteration

The full evaluation format and the Agent A / Agent B development process behind the summary in [anthropic-best-practices.md](anthropic-best-practices.md). Open when building evaluations for a Skill, or when setting up an iterative test-and-refine cycle.

## Contents

- Evaluation structure
- Creating a new Skill with Agent A and Agent B
- Iterating on an existing Skill
- Gathering team feedback
- What to observe

## Evaluation structure

```json
{
  "skills": ["pdf-processing"],
  "query": "Extract all text from this PDF file and save it to output.txt",
  "files": ["test-files/document.pdf"],
  "expected_behavior": [
    "Successfully reads the PDF file using an appropriate PDF processing library or command-line tool",
    "Extracts text content from all pages in the document without missing any pages",
    "Saves the extracted text to a file named output.txt in a clear, readable format"
  ]
}
```

This is a data-driven evaluation with a simple testing rubric. Anthropic does not currently provide a built-in way to run these evaluations — users create their own evaluation system. Evaluations are the source of truth for measuring Skill effectiveness.

Evaluation-driven development, in full:

1. **Identify gaps**: Run the agent on representative tasks without a Skill. Document specific failures or missing context.
2. **Create evaluations**: Build three scenarios that test these gaps.
3. **Establish baseline**: Measure the agent's performance without the Skill.
4. **Write minimal instructions**: Create just enough content to address the gaps and pass evaluations.
5. **Iterate**: Execute evaluations, compare against baseline, and refine.

## Creating a new Skill with Agent A and Agent B

Work with one instance ("Agent A") to create a Skill that other instances ("Agent B") will use. Agent A helps design and refine the instructions; Agent B tests them in real tasks. This works because the models understand both how to write effective agent instructions and what information agents need.

1. **Complete a task without a Skill.** Work through a problem with Agent A using normal prompting. As you work, you naturally provide context, explain preferences, and share procedural knowledge. Notice what information you repeatedly provide.
2. **Identify the reusable pattern.** After completing the task, identify what context you provided that would be useful for similar future tasks. Example: in a BigQuery analysis you might have provided table names, field definitions, filtering rules (like "always exclude test accounts"), and common query patterns.
3. **Ask Agent A to create the Skill.** For example: "Create a Skill that captures this BigQuery analysis pattern we just used. Include the table schemas, naming conventions, and the rule about filtering test accounts." Modern agents understand the Skill format and structure natively — you do not need a special system prompt or a "writing skills" skill; simply ask the agent to create a Skill and it will generate properly structured SKILL.md content with appropriate frontmatter and body.
4. **Review for conciseness.** Check that Agent A has not added unnecessary explanations. Ask, for example: "Remove the explanation about what win rate means — the agent already knows that."
5. **Improve information architecture.** Ask Agent A to organize the content more effectively, for example: "Organize this so the table schema is in a separate reference file. We might add more tables later."
6. **Test on similar tasks.** Use the Skill with Agent B — a fresh instance with the Skill loaded — on related use cases. Observe whether Agent B finds the right information, applies rules correctly, and handles the task successfully.
7. **Iterate based on observation.** If Agent B struggles or misses something, return to Agent A with specifics: "When the agent used this Skill, it forgot to filter by date for Q4. Should we add a section about date filtering patterns?"

You provide domain expertise, Agent A understands agent needs, Agent B reveals gaps through real usage, and iterative refinement improves the Skill based on observed behavior rather than assumptions.

## Iterating on an existing Skill

Alternate between working with Agent A (refining), testing with Agent B (real work), and observing Agent B's behavior.

1. **Use the Skill in real workflows.** Give Agent B, with the Skill loaded, actual tasks, not test scenarios.
2. **Observe Agent B's behavior.** Note where it struggles, succeeds, or makes unexpected choices. Example observation: "When I asked Agent B for a regional sales report, it wrote the query but forgot to filter out test accounts, even though the Skill mentions this rule."
3. **Return to Agent A for improvements.** Share the current SKILL.md and describe what you observed: "I noticed Agent B forgot to filter test accounts when I asked for a regional report. The Skill mentions filtering, but maybe it's not prominent enough?"
4. **Review Agent A's suggestions.** Agent A might suggest reorganizing to make rules more prominent, using stronger language like "MUST filter" instead of "always filter", or restructuring the workflow section.
5. **Apply and test changes.** Update the Skill with Agent A's refinements, then test again with Agent B on similar requests.
6. **Repeat based on usage.** Continue the observe–refine–test cycle as new scenarios appear.

## Gathering team feedback

1. Share Skills with teammates and observe their usage.
2. Ask: Does the Skill activate when expected? Are the instructions clear? What's missing?
3. Incorporate feedback to address blind spots in your own usage patterns.

## What to observe

- **Unexpected exploration paths** — the agent reads files in an order you did not anticipate; the structure may not be as intuitive as you thought.
- **Missed connections** — the agent fails to follow references to important files; the links may need to be more explicit or prominent.
- **Overreliance on certain sections** — if the agent repeatedly reads the same file, consider whether that content should be in the main SKILL.md instead.
- **Ignored content** — if the agent never accesses a bundled file, it might be unnecessary or poorly signalled in the main instructions.

The `name` and `description` in the metadata are particularly critical: agents use them when deciding whether to trigger the Skill for the current task, so they must clearly describe what the Skill does and when it should be used.
