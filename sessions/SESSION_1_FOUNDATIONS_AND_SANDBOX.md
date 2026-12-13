# Session 1 — Foundations, Platform Core and Sandbox App

> **Run order:** 1 of 4 (first). **Previous sessions:** none. **Next:** Session 2 (agent core + bug pipeline).
> **You start cold.** Read these in full before writing code:
> 1. This file.
> 2. `sessions/CONTRACTS.md` (frozen contracts: layout, schema, interfaces, env vars, sandbox spec). **Binding.**
> 3. `IMPLEMENTATION_PLAN.md` §1–§4 for background only.
>
> **No testing in this session** (CONTRACTS §0.3). Build, compile, lint, apply migrations and boot services only. Do not create `tests/` or `evals/`. Do not run pytest.

---

## 1. Mission
Lay the foundation every later session builds on:
- the infrastructure (docker-compose, images, env);
- the platform core (DB schema, auth, RBAC, audit, jobs, events, policy engine, approvals, case state machine);
- the base HTTP API;
- the knowledge store;
- the read-side integration adapters;
- **CollectPro**, the sandbox app with realistic seeded issues, its Gitea repo and its test image.

When you finish, `docker compose up` brings up a working platform where a user can log in, create a case, post messages, see them stream over SSE, and decide approvals. The agent is not built yet: jobs queue up with no handler.

## 2. Requirements this session enables
T-4 persistence · T-5 approvals infrastructure · T-6 RBAC · T-7 audit/observability base · T-8 job retries/dead-letter · F-2/F-3/F-5/F-7 knowledge store, authority and staleness · C-4 read-only integrations (logs, API, SQL, config) · C-10 production-write guard · DL-1 deployable stack · DL-4 sandbox · DL-2 commit history begins.

## 3. Out of scope (do NOT build)
LLM calls, agent loop and tools (S2) · code repo, worktree, test runner and PR adapters (S2) · PRD, tickets, follow-ups and notifications (S3) · web UI, metrics and final docs (S4) · any tests or evals (testing phase).

---

## 4. Tasks (in order, commit after each numbered task)

### 4.1 Repo bootstrap
- `git init` in `C:\project`. Add `.gitignore` (Python, Node, `.env`, `__pycache__`, `.venv`, `node_modules`, `/data`) and `.gitattributes` (`* text=auto eol=lf`, `*.pdf binary`).
- Create the directory skeleton from CONTRACTS §1 (empty `__init__.py` where needed). Commit the existing `ps.pdf`, `IMPLEMENTATION_PLAN.md` and `sessions/` as the first commit: `chore: initial planning documents`.

### 4.2 Infra
- `infra/docker-compose.yml` with the services, ports, volumes and env from CONTRACTS §2. Use named volumes `resolve_workspaces` (mounted in the worker as `/workspaces`), `collectpro_logs`, `secrets`, `pgdata` and `gitea_data`. Give the `workspaces` volume an explicit `name: resolve_workspaces` so the worker can mount the same volume into sibling test containers.
- `infra/postgres/init/01-init.sql`: create DBs `resolve` and `collectpro`, roles `resolve`, `collectpro` and `collectpro_ro`, and `CREATE EXTENSION vector` + `pgcrypto` in `resolve`.
- `backend/Dockerfile` (python:3.12-slim, install deps, pre-download the fastembed model during build so runtime needs no network for embeddings, install `git` and `ripgrep`). The same image serves api, worker and bootstrap with different commands.
- `infra/.env.example` exactly as CONTRACTS §2.1. In `README.md` (stub): prerequisites, `copy infra\.env.example infra\.env`, `docker compose -f infra/docker-compose.yml up --build`.
- Health checks: postgres (`pg_isready`), api (`/api/health`), collectpro (`/health`), gitea. Order `depends_on` with `condition: service_healthy`. The `bootstrap` service must complete before api/worker start (`service_completed_successfully`).

### 4.3 Backend project skeleton
- `backend/pyproject.toml` with the CONTRACTS §2.2 stack and `ruff` config. Package `resolve`.
- `resolve/core/settings.py`, `db.py`, `enums.py` (CONTRACTS §3), `logging.py` (JSON logs with `trace_id`, `case_id`, `job_id` context vars), `tracing.py` (OpenTelemetry tracer provider with a console/OTLP exporter switchable by env `OTEL_EXPORTER`; default `none`).

