# AEP Skills Global Install Implementation Plan (v3, after wringer panel + independent review)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the AEP skills that are portable on this host discoverable by Claude Code, Codex, OpenCode and Antigravity (CLI and IDE), launched directly or under T3 Code, Orca or Herdr, on the default home and on any additional account home, with AEP sources untouched and full reversibility. Skills that conflict with the playbook, depend on absent host layout, or lack frontmatter are listed with reasons and installed only on explicit user decision.

**Architecture:** (1) A pinned, immutable **snapshot** of `skills/` made with `git archive <sha>` at `~/.agents/aep/<sha>/skills`, with a `current` symlink swapped atomically on update. (2) **Per-skill symlinks** from each harness's skill folder to `~/.agents/aep/current/skills/<name>`; the kernel resolves `..` physically through them, so sibling and relative references keep working. (3) A reviewed `tiers.json` decides *what* is exposed; no install-time regex guessing. (4) A canary experiment decides *where* links are needed per harness before anything real is written. (5) Manifest written first, so interruption converges on re-run.

**Tech Stack:** Python 3 stdlib (`/opt/homebrew/bin/python3`), `git archive`, POSIX shell. No Cargo, no Node/npx, no network.

**Spec / ground truth (verified 2026-11-28, AEP HEAD `50ffe2a`, branch `develop`):**

