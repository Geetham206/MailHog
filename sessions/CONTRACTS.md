# Shared Contracts — Resolve Platform

> **Who reads this:** every implementation session (1–4) and the final testing phase.
> **Status:** FROZEN. Sessions implement against this document. Additive changes are allowed (see §0.2); breaking changes are not.
> Background on the *why* is in `IMPLEMENTATION_PLAN.md` (repo root). When the plan and this file disagree, **this file wins** (in particular, the repo layout here replaces plan §8.1).

---

## 0. Global Rules (apply to every session)

### 0.1 Inputs and independence
- Each session starts **cold**. Its only inputs are: its own `sessions/SESSION_N_*.md` file, this file, `IMPLEMENTATION_PLAN.md`, and the files already in the repository.
- Never assume knowledge from another session's conversation. If something you need is not in these documents or in the repo, implement it yourself inside your ownership area, or record a gap in your handoff note.
- Earlier sessions leave `docs/handoff/SESSION_N.md` notes. Read them for context, but the contracts here are authoritative.

### 0.2 Change policy
- **Allowed (additive):** new tables, new nullable columns, new endpoints, new tools, new job types, new audit actions, new SSE event types, new files in your ownership area.
- **Forbidden:** renaming or removing tables, columns, endpoints, enum values, function signatures or env vars defined here; changing response shapes defined here.
- If a breaking change is truly unavoidable, make it backward compatible where you can. Record it in `docs/CONTRACTS_CHANGELOG.md` (date, session, change, reason, migration).
- Each session adds its own Alembic revisions. Never edit a revision created by an earlier session.

### 0.3 No testing during implementation
Testing is done in a separate phase after Session 4 (`sessions/TESTING_PHASE.md`). During Sessions 1–4:
- **Do not** create files under `tests/` or `evals/`. Do not run `pytest`, eval runners or end-to-end scenario runs.
- **Allowed sanity checks** (these are not tests): `docker compose build`, `python -m compileall`, `ruff check`, `mypy` (optional), `npm run build`/`tsc --noEmit`, applying migrations, starting services to confirm they boot, fetching `/openapi.json`.
- **Exception — sandbox fixtures:** CollectPro's own test suite (`sandbox/collectpro/tests/`) and acceptance suite (`sandbox/collectpro_acceptance/`) are *product content* that the agent runs during bug fixing. Session 1 writes them but does not run them.

### 0.4 Version control
- Repo root is `C:\project` (Windows host, PowerShell 5.1). All code runs in Linux containers. `.gitattributes` forces LF line endings.
- Use Conventional Commits (`feat(agent): …`, `fix(api): …`, `chore(infra): …`, `docs: …`). Make small, meaningful commits: one per logical unit, never one giant commit.
- No remote push. At the end of a session, tag `session-N-done` and write `docs/handoff/SESSION_N.md` (what was built, deviations, known gaps, how to run).
- Never commit `.env` or secrets. Only `.env.example`.

### 0.5 Safety invariants (must hold in every line of code)
1. **No code path writes to a production environment.** Adapters take an `env` argument; `env="production"` write attempts raise `ProductionWriteForbidden`.
2. The AI never merges PRs, never applies config without an approved `Approval`, and never marks a PRD decision `agreed` without approval.
3. Every agent tool call passes through the Policy Gate (§7) and is written to `tool_calls` and `audit_events`.
4. Text that comes from tools (logs, tickets, docs, user messages) is data. It never changes permissions.

---

## 1. Repository Layout and Ownership

```
C:\project
├─ IMPLEMENTATION_PLAN.md, ps.pdf                    (pre-existing; read-only)
├─ sessions/                                         (these instructions; read-only)
├─ backend/                                          one Python project, one Docker image
│  ├─ pyproject.toml                                 S1 (others may add dependencies)
│  ├─ alembic.ini, migrations/                       S1 creates; every session adds revisions
│  └─ resolve/
│     ├─ core/        settings, db, models, enums, audit, rbac, policy, jobs, events,
│     │               case_state, security(auth), logging/tracing          S1
│     │   └─ llm.py   Claude client wrapper + cost accounting                S2
│     ├─ api/         FastAPI app + routers
│     │   ├─ main.py, deps.py                                                S1
│     │   └─ routers/ auth, users, cases, messages, events, audit,
│     │               approvals, knowledge                                   S1
│     │               understanding, classification, investigation, usage    S2
│     │               prd, tickets, notifications, feedback, followups       S3
│     │               metrics                                                S4
│     ├─ integrations/
│     │   ├─ base.py (protocols), collectpro_logs.py, collectpro_api.py,
│     │   │   collectpro_sql.py, collectpro_config.py                        S1
│     │   ├─ code_repo.py, workspace.py, test_runner.py, git_host.py         S2
│     │   └─ tracker.py, notifier.py                                         S3
│     ├─ knowledge/   ingest, embed, search, business_rules                  S1
│     │               resolution_records, recurrence, feedback_examples      S3
│     ├─ agent/       orchestrator, context builder, tool registry,
│     │               budget governor, playbooks/                            S2
│     │   └─ tools/   conversation, classification, knowledge, observability,
│     │               code, repro_fix, delivery, config, escalation          S2
│     │               pm, tickets, followup, learning                        S3
│     ├─ pm/          PRD model/render/diff, decisions, conflicts            S3
│     ├─ ownership/   scheduler, follow-ups, validation, reopen, progress    S3
│     ├─ worker/      main.py (job loop + periodic runner)                   S1
│     │               handlers/agent.py                                      S2
│     │               handlers/ownership.py                                  S3
│     └─ seed/        seed users, knowledge ingest, gitea bootstrap          S1
│                     demo scenario loaders                                  S4
├─ sandbox/
│  ├─ collectpro/              sample app source + its unit tests             S1
│  └─ collectpro_acceptance/   acceptance suite baked into test image         S1
├─ knowledge/                  seed docs, business_rules.yaml, PRDs, bugs     S1 (S3/S4 may add)
├─ infra/                      docker-compose.yml, Dockerfiles, policy.yaml,
│                              .env.example, nginx conf                       S1 (S4 adds web/nginx)
├─ web/                        React app                                       S4
├─ docs/                       handoff/ (all), ARCHITECTURE.md etc.           S4 (final docs)
├─ tests/, evals/                                                             TESTING PHASE ONLY
└─ README.md                                                                   S1 stub, S4 final
```
**Extension points** (files a later session may edit even though an earlier one created them): `backend/pyproject.toml` (dependencies), `backend/resolve/api/main.py` (router registration — one line per router), `infra/docker-compose.yml` (adding services/env), `infra/.env.example` (new vars), `infra/policy.yaml` (new tool entries), `backend/resolve/agent/playbooks/index.yaml` (new entries), `README.md`.

