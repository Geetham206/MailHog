# Architecture

Resolve is a small, deliberately boring stack: one Python backend image (API, worker, bootstrap), one
PostgreSQL database (state, vectors, queue, audit), a React SPA behind nginx, and sandbox services that stand
in for the systems a real deployment would integrate with (CollectPro, Gitea, MailHog). The interesting part
is the split of responsibilities: **the model decides, the code enforces.**

## 1. System overview

```mermaid
flowchart LR
  subgraph Browser
    UI["Web app (React · Vite · TanStack Query)<br/>chat · case tabs · approvals · tickets · knowledge · metrics"]
  end
  UI -- "REST + SSE (/api, JWT)" --> NGINX["web: nginx :8080<br/>SPA + /api proxy (no buffering)"]
  NGINX --> API["api: FastAPI :8000<br/>auth · RBAC · routers · SSE (LISTEN)"]
  API -- "enqueue jobs" --> PG[("PostgreSQL 16 + pgvector<br/>cases · understanding · investigation · PRDs<br/>approvals · tickets · knowledge+embeddings<br/>jobs queue · audit hash chain · llm/tool calls")]
  API <-- "pg_notify case_events" --> PG
  W["worker: job loop + periodic runner<br/>orchestrator · policy gate · tools · scheduler"] <--> PG
  W -- "Messages API (streaming, tools, effort)" --> CLAUDE["Claude API"]
  W -- "logs · GET API · read-only SQL · config (staging)" --> CP["collectpro :8100<br/>+ collectpro DB (ro role, masked views)"]
  W -- "clone / push resolve/* · open PR (no merge)" --> GITEA["gitea :3000"]
  W -- "docker.sock: one container per test run<br/>network=none" --> TR["collectpro-test image<br/>unit + hidden acceptance suite"]
  W -- "SMTP" --> MH["mailhog :8025"]
  BOOT["bootstrap (one-shot)<br/>migrations · users · knowledge · Gitea repo"] --> PG
  BOOT --> GITEA
```

| Component | Responsibility | Code |
|---|---|---|
| **web** | Natural-language entry point, live case view (SSE), HITL surfaces (approvals, overrides, conflict resolution, PRD edits, ticket board), audit timeline, knowledge, metrics. Hides actions the role lacks; the API enforces. | `web/src/` |
| **api** | JWT auth, RBAC on every route, case/PRD/approval/ticket endpoints, SSE stream per case (async psycopg `LISTEN`), metrics. Every mutation is audited. | `backend/resolve/api/` |
| **worker** | Durable job loop (`SELECT … FOR UPDATE SKIP LOCKED`, leases, retries, dead-letter), periodic runner (scheduler tick, digest, staleness), agent turns, approval actions, validation runs, email. | `backend/resolve/worker/`, `core/jobs.py` |
| **orchestrator** | The agent: builds context, calls Claude with the tools this actor may use, runs tool calls through the policy gate in parallel, checkpoints after every batch. | `agent/orchestrator.py`, `agent/context.py`, `agent/registry.py` |
| **tools** (66) | Typed, strict-schema tools in tiers `read`, `case_write`, `sandbox_write`, `repo_write`, `ticket_write`, `notify`, `approval_required`. No production write tool exists. | `agent/tools/*.py`, `infra/policy.yaml` |
| **integrations** | Adapters behind protocols: CollectPro logs/API/SQL/config, code repo (read-only mirror), worktrees, Docker test runner, Gitea PRs, built-in tracker, notifier. | `integrations/` |
| **knowledge** | Ingestion, fastembed embeddings (384-d), hybrid search (0.6 cosine + 0.4 ts_rank) filtered by `as_of`, authority and staleness, business rules registry, resolution records, recurrence, feedback lessons. | `knowledge/` |
| **pm / ownership** | PRD versions + decision lifecycle + conflicts + ticket generation; scheduler sweeps, follow-ups, validation and reopen. | `pm/`, `ownership/` |

## 2. Data model (core tables)

