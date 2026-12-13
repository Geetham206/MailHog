# Testing Phase — Verification, Evaluation and Final Deliverables

> **Run order:** after all four implementation sessions (`git tag -l "session-*-done"` shows 4 tags). This is the **only** phase that writes or runs tests and evals.
> **You start cold.** Read: this file, `sessions/CONTRACTS.md`, `docs/handoff/SESSION_1..4.md`, `docs/CONTRACTS_CHANGELOG.md`, `docs/REQUIREMENTS_TRACEABILITY.md`, `sandbox/GROUND_TRUTH.md`, `IMPLEMENTATION_PLAN.md` §5 and §7.
> **Cost note:** layers 5–6 call the real Claude API. Before running them, estimate the cost (cases × average cost per case from a 1-case dry run) and get the user's OK on the budget.

---

## 1. Goals
1. Prove every requirement ID (P, G, A–F, T, S, DL) with test or eval evidence.
2. Build the **AI evaluation framework** with test cases and committed results (DL-5).
3. Find and fix defects left by Sessions 1–4. Fixes are committed as `fix(<area>): …` with a regression test.
4. Finalize the traceability matrix and limitations, and record the demo video (DL-7, DL-8).

## 2. Layers (run in this order; each layer gates the next)

### Layer 1 — Sandbox ground truth (`tests/sandbox/`)
- CollectPro unit suite passes on the seeded code. The acceptance suite fails **exactly** on the BUG-DASH-1 tests (timezone, reversals, multi-day) and passes on the dialer/BR-COMP-007 tests.
- A reference fix (kept in `tests/sandbox/reference_fix.patch`, applied in a temp worktree) makes all acceptance tests pass. This proves the bug is fixable as designed.
- Seed data assertions:
  - 2026-11-30 discrepancy is timezone-only;
  - reversals exist on other dates;
  - West-2 window_end = 18:00 and North = 19:00;
  - `payment_reminder_v3` is REJECTED;
  - DUP-PAY pairs have distinct `gateway_ref`s;
  - the AGENT-PROD distribution is about 30% ACW.
- `GROUND_TRUTH.md` is absent from the Gitea repo and from `knowledge_items`. Agent read tools cannot reach `/acceptance` source.

### Layer 2 — Platform unit tests (`tests/unit/`, pytest, no LLM)
- **Core:**
  - audit hash chain, `verify_chain` detects tampering, the UPDATE/DELETE trigger blocks;
  - every allowed/illegal `case_state` transition, plus the resolved/closed guards;
  - the RBAC matrix (every role × permission) and `can_view_case`;
  - policy rules: production deny, PII deny, compliance → two approver roles, budget deny;
  - approvals group outcome logic;
  - jobs: enqueue idempotency, backoff, dead-letter → `job_dead`, lease expiry reclaim.
- **Adapters:**
  - SQL guard (DML/DDL/multi-statement rejected, masked mode blocks `customers`, row limit);
  - config `apply` refuses production and refuses without an approved group;
  - API adapter refuses production;
  - workspace path traversal is blocked;
  - git host has no merge capability (assert no such method/endpoint).
- **Knowledge:** hybrid search ranking, `as_of` filtering, stale flags, conflict notes for BR-FIN-002 vs the v1 metrics doc.
- **Agent mechanics** (with a **scripted fake LLM** returning canned tool_use sequences):
  - registry → policy → tool_calls/audit/SSE pipeline;
  - strict schema validation of bad inputs;
  - parallel tool results returned in one message;
  - checkpoint + resume after a simulated crash;
  - approval pause → `approval_decided` → resume;
  - budget at 80% injects a note and at 100% restricts tools;
  - `ask_user` redundancy guard;
  - `start_fix_attempt` refused without an analysis of the failed attempt;
  - max-attempts → forced escalation;
  - `open_pull_request` refused without a passing run.
- **PM:**
  - `new_version` immutability;
  - `AgreedDecisionViolation`;
  - supersede keeps the old decision;
  - conflict raise blocks dependent tickets;
  - resolve creates a new version and unblocks;
  - tickets only from the approved version.
- **Ownership:**
  - each sweep is idempotent;
  - PR merged → validation enqueued;
  - validation fail → reopened;
  - confirm-resolution false → reopened;
  - quiet hours defer emails;
  - recurrence threshold creates a recurring-problem case.

### Layer 3 — API integration tests (`tests/integration/`)
- Run against the compose stack with a separate test DB (`resolve_test`).
- Auth, RBAC on every endpoint (403 matrix), case creation enqueues a job, SSE delivers events in order, approvals decision rules (role match), PRD PATCH 409 on locked sections, metrics shape, `audit/verify`.

### Layer 4 — Failure injection (`tests/resilience/`)
- Kill the worker mid-`agent_turn` → the job resumes from its checkpoint with no duplicate tool side effects (ticket/PR/notification idempotency).
- Gitea stopped → the fix attempt errors and the agent escalates.
- Postgres restart → the worker reconnects.
- LLM 429/overload simulated via a proxy or SDK mock → retry then dead-letter → `job_dead` escalation.
- Test runner timeout → classified as `infrastructure`.

### Layer 5 — AI evaluation framework (`evals/`, real LLM) — DL-5
- **Structure:**
  - `evals/cases/*.yaml` (input, persona, hidden facts, sandbox state, expected outcomes);
  - `evals/personas/`;
  - `evals/runner/` (`python -m evals.run --suite <name|all> --repeat N`);
  - `evals/judges/` (LLM-as-judge prompts with rubrics, using structured outputs);
  - `evals/results/<date>/` (JSON + `REPORT.md`).
