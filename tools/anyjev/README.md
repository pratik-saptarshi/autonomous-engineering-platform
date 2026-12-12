# anyjev — pinned decision-readout dependency

## What anyjev is

`anyjev` is Nokia Applied Research's Python library for turning an
open LLM into a typed decision model. A caller poses a typed question
(a choice, a yes/no, or a score) and gets back a probability
distribution over the options, read from the model's next-token
logits: option rotations average out position bias, and the label
prior is divided out with no labels and no training (the "L0"
readout). Backends cover Hugging Face transformers, vLLM, SGLang,
and llama.cpp. It is Apache-2.0 and published on PyPI; upstream is
`nokia-applied-research/AnyJev` on GitHub.

## Why it is pinned here

The fleet makes LLM-judged typed decisions (routing, severity
calls, panel verdicts) whose calibration is currently unmeasured.
AnyJev was evaluated first-hand for that purpose — code read, bench
audit, and a supervised local trial — and the record lives at
`~/workspace/Git-SCM/research/anyjev/` (verdict: borrow ideas, watch
the library). This pin lands the dependency at the exact version
that evaluation audited and trialled, `anyjev==0.3.0`, so a future
local routing pilot starts from known bytes instead of a floating
version.

## Status

Nothing in this repository consumes the dependency yet. There is no
import, no caller, and no CI step installs it. The routing pilot
that would use it is a separate step with its own change; this
directory exists so that step's dependency is already declared,
pinned, and reviewed.

## Install

In the environment that will run the pilot:

```sh
pip install -r tools/anyjev/requirements.txt
```
