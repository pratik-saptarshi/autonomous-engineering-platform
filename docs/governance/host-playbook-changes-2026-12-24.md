# Host engineering playbook: changes of 2026-12-24

A sanitized record of the three changes made to the host-wide engineering
playbook on 2026-12-24 (versions 1.8 to 1.10). The playbook itself is host
configuration and is not committed here. Workspace paths, approval entries,
toolchain fingerprints and evidence locations are left out on purpose.

Each change was approved by the playbook owner before it was applied.

## How a playbook change is made

1. The owner approves the specific change.
2. The current playbook is backed up next to it, under its version and date.
3. The text is edited, the version is raised and a dated change note records
   what changed and what did not.
4. The checksum file beside the playbook is updated and checked.
5. A pinned fingerprint is never updated only to silence a mismatch.

## 1.8: delegated model and provider selection

Delegated agents, review panels and review lanes prefer zero-cost models, and
price is checked before spending. Paid models need the owner's explicit
approval. When a free model fails, only the failed reviewers are relaunched on
another configured provider; there is no silent paid retry.

Reason: paid delegates exhausted a monthly budget and some free endpoints
returned provider errors. No component code or routing changed.

## 1.9: one scoped build-configuration approval

The build supervisor refuses a repository `.cargo/config.toml` that sets a
compiler wrapper unless that exact file, in that exact workspace, is approved.
One approval was added for one remediation workspace, with the same file
contents as an earlier approval. Supervisor logic and the other approvals did
not change. Regression cases were written first and failed on the old state.

## 1.10: job and pull request folder names

Added to the section on source and worktree protection:

> Every job-specific or PR-specific folder created by an agent or engineer,
> including throwaway ones (worktree, clone, scratch copy, review lane,
> evidence folder), MUST be named with the repository acronym and the milestone
> or story/issue code, optionally followed by the PR number and purpose:
> `<repo>-<milestone-or-issue>[-pr<N>][-purpose]`, for example `ns-m4p0a-pr995`
> or `ns-881-macos-build`. Delegated agents MUST be told this rule. Existing
> folders are not renamed or removed under this rule, and a matching or
> non-matching name is never evidence that a folder is disposable.

This is a text change only.

## Not covered here

The rule is enforced by instruction, not by a hook or script. Nothing checks a
folder name today.
