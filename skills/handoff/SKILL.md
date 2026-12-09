---
name: handoff
description: Compact the current conversation into a handoff document for another agent to pick up.
argument-hint: "What will the next session be used for?"
disable-model-invocation: true
fork_of: "mattpocock/skills"
fork_version: 1
---

Write a handoff document summarising the current conversation so a fresh agent can continue the work. Save it to the project's own handoff file: if the project already keeps a handoff or status file, update that file in place instead of creating a new temporary document; if the project keeps none, write one `HANDOVER.md` at the repo root and rewrite it in place on later handoffs. The file states what is true now, not the history of how it got there.

Include a "suggested skills" section in the document, naming which skills the next agent should call the Skill tool for.

Do not duplicate content already captured in other artifacts (specs, plans, ADRs, issues, commits, diffs). Reference them by path or URL instead.

Redact any sensitive information, such as API keys, passwords, or personally identifiable information.

If the user passed arguments, treat them as a description of what the next session will focus on and tailor the doc accordingly.

## Session-state reconciliation (harvested addition)

*Provenance: delta-harvested 2026-12-08 from `handover` in phuryn/product-engineering @ 7c4b8e3 (MIT), dropped at ~65% overlap with this skill. Only the non-overlapping remainder was taken; the harvest record is in ~/workspace/Git-SCM/research/phuryn/delta-harvest-packet-2026-12-08.html.*

An inherited report is a claim — this session's own memory included. Before writing the document:

- **Reconcile with the disk.** Read `git status`, the current branch, the commits made this session, and the files the work touched. Name uncommitted work as uncommitted.
- **Account for everything this session started.** Each background job, server, watcher, and build is still running, finished (give its exit code), or gone. Note what is still running, where its log is, and how to stop it.
- **Correct state files the disk contradicts.** If a plan's status lines, a status board, or an earlier handoff disagrees with the disk, correct those lines rather than copying them.

In the document itself:

- **Evidence, not intentions.** Record what was actually run and observed: the command, its exit code, the number, the verdict. Mark anything unverified as unverified.
- **Open decisions carry an owner.** For each one: the options, your recommendation, and whose decision it is.
- **Point to secrets, never paste them.** Where the next session will need one, name where it is kept; the value never enters the document.
- **End with one concrete next action** — a command to run or a file to open, never "continue" — and the starting line the next session should be given.

The document works if a fresh session, given only it, can say what the work is for, what is verified and what is not, and run the next action without asking what happened.
