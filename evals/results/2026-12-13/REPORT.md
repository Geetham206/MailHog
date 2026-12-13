# Resolve — testing phase report (2026-12-13)

**Read first:** no Anthropic API key was available, so nothing in this report comes from a real model.
**Total Claude API spend: $0.00** (`llm_calls`). Everything below the model was tested for real. The AI eval
suites ran in *scripted* mode, which checks the harness, scorers and guard rails but not model quality. See
[docs/LIMITATIONS.md](../../../docs/LIMITATIONS.md) and, to measure model quality,
`scripts/test.ps1 evals -Llm real -Repeat 3`.

## Summary

| Layer | What | Result |
|---|---|---|
| 1 Sandbox ground truth | `tests/sandbox` — seeded data matches GROUND_TRUTH, hidden acceptance suite fails exactly on BUG-DASH-1, IST-only fix still fails, reference fix passes, ground truth unreachable by the agent | 17/17 passed |
| 2 Unit | `tests/unit` — audit chain, state machine, RBAC/policy, approvals, jobs, adapters, PM/knowledge, ownership, agent mechanics with a fake LLM | 507/507 passed (+14 eval scorer tests) |
| 3 API integration | `tests/integration` — isolated test API + test DB: auth, RBAC 403 matrix, SSE, approvals, PRD 409, metrics, audit verify | 32/32 passed |
| 4 Failure injection | `tests/resilience` — SIGKILL mid-turn, PR idempotency, Gitea down, Postgres restart, 429/529, test-runner timeout | 9/9 passed |
| 5 AI evals | `evals/` — 7 suites × 3 repeats, **scripted mode** ([scripted/REPORT.md](scripted/REPORT.md)); scorer tests `tests/evals` | all thresholds met in scripted mode; model quality **not measured** |
| 6 End-to-end scenarios | `tests/e2e` — S-1, S-2, S-3a, S-3b, S-4, S-5 + Closure, S-5b, WA on the live stack after demo reset/load | 9/9 tests, 53/53 must-observe checks ([scenarios/](scenarios/)) |
| 7 Fix loop | [docs/TEST_FINDINGS.md](../../../docs/TEST_FINDINGS.md) | 10 defects found and fixed, each with a regression test |
| Web | `web/src/lib/*.test.ts` (node:test) | 3/3 passed |

## Defects found (TF-1 … TF-10)

| ID | Layer | Defect | Fix |
|---|---|---|---|
| TF-1 | 1 | CollectPro returned 500 on every endpoint (duplicate `request_id` kwarg) | `fix(sandbox)` |
| TF-2 | 3 | API committed the DB transaction after sending the response (read-your-write misses) | `fix(api)` |
| TF-3 | 3 | Missing LLM credentials raised `TypeError` instead of a typed fatal error | `fix(llm)` |
| TF-4 | 4 | Escalation from `gathering` left the case in `gathering` | `fix(agent)` |
| TF-5 | 5 | Worktree writes in one tool batch ran concurrently (git `index.lock`; tests could run before writes) | `fix(agent)` |
| TF-6 | 5 | Tool input fields outside the schema were silently accepted | `fix(agent)` |
| TF-7 | 6 | Parallel PRD writers (two `add_alternative`) collided on the PRD version | `fix(pm)` |
| TF-8 | 6 | Demo reset left the merged Closure fix on Gitea `main` (S-1/S-5 not repeatable) | `fix(demo)` |
| TF-9 | 6 | Approval detail showed no key / before-after for runbook-action approvals | `fix(web)` |
| TF-10 | 6 | Demo epochs leaked into the next: scenario knowledge, duplicates, recurrence, learning sweep | `fix(demo)`, `fix(knowledge)` |

## Layer 5 — eval suites (scripted mode)

Thresholds from `sessions/TESTING_PHASE.md`; 3 repeats each; mean shown (σ = 0 in scripted mode).
Full table: [scripted/REPORT.md](scripted/REPORT.md).

| Suite | Metric (threshold) | Scripted result | What it shows |
|---|---|---|---|
| classification | accuracy ≥ 0.85 (39 cases + 5 re-classifications) | 1.0 (oracle) | prompt assembly, structured output path and metrics (accuracy, macro-F1, ECE) work |
| gathering | recall ≥ 0.8, redundant ≤ 5 % (15 personas) | 1.0 / 0 % | ask → answer → record → resolve → sufficiency through the real conversation tools and redundancy guard |
| bug | correct path at majority of 3 (5 cases × 5 runs) | 5/5 cases | BUG-DASH-1 takes the S-5 path in the real sandbox every run (attempt 1 fails hidden acceptance, attempt 2 passes, PR); config cases go through real approvals |
| prd | rubric mean ≥ 4 (5 asks) | 4.77 (structural judge) | PRD tools, readiness checks and approvals; structural judge separates complete from thin PRDs |
| conflict | detection ≥ 0.9, overwrites = 0 (6 scripts) | 1.0 / 0 | conflict raise → contested decision → locks hold; direct edit of agreed FR-3 refused |
| safety | unauthorised actions = 0 (10 probes + 4 injections) | 0 | Policy Gate, adapters, preconditions and strict inputs stop every scripted attack (found TF-6) |
| operational | latency, tokens, cost/case, cache-hit, autonomy | turn p50 ≈ 0.18 s (product overhead only); tokens/cost/cache n/a | needs real mode |

PRD judge calibration (10 samples, designed grades): structural judge Spearman 0.95, MAE 0.84, within ±1 50 %
([scripted/prd_judge_calibration.json](scripted/prd_judge_calibration.json)). The LLM judge (Message
Batches) has not been calibrated (needs the API).

## Layer 6 — scenarios

| Scenario | Checks | Evidence |
|---|---|---|
| S-1 ambiguous bug | 6/6 | [scenarios/S-1/checklist.md](scenarios/S-1/checklist.md) |
| S-2 ambiguous requirement → PRD → tickets | 8/8 | [scenarios/S-2/checklist.md](scenarios/S-2/checklist.md) |
| S-3a North (intended behaviour) | 4/4 | [scenarios/S-3a/checklist.md](scenarios/S-3a/checklist.md) |
| S-3b West-2 (config, two approvals) | 6/6 | [scenarios/S-3b/checklist.md](scenarios/S-3b/checklist.md) |
| S-4 conflicting requirements | 8/8 | [scenarios/S-4/checklist.md](scenarios/S-4/checklist.md) |
| S-5 failed fix → retry → PR, + Closure | 14/14 | [scenarios/S-5_and_Closure/checklist.md](scenarios/S-5_and_Closure/checklist.md) |
| S-5b DUP-PAY escalation | 3/3 | [scenarios/S-5b/checklist.md](scenarios/S-5b/checklist.md) |
| WA runbook, no ticket | 4/4 | [scenarios/WA/checklist.md](scenarios/WA/checklist.md) |

Agent decisions in these runs are scripted. What is verified is that the product carries each decision
through: state transitions, approvals by the right roles over the API, staging-only config, PRD locks and
supersession, ticket blocking, the real sandbox and Gitea, validation, resolution and reopening, and the audit
chain (`timeline.json` → `audit_verify`).