### 4.4 Data model and migrations
- `resolve/core/models.py`: an ORM class for **every** table in CONTRACTS §4, with exact names, columns, CHECK constraints for enums, indexes (`hnsw` on `knowledge_items.embedding` with `vector_cosine_ops`, `gin` on `tsv`, plus indexes on `cases(status)`, `messages(case_id, created_at)`, `jobs(status, run_at)`, `audit_events(case_id)`).
- Alembic configured to read `DATABASE_URL`. Revision `0001_initial` creates everything.

### 4.5 Core services (signatures exactly as CONTRACTS §5)
- `audit.py`: hash-chained append-only writes under an advisory lock, plus `verify_chain`. Add a DB trigger that blocks `UPDATE`/`DELETE` on `audit_events` (append-only by construction).
- `events.py`: `publish` via `pg_notify('case_events', …)`. The payload must stay under 8 KB, so truncate `data` and include `truncated: true` when needed.
- `jobs.py`: `enqueue` (honours `idempotency_key`), the `job_handler` and `periodic` registries, lease-based claiming (`FOR UPDATE SKIP LOCKED`, `locked_until = now()+5min`), retry with backoff, dead-letter → enqueue `job_dead`, and `save_checkpoint`.
- `case_state.py`: `ALLOWED` exactly as CONTRACTS §6, including the guards for `resolved`/`closed`.
- `rbac.py`: the matrix in CONTRACTS §8, `has_perm`, `require`, `can_view_case`.
- `policy.py` + `infra/policy.yaml`: a YAML loader with env-var interpolation and the rule matcher (supports `tool`, `args.<path>`, `role_not_in`, `rule_tag`). Budget checks. `ProductionWriteForbidden`.
- `approvals.py`: `request_approval` (one row per required role, shared `group_id`, audit `approval.requested`, publish `approval.requested`, notify every user with that role: use `get_adapters().notifier` if it is set (S3 provides it later), otherwise insert `notifications` rows directly), `decide`, `group_outcome`, and the `register_approval_action` registry (an empty dict-based registry; S2/S3 register actions).
- `security.py`: bcrypt hashing, JWT issue/verify (HS256, 12h expiry).

### 4.6 Worker runtime
- `resolve/worker/main.py`: imports `resolve.worker.handlers` (auto-import every module in that package; the package is empty for now), runs N worker threads claiming jobs, and runs a periodic runner thread that enqueues registered periodic jobs on schedule (idempotency key = `name:epoch_bucket`). Shut down gracefully on SIGTERM. Log jobs with no registered handler at WARNING and leave them `queued` (do not dead-letter them). This lets later sessions add handlers without losing jobs that queued earlier.

### 4.7 HTTP API (S1 endpoints in CONTRACTS §11)
- `resolve/api/main.py` (app factory, CORS for `http://localhost:5173` and `:8080`, `/api/health`, router registration), `deps.py` (db session, `current_user`, SSE token auth).
- Routers: `auth`, `users`, `cases`, `messages`, `events` (async SSE via psycopg async `LISTEN case_events`, filtered by case and RBAC, heartbeats every 15 s), `audit`, `approvals`, `knowledge`.
- `POST /cases`: create the case (status `new`, type `undetermined`, title = first 80 chars), the first message and the watcher. Audit `case.created`. Enqueue `agent_turn` with payload `{trigger:"message", message_id}`.
- Audit every mutating endpoint. Return Pydantic response models. Export the OpenAPI schema at `/api/openapi.json`.

### 4.8 Knowledge store
- `resolve/knowledge/embed.py` (fastembed), `search.py` (hybrid search, as_of filtering and staleness exactly as CONTRACTS §5.1), `ingest.py` (markdown with YAML front-matter: `kind, title, source, authority, owner, effective_from, effective_to, review_due_at`), `business_rules.py` (load `knowledge/business_rules.yaml` into `business_rules`, and also upsert each rule as a `knowledge_items` row of kind `business_rule`).
- A job handler `ingest_knowledge` in `resolve/worker/handlers/knowledge.py`.

