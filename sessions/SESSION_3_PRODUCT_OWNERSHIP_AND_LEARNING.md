# Session 3 — Product Requirement Management, Ownership/Follow-ups and Continuous Learning

> **Run order:** 3 of 4. **Requires:** Sessions 1 and 2 complete (`git tag -l "session-*-done"` shows both). **Next:** Session 4.
> **You start cold.** Read these in full before writing code:
> 1. This file.
> 2. `sessions/CONTRACTS.md` (frozen; binding). Especially §0, §4 (incl. planned additive tables), §5, §6, §7, §9 (tool registry, PRD schema, job types, playbooks), §10, §11.
> 3. `docs/handoff/SESSION_1.md`, `docs/handoff/SESSION_2.md`, `docs/CONTRACTS_CHANGELOG.md` (if present).
> 4. Skim `backend/resolve/agent/registry.py`, `agent/context.py`, `agent/playbooks/index.yaml` and one existing tool module (e.g. `agent/tools/escalation.py`) to match conventions.
> 5. `IMPLEMENTATION_PLAN.md` §3.8–§3.10 and §5 (S-2, S-4) for the behaviour to implement.
>
> **No testing in this session** (CONTRACTS §0.3). Do not create `tests/` or `evals/`, and do not run pytest or scenario runs. Boot checks are allowed.

---

## 1. Mission
Make the agent act like a **product manager** for feature/enhancement requests: discovery, challenge, alternatives, a versioned structured PRD, a decision lifecycle that never loses agreed decisions, conflict handling, approvals and ticket generation.

Make the platform **own outcomes after handoff**:
- ticket and PR tracking, blockers, follow-ups and pending approvals;
- progress updates;
- validation against the original problem, and reopening on failure.

Close the **learning loop**: resolution records, recurrence detection, feedback-driven examples, and stale/conflicting knowledge handling.

## 2. Requirements covered
D-0…D-12 · E-0…E-9 · F-0…F-7 (learning side) · B-5/F-4 recurrence · T-5 approvals (PRD/decision/conflict) · T-2 (playbook-driven, no hardcoded flows) · scenario logic for S-2 and S-4, plus closure of S-1/S-5 (validation after merge).

## 3. Out of scope
Web UI, metrics endpoint, demo loaders and final docs (S4). Tests and evals (testing phase). Do not change S2's orchestrator internals: extend only through new tool modules, new job handlers, playbooks, `index.yaml` entries and the documented hooks (`register_approval_action`, `register_context_provider`, `integrations/registry.py`). If you truly need another hook, add it additively and record it in `docs/CONTRACTS_CHANGELOG.md`.

---

## 4. Tasks (commit after each numbered task)

### 4.1 Migration `0003_ownership`
Create the `recurrence_signals` and `prd_comments` tables (CONTRACTS §4, planned additive tables). Add any indexes you need (e.g. `tickets(case_id, status)`, `follow_ups(status, next_run_at)`, `approvals(status, due_at)`).

### 4.2 Integrations: tracker and notifier (CONTRACTS §5.2)
- `integrations/tracker.py`: `BuiltinTracker` on the `tickets` table.
  - Keys `RES-{n}` come from a Postgres sequence.
  - `create`, `update` (audit `ticket.updated`, publish `ticket.updated`, enqueue `ticket_status_changed` on a status change) and `get`.
  - Keep the interface generic so a Jira/Linear adapter could replace it. Document the mapping in a docstring.
- `integrations/notifier.py`: writes `notifications` rows (publishes `notification.created` on the case when `case_id` is set). If `email=True`, sends SMTP to MailHog (plain-text + simple HTML via Jinja2 templates in `resolve/ownership/templates/`).
  - Respect quiet hours 21:00–08:00 IST for emails (defer them).
- Register both in `integrations/registry.py`. S1's `approvals.request_approval` and S2's `escalate` already route through `get_adapters().notifier` when it is set, so registering it upgrades them to email automatically. Check this in their code. If either still inserts rows directly, switch it to the notifier and note it in the changelog.