```mermaid
erDiagram
  USERS ||--o{ CASES : requests
  CASES ||--o{ MESSAGES : has
  CASES ||--o{ FACTS : "knows (source, evidence)"
  CASES ||--o{ OPEN_QUESTIONS : "needs (why, asked_to)"
  CASES ||--o{ ASSUMPTIONS : "makes (status)"
  CASES ||--o{ CLASSIFICATIONS : "versioned label + rationale + alternatives"
  CASES ||--o{ HYPOTHESES : investigates
  CASES ||--o{ EVIDENCE : "logs/sql/api/code/test/knowledge/config"
  HYPOTHESES ||--o{ EVIDENCE : supports
  CASES ||--o{ FIX_ATTEMPTS : "branch, diff, tests, failure analysis"
  CASES ||--o{ ESCALATIONS : "investigation report"
  CASES ||--o{ VALIDATIONS : "repro rerun / metric / confirmation"
  CASES ||--o| PRDS : has
  PRDS ||--o{ PRD_VERSIONS : "immutable content + markdown"
  PRDS ||--o{ DECISIONS : "proposed → agreed → contested → superseded"
  DECISIONS ||--o{ CONFLICTS : contested_by
  CASES ||--o{ APPROVALS : "group_id, required_role, payload"
  CASES ||--o{ TICKETS : "epic → story → task"
  TICKETS ||--o{ TICKET_LINKS : "blocks / depends_on"
  CASES ||--o{ FOLLOW_UPS : schedules
  USERS ||--o{ NOTIFICATIONS : receives
  CASES ||--o{ AUDIT_EVENTS : "hash-chained, append-only"
  CASES ||--o{ LLM_CALLS : "tokens, cache, cost, latency"
  CASES ||--o{ TOOL_CALLS : "input, output, status, latency"
  CASES ||--o{ JOBS : "checkpoint, lease, attempts"
  KNOWLEDGE_ITEMS }o--|| BUSINESS_RULES : "authority 100"
```

All 29 S1 tables plus `case_embeddings`, `recurrence_signals`, `prd_comments` (migrations `0001`–`0003`).
Enum columns are text with CHECK constraints; FKs are `ON DELETE RESTRICT`; `audit_events` has a trigger that
blocks UPDATE/DELETE/TRUNCATE. Full column list: `sessions/CONTRACTS.md` §4.

## 3. The agent loop

```mermaid
sequenceDiagram
  autonumber
  actor U as Requester
  participant API
  participant DB as Postgres
  participant W as Worker (orchestrator)
  participant C as Claude
  participant G as Policy gate + registry
  participant T as Tool / adapter
  actor A as Approver
  U->>API: POST /cases {text}  (or a message)
  API->>DB: case + message + audit + job agent_turn (idempotency = message id)
  API-->>U: SSE message.created
  W->>DB: claim job (lease), advisory lock per case
  W->>W: system = charter + playbooks(type,status) + tool guide [cached]<br/>user = case context (understanding, evidence, knowledge, rules, conversation)
  loop until end_turn / ask_user / approval / budget / step limit
    W->>C: messages.stream(tools sorted, effort per purpose)
    C-->>W: text + tool_use blocks
    par each tool_use (thread pool)
      W->>G: validate input → check_tool(role, tier, args, budgets)
      alt deny
        G-->>W: is_error result (audited tool.denied)
      else needs approval
        G->>DB: approvals rows (group, required roles) + notify
        G-->>W: end_turn
      else allow
        G->>T: run (own txn, timeout)
        T-->>G: result → evidence / facts
        G->>DB: tool_calls + audit tool.called
        G-->>U: SSE tool.started / tool.finished
      end
    end
    W->>DB: checkpoint {transcript, step}
  end
  W->>DB: final text → agent message, audit agent.turn_finished
  A->>API: POST /approvals/{id}/decision
  API->>DB: decide → group complete → job approval_decided
  W->>T: run registered action (e.g. config apply on staging)
  W->>DB: job agent_turn {trigger: resume, outcome, action_result}
```

Key properties:
- **Dynamic decisions (T-2).** There is no `if type == bug` routing. Playbooks (`agent/playbooks/*.md`,
  selected by type and status in `index.yaml`) are advisory text. The model chooses tools and status moves;
  `case_state.ALLOWED` and its guards only refuse illegal moves (e.g. `resolved` without validation or
  supporting evidence, `closed` with pending approvals).
- **Resume anywhere (T-4).** A checkpoint after every tool batch stores the transcript; a job whose lease
  expires (worker crash) is reclaimed and continues from the checkpoint. Approval decisions resume the case
  with a new `agent_turn` carrying the outcome.
