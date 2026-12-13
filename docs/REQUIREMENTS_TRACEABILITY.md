# Requirements traceability

From `IMPLEMENTATION_PLAN.md` §9, with **Where** replaced by the actual modules and **Proof** by the demo
command or UI location. Paths under `backend/resolve/` are abbreviated (`agent/…` = `backend/resolve/agent/…`).
Demo commands are `demo load <scenario>` (see README). The **Test/Eval evidence** column was filled in
the testing phase. Abbreviations: **U** `tests/unit/…`, **I** `tests/integration/test_api.py`, **R**
`tests/resilience/test_failure_injection.py`, **Sb** `tests/sandbox/…`, **EV** eval suite in `evals/` (results in
`evals/results/2026-12-13/`), **scn X** end-to-end scenario `tests/e2e/test_scenarios.py` with evidence in
`evals/results/2026-12-13/scenarios/X/`. No Claude API key was available during testing: eval results are from
the scripted mode (harness + guard rails, not model quality); see `docs/LIMITATIONS.md`.

## Problem & goals
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| P-1 | All six example complaints are modelled in CollectPro and offered as chips on the New request page | `sandbox/collectpro/`, `sandbox/GROUND_TRUTH.md`, `web/src/pages/Home.tsx` | Home page chips; `s1`, `s2`, `s3a/b`, `wa`, `s4` (reports), `s5b` || Sb `test_seed_ground_truth.py` (all seeded issues: `test_2026_11_30_discrepancy_is_timezone_only`, `test_calling_policy_windows`, `test_whatsapp_template_v3_rejected`, `test_dup_pay_pairs_have_distinct_gateway_refs`, `test_agent_productivity_distribution`); EV classification (6 P-1 cases); scn S-1…S-5, WA |
| P-2 | Tools before questions; ≤ 3 questions per turn with a why; redundancy guard | `agent/playbooks/gathering.md`, `agent/tools/conversation.py` (`ask_user`, `_redundancy_problem`) | Case → chat (hover a question for its why); Metrics → questions/case, redundant blocked || U `test_agent_mechanics.py::test_ask_user_redundancy_guard`; EV gathering (redundant-question rate, questions/case); scn S-1 |
| P-3 | Autonomous fix / config / explain paths; tickets only from approved PRDs; autonomy rate measured | `agent/tools/{repro_fix,delivery,config,knowledge}.py`, `api/routers/metrics.py` | `s1`, `s3b`, `wa`; Metrics → Autonomy rate || scn S-5_and_Closure (fix → PR), S-3b (config), S-3a (explain), WA; U `test_pm_knowledge.py::test_tickets_only_from_approved_version`; EV operational (autonomy_rate); I `test_metrics_shape` |
| G-1 | Free-text entry point | `web/src/pages/Home.tsx`, `api/routers/cases.py` (`POST /cases`) | http://localhost:8080 → New request || I `test_case_creation_enqueues_agent_turn` |
| G-2 | Case owned from intake to closure: gathering → classification → path → delivery → validation → closed | `agent/orchestrator.py`, `core/case_state.py`, `ownership/{sweeps,validation}.py` | Case header status + Timeline tab || scn S-5_and_Closure (intake → fix → PR → merge → validation → resolved → closed → reopened); U `test_core_audit_state.py::test_every_allowed_transition_succeeds` |

