# Session 1 handoff — Foundations, platform core and sandbox

Tag: `session-1-done`. Contract deviations/additions: `docs/CONTRACTS_CHANGELOG.md` (read it — 15 entries).

## How to run
```powershell
copy infra\.env.example infra\.env
docker compose -f infra/docker-compose.yml up --build
```
Startup order: `postgres`, `gitea` → `gitea-init` (admin user) → `bootstrap` (migrations → users →
business rules + knowledge with embeddings → Gitea bot/token/repo push) → `api`, `worker`.
`collectpro` seeds its own DB and historical logs on first start. `collectpro-test` is a build-only image
(its compose service is a no-op so `up --build` tags `collectpro-test:latest`).

| What | Where |
|---|---|
| API / OpenAPI | http://localhost:8000/api/health, http://localhost:8000/api/openapi.json, `/api/docs` |
| CollectPro | http://localhost:8100/health |
| Gitea | http://localhost:3000 (admin `resolve-admin`, bot `resolve-bot`, repo `resolve-bot/collectpro`) |
| MailHog | http://localhost:8025 |
| Gitea bot token | `/data/secrets/gitea_token` in the `secrets` volume (worker mounts it rw, api ro) |
| Seed users | `backend/resolve/seed/users.yaml`, password `SEED_USER_PASSWORD` |

Bootstrap is idempotent: re-running `docker compose ... up` re-applies migrations (no-op), keeps
existing users' passwords, upserts knowledge by `source`, reuses a valid Gitea token, and skips the push
when the repo is not empty. To start from scratch: `docker compose -f infra/docker-compose.yml down -v`.

## What exists
**Infra** — `infra/docker-compose.yml` (all services from CONTRACTS §2 except `web`, plus `gitea-init`),
health checks with `service_healthy` / `service_completed_successfully` ordering, named volumes
(`resolve_workspaces` has a fixed name for sibling test containers), `infra/postgres/init/01-init.sql`
(DBs, roles, `vector` + `pgcrypto`), `backend/Dockerfile` (python:3.12-slim, git, ripgrep, fastembed
model baked into `/opt/fastembed`), root `.dockerignore` (keeps `sandbox/GROUND_TRUTH.md` out of every image).

**Core (`backend/resolve/core`)** — `settings`, `db` (`engine`, `SessionLocal`, `session_scope`),
`enums`, `models` (all 29 tables), `logging` (JSON + `trace_id`/`case_id`/`job_id` context vars,
`log_context`), `tracing` (`OTEL_EXPORTER=none|console|otlp`), `audit` (hash chain under advisory lock
7001, `verify_chain`; DB trigger blocks UPDATE/DELETE/TRUNCATE), `events` (`pg_notify('case_events')`,
truncation under 8 KB), `jobs` (enqueue/idempotency, `job_handler`, `periodic`, lease claiming, heartbeat,
backoff, dead-letter + `job_dead`, `JobContext.save_checkpoint`/`session()`/`heartbeat()`),
`case_state` (`ALLOWED`, guards, `IllegalTransition`), `rbac`, `policy` (+ `infra/policy.yaml`,
`ProductionWriteForbidden`, `assert_not_production`, `set_rule_tag_resolver`), `approvals`
(`request_approval`, `decide`, `group_outcome`, `register_approval_action`, `get_approval_action`),
`security` (bcrypt, JWT HS256 12 h).

**Migrations** — `backend/migrations/versions/0001_initial.py`: frozen DDL snapshot rendered from
`models.py`, plus the audit append-only trigger. Later sessions: add `0002_…` revisions; never edit 0001.
When you add ORM models, write the matching Alembic revision by hand (or autogenerate against a DB).

**Worker** — `python -m resolve.worker.main`: auto-imports `resolve/worker/handlers/*`, N threads
(`WORKER_CONCURRENCY`), periodic runner (idempotency `name:bucket`), unhandled job types stay `queued`
and are logged at WARNING once a minute. Handler present: `ingest_knowledge`.

**API** — routers `auth, users, cases, messages, events (SSE), audit, approvals, knowledge`. Every
mutating endpoint audits; `IllegalTransition` → 409, `ProductionWriteForbidden` → 403. SSE: `?token=`
or Bearer; the DB session is closed before streaming; heartbeats every 15 s; events filtered by case.
To add a router: one `include_router` line in `api/main.py`.

**Knowledge** — `embed.embed`, `search.search` / `upsert_item` / `is_stale`, `ingest.parse_markdown` /
`ingest_markdown` / `ingest_file` / `ingest_dir`, `business_rules.get_rule` / `rules_for_domain` /
`load_business_rules`. Seed content in `knowledge/` (6 business rules incl. BR-COMP-007, BR-FIN-002,
BR-PII-001; outdated `dashboard_metrics_v1.md`; runbook; resolved bug; historical PRD with a superseded decision).

**Integrations** — `base.py` (all protocols), `registry.py` (`Adapters`, `get_adapters()`; S2/S3 slots
are `None` — fill them in this file), `collectpro_logs` (query terms `key=value`, `key=a|b`, `key!=v`,
quoted phrases), `collectpro_api` (GET only, production raises), `collectpro_sql` (sqlglot guard, read-only
txn, 5 s timeout, masked mode blocks `customers`), `collectpro_config` (read; apply needs approved group,
production raises).

**Sandbox** — `sandbox/collectpro` (FastAPI app, services, deterministic seed, log generator, unit tests,
`Dockerfile`, `Dockerfile.test`), `sandbox/collectpro_acceptance` (finance + compliance acceptance suite and
the test-image runner), `sandbox/GROUND_TRUTH.md` (expected outcomes and exact figures — evaluation only).
Gitea repo history: 4 commits; the regression is `refactor(dashboard): simplify daily aggregation query`.

## For Session 2
- Register handlers in new modules under `resolve/worker/handlers/` (`agent_turn`, `approval_decided`,
  `job_dead`); jobs queued earlier will be picked up automatically.
- Test runner: run `collectpro-test:latest` with the `resolve_workspaces` volume mounted so the worktree
  is at `/repo` (e.g. mount the volume at `/workspaces` and set `working_dir`/`PYTHONPATH` accordingly, or
  use a volume `subpath` if your Docker version supports it), `network_mode="none"`; env
  `TEST_SELECTION`, `INCLUDE_ACCEPTANCE`; read `/repo/.results/{unit,acceptance}.xml`.
- `approvals.request_approval` uses `get_adapters().notifier` when set, otherwise inserts `notifications` rows.
- Policy tool tiers go into `infra/policy.yaml` `tools:` (the policy tier overrides the caller's tier).

## Known gaps
- No tests or evals (by design, CONTRACTS §0.3). The CollectPro unit and acceptance suites were written
  but not run.
- `ProductionWriteForbidden` is raised by the config and API adapters; there are no other write-capable
  adapters yet (S2's workspace/git host should call `assert_not_production` where an env applies).
- Approval expiry (`expired` status after `due_at`) is not automated — S3's scheduler should do it.
- `case_state` "abandoned" detection is reason-text based (changelog #7).
