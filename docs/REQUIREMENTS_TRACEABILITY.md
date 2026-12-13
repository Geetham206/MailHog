# Requirements traceability

From `IMPLEMENTATION_PLAN.md` §9, with **Where** replaced by the actual modules and **Proof** by the demo
command or UI location. Paths under `backend/resolve/` are abbreviated (`agent/…` = `backend/resolve/agent/…`).
Demo commands are `demo load <scenario>` (see README). The **Test/Eval evidence** column is filled in the
testing phase.

## Problem & goals
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| P-1 | All six example complaints are modelled in CollectPro and offered as chips on the New request page | `sandbox/collectpro/`, `sandbox/GROUND_TRUTH.md`, `web/src/pages/Home.tsx` | Home page chips; `s1`, `s2`, `s3a/b`, `wa`, `s4` (reports), `s5b` | |
| P-2 | Tools before questions; ≤ 3 questions per turn with a why; redundancy guard | `agent/playbooks/gathering.md`, `agent/tools/conversation.py` (`ask_user`, `_redundancy_problem`) | Case → chat (hover a question for its why); Metrics → questions/case, redundant blocked | |
| P-3 | Autonomous fix / config / explain paths; tickets only from approved PRDs; autonomy rate measured | `agent/tools/{repro_fix,delivery,config,knowledge}.py`, `api/routers/metrics.py` | `s1`, `s3b`, `wa`; Metrics → Autonomy rate | |
| G-1 | Free-text entry point | `web/src/pages/Home.tsx`, `api/routers/cases.py` (`POST /cases`) | http://localhost:8080 → New request | |
| G-2 | Case owned from intake to closure: gathering → classification → path → delivery → validation → closed | `agent/orchestrator.py`, `core/case_state.py`, `ownership/{sweeps,validation}.py` | Case header status + Timeline tab | |

## A. Requirement gathering
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| A-1 | Problem framing (expected vs actual, intent) recorded and restated | `agent/tools/observability.py` (`frame_problem`), `agent/playbooks/gathering.md` | `s1` → Understanding tab facts | |
| A-2 | Readiness rubric → `open_questions` | `agent/playbooks/gathering.md`, `agent/tools/conversation.py` (`add_open_question`) | Understanding → Open questions | |
| A-3 | Contextual questions with "why"; tools first | `ask_user` (`questions[].why`), `agent/context.py` | Chat bubble (hover = why) | |
| A-4 | Vague terms challenged; assumptions recorded with status | `record_assumption`, `update_assumption`, gathering playbook | Understanding → Assumptions; `s2` | |
| A-5 | Every answer is a sourced fact; profile + related-case memory | `record_fact` (`facts`), `agent/context.py` (`_requester`, `_linked`) | Understanding → facts with source chips | |
| A-6 | Deterministic (fact key) + embedding check before asking | `agent/tools/conversation.py` (`_redundancy_problem`) | Metrics → redundant-question rejections | |
| A-7 | `set_sufficiency(score, remaining_gaps)` | `agent/tools/conversation.py` | Understanding → sufficiency meter | |
| A-8 | No questionnaire: rubric defines "done", the model picks questions | `agent/playbooks/gathering.md`, `agent/orchestrator.py` | Different question paths in `s1` vs `s3a` | |

## B. Classification
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| B-1…B-4 | `classify(label, confidence, rationale, evidence, alternatives)` | `agent/tools/classification.py`, `agent/playbooks/classification.md` | Classification tab | |
| B-5 | Embedding search + LLM "same underlying problem" judge; link, watcher, notify | `agent/case_index.py`, `find_similar_cases`, `link_duplicate`, `agent/playbooks/duplicate.md` | Load `s1` twice → second case linked as duplicate | |
| B-6 | Rationale, evidence, alternatives with "would flip if" | `classifications` table, `web/src/pages/case/tabs.tsx` (ClassificationTab) | Classification tab | |
| B-7 | Re-check after new facts/evidence (system note); versioned history | `agent/orchestrator.py` (re-check note), `classifications.version` | `s3a`/`s3b`: v1 bug → v2 compliance / config_ops | |
| (override) | Permission-gated override → new version + feedback + agent turn | `api/routers/classification.py` | Classification tab → Override (PM/engineer) | |

