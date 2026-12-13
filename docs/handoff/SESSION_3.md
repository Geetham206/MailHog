# Session 3 handoff — Product requirements, ownership/follow-ups and continuous learning

Tag: `session-3-done`. Contract additions/deviations: `docs/CONTRACTS_CHANGELOG.md` (Session 3, #30–43).

## What was built
| Area | Where |
|---|---|
| Migration `0003_ownership` | `recurrence_signals`, `prd_comments` (ORM in `resolve/ownership/models.py`), `ticket_key_seq`, sweep indexes |
| Tracker | `integrations/tracker.py` — `BuiltinTracker` (`RES-{n}`; create/update/get + link/comment/list_for_case; Jira/Linear mapping in the docstring) |
| Notifier | `integrations/notifier.py` — in-app row + optional email row; email sent by job `send_email` (MailHog), deferred during 21:00–08:00 IST; templates in `resolve/ownership/templates/` |
| Session binding | `integrations/session_binding.py` — tracker/notifier accept `db=`; else bound session; else own transaction |
| PM domain | `resolve/pm/prd.py` (immutable versions, merge rules, decision locks, markdown via `pm/templates/prd.md.j2`, diff), `decisions.py`, `conflicts.py` (LLM judge, raise with evidence + blocked tickets, options, resolve), `ticket_gen.py`, `approval_actions.py` |
| Ownership | `resolve/ownership/sweeps.py`, `validation.py`, `followups.py`, `progress.py` |
| Learning | `resolve/knowledge/resolution_records.py`, `recurrence.py`, `feedback_examples.py` (feedback, few-shot examples, context providers, staleness, knowledge conflicts) |
| Worker wiring | `worker/handlers/pm.py` (approval actions), `ownership.py`, `learning.py` (context providers + staleness job), `notifications.py` (`send_email`) |
| Playbooks | `product.md` (feature/enhancement + prd_drafting/prd_review), `ownership.md` (in_delivery/validating/resolved/reopened); `index.yaml` updated |
| API | routers `prd`, `tickets`, `notifications`, `feedback`, `followups` |

## Tools (27 new; all in `infra/policy.yaml`)
| Tier | Tools |
|---|---|
| read | `get_prd`, `query_metrics_for_discovery`, `get_ticket_status` |
| case_write | `start_prd`, `update_prd_sections`, `record_discovery`, `add_alternative`, `add_edge_case`, `add_prd_open_question`, `propose_decision`, `check_statement_against_decisions`, `raise_conflict`, `propose_conflict_options`, `propose_decision_change`, `request_prd_approval`, `schedule_follow_up`, `request_validation`, `reopen_case`, `record_requester_confirmation`, `record_lesson`, `flag_knowledge_conflict` |
| notify | `notify`, `post_progress_update` |
| ticket_write | `generate_tickets`, `update_ticket`, `link_tickets` |
| approval_required | `mark_decision_agreed` (PM + named approvers) |

Approval-requesting tools that end the turn: `mark_decision_agreed`, `propose_decision_change` (`conflict_resolution`),
`request_prd_approval` (`prd_version`), plus `reopen_case`.

## Jobs
| Job | Notes |
|---|---|
| `scheduler_tick` (periodic, `SCHEDULER_TICK_SECONDS`) | sweeps: tickets (stale ≥ `STALE_TICKET_DAYS`, default 2; blocked → blocker chain), PRs (merged → `validation_run repro_rerun`; closed → `agent_turn followup/pr_closed`), approvals (reminder > due, escalate > 2×, expire > 3× → `approval_decided` rejected), follow-ups (reminder → nudge → manager; exhausted → `agent_turn followup/follow_ups_exhausted`), delivery (all tickets done → `validation_run`), recurrence, resolution records |
| `ticket_status_changed` | milestone updates (first in_progress, blocked, story/epic done, all done) → delivery validation |
| `validation_run` | `repro_rerun` (worktree attempt 101+ on merged main + TestRunner), `metric_check` (`sql:` success metrics; re-check after the timeframe), `requester_confirmation`; fail → reopen + `agent_turn validation/fail`; all pass → resolved + `case_auto_close` in 3 days |
| `case_auto_close`, `send_email` | see above |
| `progress_digest` (daily), `knowledge_staleness` (daily) | digest email + in-app per requester; stale items → follow-up to owner role on the "Knowledge maintenance" system case |

## Endpoints
`GET /cases/{id}/prd`, `GET /prds/{id}/versions[/{v}]`, `GET /prds/{id}/diff?from=&to=`,
`PATCH /prds/{id}/sections/{section}` (prd.edit; 409 on decision locks or detected contradictions),
`GET /prds/{id}/decisions`, `GET /prds/{id}/conflicts`, `GET/POST /prds/{id}/comments`,
`POST /conflicts/{id}/resolve` (conflict.resolve), `GET /tickets`, `GET/PATCH /tickets/{id}` (ticket.write),
`GET /notifications`, `POST /notifications/{id}/read`, `POST /feedback`, `GET /cases/{id}/follow-ups`,
`GET /cases/{id}/validations`, `POST /cases/{id}/confirm-resolution` (requester).

## Hooks touched in S1/S2 code (changelog #31)
- `core/approvals._notify_role` and `agent/common.notify_users` pass `db=db` to the notifier (both already routed
  through `get_adapters().notifier`; registering it upgraded approvals and escalations to email).
- `integrations/registry.py` fills `tracker` and `notifier`; `integrations/base.py` protocol comments only.
- S2's orchestrator and `approval_decided` handler are unchanged (actions registered via `register_approval_action`).

## Boot check (task 4.9) — 2026-12-13
`docker compose -f infra/docker-compose.yml build api` + `up -d` on the existing volumes. **Result: pass.** No
scenarios or tests were run.

| Check | Result |
|---|---|
| Lint | `ruff check resolve migrations` + `python -m compileall` clean (py3.12 container) |
| `bootstrap` | exit 0; Alembic at `0003_ownership`; both tables, `ticket_key_seq` and indexes present |
| Worker | 66 tools with tiers; `job_types` incl. `scheduler_tick`, `ticket_status_changed`, `validation_run`, `progress_digest`, `knowledge_staleness`, `send_email`, `case_auto_close`; no WARNING/ERROR lines |
| Registry | every tool in `policy.yaml` (none missing/stale); all schemas strict; S3 approval actions and 4 context providers registered |
| Periodic runs | `scheduler_tick`, `progress_digest`, `knowledge_staleness`, `send_email` succeeded; digest email in MailHog; the stale seeded doc produced one follow-up on the new "Knowledge maintenance" system case |
| API | `/api/openapi.json` 38 paths incl. all S3 routes; smoke as requester: notifications/follow-ups/validations/tickets 200, PRD 404 (none), ticket PATCH 403, confirm-resolution on a `new` case 409 |
| Jobs | the two CASE-1 `agent_turn` jobs remain queued, deferred to 2027-01-12; 0 `llm_calls` |

## Known gaps
- No tests or evals (CONTRACTS §0.3). None of the LLM paths (conflict judge, options, ticket breakdown, resolution
  summaries) or the repro rerun were exercised; S-2/S-4 flows are wired but unrun.
- Task 4.8 originally landed only the `prd` router; the remaining routers were added during the 4.9 boot check.
- Agreed-decision locks compare JSON exactly; a lock on a list section freezes existing items but allows additions.
- `repro_rerun` holds a DB transaction open while tests run (≤ `TEST_RUNNER_TIMEOUT_S`); validation worktrees
  (`resolve/case-N-attempt-101+`) are never pushed or cleaned up.
- Metric checks wait for the PRD timeframe from the last ticket update; an 8-week metric keeps the case
  `validating` for 8 weeks (by design) unless the requester confirms.
- Approval escalation targets admin for roles without a higher role; there is no reassignment of the approval row.
- Recurrence/resolution-record sweeps run every tick (cheap at demo scale; batch them if case volume grows).
- Follow-ups and audit markers rely on tags in `follow_ups.reason` and audit payloads instead of new columns.
- Down-vote metrics are only stored (`feedback`); S4 surfaces them in `/metrics`.
