# Session 1 handoff — Foundations, platform core and sandbox

Tag: `session-1-done`. Contract deviations/additions: `docs/CONTRACTS_CHANGELOG.md` (read it — 16 entries).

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

## Boot check (task 4.13) — 2026-12-13, Docker 29.10 / Compose v5.8, Windows host
`docker compose -f infra/docker-compose.yml up --build -d` from a clean volume set. **Result: pass**,
after the three boot fixes listed below.

| Check | Result |
|---|---|
| `gitea-init`, `bootstrap` | exit 0 (migrations → 8 users → 6 business rules + 8 docs embedded → Gitea bot, token, repo push) |
| `GET /api/health` | `{"status":"ok"}`; api container healthy |
| `GET collectpro:8100/health` | `{"status":"ok","version":"1.4.2","env":"staging"}`; seeded 2,000 customers / 4,116 payments, 11.3k log lines |
| `GET /api/openapi.json` | 200, 15 paths |
| Login `requester@resolve.local` → `POST /api/cases` | `CASE-1` created (`new` / `undetermined`); `GET /api/me` ok |
| Jobs | `agent_turn` `queued` with `{trigger:"message", message_id}`, idempotency key = message id (one per case/message); worker logs a WARNING and leaves them queued |
| SSE `GET /api/cases/{id}/events?token=` | `ready`, then `message.created` on `POST /messages` |
| Schema | 29 tables at revision `0001_initial`; `DELETE FROM audit_events` blocked by trigger; `GET /api/audit/verify` → `ok: true` |
| Knowledge | 14 items, all with embeddings; search for "collected amount definition" ranks BR-FIN-002 (100) and the stale v1 metrics doc (60, `stale: true`) |
| RBAC / approvals | requester → 403 on `/api/audit/verify`; two-role approval: wrong role refused, pending → approved, `approval_decided` enqueued, notifications inserted; `gathering → resolved` refused (writes rolled back) |
| Gitea | `resolve-bot/collectpro` on `main` with 4 commits incl. `refactor(dashboard): simplify daily aggregation query`; `GROUND_TRUTH.md` absent (404); token file 40 bytes |
| Read-only role | `collectpro_ro` reads `v_customers` (phones `XXXXXX0025`), `customers` → permission denied |
| Idempotency | `docker compose run --rm bootstrap` and a second `up -d`: exit 0, no new users, no re-push, counts unchanged |
| Lint | `ruff check backend` and sandbox clean; `compileall` clean on host and in the py3.12 container |

**Fixes made during the boot check** (each its own commit):
1. `fix(sandbox)`: CollectPro seed flushed children before parents (no ORM relationships ⇒ no FK
   ordering); Postgres rejected it. SQLite hadn't enforced FKs locally.
2. `fix(db)`: a stray UTF-8 BOM in front of the first statement of `0001_initial` (DDL had been
   rendered through a PowerShell redirect). The revision was never applied anywhere, so it was corrected in place.
3. `fix(seed)`: Alembic's `fileConfig` replaced the JSON log handler and disabled the app's loggers
   during bootstrap. That hid a crash from using the reserved `LogRecord` key `created` in `extra=`.

Note for later sessions: never use reserved `LogRecord` attribute names (`created`, `name`, `msg`,
`args`, `module`, `filename`, `lineno`, `process`, `thread`, …) as `extra=` keys.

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
  but not run. The seed script ran against Postgres (in the container) and against SQLite with foreign keys
  enforced; the true vs. dashboard figures in `sandbox/GROUND_TRUTH.md` were computed from that seed.
- First build is slow on a slow link: the backend image downloads ~250 MB (onnxruntime, numpy, the
  fastembed model). Later builds reuse the layer cache.
- The `collectpro-test` image was built but never started against a worktree (S2 does that).
- `ProductionWriteForbidden` is raised by the config and API adapters; there are no other write-capable
  adapters yet (S2's workspace/git host should call `assert_not_production` where an env applies).
- Approval expiry (`expired` status after `due_at`) is not automated — S3's scheduler should do it.
- `case_state` "abandoned" detection is reason-text based (changelog #7).
