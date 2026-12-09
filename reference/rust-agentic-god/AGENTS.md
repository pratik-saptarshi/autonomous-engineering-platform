# Agent instructions

Before any engineering task or shell/tool execution, read and apply the complete
policy at ~/.config/engineering/GLOBAL_ENGINEERING_PLAYBOOK.md. Treat it as
standing host-level governance across all sessions and delegated agents.
Repository instructions may strengthen but not weaken that policy. If the file
cannot be read, governance cannot be established, or a mandatory control fails,
stop the affected execution and report the blocker. Do not bypass it. Report
actual execution evidence, limitations and residual risks at task completion.

## Repository rules

- This repo documents the governance stack. Do not edit pins, the playbook, the launcher or the supervisor from here.
- Every statement in `docs/GOVERNANCE_PLAN.md` carries a basis tag (`[SRC]`, `[DOC]`, `[OBS]`). Do not mark an acceptance criterion PASS without a command and its observed result.
- Keep host-specific evidence (hashes, receipts, state paths) in the evidence log, not in code.
- The Rust crate is a check-only reference port. Run it only through `~/.local/bin/agent-safe cargo test --offline --locked` (or `cargo build`) from this directory. Do not run bare `cargo`, and do not use `cargo run`; the dispatcher does not allow it.
- `god_governance/` is check-only. It must never exec a command, write to the host, or accept a command to run. Real pins live only in the git-ignored `config/host.local.json`; never commit them.
- A change to the port must keep behavior identical to the installed script, or list the difference in section 4 of `docs/ANALYSIS_INSTALLED_SCRIPTS.md`.
- Run `python3 -B -m unittest discover -s tests` before committing; gate the commit on its exit code.