- `skills/`: 95 dirs; 93 with `SKILL.md`; `paperthin`, `paperthin-attribution` hold only LICENSE/NOTICE/README. 74 have valid `name`+`description` frontmatter; **19 have none** and all 11 underscore-named skills are among them (agent_operations, code_explorer, delegate_code_review, direct_drive_execution, neurogenesis, neurogenesis_teams, neurostrata_memory, plan_review_integrator, product-refinement-loop, ralph_loop, receiving-review, recurring-workflows, requesting-review, reverse_engineering, roundtable_review, self_test_gym, teach, to-questionnaire, writing-articles). Antigravity binary: "SKILL.md without frontmatter or `name`; Antigravity drops those".
- Tree is a **CI-gated mirror** (`.github/skills-manifest.sha256`, 178 entries; `.github/skills-sync-scope.txt` `[skills]` section = 82 names; 13 repo skills outside scope), synced from a "live" tree that is not on this host. `python3 scripts/check_skills_manifest.py --root skills --check` exits 0 (`OK: 178 manifest entries`). Editing in place breaks the gate. The scope file must be parsed by section (naive parse yields 90).
- **Provisional tiers** (seed only; the reviewed `tiers.json` is authoritative): **A 47** portable, valid, no risk markers, of which 12 set `disable-model-invocation` (not model-listed; resolvable by name) and 35 are model-listed (~11.4K description chars); **B 19** valid but conflict with playbook rules 2/4/7 or publish/merge (`adopting-external-skills, dispatching-parallel-agents, executing-plans, feature-pr-pipeline, finishing-a-development-branch, open-code-review-delegate, overnight-parallel-lanes, overseer, plan-review-integrator, planning-wringer, re0-git, re0-merge, re0-release, requesting-code-review, scrubbing-public-tree, subagent-driven-development, test-driven-development, using-git-worktrees, writing-plans`; none of the original 16 sets `disable-model-invocation`); **C 8** host-dependent (`egm-*` x7 with 57 `../../reference/...` refs and Muse; `untangle-codebase`); **D 19** no frontmatter. Evidence for B: `using-git-worktrees/SKILL.md:111,127` bare `cargo build/test`, `:109-117` npm/pip/poetry installs; `finishing-a-development-branch/SKILL.md:116,156` `git push -u`, `branch -D`; `feature-pr-pipeline/SKILL.md:23,46,94` push/PR/merge (explicit authorization required except under its auto-merge rule); `open-code-review-delegate/SKILL.md:206` `npm install -g`; `re0-release` tags and publishes.
- Description chars: 20,597 across all valid skills (16,291 single-line + 4,306 folded). 23 skills set `disable-model-invocation` (not model-listed by Claude 2.1.332 or OpenCode 2.4.1, which maps it to `autoinvoke=false`). About 10 exec-bit files in 6 skills; 108 script-extension files in 6 skills (mostly `archify`). 7 `SKILL.md` exceed 24 KB (`overseer` 86 KB). Only `writing-skills` carries a cross-skill `../` reference among Tier A (a usage hint); `executing-plans` (B) needs `../subagent-driven-development` and `../requesting-code-review`. Harness file tools may normalise `..` lexically, so relative references are best-effort, not relied on. `~/workspace` is absent; 8 SKILL.md reference it, ~8-9 assume Muse. Secret-pattern scan clean; no zero-width/bidi characters; no symlinks inside `skills/`.
- **Discovery per harness:** Claude Code 2.1.332 → `~/.claude/skills` (or `$CLAUDE_CONFIG_DIR/skills`); `skillOverrides` setting and `skillListingBudgetFraction` (default 0.01; budget in characters = context window × 4 × fraction, i.e. 8,000 chars at a 200K window; over budget, descriptions are shortened, degrading *existing* skills too). Codex 0.172.0 → fixed roots `codex-home-skills`, `.agents/skills`, `user-agent-skills`, `system-skills`; honours `agents/openai.yaml` implicit-invocation policy, not `disable-model-invocation` (UNVERIFIED). OpenCode 2.4.1 → reads `~/.agents` and `~/.claude` natively (dedupes by name); config `skills.paths`/`skills.urls` present in the binary (UNVERIFIED in practice); no `opencode.json` exists yet. Antigravity `agy` 1.5.3 → `~/.gemini/config/skills` and a `~/.gemini/config/skills.json` manifest (`entries[].path/exclude`, `inherits`, `include_only`); the IDE has a "Skill Custom Paths" setting, root UNVERIFIED. **T3's Antigravity profile symlinks only the `config/skills` directory**, so `skills.json` is invisible to T3; per-skill links in `~/.gemini/config/skills` are required for T3 coverage. Orca's own `skills install --all --dry-run` plans `~/.agents/skills` plus links into `~/.claude/skills` and `~/.gemini/config/skills` only.
- **Orchestrators:** T3 Code uses default homes (no `homePath`); the shared `opencode serve --service` has `survivesRestart: true` and may not rescan skills. Herdr 0.9.5 runs the real CLIs in panes (`HERDR_ENV=1`); `herdr integration` installs hooks, not skills. Orca 1.4.274 (not running) supports managed accounts (`orca account add --agent claude|codex|opencode|devin`); none configured (`accountId: null`). **Rex: not found on this host or in the governing docs.**
- No name collisions with Orca-bundled skills, the pre-existing private entries in `~/.claude/skills/` and `~/.config/opencode/skills/`, `~/.codex/skills/.system`. 214 GiB free on Data.

## Global Constraints

