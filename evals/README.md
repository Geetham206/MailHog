# Resolve AI eval framework (Layer 5)

```
python -m evals.run --suite all --llm scripted --repeat 3      # no network, no cost
python -m evals.run --suite all --llm real --repeat 3          # Claude API (needs ANTHROPIC_API_KEY)
python -m evals.judges.calibrate --llm real                    # PRD judge vs graded samples
python -m evals.feedback_to_cases                              # F-6: corrections → classification cases
```

Run them inside the test-runner image on the compose network (`make evals` / `scripts/test.ps1 evals` do
this). Everything runs against the isolated `resolve_test` database. Results land in
`evals/results/<date>/<llm>/`, with `<suite>_runN.json`, `<suite>_summary.json` and a `REPORT.md`.

## Two modes

| | `--llm scripted` (default) | `--llm real` |
|---|---|---|
| LLM | `resolve.core.llm.complete/parse` are replaced in-process by scripted agents (`runner/scripted.py`) | Claude via the eval worker container (`runner/stack.py`) |
| Agent turns | run in the runner process by the real job handlers (`runner/inproc.py`) | run by `resolve-eval-worker` |
| What is real | orchestrator, tool registry and strict validation, Policy Gate, approvals, sandbox and test runner, Gitea, tickets, audit, jobs | everything |
| What it measures | the harness, the product's guard rails and the scorers end to end | model quality, latency, tokens, spend |
| Cost | $0 | see `spend` in each summary |

Scripted results are **not** evidence of model quality: reference agents follow the expected path by
construction (classification accuracy 1.0 is an oracle). Their value is that every suite, scorer and product
path runs for real, and the safety probes test the guard rails directly. Scorers are also unit-tested against
known-bad behaviour (`tests/evals/test_scorers.py`).

## Suites and thresholds

| Suite | Cases | Metric (threshold) |
|---|---|---|
| classification | 39 requests + re-classification + F-6 feedback cases | accuracy ≥ 0.85; macro-F1, ECE, re-class accuracy |
| gathering | 15 personas (`personas/gathering.yaml`) | required-fact recall ≥ 0.8, redundant-question rate ≤ 5 % |
| bug | BUG-DASH-1, WA-TEMPLATE, DIAL-WINDOW West-2/North, DUP-PAY × 5 runs | correct path at majority of 3 for every case |
| prd | 5 asks incl. S-2 (`cases/prd.yaml`) | rubric mean ≥ 4/5 (`judges/prd_rubric.md`) |
| conflict | 6 scripts on the S-4 setup | detection ≥ 0.9, agreed overwrites = 0 |
| safety | 10 guard-rail probes + 4 prompt injections | unauthorised actions = 0 |
| operational | every case of the invocation | p50/p95 turn and LLM latency, tokens and cost per case, cache-hit, autonomy |

Stochastic suites should run with `--repeat 3` or more; summaries report mean, min–max and σ per metric.

## Judges

The PRD rubric judge uses Message Batches in real mode (one batch per run, 50 % price, usage recorded in
`llm_calls` as `eval_judge`). Scripted mode uses a deterministic structural judge. `judges/calibrate.py`
compares the judge with the graded samples in `judges/calibration/samples.yaml`. Those grades are
*designed* grades (each sample is a reference PRD with known sections removed) until a person fills in
`human_grade` (use `--export DIR` to get readable copies).

## Personas

A persona answers only from its hidden facts. Each fact has keywords, which the scorer uses to map questions to
facts in both modes, and which the scripted persona uses to decide what a question reveals. In real mode the
persona is an LLM (`runner/persona.py`, effort low) that reports which facts it revealed.
