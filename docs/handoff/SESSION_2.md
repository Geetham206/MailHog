# Session 2 handoff — Agent core, requirement gathering, classification and bug resolution

Tag: `session-2-done`. Contract additions/deviations: `docs/CONTRACTS_CHANGELOG.md` (Session 2 section).

## What was built
| Area | Where |
|---|---|
| Claude client + cost accounting | `backend/resolve/core/llm.py` — `complete()` (streamed, `client.beta.messages.stream` → `get_final_message()`), `parse()` (structured outputs via `beta.messages.parse(output_format=Model)`), `EFFORT_ROUTES`, `MODEL_PRICES_PER_MTOK`, refusal helpers, replay helpers |
| Adapters | `integrations/code_repo.py` (read-only clone at `/workspaces/_mirror`), `workspace.py` (worktree per attempt), `test_runner.py` (Docker, no network), `git_host.py` (Gitea PRs, no merge), `gitutil.py`; registered in `integrations/registry.py` |
| Tool registry + Policy Gate wiring | `agent/registry.py` |
| Context builder | `agent/context.py` (+ `register_context_provider`, `summarize_case`) |
| Orchestrator | `agent/orchestrator.py`; handlers in `worker/handlers/agent.py` (`agent_turn`, `approval_decided`, `job_dead`) |
| Approval actions | `agent/approval_actions.py` (`config_change`, `runbook_action`, `fix_pr`, `classification_override`, `escalation`) |
| Escalation report | `agent/escalation_report.py` (report JSON + markdown from DB state) |
| Tools | `agent/tools/{conversation,classification,knowledge,observability,code,repro_fix,delivery,config,escalation}.py` |
| Playbooks | `agent/playbooks/{gathering,classification,bug,config_ops,duplicate,escalation}.md` + `index.yaml` |
| Case embeddings | `agent/case_index.py`, migration `0002_case_embeddings` |
| API | routers `understanding`, `classification` (incl. override), `investigation`, `usage` (+ `api/schemas_agent.py`) |

## Tools and tiers (all registered in `infra/policy.yaml` `tools:`)
| Tier | Tools |
|---|---|
| read | `find_similar_cases`, `search_knowledge`, `get_business_rule`, `rules_for_domain`, `search_logs`, `call_api` (staging, GET), `run_sql_readonly`, `read_config`, `search_code`, `read_file`, `list_files`, `git_log`, `git_blame`, `git_show` |
| case_write | `record_fact`, `record_assumption`, `update_assumption`, `add_open_question`, `resolve_question`, `ask_user`, `set_sufficiency`, `set_case_status`, `classify`, `link_duplicate`, `add_hypothesis`, `update_hypothesis`, `add_evidence`, `frame_problem`, `record_attempt_analysis`, `explain_intended_behaviour`, `escalate` |
| notify | `post_message` |
| sandbox_write | `start_fix_attempt`, `write_repro_test`, `write_file`, `run_tests` |
| repo_write | `open_pull_request` (never merges; creates a `fix_pr` approval for an engineer) |
| approval_required | `propose_config_change`, `run_runbook_action` |

Tools that end the turn: `ask_user`, `link_duplicate`, `open_pull_request`, `propose_config_change`,
`run_runbook_action`, `escalate`. Budget-exempt (still allowed at 100 % of `CASE_COST_BUDGET_USD`):
`escalate`, `ask_user`, `post_message`.

## How a turn works
1. `agent_turn` takes a session-level Postgres advisory lock `(7002, hashtext(case_id))`. If another turn
   holds it for 20 s, the job re-enqueues a copy 15 s later (payload `_requeues`, max 60).
2. If the job has a checkpoint with a transcript, it resumes exactly there (system prompt, transcript,
   step, acting user). Otherwise it builds `system` (charter + playbooks for type/status + tool guide,
   cached) and the first user message (volatile case context + trigger). A `new` case moves to `gathering`.
3. Loop: `llm.complete(purpose)` — `fix` when status is `fixing` (max_tokens 64k), `investigation` for
   `investigating`/`escalated`, otherwise `conversation`. Response content blocks are appended unchanged
   (after the documented fallback-boundary rule); `tool_use` blocks run in parallel through the registry;
   all `tool_result`s go back in one user message; checkpoint after every batch.
4. Stops on `end_turn` (final text is posted as an agent message), a tool's `end_turn`, a refusal
   (escalated to `eng_lead` with the `stop_details` category), or `AGENT_MAX_STEPS_PER_JOB` (enqueues up to
   two `continue` turns, then posts a pause note).
5. Mid-conversation **system** messages carry: the 80 % budget warning, the 100 % "wrap up / escalate"
   notice, and "New information recorded — re-check whether the classification still holds" after
   `record_fact` / evidence-producing tools.
6. Rolling summary (`summarize_case`, purpose `summary`) refreshes on classification/status change,
   every 10 messages, or when empty; it also refreshes the case embedding.