- Playbook rule 7 / §3.1: writes under `~/.agents`, `~/.claude`, `~/.gemini` are persistent host configuration; each write phase needs explicit authorization (Task 1 D6).
- AEP sources are never modified. No `git add -A`, no commit, no push, no `git pull` (the snapshot is made from the local checkout; no network). The untracked `2026-11-16-aep-phase0-hardening.md` and `2026-11-28-t3-provider-instruction-load-proof.md` plans and `scripts/__pycache__/` are not touched.
- Install never overwrites or deletes an existing path it did not create. Collision → report and skip.
- `uninstall` removes a link only if `readlink` points inside `~/.agents/aep/`, and a snapshot only if its tree hash matches the manifest.
- Never touch the built-in protected harness directories, any directory named in the host-local protected list (Task 3), `<protected-dir>/**`, or the shared `opencode serve --service` process.
- Protected paths split in two: the installer hard-codes only generic harness directories (`~/.claude/skills/synced`, `~/.codex/skills/.system`), and every host-private directory comes from a local, uncommitted list — `AEP_SKILLS_PROTECTED_FILE`, default `~/.config/aep/skills-protected.txt`, one path per line with `#` comments. A missing default file means built-ins only; an explicitly named file that is missing or unreadable is a fail-closed error. So no private host name is committed in this repository.
- No skill script is executed by the install. Skill instructions do **not** authorize fan-out, pushes, package installs or bare `cargo`; the playbook still governs. Results must say so.
- One agent at a time for probes (playbook rule 4). Codex model calls are quota-blocked until 20:24 local 2026-11-28; use transcripts for Codex until then.
- Apply only while no other agent sessions are active; sessions started earlier will not see new skills and must be restarted.
- Results say "listed" or "slash-resolvable", never "works"/"validated". Skill behaviour is out of scope.
- Run Python with `PYTHONDONTWRITEBYTECODE=1` (or `-B`) so no `__pycache__` appears in AEP. Probe sessions launched directly use `~/.local/bin/agent-safe <claude|codex|opencode>` from a concrete workspace (playbook §3.2); T3/Herdr/Orca launches are ungoverned launchers, so their probes must be tool-free or read-only and are recorded as such.

## Review Focus