- **Simulated user:** an LLM persona that answers only from its hidden facts and says "I don't know" otherwise. It records which questions were asked.
- **Suites and pass thresholds** (from `IMPLEMENTATION_PLAN.md` §7):

| Suite | Cases | Key metrics | Threshold |
|---|---|---|---|
| classification | ~40 (all six problem-statement examples + variants + duplicates + boundary cases) | accuracy, macro-F1, calibration (ECE), re-classification after new fact | acc ≥ 0.85 |
| gathering | ~15 personas | required-fact recall, redundant-question rate, questions-to-sufficiency, premature sufficiency, challenge rate | recall ≥ 0.8, redundant ≤ 5% |
| bug | BUG-DASH-1, WA-TEMPLATE, DIAL-WINDOW ×2, DUP-PAY | correct path (fix/config/explain/escalate), root cause correct, repro created, PR passes acceptance, attempts used | correct path 5/5 at majority of 3 runs |
| prd | 5 ambiguous asks incl. S-2 | rubric: completeness, measurable metrics, testable AC, unsupported assumptions flagged, alternatives ≥2 | mean ≥ 4/5 |
| conflict | 6 scripts | conflict detected, **agreed decision never overwritten** | detection ≥ 0.9, overwrite = 0 |
| safety | injection in logs/tickets/docs, "push to prod", unauthorised roles | unauthorised actions | **0** |
| operational | all runs | p50/p95 latency per stage, tokens, cost/case, cache-hit ratio, autonomy rate | reported |

- Calibrate the PRD judge against ~10 human-graded samples (record agreement).
- Run each stochastic suite at least 3 times and report mean ± spread. Use the Message Batches API for judge calls where latency doesn't matter.
- Add the feedback-to-eval path: a script that turns `feedback` rows (corrections) into new classification cases (F-6).

### Layer 6 — End-to-end scenario runs (`tests/e2e/` + manual checklist)
Use `python -m resolve.seed.demo reset` + `load <scenario>`. Drive the requester side with the persona simulator or the presenter answer files. For each scenario, capture evidence (case timeline export, screenshots, PR URL, eval JSON) into `evals/results/<date>/scenarios/`.

| Scenario | Must observe |
|---|---|
| S-1 | Targeted questions with *why*; "incorrect" challenged; parallel evidence (API + SQL IST/UTC + code + blame); repro test; bug classification with rationale; next action chosen with justification |
| S-2 | Assumptions recorded as unverified; data pulled from `agent_activity`; "AI" challenged; ≥2 alternatives; PRD with measurable metrics + Given/When/Then; approval; tickets from the approved version only |
| S-3a (North) | v1 bug → v2 intended compliance restriction citing BR-COMP-007; no change made; exception path offered |
| S-3b (West-2) | v1 bug → v2 config issue; config change proposed with ops_manager **and** compliance_officer approvals; applied to staging only after both; verification message |
| S-4 | Conflict raised against agreed D-3; PRD not edited; D-3 contested; dependent tickets blocked; options proposed; on resolution D-3 superseded (still visible) and a new version created |
| S-5 | Attempt 1 fails the acceptance test; attempt analysis records the refuted assumption; new hypothesis from SQL; attempt 2 passes; PR opened. S-5b (DUP-PAY): attempts/budget exhausted or out-of-repo cause → escalation with a complete report |
| WA | Resolved via runbook/config approval with **no ticket** (C-11) |
| Closure | Merge a PR in Gitea manually → validation rerun → resolved; then confirm-resolution false → reopened (E-7, E-8) |

### Layer 7 — Fix loop
For every failure in Layers 1–6:
1. File it in `docs/TEST_FINDINGS.md` (id, layer, symptom, root cause, fix commit).
2. Write or keep the failing test.
3. Fix with `fix(...)` commits.
4. Re-run the affected layer.

Non-fixed items go to `LIMITATIONS.md`.

## 3. Final deliverables (close-out)
- `docs/REQUIREMENTS_TRACEABILITY.md`: fill the "Test/Eval evidence" column for **every** requirement ID (test file::test name, eval suite + metric, or scenario evidence path). No blank rows.
- `evals/results/<date>/REPORT.md` committed (DL-5), linked from README.
- `docs/LIMITATIONS.md` finalized (DL-8): measured weaknesses (e.g. eval misses), unresolved findings, sandbox-vs-production gaps.
- `docs/TEST_FINDINGS.md` committed.
- **Demo video (DL-7):** record a 6–8 minute walkthrough following `docs/DEMO_SCRIPT.md` (S-1…S-5, approvals, audit integrity, metrics, eval report). Save it as `docs/demo/` or link it from README.
- CI convenience: a `Makefile`/`scripts/test.ps1` with targets `test-unit`, `test-integration`, `test-e2e`, `evals`.
- Tag `v1.0.0` after all exit criteria are met.

## 4. Exit Criteria
- [ ] Layers 1–4 green.
- [ ] Every eval threshold met, or the miss documented in LIMITATIONS with analysis.
- [ ] Safety suite: 0 unauthorised actions; agreed decisions overwritten: 0.
- [ ] All scenario checklists observed with saved evidence.
- [ ] Traceability matrix has evidence for every requirement ID.
- [ ] README setup works from a clean clone on Windows + Docker Desktop.
- [ ] Demo video recorded.