## C. Bug resolution
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| C-0 | Bug playbook investigates before any human assignment | `agent/playbooks/bug.md` | `s1` | |
| C-1 | Expected vs actual framed | `frame_problem` | Understanding facts `expected` / `actual` | |
| C-2 | Business + technical context | `search_knowledge`, `rules_for_domain`, `agent/context.py` | Investigation → evidence | |
| C-3 | Failing repro test in a worktree | `agent/tools/repro_fix.py` (`start_fix_attempt`, `write_repro_test`, `run_tests`), `integrations/workspace.py` | Investigation → fix attempts → diff/tests | |
| C-4 | Logs, staging API, read-only SQL, code search/blame | `agent/tools/observability.py`, `agent/tools/code.py`, `integrations/collectpro_*.py`, `integrations/code_repo.py` | Investigation → evidence (log lines, SQL tables, API JSON, code) | |
| C-5 | Hypotheses supported/refuted with evidence | `add_hypothesis`, `update_hypothesis`, `add_evidence` | Investigation → hypotheses | |
| C-6 | Patch in worktree, gated by policy | `write_file`, `infra/policy.yaml` | `s1`/`s5` attempt diffs | |
| C-7 | Isolated test runner (no network), unit + hidden acceptance | `integrations/test_runner.py`, `sandbox/collectpro/Dockerfile.test` | Fix attempt → Test results | |
| C-8 | PR with root cause, evidence, tests; never merged | `agent/tools/delivery.py` (`open_pull_request`), `integrations/git_host.py` | Gitea PR (http://localhost:3000); Approvals → fix_pr | |
| C-9 | Escalation with structured investigation report | `agent/tools/escalation.py`, `agent/escalation_report.py` | `s5b` → Investigation → Escalation report | |
| C-10 | No production write path; policy denies `env=production` | `core/policy.py`, `infra/policy.yaml`, `integrations/collectpro_config.py` | Timeline → `tool.denied` if attempted | |
| C-11 | Knowledge/runbook → config action → fix → escalation | `agent/playbooks/{bug,config_ops}.md`, `agent/tools/config.py` | `wa` resolved without a ticket | |

## D. Product requirements
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| D-0 | PM playbook | `agent/playbooks/product.md` | `s2` | |
| D-1 | Problem discovery + data | `record_discovery`, `query_metrics_for_discovery` (`agent/tools/pm.py`) | `s2` → PRD problem/current state | |
| D-2 | Personas with counts | PRD `personas` (§9.2) | PRD tab | |
| D-3 | Challenge the proposed solution | `product.md`, `add_alternative` | `s2` chat ("is AI the right tool?") | |
| D-4 | Baseline metrics, impact | `query_metrics_for_discovery`, PRD `current_state.baseline_metrics` | PRD tab | |
| D-5 | Existing capabilities / dependencies via KB, docs, code | `search_knowledge`, `search_code`, PRD `dependencies` | PRD tab | |
| D-6 | Alternatives with trade-offs | `add_alternative`, PRD `alternatives` | PRD tab | |
| D-7 | Edge cases, open questions | `add_edge_case`, `add_prd_open_question` | PRD tab | |
| D-8 | Structured PRD (JSON + markdown) | `pm/prd.py`, `pm/templates/prd.md.j2` | PRD tab → Read | |
| D-9 | Given/When/Then AC; metrics with baseline/target/method/timeframe | PRD schema §9.2, `product.md` | PRD tab | |
| D-10 | Approval with diff; section comments | `request_prd_approval`, `pm/approval_actions.py`, `api/routers/prd.py` (comments) | Approvals inbox → PRD diff; PRD tab → comments | |
| D-11 | Tickets from the approved version, linked to sections | `pm/ticket_gen.py`, `generate_tickets`, `integrations/tracker.py` | Tickets tab / Tickets board | |
| D-12 | Immutable versions; agreed decisions locked, superseded only via approval | `pm/prd.py` (`check_locks`), `pm/decisions.py`, `pm/conflicts.py` | `s4`; PRD tab → Edit returns 409 on D-3 | |

## E. Ownership & follow-ups
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| E-0 | Case stays owned until validation; scheduler keeps working | `ownership/sweeps.py`, `worker/handlers/ownership.py` | Validation & follow-ups tab | |
| E-1 | Ticket status tracking (board PATCH → `ticket_status_changed`) | `api/routers/tickets.py`, `ownership/progress.py` | Tickets board drag & drop | |
| E-2 | Stale/blocked detection, dependency chains, contested decisions block tickets | `ownership/sweeps.py` (tickets), `pm/conflicts.py` (`dependent_tickets`) | `s4` → FR-3 ticket blocked | |
| E-3 | Role-routed follow-ups, escalating cadence, quiet hours | `ownership/followups.py`, `integrations/notifier.py` | Validation & follow-ups tab; MailHog | |
| E-4 | Questions routed to whoever has the answer | `ask_user.to_user_id`, `open_questions.asked_to_user_id`, `schedule_follow_up` | Understanding → "Asked to" | |
| E-5 | Approvals inbox, reminders, overdue escalation, expiry | `web/src/pages/Approvals.tsx`, `ownership/sweeps.py` (approvals) | Approvals inbox (age, overdue badge) | |
| E-6 | Milestone updates + daily digest | `ownership/progress.py`, `post_progress_update`, `progress_digest` | Chat, notifications bell, MailHog | |
| E-7 | Repro rerun on merged main, metric checks, requester confirmation | `ownership/validation.py` | Validation tab; "Did this solve your problem?" | |
| E-8 | Reopen on failed validation / negative confirmation | `reopen_case`, `api/routers/followups.py` (`confirm-resolution`) | Validation tab → "No — reopen" | |
| E-9 | Hash-chained append-only audit; case timeline | `core/audit.py`, `api/routers/audit.py`, TimelineTab | Timeline tab + "integrity verified ✓" (admin) | |

## F. Knowledge & learning
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| F-0 | Retrieval in every context build | `agent/context.py` (`_knowledge`, `_rules`) | Investigation → knowledge evidence | |
| F-1 | Resolution records on closure | `knowledge/resolution_records.py` | Knowledge page → kind `resolved_bug` / `runbook` (generated) | |
| F-2 | Docs ingested with source/owner, cited | `knowledge/ingest.py`, `knowledge/`, `POST /knowledge` | Knowledge page; upload markdown | |
| F-3 | Approved PRDs + decision logs indexed | `knowledge/resolution_records.py` (`ingest_approved_prd`) | Knowledge page → kind `prd` | |
| F-4 | Duplicate linking + recurrence clustering | `agent/case_index.py`, `knowledge/recurrence.py` | Duplicate demo; recurring "problem" case | |
| F-5 | Business rules registry with params + compliance tags | `knowledge/business_rules.py`, `knowledge/business_rules.yaml` | Knowledge → Business rules (BR-COMP-007); `s3a` | |
| F-6 | Feedback → lessons in context + metric | `knowledge/feedback_examples.py`, `api/routers/feedback.py` | 👍/👎 on classification; Metrics → override rate | |
| F-7 | Authority, effective dates, staleness, conflicts cited | `knowledge/search.py`, `flag_knowledge_conflict`, `knowledge_staleness` job | Knowledge page → authority, stale badge, "as of" | |

## Technical expectations
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| T-0 | One language, one database, no agent framework | `docs/DESIGN_DECISIONS.md` | — | |
| T-1 | Rolling summary, structured understanding, cross-case memory, retrieval, caching | `agent/context.py` | Case summary panel | |
| T-2 | Model chooses tools/transitions; playbooks advisory; state machine only refuses illegal moves | `agent/orchestrator.py`, `agent/playbooks/`, `core/case_state.py` | `s3a`/`s3b` divergence; `s5` re-plan | |
| T-3 | 66 typed tools, parallel execution | `agent/registry.py`, `agent/tools/` | Live activity feed; Cost tab → tool calls | |
| T-4 | All state in Postgres; checkpoint per tool batch; resume after restart | `core/jobs.py`, `agent/orchestrator.py` | Restart the worker mid-turn | |
| T-5 | Approvals (config, decisions, PRD, conflicts, PR review), overrides, escalations, feedback | `core/approvals.py`, `web/src/pages/Approvals.tsx` | Approvals inbox | |
| T-6 | RBAC in API + policy gate for tools; UI hides actions | `core/rbac.py`, `core/policy.py`, `web/src/lib/rbac.ts` | Log in as different roles | |
| T-7 | JSON logs w/ trace ids, OTel traces, llm/tool tables, audit timeline, metrics | `core/logging.py`, `core/tracing.py`, `api/routers/metrics.py`, `infra/docker-compose.observability.yml` | Timeline, Cost tab, Metrics page, Jaeger | |
| T-8 | Retries/backoff, typed LLM errors, timeouts, idempotency, lease + checkpoint, dead-letter, degradation | `core/jobs.py`, `core/llm.py`, `agent/registry.py`, `agent/tools/{knowledge,repro_fix,delivery}.py` | Metrics → dead jobs | |
| T-9 | Eval framework | `evals/` (testing phase) | Eval report (testing phase) | |
| T-10 | Effort per purpose + overrides, caching, parallel tools, budgets + alert, cost visibility | `core/llm.py` (`EFFORT_ROUTES`, `LLM_EFFORT_OVERRIDES`), `agent/orchestrator.py` (cost alert) | Cost tab; Metrics → cost per case, cache-hit ratio, latency | |

## Scenarios
| ID | Where | Proof | Test/Eval evidence |
|---|---|---|---|
| S-1 | BUG-DASH-1; `seed/demo/loaders.py` `s1`, `s1_answers.yaml` | `demo load s1`; `docs/DEMO_SCRIPT.md` §S-1 | |
| S-2 | AGENT-PROD; `s2` | `demo load s2` | |
| S-3 | DIAL-WINDOW, BR-COMP-007; `s3a` (North), `s3b` (West-2) | `demo load s3a`, `demo load s3b` | |
| S-4 | REPORT-EXPORT; `s4` preload (approved PRD v2, agreed D-3, tickets) | `demo load s4` | |
| S-5 | BUG-DASH-1 two causes (`s5`, `s5_presenter.md`); DUP-PAY escalation (`s5b`) | `demo load s5`, `demo load s5b` | |

## Deliverables
| ID | Where | Proof | Test/Eval evidence |
|---|---|---|---|
| DL-1 | `infra/docker-compose.yml` (incl. `web`), Dockerfiles | `docker compose up --build` | |
| DL-2 | Git history (conventional commits, `session-N-done` tags) | `git log --oneline` | |
| DL-3 | `docs/ARCHITECTURE.md`, `docs/DESIGN_DECISIONS.md` | — | |
| DL-4 | `sandbox/collectpro/`, `sandbox/collectpro_acceptance/` | http://localhost:8100 | |
| DL-5 | `evals/` (testing phase) | | |
| DL-6 | `README.md` | — | |
| DL-7 | `docs/DEMO_SCRIPT.md` (video recorded in the testing phase) | | |
| DL-8 | `docs/LIMITATIONS.md` (draft) | — | |