1. A harness ignores a symlinked skill dir (Claude and Codex are UNVERIFIED).
2. Flag-honouring: Claude and OpenCode honour `disable-model-invocation`; Codex does not appear to (UNVERIFIED) and uses `agents/openai.yaml`; Antigravity has a `DisableModelInvocation` field (UNVERIFIED). Tier B stays out by default.
3. Duplicate listings when OpenCode reads both `~/.agents` and `~/.claude`.
4. Orca managed accounts, Herdr/T3 launch env, `--gemini-dir`, `homePath` override `HOME`, `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, XDG, `OPENCODE_*`, `GEMINI_*`.
5. Context budget degrading *existing* Claude skill descriptions.
6. Antigravity under T3 has no `AGENTS.md` yet (separate plan); skills would load without the playbook.
7. Orca "Update skills" or a later skills CLI rewriting `~/.agents/skills`.
8. `superpowers:<name>` references (6 skills) do not resolve to bare names.
9. Oversized `SKILL.md` (7 over 24 KB) silently truncated or rejected.

---

### Task 1: Decisions and authorizations (USER) — DONE 2026-11-28

**Recorded decisions** (these supersede the defaults below where they differ):

- **D1/D2 = Tier A only.** Tier B (19) excluded everywhere; no `--allow`, no `skillOverrides` entries for Tier B.
- **D3 = confirmed** (Tiers C and D excluded, reasons listed).
- **D4 = draft a separate AEP PR later** adding frontmatter to the 19 Tier D skills (prepare on a branch, regenerate the manifest, do not push).
- **D5 = Rex left out.** Record "Rex: out of scope, not installed"; add later with one extra `--target`.
- **D6 = core paths authorized:** `~/.agents/aep`, `~/.agents/skills`, `~/.claude/skills`, `~/.gemini/config/skills`, plus the two canary entries. `~/.config/opencode/opencode.json` and Orca-managed homes are **not** authorized (fallback / per-home approval only).
- **D7 = I generate `tiers.json`, user reviews borderline calls** before any dry run; nothing installs until the user says so.
- **D8 = raise `skillListingBudgetFraction` to 0.02, authorized now.** This authorizes exactly one key edit in `~/.claude/settings.json` (currently only `hooks`, `statusLine`, `theme`; 52 KB): timestamped backup first, JSON-preserving single-key insert, `python3 -c 'import json;json.load(...)'` validation after, and a recorded revert command. Caveat: if the Claude window is 1M, the raise is unnecessary (budget would be ~40,000 chars); `plan` reports the measured need and the edit is still performed only at the `apply` step after the digest is shown.
- **Execution mode = native + one fresh reviewer for the installer script (Task 3).**

Original options, for reference:

- [ ] **Step 1: Confirm or amend defaults.** D1 install **Tier A only** by default (recommended); D2 Tier B (19) is **excluded**. A Tier B skill may be allowed only per harness, and only where a non-ambient control exists: on Claude via a `skillOverrides` entry in `~/.claude/settings.json` (a settings write, authorized in D6); on other harnesses not at all unless Task 4 proves a control. An allowed skill's `../sibling` targets must also be installed or the install fails; D3 Tier C (8) and Tier D (19) excluded, reasons listed; D4 fix Tier D frontmatter upstream via a separate AEP PR (not here); D5 identify **Rex** (what it is, binary/app, config path) or leave it out; D6 authorize writes to `~/.agents/aep`, `~/.agents/skills`, `~/.claude/skills`, `~/.gemini/config/skills`, the **canary entries in Task 4**, and (only if needed) `~/.claude/settings.json` (`skillOverrides` / `skillListingBudgetFraction`) and `~/.config/opencode/opencode.json` (`skills.paths`); D7 review and edit `scripts/aep-skills-tiers.json` before Task 3 Step 5 runs; D8 listing budget: Claude's budget is `window × 4 × 0.01` chars (8,000 at 200K) and Tier A needs ~11.4K, so choose (a) accept shortened descriptions (this also shortens existing skills), (b) raise `skillListingBudgetFraction` (settings write), or (c) install fewer skills.

### Task 2: Preflight snapshot (read-only)

- [ ] **Step 1:** `cd <repo> && git rev-parse HEAD && git status --short -- skills .github | wc -l`. Expected `50ffe2a…` (or current) and `0`.
- [ ] **Step 2:** `python3 scripts/check_skills_manifest.py --root skills --check`. Expected exit 0.
- [ ] **Step 3:** From a second `<repo>` checkout: `~/.local/bin/agent-safe --status` (expect `PASS`); both monitors `NORMAL`; `df -h /System/Volumes/Data` ≥ 80 GiB free.
- [ ] **Step 4:** Record baselines: `ls -A` of `~/.claude/skills ~/.codex/skills ~/.config/opencode/skills ~/.gemini/config/skills ~/.agents` (absent); `~/.config/opencode` file list; per-harness **skill-listing size before** (Claude `skill_listing` attachment `skillCount`/chars from the latest transcript; OpenCode `core/skill-guidance` rows; Codex `<skills_instructions>`; agy via Task 4 probe).
- [ ] **Step 5:** `ps` for running agent sessions; apply only when idle. Do not restart `opencode serve --service`.

### Task 3: Installer `scripts/aep-skills-install.py` (AEP, untracked)

**Files:** Create `scripts/aep-skills-install.py`, `scripts/tests/test_aep_skills_install.py`, `scripts/aep-skills-tiers.json`.

**Interfaces:** CLI `plan|apply|verify|update|uninstall|canary`; options `--repo DIR` (git checkout), `--sha SHA` (default HEAD), `--root DIR` (default `~/.agents/aep`), `--target NAME=DIR` (repeatable: `claude=~/.claude/skills`, `codex=~/.agents/skills`, `antigravity=~/.gemini/config/skills`), `--tier A[,B…]`, `--allow NAME`, `--dry-run`. Journal/manifest `<root>/manifest.json` written **before** any mutation: `{sha, tree_sha256, skills:[…], links:[{path,target,state}]}`. `plan` prints per-harness projected listing chars (model-listed skills only), oversize `SKILL.md` (>24 KB), collisions, excluded skills with reason, and **exits 2** if the projected Claude listing exceeds `window × 4 × fraction` chars; `--window` and `--budget-fraction` are required inputs (defaults 200000 and 0.01) and an exit 2 requires a recorded D8 decision before `apply` will run. `--allow NAME` is per harness (`--allow claude:NAME`).

- [ ] **Step 1: Failing tests** (`unittest`, script run via `subprocess`, as `test_skills_manifest.py` does; frontmatter validity is a regex check, PyYAML absent): (a) snapshot of a fixture repo at `<sha>` equals `git archive`; (b) tier file selects exactly A; (c) a skill with no frontmatter is excluded with reason `no-frontmatter` and never copied or edited; (d) pre-existing non-symlink at a target path → `COLLISION`, untouched; (e) `apply` twice is a no-op; (f) kill-after-manifest then `apply` converges; (g) `uninstall` removes only links pointing inside `<root>` and leaves foreign entries; (h) `..` sibling reference in a fixture skill resolves through a created link; (i) `plan` exits 2 over the budget; (j) staging dir has no `SKILL.md` and lives outside targets; (k) refuses targets inside protected roots or `~/.claude/skills/synced`.
- [ ] **Step 2:** `python3 -m unittest discover -s scripts/tests -p 'test_aep_skills_install.py' -v`. Expected FAIL (script missing).
- [ ] **Step 3:** Implement per Interfaces. Atomic update: extract to `<root>/.staging-<sha>/`, `os.replace` to `<root>/<sha>` (if `<root>/<sha>` already exists, verify its tree hash and reuse it; `os.replace` onto a non-empty directory fails with ENOTEMPTY), then `os.replace` a temp symlink over `current`. `uninstall` also removes any empty `~/.agents/aep` and `~/.agents/skills` directories that the manifest records as created by it.
- [ ] **Step 4:** Re-run tests with `PYTHONDONTWRITEBYTECODE=1`. Expected PASS.
- [ ] **Step 5:** Seed `tiers.json` from the provisional lists, then **wait for D7 review** (it, not regexes, is authoritative). `plan --dry-run` against a sandbox `--root /private/tmp/aep-skills-sandbox` with sandbox targets. Expected: selected count equals the reviewed Tier A (provisionally 47, of which 35 model-listed), 0 collisions, excluded lists printed.

### Task 4: Canary discovery matrix (decides link targets; writes only two throwaway canary entries per folder, authorized by D6)

**Interfaces:** Consumes Task 3 and D6. Produces per-harness `native | needs-link | not-supported | flag-ignored` and the symlink-follow verdict.

- [ ] **Step 1:** `canary` installs two throwaway skills from the snapshot machinery: `aep-canary` (valid frontmatter) and `aep-canary-explicit` (`disable-model-invocation: true`), linked **only** into `~/.agents/skills`.
- [ ] **Step 2:** For each harness, fresh session, evidence by type: Claude transcript `skill_listing` names; Codex rollout `<skills_instructions>`; OpenCode `core/skill-guidance` rows; Antigravity CLI one blind probe (model-reported). Expected per Orca's plan: Codex, OpenCode `native`; Claude, Antigravity `needs-link`.
- [ ] **Step 3:** For each `needs-link`, add canary links into that harness folder; re-probe. A harness that ignores symlinks → `not-supported`: STOP for it and propose a per-skill copy for Tier A only (Tier A has one cosmetic relative ref only), manifest-tracked. Probe `aep-canary-explicit` per harness: it must be absent from the model-visible listing and still resolvable by name; otherwise record `flag-ignored` (then Tier B stays excluded there).
- [ ] **Step 4:** OpenCode: if `~/.agents` and `~/.claude` both link, assert one listing per name; if not native, test `skills.paths` in a **sandbox** `OPENCODE_CONFIG` first. Antigravity IDE: check the "Skill Custom Paths" setting and `~/.gemini/config/skills`; record the IDE root or `not-supported`.
- [ ] **Step 5:** `uninstall` canary. Expected: baseline `ls -A` restored for every folder.

### Task 5: Apply

- [ ] **Step 1:** `plan` with real targets and the Task 4 matrix; user reviews digest (selected, excluded + reasons, budget, oversize, collisions).
- [ ] **Step 2:** `apply`. Expected: manifest first, then snapshot, then links; exit 0.
- [ ] **Step 3:** `verify`: tree hash of `<root>/<sha>` equals `git archive <sha>` tree; every manifest link resolves inside `<root>`; no unmanaged additions; record `sha256(manifest.json)` in Results (outside the store).

### Task 6: Harness verification and budget

- [ ] **Step 1:** Fresh session per harness (after Task 2 idle rule): expect Tier A names listed once each; compare listing size to the Task 2 baseline. Claude additionally: pre-existing skill descriptions not shortened versus baseline.
- [ ] **Step 2:** Spot-check the one Tier A relative reference (`writing-skills` → `render-graphs.js`) through the link with `ls`. Relative-path resolution is best-effort: harness file tools may normalise `..` lexically.
- [ ] **Step 3:** Antigravity: confirm the 7 large `SKILL.md` outcome (listed / warned / dropped) if any are Tier A.

### Task 7: Orchestrator and account matrix

- [ ] **Step 1: T3 Code.** Fresh thread per claudeAgent, codex, opencode, antigravity; same check. For Antigravity confirm via the profile's `config/skills` symlink. Record: instruction-load status per the separate `t3-provider-instruction-load-proof` plan (Antigravity-in-T3 skills load without `AGENTS.md` until that is done).
- [ ] **Step 2: Herdr.** In a Herdr pane (`HERDR_ENV=1`) start each CLI via `herdr agent start`; record override *names only* (`HOME|CLAUDE_CONFIG_DIR|CODEX_HOME|XDG_*|OPENCODE_*|GEMINI_*`); run the check.
- [ ] **Step 3: Orca.** User runs `orca open`. `orca account list --json` (redact emails); `orca skills install --all --dry-run` must not plan to touch our entries; in an Orca-launched pane run the override-name check and the Task 6 check for claude, codex, opencode.
- [ ] **Step 4: Additional accounts/homes.** First locate each Orca-managed or manual home read-only (including `--gemini-dir`/`homePath`). **Writing into an Orca-managed home (under `<protected-dir>/**`) requires explicit per-home user authorization**, a narrow exception to the Global Constraints; otherwise report it `uncovered`. For an authorized home add `--target claude=<home>/skills` (or the equivalent), re-`apply`, and run the sentinel probe. A home without a passing probe is reported **uncovered**, not assumed.
- [ ] **Step 5: Rex.** Per D5, discover its launch env and skill folder and add it as a target, or record "out of scope".

### Task 8: Record and maintain

- [ ] **Step 1:** Append Results to this file: sha, manifest sha256, links per harness, matrix verdicts, listing deltas, uncovered homes, known gaps (`superpowers:` prefix, flag-ignored harnesses, Orca "Update skills", Antigravity IDE).
- [ ] **Step 2:** Update procedure: user moves the AEP checkout to the desired commit, then `plan` → `apply`; the old snapshot is kept until `verify` passes, then removed by `uninstall --sha OLD`.
- [ ] **Step 3:** Propose (do not push) an AEP PR with the installer, tests, tiers file and a README section, plus a separate PR adding frontmatter to the 19 Tier D skills (regenerating the manifest).

## Out of Scope

- Editing AEP skill sources or the sync manifest; pushing; `git pull`; network.
- Node tooling (`npx skills`); Orca-bundled skills install (non-dry-run); packaging a `superpowers` Claude plugin.
- Restarting `opencode serve --service`; `herdr integration install`.
- Skill behaviour, MCP tool availability (`neurostrata_*`), `ARCHIFY_CHROME`.

## Test Plan and Acceptance Criteria

| ID | Criterion | Mechanical check |
| --- | --- | --- |
| AC1 | Installer tests pass | `python3 -m unittest discover -s scripts/tests -p 'test_aep_skills_install.py'` exit 0 |
| AC2 | AEP tracked files unchanged | `git status --short` shows no `M`/`D`/`A` entries; `check_skills_manifest.py --check` exit 0 |
| AC3 | Store exact | `verify` exit 0: snapshot tree hash equals `git archive <sha>`; manifest `skills` count equals the selected Tier A count and `links` count equals skills × folders needing links |
| AC4 | Listing | per harness, the model-listed Tier A skills (provisionally 35) appear exactly once each in the harness's listing evidence; the 12 flagged skills are absent from the model-visible listing but resolvable by name; evidence type per Task 4 Step 2 |
| AC5 | Excluded skills absent, with a reason for each | `plan` output; none of tiers B-D appear in any harness folder unless allowed per harness under D2 |
| AC6 | Tier B control | for each allowed Tier B skill, the harness shows it name-only or off per its `skillOverrides` entry; otherwise the skill is not installed there |
| AC7 | Orchestrators | Task 7 Steps 1-3 each show Tier A listed, override names recorded; T3's shared OpenCode service may legitimately report `needs service restart (not authorized)` |
| AC8 | Accounts | every discovered home has a sentinel probe pass (a session started with that home lists at least one Tier A name), else listed `uncovered` |
| AC9 | Nothing foreign touched | baseline `ls -A` of every touched folder equals baseline plus manifest links only |
| AC10 | Reversible | `uninstall` restores baseline `ls -A` for every folder (including removal of empty directories it created); manifest sha recorded outside the store |
| AC11 | Budget | `plan` prints the projected Claude listing chars versus `window × 4 × fraction`; exit 2 requires a recorded D8 decision before `apply`; after apply, pre-existing Claude skill descriptions are not shorter than the Task 2 baseline unless D8(a) was chosen |

## Execution Log

- 2026-11-29 Task 2 preflight passed (HEAD `50ffe2a`, manifest OK, agent-safe PASS, monitors NORMAL, 214 GiB free). Claude baseline listing: 37 skills, 19,947 chars.
- 2026-11-29 Task 3: installer, 14 tests, seeded tiers written (untracked). D7 review: user RELEASED all 7 borderline Tier A skills (`autobahn, diagnosing-superpowers, shower, macrothink, filing-validated-issues, filing-upstream-prs, merging-gated-prs`), so Tier A = 47 (35 model-listed, 12 explicit-only). Accepted risk: several spawn subagents or act outward; playbook rule 4 and explicit-authorization rules still govern, skill text does not authorize them.
- 2026-11-29 Task 3 review: independent reviewer REJECTED v1 (9 findings: `--old-sha` rmtree escape, stale-row journaling, canary merge, root-spelling, protected-path symlink/case, quarantine, verify gaps, missing skills/); all fixed with regression tests; re-review APPROVED-WITH-CHANGES (2 low items fixed; "adopt identical pre-existing symlink" accepted as-is). 25 tests pass.
- 2026-11-29 Task 4 canary matrix (canary entries only; baseline `ls -A` restored afterwards for all folders, `~/.agents` removed). Probes were governed (`agent-safe`, concrete workspace, tool-free), one at a time; agent-safe admission was held twice by the cargo watchdog (CRITICAL/WARNING, load) and was re-checked, not bypassed:

  | Harness | Result | Evidence |
  | --- | --- | --- |
  | Codex 0.172 | `native` via `~/.agents/skills`; symlink followed; `flag-ignored` (explicit-only canary IS listed) | rollout transcript lists both with `(file: r0/aep-canary…)` |
  | OpenCode 2.4.1 | `native` via `~/.agents/skills` (and `~/.claude` also linked: listed once); flag honoured (explicit absent) | model-reported only |
  | Claude 2.1.332 | needs link in `~/.claude/skills`; symlink followed; flag honoured | transcript `skill_listing` 37 -> 38 names, 19,947 -> 20,056 chars. The first unlinked probe was INVALID (`--tools ""` removes the Skill tool) so "needs-link" rests on documented discovery |
  | Antigravity `agy` 1.5.3 | works via link in `~/.gemini/config/skills`; flag honoured | model-reported only; IDE "Skill Custom Paths" not checked |

  Note: Claude sign-in expires between 2026-11-30 and 2026-12-03 (CLI warning).

### 2026-12-03: Task 5 apply and Task 6 harness re-probes (owner approved)

- Applied Tier A, sha `50ffe2a01da40db32660b0088399f5f1540a2883`: 47 skills (35 model-invocable, 12 explicit-only), 141 links, 0 collisions. `--window 1000000 --baseline-chars 20672`. `verify` OK, manifest sha256 `d2a12c489c0fec45cedb13c8e79dae7d7d1bb710d05de97aea2381f867abf6d5`. `~/.claude/settings.json` unchanged.
- Claude (transcript `skill_listing`): 38 -> 73 skills, 20,672 -> 29,851 chars; 35/35 model-invocable listed, 0/12 explicit-only. REGRESSION: `anthropic-skills:pdf`, `:pptx`, `:xlsx` lost their descriptions. The budget estimate (40,000) was too high. Settings edit (0.02) NOT made; awaiting owner.
- Codex (rollout): 43/47; absent `grill-me, grill-with-docs, handoff, retro` set `allow_implicit_invocation: false`. The other 8 explicit-only skills are listed. Descriptions are trimmed to <=192 chars (last pre-install session, 11-29: up to 649); plugin skills also grew since, so the share caused by this install is not isolated.
- OpenCode (model-reported): 35/35, 0/12 explicit-only.
- Antigravity (model-reported, `Gemini 4 Carbon (Low)`; `gemini-3.8-flash` no longer offered): 35/35, 0/12 explicit-only.
- T3 Code: the running Claude session in T3 Code announced the new skills after apply.
- Not tested: invoking skills (incl. oversize `humanizer`, `writing-skills`), Orca/herdr-managed homes, other accounts (Task 7). Nothing committed.
- Undo: `python3 -B scripts/aep-skills-install.py uninstall` (same repo/tiers options).
- INCIDENT 2026-12-03: the closing check ran `uninstall --dry-run`; the flag was ignored and all 141 links, the snapshot and `~/.agents` were removed (nothing the installer had not created). Re-applied at once; `verify` OK, same manifest sha256. Fix: `--dry-run` is now honoured by `uninstall`, `uninstall --old-sha` and `canary --remove`, with regression test `test_s3_dry_run_never_mutates` (failed before the fix). 26/26 tests pass. This fix has had no independent review.

### 2026-12-23: publication pass (private-name scrub, tiered registry, catalog, README)

- Private names removed from every committed file of this change: the installer's `PROTECTED` keeps only `~/.claude/skills/synced` and `~/.codex/skills/.system`, and host-private directories now come from the local, uncommitted list described in Global Constraints. Paths, build/worktree directory names and the third-party app-support path in this document are replaced by `<repo>`, `<protected-dir>` and generic wording. Tests pin `HOME` to a fixture home, so no test reads the real protected list.
- `scripts/aep-skills-tiers.json` tiers every skill: A 48 (the fixed reviewed 47 plus the generated `aep-catalog`), B 44, C 24, R 35 — 151 entries for 150 `SKILL.md` directories plus the catalog, notes on every on-request entry, no skill left in the old D tier (every skill now has frontmatter).
- `skills/aep-catalog/SKILL.md` is generated by `scripts/gen_skills_catalog.py` from the registry and frontmatter; `--check` fails on drift.
- `skills/README.md` gains a `Tier` column and a row for every skill; the 107 pre-existing rows keep their Source/License/Notes cells unchanged, and the 46 added rows take Source/License only from each skill's own frontmatter or files, else "Not recorded".
- Nothing was installed, pushed or published by this pass.
