# Census Row Template

Use one row per rule in a governance-rule census. Copy the table skeleton below and fill in one row for each rule censused.

| ID | Operative statement (short) | Source pointer | Class | State | Inscription |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

## Field rules

- ID: permanent, never reused. An ID retired with a superseded, withdrawn, or held-out rule stays retired, so a citation to an ID can never come to point at a different rule later.
- Class ∈ {index-ready, pending-stability, contested}: each row carries exactly one class.
- State ∈ {censused, published, inscribed, held-out}: each row carries exactly one state.
- A row whose Class is `contested`, or whose Source pointer is empty (a gap), must carry State `held-out`.
- Inscription ∈ {not-inscribed, inscribed-verified}: Inscription may be `inscribed-verified` only after a retrieval check confirms the entry can be retrieved from the store.
