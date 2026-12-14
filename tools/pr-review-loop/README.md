# pr-review-loop

A scheduled pull-request review loop for the Autonomous Engineering Platform:
an hourly API census of open PRs, a persistent tracker, and a
reviewer–verifier–panel–judge pipeline with pin discipline, so every verdict
names the commit it judged.

## Layout

| Path | Contents |
| --- | --- |
| `pr_review_loop/` | The engine: census, validation, ledger, gate policy (G-1…G-4), witness and snapshot commit, park migration, pilot policy |
| `tests/` | The full suite (`unittest`) |
| `run_*.py`, `verify_*.py`, `prune_stage0_scope.py` | Operator entry points |
| `manage_stage1_launchd.sh` | Installs the three hourly launchd jobs |
| `docs/process/` | The design record: standing plan, milestones, remediation, cutover notes |
| `BASELINE.sha256` | Pinned hashes of the deployed entry-point scripts |

## Running the suite

```sh
python3 -B -m unittest discover -s tests
```

Requires a stock Python 3; the suite installs nothing.

## Status

Implemented and independently reviewed through the foundation, G-1 evidence
rebuild, policy encoding (G-2/G-4 rules, park migration) and the acceptance
rehearsals. Cutover, live Stage 2 and publication remain held pending owner
decisions and a real witness enrollment; nothing here is deployed, and no
automated merge, approval or close path exists.