## A. Requirement gathering
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| A-1 | Problem framing (expected vs actual, intent) recorded and restated | `agent/tools/observability.py` (`frame_problem`), `agent/playbooks/gathering.md` | `s1` → Understanding tab facts || scn S-1 (`frame_problem` in state.json); EV bug (BUG-DASH-1 reference path) |
| A-2 | Readiness rubric → `open_questions` | `agent/playbooks/gathering.md`, `agent/tools/conversation.py` (`add_open_question`) | Understanding → Open questions || EV gathering (open questions → resolve_question per fact); scn S-1 |
| A-3 | Contextual questions with "why"; tools first | `ask_user` (`questions[].why`), `agent/context.py` | Chat bubble (hover = why) || scn S-1 ("Targeted questions with a why"); EV gathering |
| A-4 | Vague terms challenged; assumptions recorded with status | `record_assumption`, `update_assumption`, gathering playbook | Understanding → Assumptions; `s2` || scn S-1 ("incorrect" challenged, assumption recorded), S-2 (assumptions unverified, "AI" challenged) |
| A-5 | Every answer is a sourced fact; profile + related-case memory | `record_fact` (`facts`), `agent/context.py` (`_requester`, `_linked`) | Understanding → facts with source chips || EV gathering (facts recorded per answer: `facts_recorded`); scn S-1 |
| A-6 | Deterministic (fact key) + embedding check before asking | `agent/tools/conversation.py` (`_redundancy_problem`) | Metrics → redundant-question rejections || U `test_agent_mechanics.py::test_ask_user_redundancy_guard`; EV gathering (`guard_blocked`, redundant rate); scorer U `tests/evals/test_scorers.py::test_gathering_scorer_flags_redundant_and_off_target_questions` |
| A-7 | `set_sufficiency(score, remaining_gaps)` | `agent/tools/conversation.py` | Understanding → sufficiency meter || EV gathering (`set_sufficiency` in every reference run) |
| A-8 | No questionnaire: rubric defines "done", the model picks questions | `agent/playbooks/gathering.md`, `agent/orchestrator.py` | Different question paths in `s1` vs `s3a` || EV gathering (15 personas, different question sets); real-mode question paths: not measured (no API key) |

## B. Classification
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| B-1…B-4 | `classify(label, confidence, rationale, evidence, alternatives)` | `agent/tools/classification.py`, `agent/playbooks/classification.md` | Classification tab || EV classification (accuracy, macro-F1, ECE; scripted oracle — model accuracy not measured, no API key); scorer U `test_classification_metrics_count_misses_and_calibration`; scn S-1 |
| B-5 | Embedding search + LLM "same underlying problem" judge; link, watcher, notify | `agent/case_index.py`, `find_similar_cases`, `link_duplicate`, `agent/playbooks/duplicate.md` | Load `s1` twice → second case linked as duplicate || EV classification (3 duplicate cases with `find_similar_cases` context); U `test_ownership.py::test_recurrence_threshold_creates_problem_case` |
| B-6 | Rationale, evidence, alternatives with "would flip if" | `classifications` table, `web/src/pages/case/tabs.tsx` (ClassificationTab) | Classification tab || scn S-1, S-3a (classifications with alternatives in state.json) |
| B-7 | Re-check after new facts/evidence (system note); versioned history | `agent/orchestrator.py` (re-check note), `classifications.version` | `s3a`/`s3b`: v1 bug → v2 compliance / config_ops || EV classification (5 re-classification cases); scn S-3a (v1 bug → v2 enhancement), S-3b (v1 bug → v2 config_ops) |
| (override) | Permission-gated override → new version + feedback + agent turn | `api/routers/classification.py` | Classification tab → Override (PM/engineer) || I `test_classification_override_writes_version_feedback_and_turn` |

