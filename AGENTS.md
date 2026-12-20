# AGENTS.md

Operating guide for agents working in this repository.

## Rule precedence and supersession (adopted 2026-12-13)

- **Precedence ladder.** When governing texts conflict, the higher level wins: (1) Pratik's explicit instruction in the current task → (2) a dated standing rule in AGENTS.md / MEMORY.md → (3) the owning skill → (4) imported reference material. A lower level never overrides a higher one.
- **Conflicts are recorded, and escalated only when unresolved.** When the ladder settles a conflict, record the conflict and its disposition (which level won, and why) in the work record. If the ladder does not settle it — the texts sit at the same level, or the higher text is ambiguous — the conflict is reported to Pratik with both texts cited. The model does not pick a winner.
- **Supersession.** Any note that changes a prior rule must name the rule it replaces, with a date, and the old text is struck or moved to history in the same edit. A note that names nothing it replaces supersedes nothing.

## Git and review

- Use Conventional Commit subjects for every commit (`type(scope): imperative summary`, e.g. `fix(scripts): signal all daemon PIDs when stopping for backup`).
- Name branches `type/scope-short-description` (e.g. `fix/scripts-watchdog-signal-all-daemon-pids`), matching the Conventional Commit type and scope of the change.
- Use Conventional Commit subjects for PR titles as well.
- Commit with your own identity; bots use their configured user.name/user.email (no hardcoded address).
- Keep changes focused; do not rewrite shared history. Require conversation resolution before merge. Never bypass branch protection.
- Plans that change autonomous-loop guards (iterations, strikes, leases) must change code + tests, not prompts alone.
- Sign all PR titles/descriptions and all PR/issue comment text from this session with the local name given in the agent's environment (e.g. in its IDENTITY.md), ending with a `— <local name>` signature line; if the environment gives no local name, sign as `Terminator3000-DarkCrouton`. This applies to every PR body and every review/issue comment posted in this session, including replies to review threads.
- For PR review coordination across agents, follow the standing reference at `docs/2026-12-13-pr-review-learnings.html` — the PR review learnings, the system map, and the cross-system dedupe protocol.
- The standing rules that govern work on this repository are indexed in `GOVERNANCE.md` at the repo root; cite a rule by its index ID.

## Workflow lint gate (mandatory before any push)

- Run `./scripts/actionlint.sh` locally after every change to `.github/workflows/**` and before **any** push to `origin`, whatever the branch. The script verifies the checksum of the repo-pinned `actionlint` binary and lints all workflow files; it never falls back to a tool on `PATH`.
- Install the enforced hook with **an absolute path**: `git config core.hooksPath "$(git rev-parse --show-toplevel)/scripts/githooks"`. The setting lives in the shared git config, so a relative path resolves per worktree and disappears in worktrees that do not (yet) have `scripts/githooks` — the gate then vanishes silently. Verify with `git hook run pre-push` from a subdirectory and from a second worktree. If another hook system owns `core.hooksPath`, add this wrapper to that hook directory instead of replacing it.
- Before any push to a PR, also apply the `auto-merge-tripwire` skill: read the PR's auto-merge state fresh from REST **and** GraphQL, and never push to a PR armed while it has unresolved threads, failing checks or unruled findings. Lint-clean is necessary, not sufficient.
- Pinned binaries, checksums and the upgrade procedure are documented in `tools/actionlint/PROVENANCE.md`. CI runs the same wrapper, so local and CI results use the same linter version.