## Registry pipeline
validate (Pydantic; also protects eager-streamed inputs) → `policy.check_tool` (role = acting user's
role; acting user = trigger message author, else requester) → deny ⇒ `is_error` result + `tool.denied`
audit → needs_approval ⇒ the tool builds the exact payload and calls `ctx.request_approval` → run (own
transaction, own thread, per-tool timeout: default 60 s, `run_tests` 360 s) → `tool_calls` row + audit
`tool.called` + SSE `tool.started`/`tool.finished`. Outputs > 8 KB are stored in full in
`tool_calls.output`; the model gets a truncated copy plus the `tool_call_id` / `evidence_id`.
Preconditions: `start_fix_attempt` is refused at `AGENT_MAX_FIX_ATTEMPTS` and while the previous failed
attempt has no `record_attempt_analysis`.

## Approvals → resume
`approvals.decide` (S1) enqueues `approval_decided`. The handler runs the registered action:
- `config_change` / `runbook_action` approved → `ConfigAdapter.apply` on the payload's env (staging;
  production refused), evidence kind `config`; failures are audited and reported to the agent.
- `fix_pr` approved → case `in_delivery`; rejected → case `investigating` + reviewer comments as evidence.
- `classification_override` approved → new user classification version.
- `escalation` approved → escalation `acknowledged`.
Then it enqueues `agent_turn` `{trigger: "resume", group_id, subject_type, outcome, decisions,
action_result, approval_payload}` (idempotency `resume:<group_id>`). Unknown subject types just resume.

`job_dead` → escalation to `eng_lead` with the error and the last checkpoint step/note, plus an apology
message to the requester.

## Extension points for Session 3
- New tools: add a module under `resolve/agent/tools/` using `@tool(...)`; add the tool to
  `infra/policy.yaml` `tools:`. `handles_approval=True` + `ctx.request_approval(...)` for approval tools.
- Context: `resolve.agent.context.register_context_provider(name, fn)`.
- Playbooks: add files and entries in `agent/playbooks/index.yaml` (`feature`/`enhancement` →
  `product.md`; `in_delivery`/`validating`/`resolved`/`reopened` → `ownership.md`).
- Approval actions: `approvals.register_approval_action(subject, fn)`; return a dict to pass to the resumed turn.
- Delivery tracking: `get_adapters().git_host.get_pull_request(number)`; PR number/url are in the
  `fix_pr` approval payload and `fix_attempts.pr_url`.
- Helpers: `agent/common.py` (`post_message`, `notify_users`, `notify_role`, `add_evidence`,
  `upsert_fact`, `transition_if_allowed`), `agent/escalation_report.create_escalation`.

## Known gaps
- No tests or evals (CONTRACTS §0.3); no scenario was run. The test runner, worktree, PR and config-apply
  paths compile and are wired but were not exercised end to end in this session.
- The two `agent_turn` jobs for CASE-1 left queued by the Session 1 boot check were deferred (`run_at`
  moved 30 days ahead) so the boot check would not run scenario S-1 against the real API. To run them:
  `UPDATE jobs SET run_at = now() WHERE status='queued' AND type='agent_turn';`
- A tool that times out keeps running on its thread until it finishes (Python threads cannot be killed);
  its own transaction may still commit. The model already received a timeout error.
- DB pool (10 + 10 overflow) vs. concurrency: each active turn holds one connection for its lock plus up to
  4 parallel tool transactions. Raise the pool size if `WORKER_CONCURRENCY` is raised.
- Rolling summary and case embeddings refresh only at milestones; `find_similar_cases` back-fills
  embeddings for up to 50 recent cases per call.
- The redundancy guard compares questions with facts at cosine > 0.85 (bge-small); tune if it refuses
  legitimate questions.
- Approval expiry is still not automated (S3 scheduler).

## Boot check (task 5.13) — 2026-12-13
`docker compose -f infra/docker-compose.yml build api` + `up -d` on the existing volumes. **Result: pass.**
No scenarios and no tests were run.

| Check | Result |
|---|---|
| Lint | `ruff check resolve migrations` and `python -m compileall` clean (py3.12 container) |
| `bootstrap` | exit 0; Alembic at `0002_case_embeddings`; `case_embeddings` table + hnsw index present |
| Worker | logs `agent tool registry loaded` (39 tools with tiers) and `job_types: [agent_turn, approval_decided, ingest_knowledge, job_dead]`; no ERROR lines |
| Worker environment | Docker socket reachable, daemon API 1.57 (volume subpath supported), Gitea token present |
| Tool schemas | every tool definition is strict (all properties required, `additionalProperties: false`, no `$ref`); all 39 tools are in `infra/policy.yaml` |
| API | `/api/openapi.json` 21 paths incl. the 6 S2 routes; `understanding`, `classifications`, `investigation`, `tool-calls`, `usage` → 200 for the requester on CASE-1; override as requester → 403 |
| Jobs | the two CASE-1 `agent_turn` jobs from the S1 boot check remain queued and deferred (see Known gaps); 0 `llm_calls` |

Boot-check notes: the PyPI download timed out twice while rebuilding the dependency layer, so the
`anthropic` floor in `pyproject.toml` stayed at `>=0.40`, which reuses the cached layer (the image ships
2.20.0; changelog #19).
