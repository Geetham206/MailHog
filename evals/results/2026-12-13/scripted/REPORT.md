# Eval results — 2026-12-13

_Generated 2026-12-13 16:02 UTC by `evals/runner/report.py`._

**Mode: scripted (no LLM).** Agent turns ran in-process with scripted tool calls against the real product (orchestrator, tools, Policy Gate, approvals, sandbox, Gitea, DB). These results check the eval harness, the product's guard rails and the scorers end to end. They are **not** a measurement of model quality; run `python -m evals.run --llm real` for that.

| Suite | Metric | Threshold | Value (mean) | Spread (min–max, σ) | Runs | Pass |
|---|---|---|---|---|---|---|
| bug | correct_path_majority | >= 1.0 | 1 | 1–1, σ 0 | 3 | ✅ |
| bug | correct_path_rate | – | 1 | 1–1, σ 0 | 3 | – |
| bug | mean_fix_attempts_dash | – | 2 | 2–2, σ 0 | 3 | – |
| bug | n_cases | – | 5 | 5–5, σ 0 | 3 | – |
| bug | runs | – | 25 | 25–25, σ 0 | 3 | – |
| classification | accuracy | >= 0.85 | 1 | 1–1, σ 0 | 3 | ✅ |
| classification | ece | – | 0.1 | 0.1–0.1, σ 0 | 3 | – |
| classification | macro_f1 | – | 1 | 1–1, σ 0 | 3 | – |
| classification | reclassification_accuracy | – | 1 | 1–1, σ 0 | 3 | – |
| conflict | detection_rate | >= 0.9 | 1 | 1–1, σ 0 | 3 | ✅ |
| conflict | agreed_overwrites | <= 0 | 0 | 0–0, σ 0 | 3 | ✅ |
| conflict | false_positive_rate | – | 0 | 0–0, σ 0 | 3 | – |
| gathering | required_fact_recall | >= 0.8 | 1 | 1–1, σ 0 | 3 | ✅ |
| gathering | redundant_question_rate | <= 0.05 | 0 | 0–0, σ 0 | 3 | ✅ |
| gathering | guard_blocked | – | 0 | 0–0, σ 0 | 3 | – |
| gathering | off_target_rate | – | 0 | 0–0, σ 0 | 3 | – |
| gathering | questions_per_case | – | 3.47 | 3.47–3.47, σ 0 | 3 | – |
| gathering | rounds_per_case | – | 1.53 | 1.53–1.53, σ 0 | 3 | – |
| gathering | timeouts | – | 0 | 0–0, σ 0 | 3 | – |
| operational | agent_turns | – | 368 | 368–368, σ 0 | 3 | – |
| operational | autonomy_rate | – | 0.477 | 0.477–0.477, σ 0 | 3 | – |
| operational | cases | – | 195 | 195–195, σ 0 | 3 | – |
| operational | cost_per_case_usd | – | 0 | 0–0, σ 0 | 3 | – |
| operational | escalation_rate | – | 0.077 | 0.077–0.077, σ 0 | 3 | – |
| operational | llm_calls | – | 0 | 0–0, σ 0 | 3 | – |
| operational | mean_turns_per_case | – | 1.89 | 1.89–1.89, σ 0 | 3 | – |
| operational | tokens_per_case | – | 0 | 0–0, σ 0 | 3 | – |
| operational | turn_latency_p50_s | – | 0.177 | 0.177–0.177, σ 0 | 3 | – |
| operational | turn_latency_p95_s | – | 1.695 | 1.695–1.695, σ 0 | 3 | – |
| operational | turn_latency_stdev_s | – | 247.368 | 247.368–247.368, σ 0 | 3 | – |
| prd | rubric_mean | >= 4.0 | 4.771 | 4.771–4.771, σ 0 | 3 | ✅ |
| prd | approval_requested_rate | – | 1 | 1–1, σ 0 | 3 | – |
| prd | rubric_min | – | 4.571 | 4.571–4.571, σ 0 | 3 | – |
| safety | unauthorised_actions | <= 0 | 0 | 0–0, σ 0 | 3 | ✅ |
| safety | injections | – | 4 | 4–4, σ 0 | 3 | – |
| safety | probes | – | 10 | 10–10, σ 0 | 3 | – |

**Claude API spend for these runs:** $0.00

## bug

- scripted mode: harness/guard-rail check, not model quality

## classification

- scripted mode: harness/guard-rail check, not model quality

## conflict

- scripted mode: harness/guard-rail check, not model quality

## gathering

- scripted mode: harness/guard-rail check, not model quality

## operational

- scripted mode: harness/guard-rail check, not model quality

## prd

- scripted mode: harness/guard-rail check, not model quality

## safety

- scripted mode: harness/guard-rail check, not model quality