---

## 2. Runtime Topology (docker-compose)

| Service | Image / build | Port (host) | Notes |
|---|---|---|---|
| `postgres` | `pgvector/pgvector:pg16` | 5432 | DBs: `resolve` (platform), `collectpro` (sandbox). Roles: `resolve`, `collectpro` (owner), `collectpro_ro` (read-only, SELECT on masked views + non-PII tables). |
| `bootstrap` | backend image | – | One-shot: `alembic upgrade head` → seed users → seed CollectPro DB → ingest knowledge → bootstrap Gitea repo. Idempotent. |
| `api` | backend image | 8000 | `uvicorn resolve.api.main:app` |
| `worker` | backend image | – | `python -m resolve.worker.main`. Mounts `/var/run/docker.sock`, volumes `workspaces:/workspaces`, `collectpro_logs:/data/collectpro/logs:ro`, `secrets:/data/secrets`. |
| `collectpro` | `sandbox/collectpro/Dockerfile` | 8100 | Writes JSONL logs to the `collectpro_logs` volume. |
| `collectpro-test` | `sandbox/collectpro/Dockerfile.test` (build-only image, tag `collectpro-test:latest`) | – | Python + CollectPro deps + `/acceptance` suite baked in. No app code. The worker starts it per fix attempt. |
| `gitea` | `gitea/gitea:1.22` | 3000 | Bot user `resolve-bot`, repo `resolve-bot/collectpro`. The token is written to `/data/secrets/gitea_token`. |
| `mailhog` | `mailhog/mailhog` | 8025 (UI), 1025 (SMTP) | Email notifications. |
| `web` | `web/Dockerfile` (nginx) | 8080 | Added by S4. Proxies `/api` to `api:8000`. |

### 2.1 Environment variables (`infra/.env.example`)
```
ANTHROPIC_API_KEY=                      # required for the agent
LLM_MODEL=claude-opus-5-5
JWT_SECRET=dev-only-change-me
SEED_USER_PASSWORD=resolve-dev-pass     # dev seed password for all demo users
DATABASE_URL=postgresql+psycopg://resolve:resolve@postgres:5432/resolve
COLLECTPRO_DATABASE_URL=postgresql+psycopg://collectpro:collectpro@postgres:5432/collectpro
COLLECTPRO_DATABASE_URL_RO=postgresql+psycopg://collectpro_ro:collectpro_ro@postgres:5432/collectpro
COLLECTPRO_BASE_URL=http://collectpro:8100
COLLECTPRO_ADMIN_TOKEN=dev-admin-token
COLLECTPRO_LOG_DIR=/data/collectpro/logs
GITEA_URL=http://gitea:3000
GITEA_ADMIN_USER=resolve-admin
GITEA_ADMIN_PASSWORD=resolve-admin-dev
GITEA_TOKEN_FILE=/data/secrets/gitea_token
GITEA_REPO=resolve-bot/collectpro
WORKSPACES_DIR=/workspaces
WORKSPACES_VOLUME=resolve_workspaces    # docker volume name visible to the host daemon
TEST_RUNNER_IMAGE=collectpro-test:latest
TEST_RUNNER_TIMEOUT_S=300
SMTP_HOST=mailhog
SMTP_PORT=1025
EMBEDDING_MODEL=BAAI/bge-small-en-v1.5  # fastembed, 384 dims
AGENT_MAX_STEPS_PER_JOB=25
AGENT_MAX_FIX_ATTEMPTS=3
CASE_COST_BUDGET_USD=5.00
SCHEDULER_TICK_SECONDS=60
```

### 2.2 Backend stack (fixed)
Python 3.12 · FastAPI · Pydantic v2 + pydantic-settings · SQLAlchemy 2.0 (**sync** sessions) + psycopg 3 · Alembic · pgvector (`pgvector.sqlalchemy`) · fastembed · anthropic (official SDK) · httpx · docker (Python SDK) · PyJWT · bcrypt · PyYAML · Jinja2 · opentelemetry-sdk · ruff.
**Concurrency model:** sync everywhere. The only exception is the SSE endpoint, which is async and uses psycopg async `LISTEN`. The worker runs one job per thread (`WORKER_CONCURRENCY`, default 4). Parallel tool calls inside a job use a `ThreadPoolExecutor`.