- **Memory (A-5, T-1).** Facts, questions, assumptions, hypotheses and evidence are the agent's structured
  memory, rendered into every turn; a rolling summary refreshes at milestones; cross-case memory comes from the
  requester profile, linked cases, knowledge retrieval and "lessons from past corrections".

## 4. Case lifecycle

```mermaid
stateDiagram-v2
  [*] --> new
  new --> gathering
  gathering --> triaged
  gathering --> waiting_on_requester
  waiting_on_requester --> gathering
  triaged --> investigating
  triaged --> prd_drafting
  triaged --> awaiting_approval
  investigating --> fixing
  fixing --> investigating
  fixing --> awaiting_approval : PR opened (fix_pr review)
  investigating --> awaiting_approval : config change proposed
  investigating --> escalated
  fixing --> escalated
  prd_drafting --> prd_review
  prd_review --> awaiting_approval
  prd_review --> in_delivery
  awaiting_approval --> in_delivery : approved
  awaiting_approval --> investigating : rejected
  in_delivery --> validating : merged / tickets done
  validating --> resolved : validation pass
  validating --> reopened : validation fail
  triaged --> resolved : explained / config applied†
  resolved --> closed
  resolved --> reopened : requester says no
  closed --> reopened
  reopened --> investigating
  reopened --> prd_drafting
  escalated --> in_delivery
  escalated --> resolved
```
`†` resolved needs a passing validation or `knowledge`/`config` evidence. Full table: CONTRACTS §6.

## 5. Knowledge and learning loop

```mermaid
flowchart LR
  SEED["knowledge/ (rules, docs, runbooks,<br/>historical PRDs, resolved bugs)"] --> ING[ingest + embed]
  UP["POST /knowledge (markdown)"] --> ING
  ING --> KI[("knowledge_items<br/>authority · effective dates · review_due")]
  KI --> CTX["context builder<br/>(top-k hybrid search, as_of)"] --> AGENT[agent turn]
  AGENT -- "case resolved/closed" --> RR["resolution record (authority 40)"] --> KI
  AGENT -- "PRD approved" --> PRDI["approved PRD + decision log (80)"] --> KI
  HUMAN["override / 👎 / correction"] --> FB[(feedback)] --> LES["lessons from past corrections<br/>(few-shot in context)"] --> AGENT
  KI -- "review_due passed" --> STALE["staleness sweep → follow-up to owner"]
  CASES[(resolved cases)] -- "cosine > 0.85 clusters" --> REC["recurrence → problem case"]
```
Authority (`100` business rule · `80` approved PRD · `60` doc · `50` runbook · `40` resolved bug · `30` ticket ·
`20` feedback · `10` chat) and effective dates travel with every hit; conflicting sources are cited together
with a `conflict_note`, never silently resolved.

## 6. Security model
| Layer | Mechanism | Where |
|---|---|---|
| Authentication | bcrypt passwords, HS256 JWT (12 h); SSE accepts `?token=` because EventSource cannot set headers | `core/security.py`, `api/deps.py` |
| RBAC | Role → permission matrix (CONTRACTS §8) on every route; case visibility (own / watcher / team / all / approver) returns 404 not 403 | `core/rbac.py` |
| Policy gate | Declarative `infra/policy.yaml`: tier defaults, ordered rules (production → deny; unmasked SQL without engineer role → deny; config change → ops manager approval, plus compliance officer when a `compliance`-tagged rule is cited; decision agreement → PM + named approvers), step/cost budgets. Evaluated on every tool call, with the **acting user's** role. Unknown matcher keys fail closed. | `core/policy.py` |
| Production guard | No production write tool or adapter path exists. Adapters take `env`; `env=production` writes raise `ProductionWriteForbidden`; the API adapter has no production base URL. CollectPro itself refuses production config writes. | `integrations/collectpro_*.py` |
| Code changes | Only in per-attempt git worktrees on `resolve/case-N-attempt-M` branches; pushes are limited to `resolve/*`; the Gitea adapter has no merge method. | `integrations/workspace.py`, `git_host.py` |
| Sandboxed tests | One container per run from `collectpro-test`, `network_mode=none`, CPU/time limits, acceptance suite baked in (source not readable by agent tools). | `integrations/test_runner.py` |
| Data minimisation | SQL runs as `collectpro_ro` (masked `v_customers`, `customers` unreadable) inside a read-only transaction with a 5 s timeout; sqlglot guard rejects DML/DDL/multi-statements. | `integrations/collectpro_sql.py` |
| Prompt injection | Tool output is labelled data, the case record carries a data-not-instructions preamble, the charter says so — but permissions are never derived from text: the gate, RBAC and approvals are code. | `agent/registry.py`, `agent/context.py` |
| Audit | Every mutation, tool call, approval, classification, status change and message is an `audit_events` row: `hash = sha256(prev_hash + canonical_json(event))` under an advisory lock; DB trigger blocks changes; `GET /audit/verify` re-walks the chain (UI badge). | `core/audit.py` |