### 4.9 Seed knowledge content (`knowledge/`)
Write realistic, fictional content. Each file has front-matter.
- `business_rules.yaml`:
  - **BR-COMP-007**: calling window 08:00–19:00 in the customer's local time, domain `dialer`, tags `[compliance]`, owner `compliance_officer`. The statement says it is modelled on regulator guidance for recovery calls.
  - **BR-FIN-002** (2025-04-01): "Collected amount = sum of SUCCESS payments net of REVERSED, bucketed by IST business day", domain `payments`, tags `[finance]`.
  - **BR-PII-001**: exports must mask customer phone numbers unless a role-restricted, audited exception exists, domain `data`, tags `[compliance, pii]`.
  - 2–3 more plausible rules (e.g. WhatsApp template usage, data retention).
- `docs/dashboard_metrics_v1.md` (2024, authority 60, `review_due_at` in the past): an **outdated** definition, "collected = all payments received in the calendar day". This deliberately conflicts with BR-FIN-002 for F-7.
- `docs/dialer_overview.md`, `docs/whatsapp_integration.md`, `docs/reports_module.md` (states that only PDF reports exist), `docs/agent_workspace.md`.
- `runbooks/whatsapp_template_rejected.md` (authority 50): steps = check template status → switch `messaging.default_template` to the latest approved template via config change (needs Ops approval) → resubmit the rejected template.
- `resolved_bugs/2025-08_monthly_report_timezone.md`: a past bug where the monthly report bucketed by UTC. Root cause and fix described (for F-1 "seen before").
- `prds/2025_bulk_payment_upload.md` (authority 80): a historical PRD with a decision log, including one superseded decision (for F-3).

### 4.10 CollectPro sandbox (CONTRACTS §12 is the spec)
- `sandbox/collectpro/`:
  - `collectpro/` package: `models.py` (SQLAlchemy, portable to SQLite), `db.py`, `services/dashboard.py` (**seed BUG-DASH-1**: `.date()` on UTC timestamps **and** no status filter on REVERSED, written as innocent-looking code), `services/dialer_policy.py` (correct customer-local-time logic), `services/messaging.py`, `services/reports.py`, `api.py` (FastAPI, endpoints per CONTRACTS §12), `logging.py` (JSONL).
  - `seed/seed_db.py`: deterministic (fixed random seed). Teams North and West-2 (window_end 18:00 for West-2). About 2,000 customers and 30 days of payments, including:
    - payments between 00:00–05:30 IST on **2026-11-30** with **no** reversals that day;
    - reversals on other days (e.g. 2026-11-27, 2026-12-02);
    - DUP-PAY pairs;
    - `wa_templates` with `payment_reminder_v3` REJECTED;
    - `wa_messages` failures with error_code `TEMPLATE_REJECTED`;
    - `agent_activity` with the AGENT-PROD distribution;
    - `call_attempts` with BLOCKED_POLICY for West-2 between 18:00 and 19:00 and for everyone after 19:00.
  - `seed/generate_logs.py`: 30 days of JSONL consistent with the data, e.g.:
    - `dialer.call_blocked` with `reason=outside_window` and `window_end`;
    - `wa.send_failed` with `TEMPLATE_REJECTED`;
    - `payment.webhook_received` duplicates;
    - `dashboard.query` timing.
    - Include some noise and a few red herrings (e.g. a transient DB timeout warning).
  - `tests/` (product fixtures, **do not run**): unit tests that pass on the seeded code. They cover dialer policy, messaging and reports, plus dashboard tests that do **not** exercise timezone boundaries or reversals.
  - `Dockerfile` (runtime: seeds DB on first start if empty, writes logs to the volume, serves on 8100) and `Dockerfile.test` (deps only + `COPY sandbox/collectpro_acceptance /acceptance`; entrypoint runs `pytest -q /repo/tests` then `pytest -q /acceptance` with `PYTHONPATH=/repo`, emitting JUnit XML to `/repo/.results/`). Build context = repo root.