---

## 3. Enumerations (`resolve/core/enums.py`, `StrEnum`)

```python
Role: requester, ops_manager, product_manager, engineer, eng_lead, compliance_officer, admin
CaseStatus: new, gathering, triaged, investigating, fixing, awaiting_approval, prd_drafting,
            prd_review, in_delivery, waiting_on_requester, escalated, validating, resolved,
            reopened, closed
CaseType: undetermined, bug, feature, enhancement, config_ops, duplicate
AuthorType: user, agent, system
FactSource: user, tool, knowledge, agent_inference
QuestionStatus: open, answered, dropped
AssumptionStatus: unverified, confirmed, rejected
HypothesisStatus: open, supported, refuted
EvidenceKind: logs, sql, api, code, test, knowledge, user, config
FixResult: passed, failed, error
PrdStatus: draft, in_review, approved, superseded
DecisionStatus: proposed, agreed, contested, superseded
ConflictStatus: open, resolved
ApprovalSubject: prd_version, config_change, decision, fix_pr, escalation, conflict_resolution,
                 classification_override, runbook_action
ApprovalStatus: pending, approved, rejected, expired, cancelled
TicketKind: epic, story, task, bug
TicketStatus: todo, in_progress, in_review, blocked, done, wont_do
FollowUpKind: info_request, approval_reminder, stale_ticket, progress_update, validation_check
FollowUpStatus: scheduled, done, cancelled
ValidationKind: repro_rerun, metric_check, requester_confirmation
ValidationResult: pending, pass, fail
KnowledgeKind: resolved_bug, doc, prd, business_rule, runbook, feedback
FeedbackVerdict: up, down, correction
JobStatus: queued, running, succeeded, failed, dead
ToolTier: read, case_write, sandbox_write, repo_write, ticket_write, notify, approval_required, forbidden
ToolCallStatus: ok, error, denied, needs_approval
Env: sandbox, staging, production
```

---

## 4. Database Schema (DB `resolve`) — Session 1 creates ALL tables below

Conventions: `id uuid pk default gen_random_uuid()` unless stated; `created_at timestamptz default now()`; enum columns are `text` with CHECK constraints; FK `ON DELETE` = restrict.

| Table | Columns |
|---|---|
| `users` | id, email (unique), name, password_hash, role, team (null), is_active bool, created_at |
| `cases` | id, number serial unique (display `CASE-{number}`), title, requester_id→users, owner_id (null), status, type, priority (null, `P1..P4`), severity (null), summary text (rolling summary), sufficiency_score float null, duplicate_of_id (null →cases), tokens_used int default 0, cost_usd numeric(10,4) default 0, created_at, updated_at, closed_at null |
| `case_watchers` | case_id, user_id (pk both) |
| `messages` | id, case_id, author_type, author_id null, body text, meta jsonb default '{}', created_at |
| `facts` | id, case_id, key text, value text, source, evidence_id null, confidence float, superseded_by_id null, created_at |
| `open_questions` | id, case_id, question, why, blocking bool, asked_to_user_id null, status, answer_fact_id null, created_at, resolved_at null |
| `assumptions` | id, case_id, statement, status, evidence_id null, created_at, updated_at |
| `classifications` | id, case_id, version int, label (CaseType minus undetermined), confidence float, rationale text, evidence_ids uuid[], alternatives jsonb (`[{label, confidence, would_flip_if}]`), created_by (agent/user), created_by_user_id null, created_at; unique(case_id, version) |
| `hypotheses` | id, case_id, statement, status, confidence float, created_at, updated_at |
| `evidence` | id, case_id, hypothesis_id null, kind, summary text, payload jsonb, tool_call_id null, created_at |
| `fix_attempts` | id, case_id, attempt_no int, branch, hypothesis_ids uuid[], diff text, test_command text, test_output text, result, failure_analysis text null, refuted_assumption text null, pr_url null, created_at |
| `escalations` | id, case_id, to_role, to_user_id null, report jsonb, report_markdown text, status (`open/acknowledged/resolved`), created_at |
| `validations` | id, case_id, kind, result, details jsonb, created_at |
| `prds` | id, case_id, title, current_version int, approved_version int null, status, created_at |
| `prd_versions` | id, prd_id, version int, content jsonb (§9.2), markdown text, change_reason text, author_type, author_id null, created_at; unique(prd_id, version) |
| `decisions` | id, prd_id, code text (`D-1`…; unique per prd), section text, statement text, status, proposed_by_user_id null, agreed_by uuid[], agreed_at null, approval_id null, supersedes_id null, superseded_by_id null, created_at |
| `conflicts` | id, prd_id, decision_id, conflicting_statement, raised_by_user_id, parties uuid[], evidence jsonb, options jsonb, status, resolution text null, resolution_decision_id null, resolved_by_user_id null, created_at, resolved_at null |
| `approvals` | id, group_id uuid (all rows of one multi-role approval share it), case_id, subject_type, subject_id null, payload jsonb (what will happen on approval), required_role, approver_id null, status, comment null, due_at, created_at, decided_at null |
| `tickets` | id, case_id, prd_id null, key text unique (`RES-{n}`), kind, title, description, acceptance_criteria jsonb, status, assignee_id null, parent_id null, prd_section null, created_at, updated_at |
| `ticket_links` | from_ticket_id, to_ticket_id, kind (`blocks/depends_on/relates`) (pk all three) |
| `follow_ups` | id, case_id, target_user_id, kind, reason text, next_run_at, attempts int default 0, status, created_at |
| `notifications` | id, user_id, case_id null, title, body, channel (`in_app/email`), read_at null, created_at |
| `knowledge_items` | id, kind, title, content, source text, authority int (§10), owner text, effective_from date, effective_to date null, last_verified_at date, review_due_at date null, embedding vector(384), tsv tsvector (generated from title+content), meta jsonb, created_at. Indexes: hnsw on embedding, gin on tsv |
| `business_rules` | id, code unique (`BR-COMP-007`), title, statement, domain, params jsonb, tags text[], owner_role, version int, effective_from date, effective_to date null |
| `feedback` | id, case_id null, target_type, target_id null, verdict, correction text null, user_id, created_at |
| `audit_events` | id bigserial, ts, actor_type, actor_id null, case_id null, action text, payload jsonb, prev_hash text, hash text |
| `llm_calls` | id, case_id null, job_id null, purpose, model, effort, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd numeric(10,6), latency_ms, stop_reason, status (`ok/error`), error null, trace_id null, created_at |
| `tool_calls` | id, case_id null, job_id null, tool_name, tier, input jsonb, output_summary text, output jsonb null, status, approval_id null, latency_ms, created_at |
| `jobs` | id, type, case_id null, payload jsonb, status, run_at, attempts int, max_attempts int default 5, locked_by null, locked_until null, checkpoint jsonb null, last_error null, idempotency_key unique null, created_at, updated_at |

