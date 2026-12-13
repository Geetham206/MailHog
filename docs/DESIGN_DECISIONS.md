# Design decisions

Short ADRs. Each records the decision, the alternatives considered and the consequences we accept.

## ADR-1 — A hand-written tool loop on the Messages API, not Managed Agents or an agent framework
**Decision.** The orchestrator (`agent/orchestrator.py`) calls the Claude Messages API directly (streaming,
strict tool schemas, `effort` per purpose) and runs tools itself through `agent/registry.py`.
**Why.** Every tool call must pass a policy check scoped to the *acting user's* role, write `tool_calls` and
`audit_events` rows in our database, possibly create an RBAC-scoped approval and **pause the case for hours or
days**, then resume exactly where it stopped. A manual loop gives us that checkpoint/resume (transcript in the
job checkpoint), per-call auditing and approval gates with no impedance mismatch. Managed Agents was rejected
because the agent must call our own permissioned integrations (read-only DB role, staging config, worktrees,
sibling test containers) and stop on human approvals; frameworks (LangGraph, CrewAI, …) add a second state
model next to Postgres without giving us anything the ~330-line loop doesn't.
**Consequences.** We own retry/backoff, refusal handling and context management. The loop is small and
readable; behaviour lives in prompts, playbooks and tools.

## ADR-2 — PostgreSQL for everything: state, vectors, queue, audit
**Decision.** One Postgres 16 instance with pgvector holds domain state, embeddings (hnsw), the job queue
(`FOR UPDATE SKIP LOCKED`, leases, idempotency keys), SSE fan-out (`LISTEN/NOTIFY`) and the hash-chained audit log.
**Why.** Transactions span "write a fact + record the tool call + audit + enqueue the next job" atomically —
no dual-write between a DB, a broker and a vector store. Demo scale is far below Postgres' limits.
**Consequences.** Queue throughput and NOTIFY payload size (8 KB; events are truncated) are bounded. A real
deployment at scale would move the queue to a broker and keep the outbox pattern.

## ADR-3 — Safety by construction: no production write tools, no merge
**Decision.** C-10 is enforced by the *absence* of capabilities, not by prompting: there is no production
write adapter, `env=production` writes raise `ProductionWriteForbidden`, the git host adapter has no merge
method, pushes are limited to `resolve/*` branches, tests run in network-less containers, SQL runs as a
read-only role on masked views. Config changes are proposals that become an `Approval`; the change is applied
to staging only by the approval action after humans approve.
**Why.** A prompt can be talked out of a rule (prompt injection in logs/tickets); missing code cannot.
**Consequences.** Production rollout of an approved config change is a human step outside the platform. The
agent's autonomy ends at "PR open" / "staging change applied" — by design.

## ADR-4 — One model, effort routing; multi-model only if evals justify it
**Decision.** All purposes use `claude-opus-5-5`; cost/latency are tuned with `output_config.effort` per
purpose (`EFFORT_ROUTES`, overridable with `LLM_EFFORT_OVERRIDES`), prompt caching and parallel tools.
**Why.** One model keeps one prompt-cache namespace and one behaviour profile to evaluate. Effort is the first
lever; a cheaper model for dedup/triage stays an option to adopt only when the eval suite shows quality holds.
**Consequences.** Per-call cost is higher than a cascade for trivial calls; the Metrics page and eval report make
that visible so the trade-off can be revisited with data.

## ADR-5 — Playbooks instead of hardcoded workflows
**Decision.** Category knowledge (gathering, classification, bug, config-ops, duplicate, escalation, product,
ownership) is markdown guidance appended to the system prompt by type/status (`agent/playbooks/index.yaml`).
Code enforces only guardrails: allowed transitions, approvals, budgets, preconditions (e.g. no new fix attempt
before analysing the failed one).
**Why.** T-2 asks for dynamic decisions; questionnaires and state-machine scripts break on the first request
that doesn't fit (S-3 starts as a "bug" and is a compliance rule or a config issue). The agent can switch
playbooks as soon as it re-classifies.
**Consequences.** Behaviour varies between runs; it is measured by the eval suites rather than guaranteed by
branches. Hard requirements (never overwrite an agreed decision, never apply config without approval) are
still code.

## ADR-6 — A decision lifecycle for PRDs
**Decision.** PRD versions are immutable; decisions move `proposed → agreed` only through an approved approval
group, agreed (and contested) decisions lock the content they cover, a contradicting statement raises a
`Conflict` (decision → `contested`, dependent tickets → `blocked`) instead of an edit, and a resolution
supersedes the old decision with a new one that links back.
**Why.** D-12 / S-4: "evolve without losing agreed decisions" needs agreement to be data with provenance (who,
when, which approval), not prose in a document.
**Consequences.** PM edits that touch locked content get a 409 with the decision codes; changes go through a
conflict resolution. Lock comparison is exact JSON (lists can be extended but locked items not edited).

## ADR-7 — Built-in tracker and Gitea for a self-contained demo
**Decision.** Tickets live in our own `tickets` table behind a `TrackerAdapter` (`RES-n` keys, links, comments);
PRs go to a Gitea container; email goes to MailHog. The web app's Tickets board simulates an external tracker
(dragging a card triggers the same ownership flows a Jira webhook would).
**Why.** The whole loop — PR opened, reviewed, merged, validated — must be demonstrable offline with no external
accounts. The adapters mirror the Jira/GitHub surface so swapping is adapter work, not a redesign.
**Consequences.** No real webhooks: the scheduler polls Gitea for merges; the tracker has no workflow rules.

## ADR-8 — fastembed local embeddings
**Decision.** `BAAI/bge-small-en-v1.5` (384-d) via fastembed, baked into the backend image; hybrid ranking
0.6 cosine + 0.4 `ts_rank`, filtered by effective dates.
**Why.** No second API dependency or key, deterministic, fast on CPU, good enough for short operational
documents and case similarity; full text covers exact codes like `BR-COMP-007`.
**Consequences.** Retrieval quality is below large embedding models; the redundancy and duplicate thresholds
(cosine 0.85) are tuned for this model and need revisiting if it changes.

## ADR-9 — Server-sent events for live progress
**Decision.** One SSE stream per case (`GET /cases/{id}/events?token=`) fed by `pg_notify`; the web app's
`useCaseEvents` invalidates the matching TanStack Query caches per event type and shows a live activity feed.
**Why.** Progress is one-directional; SSE works through nginx with buffering off, reconnects natively and needs no
extra infrastructure. User actions stay plain REST.
**Consequences.** Notifications outside the open case page are polled (20 s) rather than pushed.
