# Managing AEP skills on a workstation

How the skills in `skills/` reach local agent harnesses. It describes
`scripts/aep-skills-install.py` as merged in #324. The design is in
[the install plan](superpowers/plans/2026-11-28-aep-skills-global-install.md).

## Model

- A commit is snapshotted with `git archive` under `~/.agents/aep/<sha>/skills`.
- `~/.agents/aep/current` points at the snapshot in use.
- Each selected skill is a symlink from a harness skill directory into
  `current`.
- `~/.agents/aep/manifest.json` is written before anything changes, so an
  interrupted run converges when it is run again.

The installer never overwrites or removes a path it did not create, uses no
network and runs no skill script.

## Tiers

`scripts/aep-skills-tiers.json` is the registry. Every skill has a tier.

| Tier | Meaning                                                                                               |
| ---- | ----------------------------------------------------------------------------------------------------- |
| A    | Core: installed in every agent                                                                        |
| R    | On request: portable and consistent with the host playbook                                            |
| B    | On request: conflicts with the playbook (fan-out, pushes, installs, host changes); ask the user first |
| C    | On request: works only where its repository files, service, binary or layout exist                    |

The generated `aep-catalog` skill tells an agent how to read an on-request
skill. `scripts/gen_skills_catalog.py --check` fails when it drifts from the
registry.

## Commands

```sh
python3 scripts/aep-skills-install.py plan       # show what would change
python3 scripts/aep-skills-install.py apply      # first install
python3 scripts/aep-skills-install.py update     # move to a new commit
python3 scripts/aep-skills-install.py verify     # check links and snapshot
python3 scripts/aep-skills-install.py uninstall  # remove what it created
```

`--dry-run`, `--sha`, `--tier`, `--target NAME=DIR` and `--root` narrow a run.
Exit codes: `0` success, `1` error or failed verification, `2` over the listing
budget, `3` a new commit needs `update`, `4` name collisions.

## Protected directories

Two harness-managed directories are always refused. Directories private to a
host go in a local file that is never committed, by default
`~/.config/aep/skills-protected.txt`, or the file named by
`AEP_SKILLS_PROTECTED_FILE`. A named file that is missing or unreadable stops
the run.

## Changing a skill

1. Change it on a branch and give it a tier in the registry.
2. Regenerate the catalog and the skills manifest.
3. Open a pull request against `develop`.
4. After the merge, run `update` to move the workstation to the new commit.

Do not edit an installed copy: it is a snapshot and the next `update` replaces
it.