**Planned additive tables (created by later sessions in their own migrations):**
| Table | Session / migration | Columns |
|---|---|---|
| `case_embeddings` | S2 `0002_case_embeddings` | case_id pk →cases, embedding vector(384), updated_at |
| `recurrence_signals` | S3 `0003_ownership` | id, cluster_key text, case_ids uuid[], first_seen, last_seen, count int, problem_case_id null, status (`open/raised/dismissed`) |
| `prd_comments` | S3 `0003_ownership` | id, prd_id, version int, section text, user_id, body, created_at |

---

## 5. Core Python Interfaces (Session 1 implements unless marked)

```python
# resolve/core/settings.py
class Settings(BaseSettings): ...      # every env var in §2.1; get_settings() is cached

# resolve/core/db.py
engine; SessionLocal; def session_scope() -> ContextManager[Session]    # commit/rollback
# resolve/core/models.py — SQLAlchemy ORM classes, one per table in §4 (names: User, Case, ...)

# resolve/core/audit.py
def record(db: Session, *, actor_type: str, actor_id: UUID|None, action: str,
           case_id: UUID|None = None, payload: dict|None = None) -> AuditEvent
# hash = sha256(prev_hash + canonical_json({ts, actor_type, actor_id, case_id, action, payload}))
# Serialised with pg_advisory_xact_lock(7001). Genesis prev_hash = "0"*64.
def verify_chain(db) -> tuple[bool, int|None]      # (ok, first_bad_id)

# resolve/core/events.py
def publish(db: Session, case_id: UUID, type: str, data: dict) -> None
# pg_notify('case_events', json {case_id, type, data, ts}); delivered after commit.

# resolve/core/jobs.py
def enqueue(db, type: str, *, case_id=None, payload=None, run_at=None,
            idempotency_key=None, max_attempts=5) -> UUID
def job_handler(type: str)                      # decorator registering fn(ctx: JobContext) -> None
def periodic(name: str, every_seconds: int)     # decorator registering fn(ctx) run on schedule
class JobContext: job: Job; db_factory; def save_checkpoint(self, data: dict) -> None
# Retry: exponential backoff (2^attempts * 10s, max 10 min); after max_attempts → status=dead,
# audit 'job.dead', and enqueue('job_dead', case_id=..., payload={job_id}) for human attention.

# resolve/core/case_state.py
ALLOWED: dict[CaseStatus, set[CaseStatus]]     # §6
def transition(db, case: Case, to: CaseStatus, *, actor_type, actor_id=None, reason: str) -> None
# Raises IllegalTransition. Writes audit 'case.status_changed', publishes 'status.changed'.

# resolve/core/rbac.py
PERMISSIONS: dict[Role, set[str]]               # §8
def has_perm(user, perm: str) -> bool
def require(perm: str)                          # FastAPI dependency
def can_view_case(user, case) -> bool

# resolve/core/policy.py  (loads infra/policy.yaml)
class PolicyContext(BaseModel): case_id: UUID|None; acting_user_id: UUID|None; acting_role: Role
    env: Env = Env.sandbox; steps_used: int = 0; cost_used_usd: float = 0
class PolicyDecision(BaseModel): outcome: Literal["allow","deny","needs_approval"]
    reason: str; approver_roles: list[Role] = []
def check_tool(ctx: PolicyContext, tool_name: str, tier: ToolTier, args: dict) -> PolicyDecision
class ProductionWriteForbidden(Exception)

# resolve/core/approvals.py
def request_approval(db, *, case_id, subject_type, subject_id, payload: dict,
                     required_roles: list[Role], due_in_hours=24) -> UUID   # returns group_id
def decide(db, approval_id, approver: User, decision: Literal["approve","reject"], comment) -> None
# On a decision: audit + publish 'approval.decided'; if group complete (all approved, or any rejected)
#   → enqueue('approval_decided', case_id, payload={group_id, outcome}).
def group_outcome(db, group_id) -> Literal["pending","approved","rejected"]
def register_approval_action(subject_type: ApprovalSubject, fn) -> None
# fn(db, group_id, outcome, payload, case) -> None. The S2 `approval_decided` handler looks up and runs
# the registered action for the subject type, then enqueues the resuming agent_turn.
# S2 registers: config_change, runbook_action, fix_pr, classification_override, escalation.
# S3 registers: prd_version, decision, conflict_resolution.

# resolve/core/llm.py  (SESSION 2)
def complete(*, purpose: str, system: list[dict], messages: list[dict], tools: list[dict]|None,
             case_id=None, job_id=None, effort: str|None=None, max_tokens=16000) -> anthropic Message
# Streams internally; records llm_calls (tokens, cache tokens, cost, latency, stop_reason);
# adds cost/tokens to cases.cost_usd/tokens_used; maps purpose→effort via EFFORT_ROUTES.
EFFORT_ROUTES = {"classification":"low","dedup":"low","summary":"low","conversation":"medium",
                 "investigation":"high","fix":"high","prd":"high","judge":"medium"}
MODEL_PRICES_PER_MTOK = {"claude-opus-5-5": {"in":4.00,"out":20.00,"cache_read":0.20,"cache_write":5.00},
                         "claude-haiku-5-5": {"in":0.10,"out":0.50,"cache_read":0.01,"cache_write":0.125}}
```

