# Resolve — Autonomous AI Product & Engineering Agent

Resolve turns a vague, free-text complaint from a business or operations user ("the collection dashboard
is showing incorrect numbers", "we need AI to improve agent productivity") into a durable **Case** and owns
it end to end: it gathers context with tools before asking questions, classifies the request (bug / feature /
enhancement / config-ops / duplicate) and revisits that when evidence changes, investigates bugs through logs,
APIs, read-only SQL and source code, reproduces and fixes them in an isolated sandbox and opens a pull request
for human review, applies approved configuration changes, writes versioned PRDs with a decision log that
cannot be silently overwritten, generates tickets, follows up with people, validates the outcome and
reopens the case if the fix did not work.

It runs as one docker-compose stack together with **CollectPro**, a fictional debt-collection app with
realistic seeded issues, a Gitea git host and MailHog for email. The agent is a hand-written tool-calling loop
on the Claude API; Python enforces the guardrails (RBAC, a declarative policy gate, approvals, budgets,
allowed state transitions, no production write path) while the model decides what to do next.

| Doc | What it covers |
|---|---|
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | System diagram, components, data model, agent loop, lifecycle, security, observability, failure handling, cost/latency |
| [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) | Short ADRs: why a manual loop, why Postgres only, safety by construction, … |
| [docs/REQUIREMENTS_TRACEABILITY.md](docs/REQUIREMENTS_TRACEABILITY.md) | Every requirement ID → file/module → where to see it |
| [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | 6–8 minute walkthrough of S-1…S-5 |
| [docs/LIMITATIONS.md](docs/LIMITATIONS.md) | Known limitations and open problems |
| [docs/CONTRACTS_CHANGELOG.md](docs/CONTRACTS_CHANGELOG.md), [docs/handoff/](docs/handoff/) | Build history per session |

## Prerequisites
- **Docker Desktop** (Windows/macOS) or Docker Engine + Compose v2, with **≥ 8 GB RAM** assigned to Docker and
  ~8 GB free disk (images, the embedding model, Node build).
- **An Anthropic API key** in `infra/.env` (`ANTHROPIC_API_KEY=`). If you use the `ant` CLI, `ant auth login`
  and copy the key it manages into the same variable. Without a key everything boots; only agent turns fail.
- Free host ports: 8080, 8000, 8100, 3000, 8025, 1025, 5432.

## Setup (PowerShell)
```powershell
copy infra\.env.example infra\.env
notepad infra\.env          # set ANTHROPIC_API_KEY=...  (optionally change JWT_SECRET / SEED_USER_PASSWORD)
docker compose -f infra/docker-compose.yml up --build -d
docker compose -f infra/docker-compose.yml ps
```
First start takes a while: the backend image downloads Python dependencies and bakes the fastembed model,
the web image runs `npm ci` + `vite build`, and `bootstrap` runs migrations, seeds users and knowledge
(with embeddings) and pushes the CollectPro repo into Gitea. Later starts reuse the build cache and are fast.
Start from scratch with `docker compose -f infra/docker-compose.yml down -v`.

| What | URL |
|---|---|
| **Web app** | http://localhost:8080 |
| API docs (Swagger) / OpenAPI | http://localhost:8000/api/docs · http://localhost:8000/api/openapi.json |
| Gitea (PRs opened by the agent) | http://localhost:3000 (repo `resolve-bot/collectpro`) |
| MailHog (email notifications) | http://localhost:8025 |
| CollectPro sandbox | http://localhost:8100/health |
| Jaeger (optional, see below) | http://localhost:16686 |

### Seed accounts
One account per role — requester (Priya, West-2), requester (Kabir, North), ops manager, product manager,
engineer, engineering lead, compliance officer, admin. The list is in
[`backend/resolve/seed/users.yaml`](backend/resolve/seed/users.yaml); all share the password set in
`SEED_USER_PASSWORD` in `infra/.env`. (The dev server, `npm run dev`, lists them on the login page.)

## Demo commands
Demo tooling runs inside the worker container. Define a helper once per PowerShell session:
```powershell
function demo { docker compose -f infra/docker-compose.yml exec worker python -m resolve.seed.demo @args }
```
```powershell
demo list
```
```powershell
demo reset
```
```powershell
demo load s1
```
| Scenario | What it loads |
|---|---|
| `s1` | S-1 ambiguous bug — "The collection dashboard is showing incorrect numbers." as Priya. Presenter answers: `backend/resolve/seed/demo/s1_answers.yaml` |
| `s2` | S-2 ambiguous requirement — "We need AI to improve agent productivity." as Ops Head |
| `s3a` / `s3b` | S-3 "not allowing agents to call customers after 7 PM" — as Kabir (North → compliance explanation) / as Priya (West-2 → config change from 18:00) |
| `s4` | S-4 conflicting requirements — preloaded Report Export case with approved PRD v2 and agreed D-3 (full phone numbers, agreed by Ops Head), tickets, then the Compliance Lead's contradicting message |
| `s5` / `s5b` | S-5 failed autonomous fix (BUG-DASH-1, two stacked causes; notes in `s5_presenter.md`) / DUP-PAY escalation branch |
| `wa` | WhatsApp delivery failure — resolved by a config/runbook change, no ticket |

`demo reset` deletes nothing: it starts a new demo epoch (closes open cases with reason `demo_reset`, cancels
their pending approvals, follow-ups and queued jobs, resets CollectPro config to the seeded values, removes
`resolve/case-*` branches and open PRs in Gitea). Users, knowledge and the audit log are kept; old cases stay
visible under "All" as closed. Add `--no-agent` to `demo load` to create a case without starting the agent.

Each loaded scenario starts real agent turns on the Claude API (cost is shown per case in the Cost tab and on
the Metrics page; the per-case budget is `CASE_COST_BUDGET_USD`).

## Development
- Web dev server with hot reload (Node 20+): `cd web; npm install; npm run dev` → http://localhost:5173
  (proxies `/api` to `localhost:8000`). Regenerate API types after backend changes: `npm run gen:api`.
  Without Node on the host, build in Docker: `docker compose -f infra/docker-compose.yml build web`.
- Backend lint: `docker run --rm -v ${PWD}/backend:/src -w /src python:3.12-slim sh -c "pip install ruff && ruff check resolve migrations"`.
- Tuning: `LLM_EFFORT_OVERRIDES={"investigation":"medium"}` changes effort per purpose without code changes;
  `CASE_COST_BUDGET_USD`, `AGENT_MAX_STEPS_PER_JOB`, `AGENT_MAX_FIX_ATTEMPTS`, `WORKER_CONCURRENCY`.
- Tracing (optional): `docker compose -f infra/docker-compose.yml -f infra/docker-compose.observability.yml up -d`
  exports OTLP spans (agent turn → LLM call → tool call) to Jaeger at http://localhost:16686.

## Troubleshooting
| Symptom | Fix |
|---|---|
| Worker logs `Cannot connect to the Docker daemon` / fix attempts fail with `infrastructure` | The worker runs CollectPro tests in sibling containers through `/var/run/docker.sock`. On Windows, Docker Desktop must use the WSL 2 engine (Settings → General) — the socket path in compose is correct for it. Check with `docker compose -f infra/docker-compose.yml exec worker python -c "import docker; print(docker.from_env().version()['ApiVersion'])"`. |
| `Bind for 0.0.0.0:8080 failed: port is already allocated` | Another process uses the port. Stop it, or change the left side of the mapping in `infra/docker-compose.yml` (e.g. `"8081:80"`). Same for 5432 (a local Postgres), 3000, 8000. |
| First `up` is very slow or times out on a download | The backend image downloads ~250 MB of Python wheels and the embedding model; the web image downloads npm packages. Re-run `up --build` — completed layers are cached. |
| `bootstrap` exited with an error | `docker compose -f infra/docker-compose.yml logs bootstrap`. It is idempotent; fix the cause and run `up` again. |
| Agent never replies | Check `ANTHROPIC_API_KEY` in `infra/.env`, then `docker compose -f infra/docker-compose.yml logs worker`. Failed turns retry with backoff; after 5 attempts the case is escalated to the engineering lead (dead job). |
| Live updates don't appear | The web container proxies SSE with buffering off; a corporate proxy in between may buffer. Reloading the case page reconnects. |
| Login fails | Accounts are created once; if you changed `SEED_USER_PASSWORD` after the first boot the old password still applies (or `down -v`). |

## Testing and evaluation
Test results, eval scores and scenario evidence: **[evals/results/2026-12-13/REPORT.md](evals/results/2026-12-13/REPORT.md)**.
Defects found while testing: [docs/TEST_FINDINGS.md](docs/TEST_FINDINGS.md). Requirement → test mapping: the
Test/Eval evidence column of [docs/REQUIREMENTS_TRACEABILITY.md](docs/REQUIREMENTS_TRACEABILITY.md).

With the stack up, run from the repo root (PowerShell; `make <target>` does the same from bash):
```powershell
scripts\test.ps1 test-unit           # Layer 1 sandbox ground truth + Layer 2 unit + eval scorer tests
scripts\test.ps1 test-integration    # Layer 3 API (isolated test API + test DB) + Layer 4 failure injection
scripts\test.ps1 test-e2e            # Layer 6 demo scenarios on the live stack (runs demo reset!)
scripts\test.ps1 evals               # Layer 5 eval suites, scripted mode (no API calls, no cost)
scripts\test.ps1 evals -Llm real     # Layer 5 with the Claude API (costs money; see evals/README.md)
scripts\test.ps1 test-web            # web helper tests (node:test in node:22-alpine)
```
Tests run in a `resolve-tests` container on the compose network against an isolated `resolve_test` database
(Layer 6 uses the live demo database). The testing phase ran without an API key: model-quality evals are not
yet measured, see [docs/LIMITATIONS.md](docs/LIMITATIONS.md).

## Repository map
```
backend/            Python 3.12 · FastAPI · SQLAlchemy · Alembic — one image for api, worker, bootstrap
  resolve/core/         settings, db, models, enums, audit (hash chain), rbac, policy gate, jobs, events,
                        case_state, approvals, llm (Claude client + cost), logging, tracing
  resolve/api/          FastAPI app + routers (auth, cases, messages, SSE events, approvals, knowledge,
                        understanding, classification, investigation, usage, prd, tickets, notifications,
                        feedback, follow-ups, metrics)
  resolve/agent/        orchestrator (tool loop), context builder, tool registry, tools/, playbooks/
  resolve/integrations/ CollectPro logs/API/SQL/config, code repo, worktrees, Docker test runner, Gitea,
                        built-in tracker, notifier
  resolve/knowledge/    ingest, embeddings, hybrid search, business rules, resolution records, recurrence,
                        feedback examples
  resolve/pm/           PRD versions/render/diff, decisions, conflicts, ticket generation
  resolve/ownership/    scheduler sweeps, follow-ups, validation, progress updates
  resolve/worker/       job loop + periodic runner, handlers
  resolve/seed/         users, bootstrap, Gitea bootstrap, demo/ (reset + scenario loaders)
  migrations/           Alembic revisions 0001–0003
web/                React + Vite + TypeScript + Tailwind + TanStack Query (served by nginx on 8080)
sandbox/collectpro/ the demo app, its unit tests and Dockerfiles; collectpro_acceptance/ hidden acceptance suite
knowledge/          seed business rules, docs, runbooks, historical PRDs, resolved bugs
infra/              docker-compose.yml, observability override, policy.yaml, nginx conf, postgres init, .env.example
docs/               architecture, design decisions, traceability, demo script, limitations, test findings, handoff notes
tests/              sandbox/ unit/ integration/ resilience/ e2e/ evals/ (pytest; see Testing and evaluation)
evals/              AI eval framework: runner/, cases/, personas/, judges/, results/<date>/
scripts/test.ps1    test targets (Makefile for bash)
sessions/           the build instructions and frozen contracts (read-only)
```