### 4.3 PM domain — `resolve/pm/`
- `prd.py`:
  - `create_prd(case_id, title)` → version 1 with an empty schema (CONTRACTS §9.2).
  - `new_version(prd_id, patch: dict, change_reason, author)` deep-merges section updates into a **new immutable** `prd_versions` row and renders markdown via a Jinja2 template. **Agreed decision protection:** if the patch changes text referenced by an `agreed` decision (`functional_requirements[].decision_codes`, or a section an agreed decision covers), it raises `AgreedDecisionViolation` listing the decision codes.
  - `diff(prd_id, from_v, to_v)`: section-level structured diff + unified markdown diff.
- `decisions.py`:
  - `propose(prd_id, section, statement, proposed_by)` → `D-{n}` with status `proposed`.
  - `agree(decision_id, approval_group_id)`: only when the group outcome is approved; sets `agreed_by/agreed_at`.
  - `contest(decision_id, conflict_id)`.
  - `supersede(old_id, new_statement, approval_group_id)` → the new decision is `agreed`, the old one `superseded` with links both ways. The old row is never deleted or edited apart from its status/link fields.
  - All functions audit (`decision.*`) and publish `prd.updated`.
- `conflicts.py`:
  - `detect(prd_id, statement, author)` → an LLM judge (`purpose="judge"`, structured output) compares the statement with **agreed and proposed** decisions plus relevant business rules. It returns `[{decision_id, contradiction: bool, explanation}]`.
  - `raise_conflict(...)`:
    - creates a `conflicts` row with evidence (both statements, authors, timestamps, the decision's approval record, relevant rules/docs with authority);
    - marks the decision `contested`;
    - flags dependent tickets `blocked` (tickets whose `prd_section` or `acceptance_criteria` reference the decision code) with a `ticket_links`/comment;
    - publishes `conflict.raised`;
    - notifies both parties and the PRD's decision owners.
  - `propose_options(conflict_id)`: LLM-drafted options with trade-offs stored in `conflicts.options`.
  - `resolve(conflict_id, option, rationale, resolver)`: requires `conflict.resolve` permission **or** an approved `conflict_resolution` group. Runs supersede (or re-affirms the old decision → back to `agreed`), creates a new PRD version, unblocks tickets and records the resolution.

### 4.4 PM tools — `agent/tools/pm.py` (register tiers in `infra/policy.yaml`)
- `start_prd(title)`, `update_prd_sections(patch, change_reason)` (catches `AgreedDecisionViolation` and returns a tool error telling the agent to use `raise_conflict` or `propose_decision_change`).
- `record_discovery(problem?, personas?, baseline_metrics?, current_state?)`: thin wrappers that write both PRD sections and facts.
- `query_metrics_for_discovery(sql)`: alias of `run_sql_readonly` with a discovery-oriented description (e.g. `agent_activity` analysis for S-2).
- `add_alternative(option, pros, cons, why_not?)`, `add_edge_case`, `add_prd_open_question(q, owner_user_id|role)` (also creates an `open_questions` row routed to that owner — E-4).
- `propose_decision(section, statement)`.
- `mark_decision_agreed(decision_id, approvers[])`: tier `approval_required`. On approval, the `approval_decided` path calls `decisions.agree`. Register the actions for `prd_version`, `decision` and `conflict_resolution` with `approvals.register_approval_action` (CONTRACTS §5) in `resolve/pm/approval_actions.py`, imported from a worker handler module so it loads at worker start. Do not edit S2's handler.
- `check_statement_against_decisions(statement, author_user_id)` → runs `conflicts.detect`. If a contradiction exists, calls `raise_conflict` instead of editing.
- `request_prd_approval(approver_roles|user_ids)` → approval subject `prd_version` (payload carries the version and its diff vs the last approved version). On approval: `prds.approved_version = v`, status `approved`.
- `generate_tickets()`: only from the **approved** version.
  - Uses the LLM (`purpose="prd"`, structured output) to produce epic → stories → tasks, each with acceptance criteria (copied or derived from AC-n), `prd_section` refs, dependencies (`ticket_links`) and a suggested assignee role.
  - Creates the tickets via the tracker and transitions the case to `in_delivery`.
- Playbook `product.md` (add to `index.yaml` for types `feature` and `enhancement`):
  - discovery order is advisory (problem → users → current state/baseline from data → impact/outcomes → existing capabilities via `search_knowledge` incl. historical PRDs and docs → dependencies);
  - **challenge the proposed solution** ("is AI/this feature the right lever?");
  - offer ≥2 alternatives with trade-offs;
  - tag every claim *verified (source)* or *assumption (owner)*;
  - never invent numbers;
  - acceptance criteria in Given/When/Then;
  - success metrics need baseline, target, method and timeframe;
  - get approval before tickets;
  - when a new statement contradicts an agreed decision, never edit — raise a conflict.

### 4.5 Ownership — `resolve/ownership/` + `worker/handlers/ownership.py` (E-0…E-9)
- Periodic `scheduler_tick` (every `SCHEDULER_TICK_SECONDS`) runs these independent, idempotent sweeps:
  1. **Ticket sweep (E-1, E-2):** stale tickets (no update for N days, configurable; demo default 2 days) → follow-up to the assignee or role. Blocked tickets → identify the blocker chain via `ticket_links`; notify the blocker's owner; post a progress note on the case.
  2. **PR sweep:** for cases in `awaiting_approval`/`in_delivery` with a `fix_attempts.pr_url`, call `GitHostAdapter.get_pull_request`.
     - Merged → transition to `in_delivery` (if not already), enqueue `validation_run(kind=repro_rerun)`.
     - Closed without merge → enqueue `agent_turn(trigger="followup", reason="pr_closed")`.
  3. **Approval sweep (E-5):** pending approvals past `due_at` → reminder; past 2×due → escalate to the next role (eng_lead for engineering, ops_manager for ops) with a notification; `expired` after 3×due.
  4. **Follow-up sweep (E-3, E-4):** due `follow_ups` → send via notifier with escalating cadence (reminder → nudge → manager role). Unanswered blocking questions after 3 attempts → `agent_turn(trigger="followup")` so the agent can decide to proceed with stated assumptions, re-route the question, or close as abandoned.
  5. **Delivery sweep:** PRD-backed cases where all tickets are `done` → enqueue `validation_run(kind=metric_check|requester_confirmation)`.
  6. **Recurrence sweep (F-4):** see 4.7.
- `ticket_status_changed` handler: posts a plain-language progress update to the requester (E-6) at milestones only (in_progress, blocked, done), not on every change. If all tickets are done → delivery sweep logic.
- `validation_run` handler (E-7):
  - `repro_rerun`: create a worktree on merged `main`, run the TestRunner (unit + acceptance). Store a `validations` row (pass/fail with the report).
  - `metric_check`: run the success-metric SQL stored in the PRD (`success_metrics[].method` may contain a `sql:` prefix) and compare with the target. If the timeframe has not elapsed, schedule a re-check.
  - `requester_confirmation`: ask the requester via message + notification ("Is the number correct now?") and create a follow-up.
  - Any fail → **reopen (E-8):** transition `validating → reopened`, audit `case.reopened` with the evidence, enqueue `agent_turn(trigger="validation", result="fail")`. The playbook tells the agent to treat the earlier attempt as context and form new hypotheses.
  - All pass → `resolved`. Notify the requester. Schedule closure after 3 days unless they object.
- `POST /cases/{id}/confirm-resolution` → `resolved=false` reopens (E-8); `true` records a pass validation and closes.
- Progress digest (E-6): a daily periodic job sends each requester a digest of their open cases (email + in-app).
- Playbook `ownership.md` (index for statuses `in_delivery`, `validating`, `resolved`, `reopened`): what to tell requesters, when to nudge, how to handle reopen and failed validation.
- Audit (E-9): every sweep action writes audit events (`followup.sent`, `approval.reminded`, `approval.escalated`, `validation.recorded`, `case.reopened`, …).

### 4.6 Ownership tools — `agent/tools/followup.py`, `agent/tools/tickets.py`
`schedule_follow_up(user_id|role, kind, reason, at)`, `notify(user_id, title, body, email?)`, `post_progress_update(text)`, `get_ticket_status(case_id?)`, `update_ticket(key, fields)`, `link_tickets(from, to, kind)`, `request_validation(kind)`, `reopen_case(reason)`.

### 4.7 Learning — `resolve/knowledge/` + `agent/tools/learning.py` (F-0…F-7)
- `resolution_records.py`: on transition to `resolved`/`closed` (hook via the audit event or an explicit call from the validation handler), generate a resolution record (LLM `purpose="summary"`: symptoms, root cause, fix/PR, config change, affected modules, how it was validated). Store it as `knowledge_items` kind `resolved_bug` (authority 40) for bugs, or as a runbook-style item for config_ops cases. On PRD approval, ingest the approved PRD markdown + decision log as kind `prd` (authority 80) (F-1, F-3).
- `recurrence.py`: clusters of resolved/closed cases with similar embeddings (`case_embeddings`, cosine > 0.85) within 60 days. `count >= 3` → `recurrence_signals` row → create a new case (type `bug` or `config_ops`) titled "Recurring: …" with the linked cases, owned by eng_lead, requesting a root-cause fix (F-4).
- `feedback_examples.py`:
  - `POST /feedback` stores the feedback.
  - Corrections on classification become **few-shot examples**: `examples_for(case_text, k=3)` retrieves similar corrected cases.
  - Inject these examples with `register_context_provider("Lessons from past corrections", ...)` (CONTRACTS §9.1). Also register `"Active PRD and decisions"` (current version summary, agreed/contested decisions with codes, open conflicts) and `"Tickets and delivery status"`. (F-6, D-12, E-1)
  - Down-votes on answers or PRD sections are recorded and surfaced in metrics (S4).
- Staleness and conflicts (F-7): a periodic job (daily) finds knowledge items with `review_due_at < today` and creates a follow-up to the item owner role ("please re-verify"). `search_knowledge` already flags conflicts (S2); add a tool `flag_knowledge_conflict(item_ids, explanation)` that records a feedback row + follow-up to the higher-authority owner.
- Tools: `record_lesson(text)` (stores feedback-kind knowledge, authority 20) and `flag_knowledge_conflict`.

### 4.8 API endpoints (S3 rows of CONTRACTS §11)
Routers `prd` (incl. versions, diff, section PATCH by `prd.edit`, which goes through `pm.prd.new_version` and the same agreed-decision protection; PATCH on a decision-locked section returns 409 with the decision codes), `tickets`, `notifications`, `feedback`, `followups` (+ validations). Also `POST /conflicts/{id}/resolve`, `POST /cases/{id}/confirm-resolution`. Register them in `api/main.py`. Human PRD edits also call `conflicts.detect` when the edit comes from someone other than the decision's agreeing parties.

### 4.9 Sanity checks and handoff
- Compile/lint clean. Rebuild and boot the stack; confirm the worker registers `scheduler_tick`, `ticket_status_changed`, `validation_run`, the digest and staleness jobs, and that the registry lists the new tools. Do not run scenarios or tests.
- `docs/handoff/SESSION_3.md`: new tools/jobs/endpoints, hooks added to S1/S2 code (also in `docs/CONTRACTS_CHANGELOG.md`), known gaps. Commit, then `git tag session-3-done`.

---

## 5. Definition of Done
- [ ] PRD versions are immutable, structured (CONTRACTS §9.2) and rendered to markdown; diff works between any two versions.
- [ ] The decision lifecycle proposed → agreed → contested → superseded is enforced. Agreed decisions can't be edited by the agent **or** by humans except through conflict resolution/supersede with approval.
- [ ] Conflict detection, raising (with evidence, blocked tickets, notifications), options and resolution.
- [ ] PRD approval and ticket generation only from the approved version, with acceptance criteria and dependencies.
- [ ] Scheduler sweeps for tickets, PRs, approvals, follow-ups, delivery, recurrence, staleness and the daily digest. Validation (repro rerun, metric, requester confirmation) with reopen on failure.
- [ ] Learning: resolution records, PRD ingestion, recurrence signals → recurring-problem cases, feedback few-shot examples injected into context, stale/conflict flags.
- [ ] Every action is audited. Notifications go in-app plus email via MailHog, with quiet hours.
- [ ] `product.md` and `ownership.md` playbooks + `index.yaml` entries.
- [ ] Conventional commits, `session-3-done` tag, handoff note.