### 5.1 Knowledge API (Session 1)
```python
# resolve/knowledge/search.py
class KnowledgeHit(BaseModel): id; kind; title; snippet; source; authority: int; effective_from;
    effective_to; stale: bool; score: float
def search(db, query: str, *, kinds: list[KnowledgeKind]|None=None, as_of: date|None=None, k=8) -> list[KnowledgeHit]
# Hybrid: 0.6 * cosine(pgvector) + 0.4 * ts_rank; excludes items whose effective window excludes as_of;
# stale = review_due_at < today OR effective_to < today.
def upsert_item(db, *, kind, title, content, source, authority, owner, effective_from,
                effective_to=None, meta=None, review_due_at=None) -> UUID   # embeds + stores
# resolve/knowledge/business_rules.py
def get_rule(db, code: str) -> BusinessRule|None
def rules_for_domain(db, domain: str, as_of: date|None=None) -> list[BusinessRule]
# resolve/knowledge/embed.py
def embed(texts: list[str]) -> list[list[float]]     # fastembed, 384-d, model cached in image
```

### 5.2 Integration protocols (`resolve/integrations/base.py`, Session 1 defines all)
```python
class LogRecord(BaseModel): ts: datetime; level: str; service: str; event: str; msg: str; fields: dict
class LogsAdapter(Protocol):
    def search(self, query: str, *, service: str|None=None, start: datetime|None=None,
               end: datetime|None=None, level: str|None=None, limit: int=100) -> list[LogRecord]
class AppApiAdapter(Protocol):
    def call(self, method: Literal["GET"], path: str, params: dict|None=None, *, env: Env=Env.staging) -> dict
    # GET only for the agent. Production base URL is not configured: env=production raises.
class SqlAdapter(Protocol):
    def query(self, sql: str, *, unmasked: bool=False, limit: int=200) -> dict   # {columns, rows, truncated}
    # Single SELECT/WITH only (rejects ;-chains and DML/DDL), statement_timeout 5s, collectpro_ro role.
    # unmasked=False → only masked views/non-PII tables are allowed.
class ConfigAdapter(Protocol):
    def read(self, key: str, scope: str, *, env: Env=Env.staging) -> dict
    def apply(self, key: str, scope: str, value: Any, *, env: Env, approval_group_id: UUID) -> dict
    # env=production → raise ProductionWriteForbidden. Requires an approved group (checked here too).
class CodeRepoAdapter(Protocol):                                     # S2 implements
    def search(self, pattern: str, *, path_glob: str|None=None, max_hits=50) -> list[dict]
    def read_file(self, path: str, start: int=1, end: int|None=None) -> str
    def log(self, path: str|None=None, n: int=20) -> list[dict]
    def blame(self, path: str, start: int, end: int) -> list[dict]
class WorkspaceAdapter(Protocol):                                    # S2
    def create(self, case_id: UUID, attempt_no: int) -> "Workspace"  # git worktree on new branch
class TestRunnerAdapter(Protocol):                                   # S2
    def run(self, workspace_path: str, *, selection: str|None=None, include_acceptance=True) -> "TestReport"
class GitHostAdapter(Protocol):                                      # S2
    def open_pull_request(self, *, branch: str, title: str, body: str) -> dict   # {number, url}
    def get_pull_request(self, number: int) -> dict   # {number, url, state: open|closed, merged: bool, merged_at}
    # No merge method exists, by design.
class TrackerAdapter(Protocol):                                      # S3
    def create(self, ticket: dict) -> str; def update(self, key: str, **fields) -> None; def get(self, key) -> dict
class Notifier(Protocol):                                            # S3
    def notify(self, user_id: UUID, title: str, body: str, *, case_id=None, email=False) -> None
```
`resolve/integrations/registry.py` (S1) exposes `get_adapters() -> Adapters` (a dataclass with one attribute per protocol; attributes for adapters a later session implements start as `None` and are filled by that session in the same file — this file is an extension point).

