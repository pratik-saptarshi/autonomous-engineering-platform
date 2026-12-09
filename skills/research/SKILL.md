---
name: research
description: Investigate a question against high-trust primary sources and capture the findings as a Markdown file in the repo. Use when the user wants a topic researched, docs or API facts gathered, or reading legwork delegated to a background agent.
---

Spin up a **background agent** to do the research, so you keep working while it reads.

Its job:

1. Investigate the question against **primary sources** (official docs, source code, specs, first-party APIs), not a secondary write-up of them. Follow every claim back to the source that owns it.
2. Write the findings to a single Markdown file, citing each claim's source.
3. Save it where the repo already keeps such notes; match the existing convention, and if there is none, put it somewhere sensible and say where.

Keep the working path clean: the findings file carries the findings and their citations, not the history of the investigation. Provenance — search trails, dead ends, how sources were gathered — lives in a separate file or a clearly fenced section of its own, and is written or loaded only when the user asks for provenance detail or a finding flags uncertainty that has to be source-checked.