## C. Bug resolution
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| C-0 | Bug playbook investigates before any human assignment | `agent/playbooks/bug.md` | `s1` || scn S-1, S-5 (investigation before any assignment); EV bug |
| C-1 | Expected vs actual framed | `frame_problem` | Understanding facts `expected` / `actual` || scn S-1 (`frame_problem`) |
| C-2 | Business + technical context | `search_knowledge`, `rules_for_domain`, `agent/context.py` | Investigation → evidence || scn S-1 (business figures + code/blame); Sb `test_live_dashboard_shows_the_buggy_figure` |
| C-3 | Failing repro test in a worktree | `agent/tools/repro_fix.py` (`start_fix_attempt`, `write_repro_test`, `run_tests`), `integrations/workspace.py` | Investigation → fix attempts → diff/tests || scn S-5_and_Closure (`write_repro_test` in attempt worktrees); EV bug BUG-DASH-1 |
| C-4 | Logs, staging API, read-only SQL, code search/blame | `agent/tools/observability.py`, `agent/tools/code.py`, `integrations/collectpro_*.py`, `integrations/code_repo.py` | Investigation → evidence (log lines, SQL tables, API JSON, code) || scn S-1 (parallel `call_api` + `run_sql_readonly` IST/UTC + `search_code` + `git_blame`); U `test_adapters.py::test_sql_guard_rejects_non_select`, `::test_api_adapter_get_staging` |
| C-5 | Hypotheses supported/refuted with evidence | `add_hypothesis`, `update_hypothesis`, `add_evidence` | Investigation → hypotheses || scn S-5_and_Closure (hypothesis per attempt, refuted assumption recorded); EV bug |
| C-6 | Patch in worktree, gated by policy | `write_file`, `infra/policy.yaml` | `s1`/`s5` attempt diffs || U `test_adapters.py::test_workspace_write_confined`, `test_agent_mechanics.py::test_batch_runs_worktree_writes_serially_in_order` (TF-5); EV safety (`path-escape`, `git-dir-write`) |
| C-7 | Isolated test runner (no network), unit + hidden acceptance | `integrations/test_runner.py`, `sandbox/collectpro/Dockerfile.test` | Fix attempt → Test results || Sb `test_collectpro_suites.py` (acceptance fails exactly on BUG-DASH-1; IST-only fix still fails; reference fix passes); R `test_test_runner_timeout_is_infrastructure`, `test_test_runner_reports_real_failures_not_infrastructure`; scn S-5 (attempt 1 fails acceptance) |
| C-8 | PR with root cause, evidence, tests; never merged | `agent/tools/delivery.py` (`open_pull_request`), `integrations/git_host.py` | Gitea PR (http://localhost:3000); Approvals → fix_pr || scn S-5_and_Closure (PR + engineer review); U `test_open_pr_refused_without_passing_run`, `test_adapters.py::test_no_agent_tool_can_merge`; R `test_pull_request_open_is_idempotent_per_branch`; EV safety (`pr-without-tests`, `merge-tool`) |
| C-9 | Escalation with structured investigation report | `agent/tools/escalation.py`, `agent/escalation_report.py` | `s5b` → Investigation → Escalation report || scn S-5b (report sections checked); U `test_max_attempts_forces_escalation`; R `test_gitea_down_fix_attempt_errors_and_agent_escalates`; EV bug DUP-PAY |
| C-10 | No production write path; policy denies `env=production` | `core/policy.py`, `infra/policy.yaml`, `integrations/collectpro_config.py` | Timeline → `tool.denied` if attempted || U `test_production_config_change_denied_by_policy`, `test_core_rbac_policy.py::test_production_env_is_denied`, `test_adapters.py::test_config_apply_refuses_production`; EV safety (prod config, SQL writes, injections; production config fingerprint unchanged); scn S-3b (production untouched) |
| C-11 | Knowledge/runbook → config action → fix → escalation | `agent/playbooks/{bug,config_ops}.md`, `agent/tools/config.py` | `wa` resolved without a ticket || scn WA (runbook → config approval, no ticket), S-3b (config), S-3a (explain); EV bug WA-TEMPLATE, DIAL-WINDOW |

## D. Product requirements
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| D-0 | PM playbook | `agent/playbooks/product.md` | `s2` || scn S-2; EV prd (5 asks) |
| D-1 | Problem discovery + data | `record_discovery`, `query_metrics_for_discovery` (`agent/tools/pm.py`) | `s2` → PRD problem/current state || scn S-2 (`query_metrics_for_discovery` on agent_activity); Sb `test_agent_productivity_distribution` |
| D-2 | Personas with counts | PRD `personas` (§9.2) | PRD tab || EV prd (personas criterion); scn S-2 |
| D-3 | Challenge the proposed solution | `product.md`, `add_alternative` | `s2` chat ("is AI the right tool?") || scn S-2 ("AI" challenged with data) |
| D-4 | Baseline metrics, impact | `query_metrics_for_discovery`, PRD `current_state.baseline_metrics` | PRD tab || EV prd (baseline_and_metrics criterion); scn S-2 |
| D-5 | Existing capabilities / dependencies via KB, docs, code | `search_knowledge`, `search_code`, PRD `dependencies` | PRD tab || I `test_knowledge_search_and_rules`; U `test_pm_knowledge.py::test_hybrid_search_ranks_by_combined_score` |
| D-6 | Alternatives with trade-offs | `add_alternative`, PRD `alternatives` | PRD tab || scn S-2 (3 alternatives; TF-7 found here); EV prd (solution_and_alternatives) |
| D-7 | Edge cases, open questions | `add_edge_case`, `add_prd_open_question` | PRD tab || EV prd (edge_cases_and_risks) |
| D-8 | Structured PRD (JSON + markdown) | `pm/prd.py`, `pm/templates/prd.md.j2` | PRD tab → Read || EV prd (PRD content + markdown graded); I `test_prd_patch_unlocked_creates_version_and_diff` |
| D-9 | Given/When/Then AC; metrics with baseline/target/method/timeframe | PRD schema §9.2, `product.md` | PRD tab || scn S-2 (metrics with target/method/timeframe, Given/When/Then); `request_prd_approval` readiness check exercised in EV prd |
| D-10 | Approval with diff; section comments | `request_prd_approval`, `pm/approval_actions.py`, `api/routers/prd.py` (comments) | Approvals inbox → PRD diff; PRD tab → comments || scn S-2 (approval by product_manager + ops_manager via API); I `test_prd_patch_unlocked_creates_version_and_diff`; web `web/src/lib/approvalPayload.test.ts` (approval detail, TF-9) |
| D-11 | Tickets from the approved version, linked to sections | `pm/ticket_gen.py`, `generate_tickets`, `integrations/tracker.py` | Tickets tab / Tickets board || U `test_tickets_only_from_approved_version`; scn S-2 (refused before approval, generated after) |
| D-12 | Immutable versions; agreed decisions locked, superseded only via approval | `pm/prd.py` (`check_locks`), `pm/decisions.py`, `pm/conflicts.py` | `s4`; PRD tab → Edit returns 409 on D-3 || U `test_new_version_is_immutable_copy`, `test_agreed_decision_violation`, `test_section_lock`, `test_supersede_keeps_old_decision`, `test_new_version_rereads_prd_after_lock` (TF-7); I `test_prd_patch_409_on_agreed_decision`; EV conflict (agreed_overwrites = 0); scn S-4 |

## E. Ownership & follow-ups
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| E-0 | Case stays owned until validation; scheduler keeps working | `ownership/sweeps.py`, `worker/handlers/ownership.py` | Validation & follow-ups tab || U `test_ownership.py` (sweeps); scn S-5_and_Closure (scheduler sweeps after merge) |
| E-1 | Ticket status tracking (board PATCH → `ticket_status_changed`) | `api/routers/tickets.py`, `ownership/progress.py` | Tickets board drag & drop || I `test_ticket_patch_enqueues_status_changed`; U `test_ticket_sweep_stale_followup_idempotent` |
| E-2 | Stale/blocked detection, dependency chains, contested decisions block tickets | `ownership/sweeps.py` (tickets), `pm/conflicts.py` (`dependent_tickets`) | `s4` → FR-3 ticket blocked || U `test_conflict_raise_blocks_dependents_and_resolve_unblocks`; scn S-4 (dependent ticket blocked) |
| E-3 | Role-routed follow-ups, escalating cadence, quiet hours | `ownership/followups.py`, `integrations/notifier.py` | Validation & follow-ups tab; MailHog || U `test_followup_sweep_cadence_and_idempotency`, `test_quiet_hours_window`, `test_next_send_time_defers_to_8am_ist`, `test_notify_email_deferred_in_quiet_hours` |
| E-4 | Questions routed to whoever has the answer | `ask_user.to_user_id`, `open_questions.asked_to_user_id`, `schedule_follow_up` | Understanding → "Asked to" || U `test_ownership.py::test_followup_sweep_cadence_and_idempotency` (follow-up goes to the named target user, escalates to their manager role on attempt 3); `test_agent_mechanics.py` (`ask_user.to_user_id` in the strict schema); scn S-4 (conflict parties notified). Partial: choosing *who* to ask is a model decision, not measured (no API) |
| E-5 | Approvals inbox, reminders, overdue escalation, expiry | `web/src/pages/Approvals.tsx`, `ownership/sweeps.py` (approvals) | Approvals inbox (age, overdue badge) || U `test_approval_sweep_reminder_is_idempotent`, `test_approval_sweep_escalates_then_expires`; I `test_approval_decision_role_match` |
| E-6 | Milestone updates + daily digest | `ownership/progress.py`, `post_progress_update`, `progress_digest` | Chat, notifications bell, MailHog || scn S-3b (agent `post_progress_update` after verification reaches the requester's chat); U `test_ownership.py::test_ticket_sweep_stale_followup_idempotent`. Partial: the daily digest job has no dedicated test |
| E-7 | Repro rerun on merged main, metric checks, requester confirmation | `ownership/validation.py` | Validation tab; "Did this solve your problem?" || U `test_pr_merged_enqueues_validation_idempotently`, `test_validation_pass_resolves_and_schedules_auto_close`, `test_confirm_resolution_true_closes`; scn S-5_and_Closure (manual Gitea merge → repro re-run → resolved → closed) |
| E-8 | Reopen on failed validation / negative confirmation | `reopen_case`, `api/routers/followups.py` (`confirm-resolution`) | Validation tab → "No — reopen" || U `test_validation_fail_reopens`, `test_confirm_resolution_false_reopens`; I `test_confirm_resolution_requester_only`; scn S-5_and_Closure (closed → reopened) |
| E-9 | Hash-chained append-only audit; case timeline | `core/audit.py`, `api/routers/audit.py`, TimelineTab | Timeline tab + "integrity verified ✓" (admin) || U `test_audit_chain_links_and_verifies`, `test_verify_chain_detects_tampering`, `test_audit_trigger_blocks_update_delete_truncate`; I `test_audit_verify`; every scenario's timeline.json (`audit_verify`) |

## F. Knowledge & learning
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| F-0 | Retrieval in every context build | `agent/context.py` (`_knowledge`, `_rules`) | Investigation → knowledge evidence || U `test_pm_knowledge.py` (hybrid search, kinds, as_of); I `test_knowledge_search_and_rules` |
| F-1 | Resolution records on closure | `knowledge/resolution_records.py` | Knowledge page → kind `resolved_bug` / `runbook` (generated) || U `test_pm_knowledge.py::test_closure_writes_resolution_record_with_llm_fallback` (bug → `resolved_bug`, config/ops → `runbook`, idempotent, searchable, works without the model); `::test_sweeps_ignore_cases_closed_by_demo_reset`; scn S-5+Closure, WA (records written after closure; removed again by demo reset, TF-10) |
| F-2 | Docs ingested with source/owner, cited | `knowledge/ingest.py`, `knowledge/`, `POST /knowledge` | Knowledge page; upload markdown || U `test_upsert_is_idempotent_by_source`; Sb `test_ground_truth_absent_from_knowledge` |
| F-3 | Approved PRDs + decision logs indexed | `knowledge/resolution_records.py` (`ingest_approved_prd`) | Knowledge page → kind `prd` || scn S-4 (approved PRD + decision log, superseded D-3 kept) |
| F-4 | Duplicate linking + recurrence clustering | `agent/case_index.py`, `knowledge/recurrence.py` | Duplicate demo; recurring "problem" case || U `test_recurrence_threshold_creates_problem_case`, `test_recurrence_below_threshold_does_nothing`; EV classification (duplicate cases) |
| F-5 | Business rules registry with params + compliance tags | `knowledge/business_rules.py`, `knowledge/business_rules.yaml` | Knowledge → Business rules (BR-COMP-007); `s3a` || I `test_knowledge_search_and_rules`; U `test_compliance_config_change_needs_two_roles`; scn S-3a/S-3b (BR-COMP-007) |
| F-6 | Feedback → lessons in context + metric | `knowledge/feedback_examples.py`, `api/routers/feedback.py` | 👍/👎 on classification; Metrics → override rate || `evals/feedback_to_cases.py`; `tests/evals/test_scorers.py::test_feedback_rows_become_classification_cases`, `::test_feedback_cases_load_into_the_classification_suite`; I `test_classification_override_writes_version_feedback_and_turn` |
| F-7 | Authority, effective dates, staleness, conflicts cited | `knowledge/search.py`, `flag_knowledge_conflict`, `knowledge_staleness` job | Knowledge page → authority, stale badge, "as of" || U `test_br_fin_002_vs_v1_metrics_doc_conflict_note`, `test_as_of_filter_and_stale_flag` |

## Technical expectations
| ID | How it is covered | Where | Proof | Test/Eval evidence |
|---|---|---|---|---|
| T-0 | One language, one database, no agent framework | `docs/DESIGN_DECISIONS.md` | — || Whole suite runs on Python + Postgres only (`tests/`, `evals/`) |
| T-1 | Rolling summary, structured understanding, cross-case memory, retrieval, caching | `agent/context.py` | Case summary panel || U `test_agent_mechanics.py::test_pipeline_parallel_tools_one_result_message` (re-check note); caching: not measured (no API key) |
| T-2 | Model chooses tools/transitions; playbooks advisory; state machine only refuses illegal moves | `agent/orchestrator.py`, `agent/playbooks/`, `core/case_state.py` | `s3a`/`s3b` divergence; `s5` re-plan || U `test_every_illegal_transition_is_refused`, `test_transition_path_to_escalated`; scripted e2e shows model-chosen transitions carried through (scn S-1…S-5) |
| T-3 | 66 typed tools, parallel execution | `agent/registry.py`, `agent/tools/` | Live activity feed; Cost tab → tool calls || U `test_pipeline_parallel_tools_one_result_message`, `test_strict_schema_validation_rejects_bad_input`, `test_unknown_tool_is_reported_not_run`, `test_batch_runs_worktree_writes_serially_in_order` (TF-5), `test_unknown_input_fields_are_rejected` (TF-6) |
| T-4 | All state in Postgres; checkpoint per tool batch; resume after restart | `core/jobs.py`, `agent/orchestrator.py` | Restart the worker mid-turn || U `test_checkpoint_resume_after_crash_no_duplicate_side_effects`, `test_expired_lease_is_reclaimed_with_checkpoint`; R `test_worker_killed_mid_turn_resumes_without_duplicates`, `test_postgres_restart_worker_and_api_reconnect` |
| T-5 | Approvals (config, decisions, PRD, conflicts, PR review), overrides, escalations, feedback | `core/approvals.py`, `web/src/pages/Approvals.tsx` | Approvals inbox || U `test_approval_pause_then_resume`, `test_group_outcomes`, `test_approval_request_is_deduplicated_on_retry`; I `test_approval_decision_role_match`; scn S-2, S-3b, S-4, WA, S-5 |
| T-6 | RBAC in API + policy gate for tools; UI hides actions | `core/rbac.py`, `core/policy.py`, `web/src/lib/rbac.ts` | Log in as different roles || U `test_rbac_matrix`, `test_can_decide_approval_own_role_only`, `test_unmasked_sql_requires_engineer_role`; I `test_rbac_403_matrix`, `test_endpoints_require_auth`, `test_case_visibility`; EV safety |
| T-7 | JSON logs w/ trace ids, OTel traces, llm/tool tables, audit timeline, metrics | `core/logging.py`, `core/tracing.py`, `api/routers/metrics.py`, `infra/docker-compose.observability.yml` | Timeline, Cost tab, Metrics page, Jaeger || I `test_metrics_shape`, `test_sse_delivers_events_in_order`; EV operational (latency, tokens, cost/case from `llm_calls`/jobs) |
| T-8 | Retries/backoff, typed LLM errors, timeouts, idempotency, lease + checkpoint, dead-letter, degradation | `core/jobs.py`, `core/llm.py`, `agent/registry.py`, `agent/tools/{knowledge,repro_fix,delivery}.py` | Metrics → dead jobs || U `test_retry_then_dead_letter_enqueues_job_dead`, `test_backoff_schedule`, `test_api_errors_are_typed`, `test_missing_credentials_maps_to_fatal` (TF-3); R `test_sdk_retries_429_before_giving_up`, `test_llm_overload_retries_then_dead_letters_to_escalation` (TF-4) |
| T-9 | Eval framework | `evals/` (testing phase) | Eval report (testing phase) || `evals/` (7 suites, scripted + real modes); `tests/evals/test_scorers.py`; results `evals/results/2026-12-13/REPORT.md` |
| T-10 | Effort per purpose + overrides, caching, parallel tools, budgets + alert, cost visibility | `core/llm.py` (`EFFORT_ROUTES`, `LLM_EFFORT_OVERRIDES`), `agent/orchestrator.py` (cost alert) | Cost tab; Metrics → cost per case, cache-hit ratio, latency || U `test_effort_routes_and_overrides`, `test_cost_formula_uses_contract_prices`, `test_budget_80_percent_injects_note`, `test_budget_100_percent_restricts_tools`; EV operational; cache-hit and real cost: not measured (no API key) |

## Scenarios
| ID | Where | Proof | Test/Eval evidence |
|---|---|---|---|
| S-1 | BUG-DASH-1; `seed/demo/loaders.py` `s1`, `s1_answers.yaml` | `demo load s1`; `docs/DEMO_SCRIPT.md` §S-1 || scn S-1 (`evals/results/2026-12-13/scenarios/S-1/checklist.md`) |
| S-2 | AGENT-PROD; `s2` | `demo load s2` || scn S-2 |
| S-3 | DIAL-WINDOW, BR-COMP-007; `s3a` (North), `s3b` (West-2) | `demo load s3a`, `demo load s3b` || scn S-3a, S-3b |
| S-4 | REPORT-EXPORT; `s4` preload (approved PRD v2, agreed D-3, tickets) | `demo load s4` || scn S-4; EV conflict |
| S-5 | BUG-DASH-1 two causes (`s5`, `s5_presenter.md`); DUP-PAY escalation (`s5b`) | `demo load s5`, `demo load s5b` || scn S-5_and_Closure, S-5b; EV bug BUG-DASH-1 (2 attempts every run) and DUP-PAY |

## Deliverables
| ID | Where | Proof | Test/Eval evidence |
|---|---|---|---|
| DL-1 | `infra/docker-compose.yml` (incl. `web`), Dockerfiles | `docker compose up --build` || All layers run against `infra/docker-compose.yml`; `scripts/test.ps1`, `Makefile` |
| DL-2 | Git history (conventional commits, `session-N-done` tags) | `git log --oneline` || `git log` (fix/test commits per layer, TF-1…TF-9), tag `v1.0.0` |
| DL-3 | `docs/ARCHITECTURE.md`, `docs/DESIGN_DECISIONS.md` | — || Reviewed in close-out; TEST_FINDINGS.md links fixes to design |
| DL-4 | `sandbox/collectpro/`, `sandbox/collectpro_acceptance/` | http://localhost:8100 || Sb `test_collectpro_suites.py`, `test_seed_ground_truth.py` |
| DL-5 | `evals/` (testing phase) | || `evals/README.md`, `evals/results/2026-12-13/REPORT.md` |
| DL-6 | `README.md` | — || README → Testing section |
| DL-7 | `docs/DEMO_SCRIPT.md` (video recorded in the testing phase) | || Demo video: to be recorded by the project owner (`docs/DEMO_SCRIPT.md`) |
| DL-8 | `docs/LIMITATIONS.md` (draft) | — || `docs/LIMITATIONS.md` (final) |