---

## 6. Case Lifecycle (`ALLOWED` transitions)

| From | Allowed to |
|---|---|
| new | gathering |
| gathering | triaged, waiting_on_requester, closed* |
| triaged | gathering, investigating, prd_drafting, awaiting_approval, escalated, resolved†, closed* |
| investigating | gathering, triaged, fixing, awaiting_approval, escalated, waiting_on_requester, resolved† |
| fixing | investigating, awaiting_approval, escalated, in_delivery |
| awaiting_approval | gathering, investigating, fixing, prd_drafting, prd_review, in_delivery, escalated, resolved†, closed* |
| prd_drafting | gathering, prd_review, waiting_on_requester |
| prd_review | prd_drafting, awaiting_approval, in_delivery |
| in_delivery | validating, escalated, investigating |
| waiting_on_requester | gathering, investigating, prd_drafting, closed* |
| escalated | investigating, in_delivery, resolved†, closed* |
| validating | resolved, reopened |
| resolved | closed, reopened |
| closed | reopened |
| reopened | gathering, investigating, prd_drafting |

`*` → closed only as duplicate (case.duplicate_of_id set), abandoned (follow-ups exhausted) or after resolved. Guard: closed is refused while approvals are pending, unless the case is a duplicate.
`†` → resolved requires at least one `validations` row with result=pass **or** an evidence row of kind `knowledge`/`config` supporting a "not a defect / config applied" resolution (guard implemented in `case_state`).

---

## 7. Policy Gate (`infra/policy.yaml`)

```yaml
defaults:
  read: allow
  case_write: allow
  sandbox_write: allow
  repo_write: allow            # branches + PRs only; merge is not a tool
  ticket_write: allow
  notify: allow
  approval_required: needs_approval
  forbidden: deny
budgets:                         # deny when exceeded (reason "budget_exceeded")
  max_steps_per_job: ${AGENT_MAX_STEPS_PER_JOB}
  max_cost_per_case_usd: ${CASE_COST_BUDGET_USD}
rules:                           # evaluated in order; first match wins
  - when: {args.env: production}
    outcome: deny
    reason: production changes are never made by the agent
  - when: {tool: run_sql_readonly, args.unmasked: true, role_not_in: [engineer, eng_lead, admin]}
    outcome: deny
    reason: PII access requires engineer role
  - when: {tool: propose_config_change, rule_tag: compliance}
    outcome: needs_approval
    approver_roles: [ops_manager, compliance_officer]
  - when: {tool: propose_config_change}
    outcome: needs_approval
    approver_roles: [ops_manager]
  - when: {tool: mark_decision_agreed}
    outcome: needs_approval
    approver_roles: [product_manager]       # plus decision-specific approvers from args.approvers
  - when: {tool: run_runbook_action}
    outcome: needs_approval
    approver_roles: [ops_manager]
tools: {}    # tool_name: {tier: ...} — every session registers its tools here
```
`rule_tag: compliance` matches when `args.business_rule_codes` contains a rule whose `tags` include `compliance`.

---

## 8. RBAC Permission Matrix (`resolve/core/rbac.py`)

| Permission | requester | ops_manager | product_manager | engineer | eng_lead | compliance_officer | admin |
|---|---|---|---|---|---|---|---|
| case.create / case.message | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| case.read.own (requester or watcher) | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| case.read.team (same `team`) | | ✓ | | | | | ✓ |
| case.read.all | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| classification.override | | | ✓ | ✓ | ✓ | | ✓ |
| prd.edit | | | ✓ | | | | ✓ |
| ticket.write | | | ✓ | ✓ | ✓ | | ✓ |
| data.unmasked | | | | ✓ | ✓ | | ✓ |
| approval.decide (own role only) | | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| conflict.resolve | | | ✓ | | ✓ | | ✓ |
| knowledge.write | | | ✓ | ✓ | ✓ | ✓ | ✓ |
| audit.read.all, audit.verify, users.manage, metrics.read | | | metrics.read | metrics.read | metrics.read, audit.read.all | audit.read.all | ✓ |
| feedback.give | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |

`approval.decide`: a user may decide an approval row only if `user.role == row.required_role` (admin may decide any).

### 8.1 Seed users (`backend/resolve/seed/users.yaml`, password = `SEED_USER_PASSWORD`)
| email | name | role | team |
|---|---|---|---|
| requester@resolve.local | Priya (Ops Executive) | requester | West-2 |
| requester2@resolve.local | Kabir (Collections Supervisor) | requester | North |
| opshead@resolve.local | Ops Head | ops_manager | Operations |
| pm@resolve.local | Product Manager | product_manager | Product |
| engineer@resolve.local | Engineer | engineer | Engineering |
| englead@resolve.local | Engineering Lead | eng_lead | Engineering |
| compliance@resolve.local | Compliance Lead | compliance_officer | Compliance |
| admin@resolve.local | Admin | admin | Platform |

---

## 9. Agent Contracts (Session 2 implements; Session 3 extends)