- `sandbox/collectpro_acceptance/` (**do not run**):
  - `test_daily_collections_ist_business_day` (fails on the seeded code: timezone);
  - `test_daily_collections_net_of_reversals` (fails: reversals);
  - `test_dashboard_matches_ledger_multi_day` (fails until both are fixed; its assertion message should show the expected vs actual amount and the date);
  - dialer acceptance tests asserting BR-COMP-007 (pass).
  - Tests build their own SQLite fixtures. No network.
- `sandbox/GROUND_TRUTH.md`: the true root causes and expected agent outcomes for each seeded issue. **Never** ingest it into knowledge. Exclude it from the Gitea repo push.

### 4.11 Read-side integration adapters (CONTRACTS §5.2)
- `integrations/base.py` (all protocols, including the ones S2/S3 implement), `registry.py` (`Adapters` dataclass + `get_adapters()`; S2/S3 attributes `None` for now).
- `collectpro_logs.py` (reads JSONL from the volume; supports substring/`key=value` query terms, time range, level, service).
- `collectpro_api.py` (httpx; GET only; env staging → `COLLECTPRO_BASE_URL`; production → raise).
- `collectpro_sql.py` (sqlglot or a strict parser check: one SELECT/WITH statement; `SET statement_timeout`; row limit; masked mode rejects references to the `customers` table).
- `collectpro_config.py` (read via `/admin/config`; `apply` verifies `approvals.group_outcome == "approved"` then PUTs with the admin token; production → `ProductionWriteForbidden`).

### 4.12 Seed + bootstrap
- `resolve/seed/users.yaml` + `seed_users.py` (CONTRACTS §8.1).
- `resolve/seed/bootstrap_gitea.py`:
  1. Wait for Gitea.
  2. Create the admin user via the Gitea CLI or API, then the bot user `resolve-bot` and an access token. Write the token to `GITEA_TOKEN_FILE`.
  3. Create the repo `resolve-bot/collectpro`.
  4. Push `sandbox/collectpro/` (excluding `GROUND_TRUTH.md`) as the initial commit on `main`, using a temp-dir git init so the main repo is not touched. Include 3–4 synthetic historical commits so `git log`/`blame` are meaningful. The commit that introduced the dashboard bug should be titled like `refactor(dashboard): simplify daily aggregation query`.
  5. Must be idempotent.
- `resolve/seed/run_bootstrap.py`: migrations → users → business rules + knowledge ingest → Gitea bootstrap. (CollectPro seeds its own DB.)

### 4.13 Sanity checks and handoff
- `docker compose -f infra/docker-compose.yml build`, then `up`. Confirm that bootstrap completes, `/api/health` and `collectpro /health` respond, and `/api/openapi.json` loads. Log in with a seed user via `curl`/`Invoke-RestMethod`, create a case, and see a queued `agent_turn` job in the DB. This is a boot check, not a test suite. Do not write test files.
- `ruff check backend` clean. `python -m compileall backend sandbox` clean.
- Write `docs/handoff/SESSION_1.md`: what exists, how to run, any deviations (also record them in `docs/CONTRACTS_CHANGELOG.md`), known gaps. Commit, then `git tag session-1-done`.

---

## 5. Definition of Done
- [ ] Every table in CONTRACTS §4 exists via Alembic `0001_initial`, with the audit append-only trigger.
- [ ] Every S1 interface in CONTRACTS §5 / §5.1 / §5.2 has the exact signatures.
- [ ] Every S1 endpoint in CONTRACTS §11 exists, is RBAC-protected and audited. SSE streams `message.created`.
- [ ] Policy engine + `infra/policy.yaml`; the production guard exists in every write-capable adapter.
- [ ] Knowledge seeded (rules, docs incl. outdated v1 metric doc, runbook, resolved bug, historical PRD) with embeddings.
- [ ] CollectPro runs with deterministic seeded data and logs. All six seeded issues are present as specified. The unit and acceptance suites are written (not run). The test image builds.
- [ ] Gitea repo `resolve-bot/collectpro` has a meaningful history. The token file exists.
- [ ] `docker compose up` boots cleanly from scratch. Bootstrap is idempotent on restart.
- [ ] Commits are small and conventional. `session-1-done` tag. Handoff note written.
