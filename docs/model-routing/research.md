# Evaluation of the `model-router-index` skill

Run on 2026-12-31. The question was whether loading the skill makes an agent route work more
accurately than the policy text alone.

**Result: no measurable difference.** The skill is offered as a short index to the policy, with no
accuracy claim.

## Method

- Six routing jobs with three binary criteria each (54 points over three runs per arm). See
  [`eval/cases.md`](eval/cases.md) and [`eval/key.md`](eval/key.md).
- The cases and key were written from the policy files by an agent that had not read the skill.
- Both arms had the policy. Only the skill arm loaded the skill, through the skill tool.
- In the first run, labels for the skill arm and the original baseline were fixed before any answer
  arrived, and `claude-sonnet-5-6` scored them blind. That baseline was discarded (see below). Its
  replacement ran afterwards and its answer file names the arm, so the policy-only score of 44
  cannot be treated as blind.
- In the rerun, labels were fixed before any answer arrived and all six candidates ran on
  `mistral-5-0-flash`. The session log says `claude-sonnet-5-6` scored them blind; the run's files
  do not record it.

## Results

| Run | Skill loaded | Policy only | Answers |
|---|---|---|---|
| First run | 49/54 (16, 16, 17) | 44/54 (15, 17, 12) | [skill](eval/answers.md), [policy](eval/answers-policy-baseline.md) |
| Rerun after the policy fix | 46/54 (16, 12, 18) | 49/54 (17, 16, 16) | [both](eval/answers-rerun.md) |

The first run's 5-point lead for the skill came from criteria 1A and 1B. They expect a job verified
by the repository's own script to stay local, and at that time only the skill stated that rule.
Without those two criteria both arms scored 43 of 48. Before the rerun, that rule moved into the
policy, together with a second one exposed by the first run: tell the next delegate that the earlier
run came back empty. The same cases and key were then run again, so the rerun is not an independent
test. The policy-only arm came out 3 points ahead. With three runs per arm and individual scores
from 12 to 18, that is noise.

## Earlier figures, withdrawn

A first comparison reported 28/36 without the skill and 35/36 with it. Do not cite it: the author of
the skill wrote the criteria and did the scoring, the skill text was pasted into the brief, and it
scored a version of the text that was later changed.

A second observation did not reproduce. In an earlier comparison, scored by the author, unblinded
and with the skill text pasted in, 0 of 3 runs without the skill asked the human to switch models and
3 of 3 runs with it did. Job 6 of the blind runs tests the same behaviour, and all six policy-only
answers there asked for the switch. Those answers describe what the agent would do, so the two tests
are not identical. The raw answers of the earlier comparison are not kept here.

## Review panel

Review seats, a leakage audit and an independent reviewer examined the first version
([`eval/panel-record.md`](eval/panel-record.md) has excerpts). A judge, whose ruling is not in that
file, said amend, then ship. The changes made: a wrong model id fixed, a duplicated seat table
removed in favour of the policy files, a failover order that appeared in no policy file removed, and
the local-work rule narrowed.

## Limits

- Three runs per arm on six jobs can detect only a large effect.
- The key was written by a flash-tier model: the provider accepted an orchestration model id and ran
  a smaller one. An orchestration seat audited the key afterwards and judged 16 of 18 criteria sound.
- The rerun log records that all six runs executed on the requested model. An earlier probe found
  that this driver leaves `executedModel` empty, so treat that as unconfirmed.
- Criteria 4A and 4C ask for slightly more than the policy states. Most candidates missed them, and
  they were left unchanged.
- Speed of reaching a routing decision, the benefit the skill most plausibly has, was not measured.
- Per-criterion score sheets were not saved. The answers and key allow rescoring.
- After the rerun the skill gained its scope note, a pointer to this folder, a sentence about an empty
  `executedModel` and a reworded pointer to the instruction files. Those edits are untested.
- The role bindings for `design`, `research` and the default changed in policy version 3 and have not
  been probed since.

## Which answer came from which arm

| File | Skill loaded | Policy only | Not used |
|---|---|---|---|
| `answers.md` | X1, X2, X4 | | X3, X5, X6 |
| `answers-policy-baseline.md` | | Y1, Y2, Y3 | |
| `answers-rerun.md` | Z4, Z1, Z3 | Z2, Z6, Z5 | |

X3, X5 and X6 were a first baseline that was told to read only the cases, so it compared no policy
with policy plus skill. It scored 4, 7 and 8 of 18 and is not used. The X labels are identified from
the answers themselves (only that baseline invents a `fast` tier); the Z labels were recorded when
the run started.

The files under `eval/` are the run's records, with home-directory paths replaced by `/home/dev`. The
project names in the cases are invented.