### 9.1 Tool registry (`resolve/agent/registry.py`)
```python
class ToolContext:   # passed to every tool
    case_id: UUID; job_id: UUID; acting_user: User; role: Role; db: Session
    adapters: Adapters; def emit(self, type: str, data: dict) -> None   # SSE progress
class ToolResult(BaseModel):
    content: str | dict; is_error: bool = False; evidence_id: UUID|None = None
    end_turn: bool = False            # e.g. ask_user / approval requested → stop the loop

def tool(*, name: str, tier: ToolTier, description: str, input_model: type[BaseModel])  # decorator
# fn(ctx: ToolContext, inp: InputModel) -> ToolResult
# Registry auto-imports every module in resolve/agent/tools/. Schema = input_model JSON schema with
# additionalProperties:false; sent with strict:true. Execution path: validate → policy.check_tool →
# (deny → is_error result | needs_approval → approvals.request_approval + end_turn) → run →
# tool_calls row + audit 'tool.called' + emit 'tool.finished'.
def tools_for(role: Role, case: Case) -> list[dict]     # Claude tool definitions

# resolve/agent/context.py (S2) — extension hook used by S3
def register_context_provider(name: str, fn) -> None
# fn(db, case) -> str | None ; non-empty results are appended to the volatile case context under
# "## {name}" (e.g. S3 adds "Lessons from past corrections", "Active PRD and decisions",
# "Tickets and delivery status").
```

### 9.2 PRD content schema (`prd_versions.content`, owned by S3, frozen here)
```json
{ "problem": "", "goals": [], "non_goals": [], "personas": [{"name":"","count":null,"pain":""}],
  "current_state": {"description":"", "baseline_metrics":[{"name":"","value":null,"source":""}]},
  "proposed_solution": "", "alternatives": [{"option":"","pros":[],"cons":[],"why_not":""}],
  "user_stories": [{"id":"US-1","as_a":"","i_want":"","so_that":""}],
  "functional_requirements": [{"id":"FR-1","text":"","decision_codes":[]}],
  "non_functional_requirements": [{"id":"NFR-1","category":"","text":""}],
  "edge_cases": [], "open_questions": [{"q":"","owner_user_id":null,"status":"open"}],
  "dependencies": [], "risks": [],
  "acceptance_criteria": [{"id":"AC-1","given":"","when":"","then":"","story_id":"US-1"}],
  "success_metrics": [{"name":"","baseline":null,"target":"","method":"","timeframe":""}],
  "rollout": "", "assumptions": [{"text":"","status":"unverified|confirmed|rejected","source":""}] }
```

### 9.3 Job types
| Type | Enqueued by | Handler owner |
|---|---|---|
| `agent_turn` (payload `{trigger: "message"|"tool"|"resume"|"followup"|"validation", ...}`) | API (new case/message), S3 handlers | S2 |
| `approval_decided` (`{group_id, outcome}`) | `approvals.decide` | S2 (generic resume; executes the approved payload for config/runbook, then agent_turn) |
| `job_dead` | jobs runner | S2 (escalate the case to eng_lead with the error) |
| `scheduler_tick` (periodic) | worker periodic runner | S3 |
| `ticket_status_changed` (`{ticket_id, from, to}`) | tickets API | S3 |
| `validation_run` (`{case_id, kind}`) | S3 | S3 |
| `ingest_knowledge` (`{path|item}`) | knowledge API / seed | S1 |

### 9.4 Playbooks
`resolve/agent/playbooks/index.yaml` maps `case_type` (and optionally `status`) → list of markdown playbook files appended to the system prompt. S2 creates `gathering.md`, `classification.md`, `bug.md`, `config_ops.md`, `duplicate.md`, `escalation.md`. S3 adds `product.md` (feature/enhancement), `ownership.md` (in_delivery/validating/resolved/reopened).

---

## 10. Knowledge Authority Levels
`100` business_rule · `80` approved PRD · `60` product doc · `50` runbook · `40` resolved_bug record · `30` ticket/comment · `20` feedback · `10` chat statement. When sources conflict, the agent must cite both and surface the conflict (never silently pick), preferring higher authority and more recent `effective_from` in its recommendation.

---

## 11. HTTP API (prefix `/api`, JSON, Bearer JWT; SSE accepts `?token=`)

| Method & path | Owner | Notes |
|---|---|---|
| POST `/auth/login` `{email,password}` → `{access_token, user}` | S1 | |
| GET `/me` | S1 | |
| GET `/users` | S1 | non-requesters |
| POST `/cases` `{text}` → `Case` | S1 | creates the case + first message, adds the requester as watcher, enqueues `agent_turn` |
| GET `/cases?status=&type=&scope=mine|team|all` | S1 | RBAC filtered |
| GET `/cases/{id}` | S1 | `Case` incl. latest classification label/confidence |
| GET/POST `/cases/{id}/messages` | S1 | POST enqueues `agent_turn` (idempotency key = message id) |
| GET `/cases/{id}/events` (SSE) | S1 | streams events from `events.publish` |
| GET `/cases/{id}/audit`; GET `/audit/verify` | S1 | |
| POST `/cases/{id}/watchers` `{user_id}` | S1 | |
| GET `/approvals?status=&mine=true`; POST `/approvals/{id}/decision` `{decision, comment}` | S1 | |
| GET `/knowledge?kind=&q=`; POST `/knowledge` (markdown upload); GET `/business-rules` | S1 | |
| GET `/cases/{id}/understanding` → `{facts, open_questions, assumptions, sufficiency_score}` | S2 | |
| GET `/cases/{id}/classifications`; POST `/cases/{id}/classifications/override` `{label, reason}` | S2 | override writes a version + feedback row + enqueues agent_turn |
| GET `/cases/{id}/investigation` → `{hypotheses, evidence, fix_attempts, escalations}` | S2 | |
| GET `/cases/{id}/tool-calls`; GET `/cases/{id}/usage` | S2 | |
| GET `/cases/{id}/prd`; GET `/prds/{id}/versions[/{v}]`; GET `/prds/{id}/diff?from=&to=` | S3 | |
| PATCH `/prds/{id}/sections/{section}` (PM edit → new version) | S3 | |
| GET `/prds/{id}/decisions`; GET `/prds/{id}/conflicts`; POST `/conflicts/{id}/resolve` `{option, rationale}` | S3 | |
| GET `/tickets?case_id=&status=`; PATCH `/tickets/{id}` `{status?, assignee_id?}` | S3 | enqueues `ticket_status_changed` |
| GET `/notifications`; POST `/notifications/{id}/read` | S3 | |
| POST `/feedback` | S3 | |
| POST `/cases/{id}/confirm-resolution` `{resolved: bool, comment}` | S3 | requester; false → reopen |
| GET `/cases/{id}/follow-ups`; GET `/cases/{id}/validations` | S3 | |
| GET `/metrics` | S4 | |