## 7. Observability
- **Structured JSON logs** with `trace_id`, `case_id`, `job_id` context vars on every line (`core/logging.py`).
- **Traces**: OpenTelemetry spans for agent turns, `llm.call` (model, effort, tokens, cost) and tool calls;
  `OTEL_EXPORTER=none|console|otlp`; `infra/docker-compose.observability.yml` adds Jaeger.
- **Tables**: `llm_calls` (purpose, effort, input/output/cache tokens, cost, latency, stop reason),
  `tool_calls` (input, output summary/full output, status, latency), `jobs` (attempts, last error), `audit_events`.
- **UI**: live activity feed per case (SSE), Timeline tab with integrity badge, Cost tab (per purpose tokens,
  cost, p50/p95 latency, tool calls), Metrics page (`GET /api/metrics`: autonomy rate, time to first
  response/classification/resolution, reopen rate, pending approvals, override rate, questions per case and
  redundant-question blocks, cost per case, cache-hit ratio, latency by purpose, tool error rate, dead jobs).

## 8. Failure handling
| Failure | Behaviour |
|---|---|
| LLM transient (429/5xx/network) | SDK retries (3) → `LLMRetryableError` → job retried with exponential backoff (2^n·10 s, ≤ 10 min) from its checkpoint. |
| LLM permanent (400/401/config) | `LLMFatalError` → job dead-lettered immediately → `job_dead` escalates the case to the engineering lead with the error and an apology to the requester. |
| Refusal | Server-side fallback enabled; a final refusal escalates with its category. |
| Tool error / timeout | Per-tool timeout (60 s default, tests 360 s); the error goes back to the model as an `is_error` result and is recorded. Invalid tool input is rejected by Pydantic before running. |
| Worker crash | Lease expires → another worker reclaims the job → resumes from the last checkpoint. Approval requests are de-duplicated against identical pending groups, PR creation is idempotent per branch, tickets are generated once per PRD, sweep actions leave audit markers / job idempotency keys. |
| Knowledge search down | The tool returns `knowledge_unavailable` (not an error) and the context says so; the agent continues and must not assume no rule applies. |
| Gitea / workspace down | The fix attempt is recorded with result `error` and an `infrastructure:` failure analysis; the model is told to retry once or escalate. A failed PR push keeps the passing attempt and records why. |
| Test infrastructure | Timeouts and missing reports are `infrastructure_error`, distinct from test failures, so they are not mistaken for evidence. |
| Budget | 80 % → system note to the model + one notification to engineering leads; 100 % → only `escalate`, `ask_user`, `post_message` allowed. |

## 9. Cost and latency strategy
- **One model, effort per purpose** (`EFFORT_ROUTES`: classification/dedup/summary `low`, conversation/judge
  `medium`, investigation/fix/prd `high`), tunable at runtime with `LLM_EFFORT_OVERRIDES` (JSON).
- **Prompt caching**: the system prompt (charter + playbooks + tool guide) and the tool list are deterministic
  (tools sorted by name, no timestamps) and sit before the cache breakpoint; volatile case context follows;
  operator notes go in mid-conversation system messages so the prefix stays cached. Cache-hit ratio is on the
  Metrics page.
- **Parallel tools**: independent tool calls in one model turn run concurrently in a thread pool.
- **Context hygiene**: tool outputs over 8 KB are stored in full and truncated for the model; old turns are
  summarised into the rolling summary and structured state instead of replaying everything.
- **Streaming + background work**: the UI streams progress (`agent.progress`, `tool.*`) while turns run in
  the worker; nothing blocks an HTTP request on the model.
- **Budgets**: per-case cost budget and per-job step limit, enforced by the policy gate.
