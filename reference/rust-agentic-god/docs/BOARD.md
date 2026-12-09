# Project board

`docs/GOVERNANCE_PLAN.md` is projected onto a private GitHub Projects V2 board, "<private project title>" (<project number>), linked to this repository. The plan is authoritative. The board is a view of it.

## What is on the board

254 draft items, no repository issues:

| Level | Items |
|---|---:|
| Capability | 8 |
| Feature | 34 |
| Function | 69 |
| Task | 52 |
| Outcome | 34 |
| Criterion | 45 |
| Gap | 12 |

Custom fields: `Level`, `Capability` (CAP-01 to CAP-08), `State` (`DOCUMENTED`, `DONE`, `VERIFY`, `PLAN`, `PASS`, `FAIL`, `UNTESTED`, `OPEN`), `Basis`, `Node ID`, `Parent`. The built-in `Status` field is not used.

Each item body starts with the identity marker `<!-- god-plan:<ID> -->`. Identity is that marker. A title is never identity.

## Keeping it in sync

`tools/plan_to_project.py` is standard library only and uses the `gh` CLI. It needs the `project` token scope.

```sh
python3 -B tools/plan_to_project.py plan --offline            # parse only, no GitHub calls
python3 -B tools/plan_to_project.py plan --project <project number>          # what would change (read-only)
python3 -B tools/plan_to_project.py apply --project <project number>         # dry run
python3 -B tools/plan_to_project.py apply --project <project number> --apply # write
python3 -B tools/plan_to_project.py verify --project <project number>        # read-only check
python3 -B -m unittest discover -s tests                      # 13 offline tests
```

Rules the tool follows:

- nothing is written without `--apply`
- it never renames or deletes a project, field or item
- creates are not blindly retried. A rerun finds existing items by their body marker, so a lost response cannot create a duplicate
- field updates are idempotent and are retried up to three times with backoff on HTTP 502, 503 or 504
- requests carry at most 8 aliased mutations. The AEP sync tool uses 40, which drew HTTP 502 from GitHub (plan `GAP-05`); 8 completed 254 creates and 1,472 field updates with no errors
- reports go outside the repo (default `<home>/.local/state/god-plan-sync`) because they hold live IDs

An item whose plan text changed has its title and body left alone. Only field values are updated, so edit a title or body by hand on the board if you need to, or add a body-update step to the tool first (`T-07.4.2` is the related AEP-side task).

## One-time setup (already done)

```sh
gh project create --owner <user> --title "<private project title>"
gh project field-create <project number> --owner <user> --name Level --data-type SINGLE_SELECT \
  --single-select-options "Capability,Feature,Function,Task,Outcome,Criterion,Gap"
gh project field-create <project number> --owner <user> --name Capability --data-type SINGLE_SELECT \
  --single-select-options "CAP-01,CAP-02,CAP-03,CAP-04,CAP-05,CAP-06,CAP-07,CAP-08"
gh project field-create <project number> --owner <user> --name State --data-type SINGLE_SELECT \
  --single-select-options "DOCUMENTED,DONE,VERIFY,PLAN,PASS,FAIL,UNTESTED,OPEN"
gh project field-create <project number> --owner <user> --name Basis   --data-type TEXT
gh project field-create <project number> --owner <user> --name "Node ID" --data-type TEXT
gh project field-create <project number> --owner <user> --name Parent  --data-type TEXT
gh project link <project number> --owner <user> --repo <user>/rust-agentic-GOD
```

## Relationship to the AEP Resource Governor board

The AEP bead graph lives on a separate board, "AEP Resource Governor V2" (<project number>), managed by `sync_github.py` in the AEP roadmap package. The two boards must keep different titles, because the AEP tool finds its board by exact title and would stop with `PROJECT_AMBIGUOUS` if two matched.