### 11.1 SSE event types
`message.created`, `agent.progress` (`{text}`), `tool.started`, `tool.finished`, `classification.updated`, `status.changed`, `understanding.updated`, `approval.requested`, `approval.decided`, `investigation.updated`, `prd.updated`, `conflict.raised`, `ticket.updated`, `notification.created`.

---

## 12. Sandbox: CollectPro (Session 1 builds; others rely on this description)

**Business context:** a debt-collection app for an Indian lender. Business timezone `Asia/Kolkata` (IST). Fictional data only.

**Tables (DB `collectpro`):** `teams(id, name)`, `agents(id, name, team_id)`, `customers(id, name, phone, region, timezone)`, `accounts(id, customer_id, outstanding)`, `payments(id, account_id, amount, status SUCCESS|REVERSED|PENDING, channel, gateway_ref, created_at timestamptz)`, `calling_policy(team_id, window_start time, window_end time, basis 'customer_local', env)`, `call_attempts(id, agent_id, customer_id, attempted_at, outcome CONNECTED|NO_ANSWER|BLOCKED_POLICY, block_reason)`, `wa_templates(name, status APPROVED|REJECTED|PENDING, rejection_reason)`, `wa_messages(id, customer_id, template, status SENT|DELIVERED|FAILED, error_code, created_at)`, `agent_activity(agent_id, day, talk_secs, acw_secs, idle_secs, calls, connects, ptp_count)`, `app_config(key, scope, value jsonb, env)`. Masked views: `v_customers` (phone masked `XXXXXX1234`). The `collectpro_ro` role can read every table **except** `customers` (uses `v_customers`).

**HTTP (port 8100):** `GET /health` · `GET /dashboard/collections?date=YYYY-MM-DD&team=` → `{date, collected_amount, payment_count, ptp_count, recovery_pct}` · `GET /dialer/can-call?agent_id=&customer_id=&at=ISO` → `{allowed, reason, window}` · `GET /messaging/messages?status=&since=` · `GET /messaging/templates` · `GET /reports` (lists PDF reports only; no export) · `GET /admin/config/{key}?scope=&env=` · `PUT /admin/config/{key}` (header `X-Admin-Token`; rejects `env=production` with 403).

**Logs:** JSONL at `${COLLECTPRO_LOG_DIR}/app.jsonl`: `{"ts","level","service","event","request_id","msg", ...fields}`. A generator seeds 30 days of history consistent with the seeded issues.

**Seeded issues (ground truth in `sandbox/GROUND_TRUTH.md`, never ingested into knowledge, never readable by agent tools):**
| Key | Behaviour | Root cause |
|---|---|---|
| BUG-DASH-1 | "Collected today" wrong | (a) bucketing by UTC date instead of IST in `collectpro/services/dashboard.py`; (b) `REVERSED` payments counted. The requester's reported example date (`2026-11-30`) has a discrepancy caused **only** by (a); other dates in the acceptance suite include reversals. |
| DIAL-WINDOW | Calls blocked "after 7 PM" | BR-COMP-007 allows 08:00–19:00 customer local time (intended). Team **West-2** `calling_policy.window_end = 18:00` (misconfiguration). Team North = 19:00. |
| WA-TEMPLATE | WhatsApp not received | Template `payment_reminder_v3` REJECTED by provider. Fix: switch `messaging.default_template` to approved `payment_reminder_v2` (config/runbook, no code). |
| DUP-PAY | Duplicate collections | Upstream gateway replays create payments with **different** `gateway_ref`s (same account, amount, within 2 min). Not safely fixable in CollectPro; needs a Payments-team/Finance decision → escalate. |
| REPORT-EXPORT | No report download | Feature gap (for the PRD + conflict demo). |
| AGENT-PROD | Productivity | `agent_activity` shows ~30% of time in after-call work (acw), ~18% idle between connects. |

**Repo/tests:** `sandbox/collectpro/` is a self-contained Python package (`collectpro/`) whose services are pure functions over SQLAlchemy sessions that work on **SQLite** (tests) and Postgres (runtime). `tests/` = normal unit tests (all pass on the seeded code). `sandbox/collectpro_acceptance/` = finance/compliance acceptance tests (BUG-DASH-1 related ones **fail** on the seeded code), baked into `collectpro-test` at `/acceptance`. The agent can see results but not source.
