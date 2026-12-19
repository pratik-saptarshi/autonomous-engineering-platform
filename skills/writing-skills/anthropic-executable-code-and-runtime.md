# Anthropic best practices — executable code and runtime

Detail for Skills that ship scripts, behind the summary in [anthropic-best-practices.md](anthropic-best-practices.md). Open when a Skill includes executable code, or when checking how the runtime loads files and runs scripts.

## Contents

- Solve, don't punt — code
- Justified constants — code
- Utility scripts — worked example
- Visual analysis
- Plan-validate-execute, in detail
- Package dependencies by platform
- Runtime environment, in detail
- MCP tool references
- Stating dependencies

## Solve, don't punt — code

Good — errors are handled explicitly:

```python
def process_file(path):
    """Process a file, creating it if it doesn't exist."""
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        # Create file with default content instead of failing
        print(f"File {path} not found, creating default")
        with open(path, 'w') as f:
            f.write('')
        return ''
    except PermissionError:
        # Provide alternative instead of failing
        print(f"Cannot access {path}, using default")
        return ''
```

Bad — the script just fails and leaves the agent to figure it out:

```python
def process_file(path):
    # Just fail and let the agent figure it out
    return open(path).read()
```

## Justified constants — code

Good — every value carries its reason (Ousterhout's law: if you don't know the right value, the agent cannot determine it either):

```python
# HTTP requests typically complete within 30 seconds
# Longer timeout accounts for slow connections
REQUEST_TIMEOUT = 30

# Three retries balances reliability vs speed
# Most intermittent failures resolve by the second retry
MAX_RETRIES = 3
```

Bad — magic numbers: `TIMEOUT = 47  # Why 47?` and `RETRIES = 5  # Why 5?`

## Utility scripts — worked example

````markdown
## Utility scripts

**analyze_form.py**: Extract all form fields from PDF

```bash
python scripts/analyze_form.py input.pdf > fields.json
```

Output format:
```json
{
  "field_name": {"type": "text", "x": 100, "y": 200},
  "signature": {"type": "sig", "x": 150, "y": 500}
}
```

**validate_boxes.py**: Check for overlapping bounding boxes

```bash
python scripts/validate_boxes.py fields.json
# Returns: "OK" or lists conflicts
```

**fill_form.py**: Apply field values to PDF

```bash
python scripts/fill_form.py input.pdf fields.json output.pdf
```
````

Make clear in the instructions whether the agent should execute the script (most common: "Run `analyze_form.py` to extract fields") or read it as reference (for complex logic: "See `analyze_form.py` for the field extraction algorithm"). Execution is preferred for most utility scripts because it is more reliable and efficient.

## Visual analysis

When inputs can be rendered as images, have the agent analyze them:

````markdown
## Form layout analysis

1. Convert PDF to images:
   ```bash
   python scripts/pdf_to_images.py form.pdf
   ```

2. Analyze each page image to identify form fields
3. The agent can see field locations and types visually
````

You need to write the `pdf_to_images.py` script yourself. Agent vision helps it understand layouts and structures.

## Plan-validate-execute, in detail

When agents perform complex, open-ended tasks, they can make mistakes. The plan-validate-execute pattern catches errors early: the agent first creates a plan in a structured format, validates that plan with a script, and only then executes it.

Example: updating 50 form fields in a PDF from a spreadsheet. Without validation the agent might reference non-existent fields, create conflicting values, miss required fields, or apply updates incorrectly. The fix is the PDF form filling workflow (see anthropic-examples-and-patterns.md) with an intermediate `changes.json` added: analyze → **create plan file** → **validate plan** → execute → verify.

Why it works:

- **Catches errors early** — validation finds problems before changes are applied.
- **Machine-verifiable** — scripts provide objective verification.
- **Reversible planning** — the agent can iterate on the plan without touching originals.
- **Clear debugging** — error messages point to specific problems.

Use it for batch operations, destructive changes, complex validation rules, and high-stakes operations. Make validation scripts verbose, with specific error messages like "Field 'signature_date' not found. Available fields: customer_name, order_total, signature_date_signed", so the agent can fix the issue.

## Package dependencies by platform

Skills run in the code execution environment with platform-specific limitations:

- **claude.ai**: can install packages from npm and PyPI and pull from GitHub repositories.
- **Anthropic API**: has no network access and no runtime package installation.

List required packages in SKILL.md and verify they are available — see the code execution tool documentation at <https://platform.claude.com/docs/en/agents-and-tools/tool-use/code-execution-tool>

## Runtime environment, in detail

Skills run in a code execution environment with filesystem access, bash commands, and code execution capabilities. For the conceptual explanation, see "The Skills architecture" in the Skills overview: <https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview#the-skills-architecture>

How agents access Skills:

1. **Metadata pre-loaded** — at startup, the name and description from all Skills' YAML frontmatter are loaded into the system prompt.
2. **Files read on demand** — agents use file-reading tools to access SKILL.md and other files from the filesystem when needed.
3. **Scripts executed efficiently** — utility scripts run via bash without loading their full contents into context; only the script's output consumes tokens.
4. **No context penalty for large files** — reference files, data, or documentation consume no context tokens until actually read.

Authoring consequences:

- **File paths matter** — agents navigate the skill directory like a filesystem. Use forward slashes (`reference/guide.md`), not backslashes.
- **Name files descriptively** — `form_validation_rules.md`, not `doc2.md`.
- **Organize for discovery** — structure directories by domain or feature: `reference/finance.md`, `reference/sales.md`, not `docs/file1.md`, `docs/file2.md`.
- **Bundle comprehensive resources** — complete API docs, extensive examples, and large datasets are fine; there is no context penalty until they are accessed.
- **Prefer scripts for deterministic operations** — write `validate_form.py` rather than asking the agent to generate validation code.
- **Make execution intent clear** — "Run `analyze_form.py` to extract fields" (execute) versus "See `analyze_form.py` for the extraction algorithm" (read as reference).
- **Test file access patterns** — verify the agent can navigate the directory structure by testing with real requests.

Example of the filesystem model in action:

```text
bigquery-skill/
├── SKILL.md (overview, points to reference files)
└── reference/
    ├── finance.md (revenue metrics)
    ├── sales.md (pipeline data)
    └── product.md (usage analytics)
```

When the user asks about revenue, the agent reads SKILL.md, sees the reference to `reference/finance.md`, and reads just that file. `sales.md` and `product.md` stay on the filesystem, consuming zero context tokens until needed. This filesystem-based model is what enables progressive disclosure.

For complete technical details, see "How Skills work" in the Skills overview: <https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview#how-skills-work>

## MCP tool references

If a Skill uses MCP (Model Context Protocol) tools, always use fully qualified tool names to avoid "tool not found" errors.

Format: `ServerName:tool_name`

```markdown
Use the BigQuery:bigquery_schema tool to retrieve table schemas.
Use the GitHub:create_issue tool to create issues.
```

`BigQuery` and `GitHub` are MCP server names; `bigquery_schema` and `create_issue` are the tool names within those servers. Without the server prefix, agents may fail to locate the tool, especially when multiple MCP servers are available.

## Stating dependencies

Bad — assumes installation: "Use the pdf library to process the file."

Good — explicit about dependencies:

````markdown
Install required package: `pip install pypdf`

Then use it:
```python
from pypdf import PdfReader
reader = PdfReader("file.pdf")
```
````
