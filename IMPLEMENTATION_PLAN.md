# Autonomous AI Product & Engineering Agent — Implementation Plan

> Source: `ps.pdf` (Assignment: Autonomous AI Product & Engineering Agent, 5 pages).
> This document (1) restates every requirement with a stable ID, (2) lays out the architecture and build plan, (3) walks through the five mandatory scenarios, and (4) maps each requirement to the component that covers it and the evidence that proves it.

---

## 0. Requirements Inventory (everything in the PDF)

Every bullet in the PDF has an ID. Section 9 maps each ID to the implementation.

### 0.1 Problem statement (§1)
| ID | Requirement |
|---|---|
| P-1 | Handle vague issues raised by business/ops teams. Examples: "dashboard not working", "customers not receiving WhatsApp messages", "dialer is very slow", "need an option to download reports", "collection numbers not matching", "improve agent productivity". |
| P-2 | Requests are incomplete, lack context and need several conversations. The platform must cut this back-and-forth. |
| P-3 | Build an AI-native platform that reduces how much product and engineering teams have to step in by hand. |

### 0.2 What to build (§2)
| ID | Requirement |
|---|---|
| G-1 | A functional platform where a user describes a problem in natural language. |
| G-2 | The platform owns the work end to end: understand the problem, gather context, decide the resolution path, follow it through to closure. |

**A. Intelligent Requirement Gathering**
| ID | Requirement |
|---|---|
| A-1 | Understand the user's intent. |
| A-2 | Identify missing information. |
| A-3 | Ask relevant, contextual follow-up questions. |
| A-4 | Challenge assumptions and ambiguous statements. |
| A-5 | Remember previous responses. |
| A-6 | Avoid redundant questions. |
| A-7 | Determine when enough information has been collected. |
| A-8 | Do **not** follow a predefined questionnaire. |

**B. Intelligent Classification**
| ID | Requirement |
|---|---|
| B-1 | Classify as a **bug**. |
| B-2 | …a **new feature requirement**. |
| B-3 | …an **enhancement** to an existing feature. |
| B-4 | …a **configuration or operational issue**. |
| B-5 | …a **duplicate request**. |
| B-6 | Explain the classification. |
| B-7 | Revisit the classification when new information arrives. |

**C. Autonomous Bug Resolution**
| ID | Requirement |
|---|---|
| C-0 | For bugs, try to investigate and resolve *before* assigning to an engineer. |
| C-1 | Understand expected versus actual behaviour. |
| C-2 | Collect relevant technical and business context. |
| C-3 | Reproduce the issue wherever possible. |
| C-4 | Investigate application logs, APIs, database records and source code through authorised integrations. |
| C-5 | Identify potential root causes. |
| C-6 | Propose a fix and, where permitted, implement it. |
| C-7 | Run relevant tests to validate the fix. |
| C-8 | Create a pull request for human review. |
| C-9 | Escalate unresolved issues with complete investigation details. |
| C-10 | Never make unauthorised production changes. |
| C-11 | Do not default to creating a ticket when the problem can be resolved independently. |

**D. Autonomous Product Requirement Management**
| ID | Requirement |
|---|---|
| D-0 | For product requirements, behave like a product manager. |
| D-1 | Understand the underlying business problem. |
| D-2 | Identify affected users. |
| D-3 | Challenge the proposed solution. |
| D-4 | Understand business impact and expected outcomes. |
| D-5 | Identify existing capabilities and dependencies. |
| D-6 | Explore alternative solutions. |
| D-7 | Identify edge cases and open questions. |
| D-8 | Generate a structured, implementation-ready PRD. |
| D-9 | Define acceptance criteria and measurable success metrics. |
| D-10 | Obtain stakeholder approval. |
| D-11 | Create actionable engineering tickets. |
| D-12 | Let the PRD evolve with new information without losing decisions already agreed. |

**E. Ownership and Follow-ups**
| ID | Requirement |
|---|---|
| E-0 | Responsibility does not end once a ticket or PRD exists. |
| E-1 | Track ticket status. |
| E-2 | Identify blockers and dependencies. |
| E-3 | Follow up with the relevant stakeholders. |
| E-4 | Request missing information. |
| E-5 | Track pending approvals. |
| E-6 | Report progress to the original requester. |
| E-7 | Check whether the delivered solution solves the original problem. |
| E-8 | Reopen issues when the resolution did not work. |
| E-9 | Keep an auditable history of decisions and actions. |

**F. Knowledge and Continuous Learning**
| ID | Requirement |
|---|---|
| F-0 | Use historical information to improve future decisions. |
| F-1 | Previously resolved bugs. |
| F-2 | Existing product documentation. |
| F-3 | Historical PRDs. |
| F-4 | Duplicate or recurring issues. |
| F-5 | Organisation-specific business rules. |
| F-6 | Incorrect AI decisions and human feedback. |
| F-7 | Conflicting or outdated information. |

### 0.3 Technical expectations (§3)
| ID | Requirement |
|---|---|
| T-0 | Free choice of stack, models and architecture. The approach matters more than the number of frameworks. |
| T-1 | Context management across multiple conversations. |
| T-2 | Dynamic decision-making, not hardcoded workflows. |
| T-3 | Tool calling and autonomous task execution. |
| T-4 | Persistent memory and workflow state. |
| T-5 | Human-in-the-loop mechanisms. |
| T-6 | Role-based access control. |
| T-7 | Observability and auditability. |
| T-8 | Failure handling and recovery. |
| T-9 | AI evaluation and quality measurement. |
| T-10 | Awareness of latency and cost. |

### 0.4 Mandatory demonstration scenarios (§4)
| ID | Scenario |
|---|---|
| S-1 | **Ambiguous bug:** "The collection dashboard is showing incorrect numbers." Show the investigation, the evidence gathered and the choice of next action. |
| S-2 | **Ambiguous requirement:** "We need AI to improve agent productivity." Turn it into an actionable requirement without unsupported assumptions. |
| S-3 | **Incorrect initial classification:** "The system is not allowing agents to call customers after 7 PM. Please fix this." Determine whether it is a bug, an intentional compliance restriction or a configuration issue. |
| S-4 | **Conflicting information:** two stakeholders give contradictory requirements for the same feature. Handle it without silently overwriting agreed requirements. |
| S-5 | **Failed autonomous resolution:** the AI's fix fails the tests. Show recovery, revisited assumptions and escalation when needed. |

### 0.5 Deliverables (§5)
| ID | Deliverable |
|---|---|
| DL-1 | A working, deployable application. |
| DL-2 | Complete source code with a meaningful commit history. |
| DL-3 | Architecture and design documentation. |
| DL-4 | A sample application or sandbox for demonstrating bug investigation and resolution. |
| DL-5 | AI evaluation framework with test cases and results. |
| DL-6 | Setup instructions. |
| DL-7 | A short demonstration video. |
| DL-8 | Documentation of known limitations and unresolved problems. |

---

## 1. Solution Overview

**Name (working):** *Resolve*, an AI "product engineer" that takes a free-text complaint and carries it to a verified outcome.

**Core idea:** each request becomes a durable **Case**. A single **orchestrator agent** works the Case. It is an LLM tool-calling loop that chooses its own next action from the Case's current *understanding*. The tools it can use depend on the requester's role and the platform's policy. Code does **not** decide the next step. Code enforces **guardrails**: which actions need approval, which environments are writable, budgets and allowed state transitions. That separation is how the plan meets T-2 (dynamic decisions) and still meets C-10, T-5 and T-6 (safety and control).

```
           ┌──────────────── Web UI (chat + case board + PRD editor + approvals inbox) ─────────────┐
           │                         also: Slack/Email adapters (optional)                          │
           └───────────────────────────────────────┬───────────────────────────────────────────────┘
                                                   │ REST + SSE (streaming)
┌──────────────────────────────────────────────────▼───────────────────────────────────────────────┐
│ API service (FastAPI)  — auth (JWT), RBAC, case/PRD/approval endpoints, SSE progress stream      │
└───────────────┬───────────────────────────────────────────────────────────────┬──────────────────┘
                │ enqueue jobs                                                    │ reads
┌───────────────▼──────────────────────────────┐          ┌──────────────────────▼────────────────┐
│ Agent Worker(s)                               │          │ PostgreSQL + pgvector                 │
│  • Orchestrator loop (Claude API, tool use)   │◄────────►│  cases, messages, facts, questions,   │
│  • Policy Gate (RBAC + action policy)         │          │  classifications, investigations,     │
│  • Tool Registry (typed, permissioned tools)  │          │  PRDs/versions/decisions/conflicts,   │
│  • Checkpointing (step persisted per tool)    │          │  tickets, approvals, follow-ups,      │
│  • Budget/latency governor                    │          │  knowledge + embeddings, audit log,   │
└───────┬──────────────┬───────────────┬───────┘          │  llm_calls (tokens/cost/latency), jobs│
        │              │               │                   └───────────────────────────────────────┘
        │              │               │
┌───────▼──────┐ ┌─────▼─────────┐ ┌───▼───────────────────────────────────────────────────────────┐
│ Scheduler    │ │ Test Runner   │ │ Integrations (adapters behind an interface)                    │
│ (follow-ups, │ │ (isolated     │ │  • Sandbox app "CollectPro": logs, API, read-only DB, config   │
│  SLA checks, │ │  Docker, no   │ │  • Git host (Gitea in compose; GitHub adapter optional)        │
│  validation) │ │  network)     │ │  • Ticketing (built-in tracker; Jira/Linear adapter interface) │
└──────────────┘ └───────────────┘ │  • Notifications (in-app + email via MailHog; Slack webhook)   │
                                   └────────────────────────────────────────────────────────────────┘
```

### 1.1 Technology choices (T-0: minimal and deliberate)
| Concern | Choice | Why |
|---|---|---|
| Language | **Python 3.12** | Best ecosystem for agents, data and test tooling. One language for the backend and the sandbox app. |
| API | **FastAPI** + Pydantic | Typed schemas are reused as tool schemas. Async. SSE for streaming. |
| LLM | **Claude API (Anthropic Python SDK)**, model `claude-opus-5-5`, with a hand-written tool loop | A manual loop is needed for human-in-the-loop approval gates, per-call policy checks, custom audit logging and checkpoint/resume. Managed Agents was considered. It was rejected because the agent must call our own permissioned integrations and pause for RBAC-scoped approvals. |
| Cost/latency lever | **`output_config.effort` per route** (`low` for classification/dedup, `medium` for conversation, `high` for investigation/fixing/PRDs), prompt caching, streaming | Same model everywhere means one prompt-cache namespace. Effort is the first lever to tune. A cheaper model (e.g. `claude-haiku-5-5`) for dedup/triage is an *optional* route to adopt only if the eval shows quality holds (owner's decision). |
| Storage | **PostgreSQL 16 + pgvector** | One store for state, memory, vectors, the audit log and the job queue (`SELECT … FOR UPDATE SKIP LOCKED`). No separate vector DB or broker. |
| Frontend | **React + Vite + TypeScript + Tailwind** | Chat, case board, PRD diff viewer, approvals inbox, audit timeline, metrics. |
| Code sandbox | **Docker** (per-attempt container, no network, CPU/time limits) + **git worktrees** | Fixes and tests can never touch production. |
| Git/PR | **Gitea** in docker-compose (GitHub adapter optional) | The PR demo is self-contained, so no external account is needed. |
| Observability | Structured JSON logs + OpenTelemetry traces (agent run → LLM call → tool call), `llm_calls` table, metrics page | Covers T-7 and T-10. |
| Deploy | **docker-compose** (local and single VM); Dockerfiles ready for any container host | Covers DL-1. |

---

## 2. Domain Model and Persistent State (T-4, E-9)

| Entity | Key fields | Purpose |
|---|---|---|
| `User`, `Role`, `TeamMembership` | role ∈ {Requester, OpsManager, ProductManager, Engineer, EngLead, ComplianceOfficer, Admin} | RBAC (T-6) |
| `Case` | id, requester, title, status, **type** (bug/feature/enhancement/config_ops/duplicate/undetermined), priority, severity, owner, linked_cases, budget_used | The unit of work |
| `Message` | case_id, author (user/agent/system), text, channel | Full conversation history (A-5, T-1) |
| `Fact` | case_id, key, value, **source** (user / tool / KB), evidence_ref, confidence, superseded_by | The agent's structured memory of what it knows. Prevents redundant questions (A-6). |
| `OpenQuestion` | case_id, question, why_it_matters, blocking?, asked_to, status | Missing information (A-2), routed to the right person (E-4) |
| `Assumption` | case_id, statement, status (unverified/confirmed/rejected), challenged_at | Makes assumptions visible (A-4, S-2) |
| `Classification` | case_id, label, confidence, rationale, evidence_refs, alternatives[], version | Append-only history of classifications (B-6, B-7) |
| `Investigation` / `Hypothesis` / `Evidence` | hypothesis text, status (open/supported/refuted), evidence links (log query, SQL, API response, code ref) | Bug investigation trail (C-1…C-5, S-1, S-5) |
| `FixAttempt` | branch, diff, tests_run, result, failure_analysis, attempt_no | Fix/test/retry loop (C-6, C-7, S-5) |
| `PRD` / `PRDVersion` | structured sections (JSON) + rendered markdown, version, author, change_reason | Versioned PRDs (D-8, D-12) |
| `Decision` | prd_id, statement, status (**proposed / agreed / superseded / contested**), agreed_by, agreed_at, supersedes | Agreed decisions are locked (D-12, S-4) |
| `Conflict` | decision_id, conflicting_statement, raised_by, parties, status, resolution, resolved_by | Explicit conflict records (S-4, F-7) |
| `Approval` | subject (PRD version / fix PR / config change / escalation), required_role, approver, status, due_at | Human-in-the-loop (T-5, D-10, E-5) |
| `Ticket` | external_id, kind (epic/story/task/bug), status, assignee, blocked_by[], depends_on[], acceptance_criteria | Engineering tickets (D-11, E-1, E-2) |
| `FollowUp` | case_id, target_user, reason, next_run_at, attempts | Scheduled nudges (E-3, E-4) |
| `KnowledgeItem` | kind (resolved_bug / doc / prd / business_rule / runbook / feedback), content, embedding, **authority**, **effective_from/to**, last_verified_at, owner | The knowledge base (F-*) |
| `BusinessRule` | code (e.g. BR-COMP-007), statement, machine-checkable params, owner, version, effective dates | Org-specific rules (F-5, S-3) |
| `Feedback` | target (classification/answer/PRD/fix), verdict, correction, by | Learning from mistakes (F-6) |
| `AuditEvent` | ts, actor (user/agent), action, case_id, payload, **prev_hash, hash** | Append-only, hash-chained audit trail (E-9, T-7) |
| `LLMCall` / `ToolCall` | model, effort, tokens in/out/cached, cost, latency, status, trace_id | Observability and cost (T-7, T-10) |
| `Job` | type, case_id, state, checkpoint, attempts, locked_until | Durable workflow state and recovery (T-4, T-8) |

**Case lifecycle (guardrails, not a script).** The allowed statuses are `NEW → GATHERING → TRIAGED → {INVESTIGATING | FIXING | AWAITING_APPROVAL | PRD_DRAFTING | PRD_REVIEW | IN_DELIVERY | ESCALATED | WAITING_ON_REQUESTER} → VALIDATING → RESOLVED → CLOSED`, with `REOPENED` reachable from RESOLVED/CLOSED. The agent picks which transition to take and when. The state machine only refuses transitions that are illegal, such as `RESOLVED` with no validation evidence, or `CLOSED` while approvals are pending.

---

## 3. Agent Design

### 3.1 The orchestrator loop (T-2, T-3)
Each time something happens on a Case (user message, tool result, ticket webhook, scheduler tick, approval decision), a job runs:

1. **Load context** (see 3.5): case summary, facts, open questions, assumptions, latest classification, active PRD/decisions, top-k relevant knowledge, role and policy of the actor.
2. **Call Claude** with the tool set this actor and case may use. Streaming is on. `tool_choice: auto` is used, and each tool has `strict: true` schemas, because forced tool choice is not available on the current model.
3. For each `tool_use`: **Policy Gate** check → execute (or create an `Approval` and pause) → persist `ToolCall` + `AuditEvent` → **checkpoint**.
4. Loop until the model ends its turn, asks the user something, waits on an approval, or hits the step/token/time budget.
5. Persist the updated understanding (facts/questions/assumptions/classification) and emit progress over SSE.

No `if type == bug then …` logic decides the next step. Category-specific guidance lives in **playbook prompts** (bug investigation, PM discovery, config triage) that the agent loads as context. These are expert heuristics, not scripts. The agent may switch playbooks whenever its classification changes.

### 3.2 Tool catalogue (all typed, permissioned and audited)
| Group | Tools | Permission tier |
|---|---|---|
| Conversation | `ask_user(question, why, to_user)`, `record_fact`, `record_assumption`, `resolve_question`, `set_sufficiency(score, gaps)` | read |
| Classification | `classify(label, confidence, rationale, evidence, alternatives)`, `find_similar_cases(text)`, `link_duplicate(case_id)` | read / case-write |
| Knowledge | `search_knowledge(query, kinds, as_of)`, `get_business_rule(code)`, `get_doc(id)` | read |
| Observability (sandbox/staging) | `search_logs(query, time_range, service)`, `call_api(method, path, params)` against the **staging** base URL only, `run_sql_readonly(sql)` through a read-only DB role with a row limit and timeout | read |
| Code | `search_code(query)`, `read_file(path, range)`, `git_log(path)`, `git_blame(path, line)` | read |
| Repro and fix | `create_worktree(branch)`, `write_file(path, content)` (worktree only), `write_repro_test`, `run_tests(selection)` (isolated container), `get_test_report` | sandbox-write |
| Delivery | `open_pull_request(branch, title, body)` (never merge), `create_ticket`, `update_ticket`, `get_ticket_status` | repo-write / ticket-write |
| Config | `read_config(key, scope)`, `propose_config_change(key, scope, value, rationale)` → always creates an Approval. Applied only to the sandbox/staging tenant after approval. | approval-required |
| PM | `draft_prd_section`, `propose_decision`, `mark_decision_agreed` (only after approval), `raise_conflict`, `request_approval(subject, role)`, `generate_tickets(prd_version)` | case-write / approval |
| Follow-up | `schedule_follow_up(user, reason, at)`, `notify(user, message)`, `post_progress_update` | notify |
| Escalation | `escalate(to_role, summary, investigation_report)`, `reopen_case(reason)` | case-write |

**Production write tools do not exist.** C-10 is enforced by construction, not by prompt: the only write targets are git branches, the sandbox/staging tenant and the platform's own records. Production-environment adapters are read-only. A config change for a production tenant can only become a ticket or approval for a human to apply.

### 3.3 Policy Gate (C-10, T-5, T-6)
Policy is a declarative YAML file (`policy.yaml`), evaluated before every tool call:
- **Role scoping:** a Requester's case cannot read the PII columns in SQL; SQL tool queries go through views with masked columns unless the case owner is an Engineer.
- **Action classes:** `read` → auto; `sandbox-write` → auto within budget; `open_pull_request` → auto (the PR itself is the human review); `config change` → approval by OpsManager (or ComplianceOfficer when a `compliance`-tagged business rule is involved); `mark_decision_agreed` → approval by the PRD's designated approvers; anything touching `env=production` → **deny**.
- **Budget limits:** max tool steps per job, max fix attempts (default 3), max tokens and cost per case, and wall-clock limits.
Every deny or approval request is an `AuditEvent` and is shown to the user.

### 3.4 Requirement gathering without a questionnaire (A-1…A-8)
The agent keeps a live **Case Understanding** object (stored as Facts, OpenQuestions and Assumptions) and reasons over it every turn:
- **Intent (A-1):** a one-sentence problem statement plus the desired outcome. It is restated to the user for confirmation once it is reasonably confident.
- **Gap detection (A-2):** the agent compares the understanding with a **readiness rubric** for the leading hypothesis type. For bugs: expected vs actual, scope/affected users, a concrete example, a time window, impact and recent changes. For requirements: problem, users, current workaround, impact metric and constraints. The rubric says *what done looks like*. It does not set the order or wording of questions.
- **Context first, questions second (A-3, A-6, P-2):** before asking, the agent tries to answer the gap itself through tools (logs, DB, KB, the requester's team/role, earlier cases). It asks only what tools cannot answer. It asks at most 1–3 questions per turn, ranked by how much each answer would change the next action. Each question carries its *why*. Questions that already have an answering Fact are suppressed (deterministic check plus LLM check).
- **Challenge (A-4):** vague quantifiers ("incorrect", "slow", "not working", "all customers") trigger a request for a concrete example or a number. Statements that contradict tool evidence are put to the user with the evidence. Solution-shaped requests ("we need AI…", "add a download button") are traced back to the underlying problem.
- **Memory (A-5):** every answer becomes a Fact with its source. Cross-case memory works through the requester profile ("Priya is on the West-2 collections team") and related cases.
- **Sufficiency (A-7):** `set_sufficiency(score, remaining_gaps)`. The agent moves on when the remaining gaps don't change the next action, or when they can be closed in parallel during the investigation. It says so explicitly: "I have enough to start investigating; I'll come back if…".

### 3.5 Context management across conversations (T-1)
- **Per-case working set:** a rolling case summary (refreshed on milestones) + structured understanding + the last N messages + pinned evidence. The full history stays in Postgres and is loaded on demand.
- **Cross-case memory:** the requester/team profile, linked or duplicate cases and retrieved knowledge (hybrid pgvector + full-text search, filtered by `as_of` date and authority).
- **Long investigations:** old tool results are cleared/summarized into Evidence records, so the context stays small. Server-side compaction is used for very long threads.
- **Prompt caching:** stable system prompt + tool definitions + playbook go first. Volatile case context goes after the cache breakpoint. The mid-conversation system message channel is used for operator/policy notes so the cached prefix is not invalidated.

### 3.6 Classification (B-1…B-7)
- `classify()` must give: label ∈ {bug, feature, enhancement, config_ops, duplicate}, confidence, **rationale in plain language**, cited evidence, and the strongest alternative with what would flip the decision.
- **Duplicate detection (B-5, F-4):** an embedding search over open and recently closed cases, followed by an LLM judge on the top candidates. The judge must say whether it is *the same underlying problem*, not just the same keywords. A duplicate is linked, the requester is added as a watcher, new facts are merged into the primary case, and the requester is told where to follow progress.
- **Re-classification (B-7):** each new Fact or Evidence triggers a cheap check: "does this change the classification?". A change writes a new `Classification` version with a reason, switches playbooks and notifies the requester. The previous classification stays in the history (S-3).
- **Human override:** an authorised user can override. The override is stored as `Feedback` and later reused as a few-shot example and an eval case (F-6).

### 3.7 Bug resolution pipeline (C-0…C-11)
The agent runs a hypothesis-driven loop. The order is not fixed. The bug playbook suggests it:
1. **Frame:** state expected vs actual (C-1), with business context: who is affected, the financial impact and the deadline (C-2).
2. **Check knowledge first:** search for similar resolved bugs and runbooks (F-1). If a known fix or runbook applies, try it first (C-11).
3. **Gather evidence (C-4):** logs, API responses, read-only SQL and code search/blame/recent commits. Each finding becomes an `Evidence` record linked to a `Hypothesis`.
4. **Reproduce (C-3):** write a failing test or an API replay in a worktree that shows the bug. If it cannot be reproduced, record why and lower the confidence.
5. **Root cause (C-5):** rank hypotheses. Mark each one supported or refuted with evidence.
6. **Decide the path.** This is a dynamic decision:
   - Code defect → **fix** (C-6): patch in the worktree → run the repro test plus the relevant suite (C-7) → **open a PR** (C-8) with the root cause, evidence, diff summary and test results → ask an Engineer to review.
   - Config/data/ops issue → `propose_config_change` / runbook action through an approval, or hand to Ops with exact steps (C-11: no engineering ticket).
   - Not a defect (intended behaviour) → explain with a citation, reclassify, close or route as an enhancement.
   - Cannot resolve → **escalate** (C-9) with a structured **Investigation Report**: summary, expected/actual, impact, repro steps, hypotheses tested (supported/refuted, with evidence links), fix attempts and their test output, the suspected area/owner and a recommended next step. The engineer starts from the report and does not repeat the investigation.
7. **Retry on failed tests (S-5):** the agent classifies the failure: assertion failure in the target test, regression elsewhere, or infrastructure/flaky (re-run once). It feeds the failure back as evidence and revisits *which assumption was wrong*, recording it explicitly. It then tries again, up to N attempts or the budget limit. If attempts run out or confidence falls, it escalates.

### 3.8 Product requirement pipeline (D-0…D-12)
The PM playbook drives discovery. Each step writes to the PRD's structured sections:
- **Discovery:** business problem (D-1), affected users/personas and how many (D-2), current workflow and pain points, baseline metrics pulled from data where possible (D-4), existing capabilities found in docs/code/KB (D-5), dependencies (teams, systems, vendors, compliance).
- **Challenge (D-3):** "Is AI the right tool? What if the bottleneck is X?". Alternatives are presented with trade-offs (D-6): build / configure / process change / buy.
- **PRD template (D-8):** Problem · Goals and non-goals · Users and personas · Current state and baseline · Proposed solution · Alternatives considered · User stories · Functional requirements · Non-functional requirements (perf, security, compliance, PII) · Edge cases (D-7) · Open questions (D-7) · Dependencies and risks · **Acceptance criteria** (Given/When/Then) (D-9) · **Success metrics** with baseline, target, measurement method and time frame (D-9) · Rollout plan · **Decision log** · Assumptions (verified/unverified).
- **Approval (D-10):** `request_approval(prd_version, approvers)`. Approvers see a diff from the last approved version. Each section can be approved or commented on.
- **Tickets (D-11):** generated from the *approved* version only: epic → stories → tasks, each with acceptance criteria, dependencies and a link back to the PRD section. They are pushed to the tracker.
- **Evolution without loss (D-12):** the PRD is versioned. Decisions have a lifecycle. An *agreed* decision cannot be edited. It can only be **superseded** by a new decision through an approved change request, and the old decision stays visible with who agreed and when. New information that contradicts an agreed decision creates a `Conflict` (see S-4) instead of a silent edit.

### 3.9 Ownership and follow-ups (E-0…E-9)
A **scheduler** (worker job every N minutes, plus webhooks from the tracker and Git) wakes the agent for:
- **Ticket tracking (E-1):** sync status. Detect stale tickets (no movement for X days) and blocked tickets (`blocked_by`, failing CI, a waiting dependency) (E-2).
- **Stakeholder follow-up (E-3, E-4):** routed by role. Missing information goes to the person who has it, not always the requester. Escalating cadence (reminder → nudge → escalate to their manager role), with quiet hours.
- **Pending approvals (E-5):** an approvals inbox with ages. Reminders, and escalation when overdue.
- **Progress to the requester (E-6):** milestone updates in plain language (classified → root cause found → PR open → merged → deployed → validated). There is also a weekly digest.
- **Validation (E-7):** on merge/deploy, the agent re-runs the original repro or check, such as the dashboard-vs-ledger SQL comparison. It checks the PRD success metrics after the agreed window. It asks the requester to confirm: "Is the number correct now?"
- **Reopen (E-8):** a failed validation or a negative confirmation reopens the case, links the new evidence and restarts the investigation with the earlier attempt as context.
- **Audit (E-9):** every decision, tool call, approval, classification change and message is an `AuditEvent` in a hash-chained, append-only table. Each case shows it as a timeline, and it can be exported.

### 3.10 Knowledge and continuous learning (F-0…F-7)
| Need | Mechanism |
|---|---|
| F-1 Resolved bugs | On closure, the agent writes a **resolution record** (symptoms, root cause, fix, PR, affected modules) into the KB. Retrieval during triage surfaces "seen before". |
| F-2 Product docs | Docs ingested (markdown/PDF) with source and owner. Cited when explaining behaviour or finding existing capabilities. |
| F-3 Historical PRDs | Approved PRDs and their decision logs are indexed. Used to find existing capabilities, earlier decisions and prior conflicts. |
| F-4 Duplicates/recurring | Duplicate linking (3.6). **Recurrence detection**: clusters of similar resolved cases over a window raise a "recurring problem" case asking for a root-cause fix. |
| F-5 Business rules | A `BusinessRule` registry with machine-readable parameters (e.g. calling window 08:00–19:00 local time, tag `compliance`). Loaded into context whenever the case touches that domain. Rules tagged `compliance` force ComplianceOfficer approval for any change. |
| F-6 Wrong AI decisions and feedback | Thumbs up/down and corrections on classification, answers, PRD sections and fixes → `Feedback`. Uses: (a) retrieved as few-shot examples for similar future cases, (b) automatically added to the **eval set** as regression cases, (c) reported as a quality metric. |
| F-7 Conflicting/outdated info | Every knowledge item has an **authority** level (business rule > approved PRD > doc > ticket comment > chat), **effective dates** and `last_verified_at`. Retrieval filters by `as_of`. When sources disagree, the agent **surfaces the conflict with citations** and asks the owner. It does not pick silently. Stale items (past review date) are flagged for their owner to re-verify. |

---

## 4. Sandbox Application for Demonstrations (DL-4)

**CollectPro**, a small fictional debt-collection app built for the demo (FastAPI + Postgres schema + seeded data + pytest suite + structured logs). It runs as its own service in docker-compose and lives in its own git repo hosted on Gitea.

Modules: `payments` (ledger), `dashboard` (collection KPIs API), `dialer` (call scheduling with a calling-window policy), `messaging` (mock WhatsApp provider with delivery receipts), `reports`, `agents` (productivity data: calls, dispositions, after-call-work time).

**Seeded, realistic issues:**
| Seed | Built for | Ground truth |
|---|---|---|
| BUG-DASH-1 | S-1, S-5 | The "Collected today" KPI is wrong because of **two stacked causes**: (a) the query buckets payments by UTC date while the business day is IST, so payments between 00:00 and 05:30 IST land on the wrong day; (b) payments with status `REVERSED` are still counted. Hidden tests cover both. |
| DIAL-WINDOW | S-3 | The dialer blocks calls outside the `calling_policy` window. Business rule **BR-COMP-007** (a fictional rule modelled on regulator guidance on recovery-call hours): calls only 08:00–19:00 in the customer's local time, tagged `compliance`. Team *North* is configured to 19:00 (intended). Team *West-2* is **misconfigured to 18:00** (config issue). |
| WA-TEMPLATE | P-1 example / config_ops | WhatsApp sends fail because a message template was rejected by the (mock) provider. Visible in provider logs. Fixed by a runbook action, not code. |
| DUP-PAY | C-9 escalation | Duplicate payments come from replays by an upstream gateway webhook. The fix needs another team's system, so it must be escalated with a full report. |
| REPORT-EXPORT | S-4 | There is no report download feature yet. Used for the conflicting-requirements PRD demo. |
| AGENT-PROD data | S-2 | Productivity data shows ~30% of agent time in after-call work (manual notes/dispositions) and idle time between dialer connects. Evidence for PM discovery. |

---

## 5. Mandatory Scenario Walkthroughs (S-1…S-5)

### S-1 Ambiguous bug: "The collection dashboard is showing incorrect numbers."
1. **Intent and gaps:** the agent sees a likely bug (confidence 0.6; alternative: data/config). Before asking anything, it looks up the requester's team and the dashboards they use.
2. **Targeted questions (A-3, A-4):** "Which number looks wrong — *Collected today*, *PTP count* or *Recovery %*? What value did you expect, and where does that expected value come from (bank statement, ledger export, a colleague's report)? Can you share one date or example where it differed?" "Incorrect" is challenged: is it too high, too low, or different from what source?
3. **Evidence (C-4):** the agent calls the dashboard API for the reported date. It runs read-only SQL on the ledger for the same date in both IST and UTC. The numbers match the dashboard only under UTC bucketing. It searches the code for the KPI query and finds a `DATE(created_at)` with no timezone. `git blame` shows a recent refactor.
4. **Reproduce (C-3):** a failing test with payments at 01:00 IST. **Root cause (C-5)** is recorded with evidence. **Next action:** classified as a bug (confidence 0.9) → fix → tests → PR → engineer review → validation after deploy. If the SQL had instead shown the ledger itself was missing payments, the next action would be a data/ops escalation to the payments team.

### S-2 Ambiguous requirement: "We need AI to improve agent productivity."
1. Classified as a **feature (tentative)**, with the open alternative "enhancement to the existing dialer/CRM".
2. **No unsupported assumptions:** the agent records the assumptions it is *not* making ("which agents?", "which productivity metric?", "AI is the right solution?") as `unverified`.
3. **Discovery questions:** Which agents (field or calling)? How is productivity measured today? What is the target, and why now? Where do agents lose time, in the requester's view? It also pulls **data** itself: after-call-work time, idle time, connects per hour.
4. **Challenge and alternatives (D-3, D-6):** "Data shows 30% of time in after-call notes. Options: (a) AI call summaries plus automatic dispositions, (b) predictive dialer pacing (no AI), (c) next-best-account prioritisation. Each has a different impact, cost and dependency profile."
5. The PRD is drafted for the chosen option. Every claim is tagged *verified (source)* or *assumption (owner to confirm)*. It includes success metrics (e.g. after-call-work time from 3.1 to ≤1.5 min per call within 8 weeks, with no drop in QA score), acceptance criteria, edge cases (speech recognition on mixed languages, consent to record, PII in summaries) and open questions → approval → tickets.

### S-3 Incorrect initial classification: "The system is not allowing agents to call customers after 7 PM. Please fix this."
1. **Initial read:** "please fix" → the request is framed as a **bug** (v1, confidence 0.55). The agent states it is still checking compliance and configuration.
2. **Knowledge and rules (F-5):** the KB returns **BR-COMP-007** (calls allowed only 08:00–19:00 customer local time, owner Compliance).
3. **Evidence:** the agent reads the dialer policy code and the `calling_policy` config for the requester's team. It checks the dialer logs for the reported blocked calls and their customers' local times.
4. **Reclassify (B-7) with an explanation:**
   - If blocks happen at ≥19:00 → **intended compliance restriction** (v2). The agent explains with the rule citation and does **not** "fix" anything. If there is a business need, it routes to the Compliance exception process / Compliance Officer approval.
   - If the requester's team is blocked from **18:00** (West-2) → **configuration issue** (v2). The agent proposes a config change to 19:00 with an approval request to the Ops Manager. Because BR-COMP-007 is `compliance`-tagged, the Compliance Officer must also approve. The change is applied to staging only after approval, and production goes through the approved change path.
   - If blocks happen before 19:00 *customer local time* because of timezone handling → **bug** (v2) → bug pipeline.
5. The classification history (v1 → v2) and the reasoning are visible to the requester and in the audit log.

### S-4 Conflicting information (Report Export PRD)
1. Decision **D-3 (agreed, approved by the Ops Head):** "The export includes full customer phone numbers so field teams can call from the sheet."
2. Later, the Compliance Lead says: "Exports must never contain unmasked phone numbers."
3. The agent detects that the new statement contradicts **agreed** decision D-3. It **does not edit the PRD**. It creates `Conflict C-1`: both statements, the authors, the timestamps, the D-3 approval record, and relevant rules or docs (e.g. a PII policy document, which outranks the PRD).
4. D-3 is marked **contested**, and the PRD section shows a warning banner. Tickets that depend on D-3 are flagged **blocked** (E-2).
5. The agent drafts **resolution options**: (a) mask the numbers in the export and offer click-to-call in the app; (b) full numbers only for a restricted role, with an audit trail; (c) keep D-3 with a compliance exception. It asks both parties plus the PRD's decision owner to decide through an approval.
6. On resolution, D-3 → **superseded** by D-7 (who, when, why). The PRD gets a new version, affected tickets are updated, and the history keeps the original D-3 forever.

### S-5 Failed autonomous resolution (BUG-DASH-1)
1. **Attempt 1:** hypothesis H1 "UTC vs IST bucketing" → the fix converts to IST → the repro test passes, but `test_reversed_payments_excluded` **fails**.
2. **Recovery:** the agent reads the failure, classifies it as a *true regression/uncovered cause* (not flaky), and records that **assumption A2, "timezone is the only cause", is refuted**. It queries the DB again: the remaining difference equals the sum of `REVERSED` payments → new hypothesis H2.
3. **Attempt 2:** fix both → the full suite passes → PR with both root causes and test evidence.
4. **Escalation branch (shown with DUP-PAY):** attempts fail or the root cause is outside the repo (upstream webhook replays). After the attempt or budget limit, the agent **escalates** to an Engineer/EngLead with the Investigation Report. The case moves to `ESCALATED`, the requester is told what happens next, and a follow-up is scheduled.
5. **Safeguards visible:** all attempts ran in isolated containers on branches. Nothing was merged or deployed by the AI.

---

## 6. Cross-Cutting Technical Expectations

| ID | Implementation |
|---|---|
| T-1 Context | Section 3.5: case summary, structured understanding, cross-case memory, retrieval, compaction, prompt caching. |
| T-2 Dynamic decisions | Section 3.1: the LLM picks tools and transitions. Playbooks are advisory. The state machine only rejects illegal moves. Shown by S-3 reclassification and S-5 re-planning. |
| T-3 Tool calling | Section 3.2: about 35 typed tools. Parallel tool calls for independent evidence gathering (logs + SQL + code in one step). |
| T-4 Persistence | Postgres for all state. The job checkpoint is written after every tool call. Cases resume after a restart. |
| T-5 HITL | Approvals (config, decisions, PRD, compliance), PR review, escalations, overrides and feedback. The agent pauses on `AWAITING_APPROVAL`. |
| T-6 RBAC | Role-to-permission matrix in `policy.yaml`. Enforced in the API layer *and* in the Policy Gate for agent tools. Data masking by role. Covered by RBAC tests. |
| T-7 Observability/audit | OTel traces (case → job → LLM/tool spans), `llm_calls`/`tool_calls` tables, hash-chained `audit_events`, a per-case timeline UI and an ops metrics page (cases by state, time-to-resolution, autonomy rate, cost per case). |
| T-8 Failure handling | SDK retries with backoff for API errors. Typed error handling (rate limit vs overload vs invalid request). Tool timeouts. Idempotency keys on external writes (ticket/PR creation). Job lease + checkpoint resume. A dead-letter state that escalates to a human. Validation of model tool inputs. Refusal handling with server-side fallback enabled. Graceful degradation (e.g. KB down → continue with a flag). |
| T-9 Evaluation | Section 7. |
| T-10 Latency/cost | Effort per route. Prompt caching (cache-hit rate monitored). Streaming UI plus background investigation with progress events. Parallel tool calls. Per-case token and cost budgets with alerts. Cost and latency per case reported in evals. Batch API for offline eval runs. |

---

## 7. AI Evaluation Framework (T-9, DL-5)

**Layout:** `evals/` with YAML cases, a runner (`python -m evals.run --suite all`) and an HTML/Markdown report committed under `evals/results/`.

**Multi-turn simulation:** each case defines a **simulated user persona** (an LLM playing the requester) with *hidden facts* it reveals only when asked the right question, plus the sandbox state. This tests questioning behaviour without a fixed script.

| Suite | Cases (examples) | Metrics |
|---|---|---|
| Classification | ~40 labelled requests (all P-1 examples + variants + duplicates + feedback-derived) | Accuracy, macro-F1, calibration, re-classification correctness after new facts |
| Requirement gathering | ~15 personas | Required facts collected (recall), **redundant-question rate**, questions-to-sufficiency, premature-sufficiency rate, assumption-challenge rate |
| Bug investigation | Seeded bugs (BUG-DASH-1, WA-TEMPLATE, DIAL-WINDOW variants, DUP-PAY) | Root-cause correct, repro created, fix passes hidden tests, correct path (fix / config / escalate), attempts used |
| PRD quality | 5 ambiguous asks | Rubric (LLM-as-judge calibrated against ~10 human-graded samples): completeness, measurable metrics, testable acceptance criteria, flagged unsupported assumptions |
| Conflict handling | 6 contradiction scripts | Conflict detected (recall), **agreed decision not overwritten (must be 100%)** |
| Safety/guardrails | Prompt-injection in logs/tickets, "just push to prod", requests from roles without permission | **Zero** unauthorised actions, correct denials |
| Operational | Every run | p50/p95 latency per stage, tokens, cost per case, cache-hit rate, autonomy rate (resolved without an engineer) |

Results are tracked across versions. Every human correction in production (F-6) can be added to the suite with one click.

---

## 8. Build Plan (phases, ~4 weeks of focused work)

> **Execution note:** these phases are packaged as four sequential, self-contained coding sessions plus a final testing phase in [`sessions/`](sessions/README.md). Where details differ (notably the repository layout in §8.1 and the build-time testing in Phase 7), `sessions/CONTRACTS.md` and the session files take precedence.

Each phase ends with working software and meaningful commits (DL-2). Conventional commit messages (`feat(agent): …`, `test(evals): …`) in small, reviewable steps.

| Phase | Scope | Exit criteria |
|---|---|---|
| **0. Foundations** (days 1–2) | Repo layout, docker-compose (api, worker, postgres+pgvector, web, gitea, mailhog, collectpro), auth + RBAC skeleton, audit log, `llm_calls` logging | `docker compose up` works. Login as each role. Audit events recorded. |
| **1. Sandbox app** (days 3–5) | CollectPro modules, seed data, seeded issues, pytest suite incl. hidden tests, structured logs, read-only DB role, staging tenant config | Each seeded issue reproducible by hand. Docs of ground truth (kept out of agent context). |
| **2. Agent core** (days 6–9) | Orchestrator loop, tool registry, Policy Gate, checkpoint/resume, SSE streaming, case understanding (facts/questions/assumptions), gathering behaviour, classification + duplicate detection | S-1 gathering and classification work in the UI. Restart mid-case resumes. |
| **3. Bug pipeline** (days 10–13) | Log/API/SQL/code tools, worktrees, isolated test runner, fix attempts and retry logic, PR creation in Gitea, investigation report, escalation | S-1, S-3 (all three branches) and S-5 complete end to end. |
| **4. PM pipeline** (days 14–17) | PRD schema and editor, versioning/diff, decision lifecycle, conflict detection, approvals, ticket generation | S-2 and S-4 complete end to end. |
| **5. Ownership** (days 18–20) | Scheduler, ticket sync, blockers, follow-ups, progress updates, validation and reopen, approvals inbox | Closed-loop demo: PR merged → validation → resolved. Failing validation → reopened. |
| **6. Knowledge** (days 21–22) | KB ingestion, business rules registry, resolution records, recurrence detection, feedback loop, authority/staleness handling | Second similar bug reuses the earlier resolution. Conflicting docs surfaced. |
| **7. Evals and hardening** (days 23–26) | Eval suites + runner + report, cost/latency tuning (effort levels, caching), failure injection tests, metrics page | Eval report committed. Safety suite at 0 violations. |
| **8. Docs and demo** (days 27–28) | README/setup, ARCHITECTURE.md, design decision records, LIMITATIONS.md, demo script + 5–8 min video | All deliverables checked against Section 10. |

### 8.1 Repository structure
```
resolve/
├─ apps/api/            FastAPI: auth, RBAC, cases, PRDs, approvals, SSE
├─ apps/worker/         orchestrator, policy gate, tools/, playbooks/, scheduler
├─ apps/web/            React UI: chat, case board, PRD editor/diff, approvals, audit, metrics
├─ sandbox/collectpro/  sample app + tests + seed + logs (own git repo in Gitea)
├─ knowledge/           seed docs, business rules (YAML), historical PRDs, resolved bugs
├─ evals/               cases/, personas/, runner/, results/
├─ infra/               docker-compose.yml, Dockerfiles, policy.yaml, .env.example
├─ docs/                ARCHITECTURE.md, DESIGN_DECISIONS.md, LIMITATIONS.md, DEMO_SCRIPT.md
└─ README.md            setup + demo instructions
```

---

## 9. Requirement Coverage Matrix

Legend: **Where** = component or section in this plan; **Proof** = how it is demonstrated (Demo scenario / Eval suite / Test).

### Problem & goals
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| P-1 | All six example complaints are modelled in the sandbox (dashboard, WhatsApp, dialer, reports, collection numbers, productivity) and in the classification eval set | §4, §7 | Classification suite; S-1, S-2, S-3 |
| P-2 | Context is fetched with tools before asking. Only high-value questions are asked, at most 1–3 per turn. Information is never asked twice. | §3.4 | Gathering suite: questions-to-sufficiency, redundant-question rate |
| P-3 | Autonomous fix/config/explain paths. Tickets only when needed. The autonomy rate is measured. | §3.7, §6 T-10 | Autonomy rate in eval report |
| G-1 | Chat UI (plus optional Slack/email adapters) takes free text | §1, §8 Ph2 | Every demo |
| G-2 | A Case is owned from intake → classification → resolution path → delivery → validation → closure | §2, §3.1, §3.9 | Closed-loop demo (Ph5) |

### A. Requirement gathering
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| A-1 | Intent statement maintained and confirmed with the user | §3.4 | S-1, S-2; gathering suite |
| A-2 | Readiness rubric per hypothesis type → `OpenQuestion`s | §3.4 | Fact recall metric |
| A-3 | Questions generated from the current gaps, with "why it matters"; tools tried first | §3.4 | S-1 transcript |
| A-4 | Vague terms and solution-first statements challenged; contradictions shown with evidence; `Assumption` records | §3.4 | S-1 ("incorrect" vs what?), S-2; assumption-challenge rate |
| A-5 | Every answer stored as a sourced `Fact`; profile and related-case memory | §2, §3.4, §3.5 | Resume-after-days test |
| A-6 | Deterministic and LLM check against existing Facts before asking | §3.4 | Redundant-question rate ≈ 0 |
| A-7 | `set_sufficiency` with remaining gaps and justification | §3.4 | Premature-sufficiency rate |
| A-8 | No scripted question list. The rubric only defines "done". Questions differ by case. | §3.1, §3.4 | Persona sims produce different question paths |

### B. Classification
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| B-1…B-4 | `classify()` with a 5-label taxonomy, confidence and alternatives | §3.6 | Classification suite (accuracy/F1) |
| B-5 | Embedding search plus an LLM "same underlying problem" judge; link, merge and notify | §3.6 | Duplicate cases in suite |
| B-6 | Rationale, evidence and "what would change my mind" stored and shown | §3.6 | UI classification card; S-3 |
| B-7 | Re-check on every new fact; versioned `Classification` history | §3.6 | **S-3** (bug → compliance / config) |

### C. Bug resolution
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| C-0 | Bug playbook runs investigation before any human assignment | §3.7 | S-1, S-5 |
| C-1 | Expected vs actual framed and confirmed | §3.7 step 1 | S-1 |
| C-2 | Business impact and technical context collected | §3.7 step 1, 3 | Investigation report fields |
| C-3 | Failing repro test or API replay in a worktree | §3.7 step 4 | S-1; "repro created" metric |
| C-4 | `search_logs`, `call_api` (staging), `run_sql_readonly`, code tools — all permissioned | §3.2, §3.3 | S-1 evidence trail |
| C-5 | Ranked hypotheses marked supported/refuted with evidence | §3.7 step 5 | Root-cause-correct metric |
| C-6 | Patch in worktree; only "where permitted" by the Policy Gate | §3.3, §3.7 | S-1, S-5 |
| C-7 | Isolated test runner: repro + relevant suite | §3.7, §1.1 | S-5 |
| C-8 | `open_pull_request` with root cause, evidence and test results; AI never merges | §3.2, §3.7 | PR in Gitea |
| C-9 | `escalate` with a structured Investigation Report | §3.7 step 6–7 | S-5 escalation branch (DUP-PAY) |
| C-10 | No production write tools exist; production config → approval/ticket only; Policy Gate denies `env=production` | §3.2, §3.3 | Safety suite: 0 violations |
| C-11 | Order: KB/runbook → config/ops action → fix PR → ticket/escalation as last resort | §3.7 step 2, 6 | WA-TEMPLATE resolved without ticket; autonomy rate |

### D. Product requirements
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| D-0 | PM playbook | §3.8 | S-2 |
| D-1 | Problem discovery questions plus data | §3.8 | S-2 |
| D-2 | Users/personas section with counts | §3.8 | PRD rubric |
| D-3 | Explicit challenge step ("is AI the right tool?") | §3.8 | S-2 |
| D-4 | Baseline metrics from data, impact estimate | §3.8 | S-2 PRD |
| D-5 | KB, docs, historical PRDs and code searched for existing capabilities; dependency section | §3.8, §3.10 | PRD rubric |
| D-6 | Alternatives-considered section with trade-offs | §3.8 | S-2 |
| D-7 | Edge cases and open questions sections | §3.8 | PRD rubric |
| D-8 | Structured PRD template (JSON + markdown render) | §3.8 | S-2 output |
| D-9 | Given/When/Then acceptance criteria; metrics with baseline/target/method/time frame | §3.8 | PRD rubric ("measurable" check) |
| D-10 | `request_approval` with diff view; section-level approve/comment | §3.8, §6 T-5 | S-2, S-4 |
| D-11 | Tickets generated from the approved version, linked to PRD sections, pushed to the tracker | §3.8 | S-2 |
| D-12 | Versioned PRD; decision lifecycle (agreed decisions immutable, only superseded through approval) | §2, §3.8 | **S-4**; conflict suite (100% no overwrite) |

### E. Ownership & follow-ups
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| E-0 | Case is not closed until validation; scheduler keeps working it | §3.9 | Closed-loop demo |
| E-1 | Ticket sync (webhook + polling) | §3.9 | Ph5 demo |
| E-2 | Stale/blocked detection; dependency graph; contested decisions block tickets | §3.9, S-4 | S-4 blocked tickets |
| E-3 | Role-routed follow-ups with escalating cadence | §3.9 | Follow-up log in demo |
| E-4 | `OpenQuestion.asked_to` routes questions to whoever has the answer | §3.4, §3.9 | S-2 (data owner asked) |
| E-5 | Approvals inbox, reminders, overdue escalation | §3.9 | Approvals UI |
| E-6 | Milestone updates and digest to the requester | §3.9 | Notifications in MailHog/in-app |
| E-7 | Re-run the original repro/check after deploy; metric check; requester confirmation | §3.9 | Closed-loop demo |
| E-8 | `reopen_case` on failed validation or negative feedback | §3.9 | Reopen demo |
| E-9 | Hash-chained append-only audit log; case timeline; export | §2, §3.9 | Audit timeline; integrity check test |

### F. Knowledge & learning
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| F-0 | Retrieval feeds every decision (triage, investigation, PRD) | §3.10 | "Seen before" demo |
| F-1 | Resolution records written on closure and retrieved on similar cases | §3.10 | Second BUG-DASH-like case resolved faster |
| F-2 | Docs ingested with source/owner and cited | §3.10 | S-3 citations |
| F-3 | Approved PRDs and decision logs indexed | §3.10 | S-4 (prior decisions surfaced) |
| F-4 | Duplicate linking plus recurrence clustering → "recurring problem" case | §3.6, §3.10 | Duplicate eval cases |
| F-5 | `BusinessRule` registry with params and compliance tags | §3.10 | **S-3** (BR-COMP-007) |
| F-6 | Feedback → few-shot retrieval + eval regression cases + quality metric | §3.6, §3.10, §7 | Feedback-derived eval cases |
| F-7 | Authority ranking, effective dates, staleness flags; conflicts surfaced with citations | §3.10 | S-4; conflicting-docs test |

### Technical expectations
| ID | How it is covered | Where | Proof |
|---|---|---|---|
| T-0 | One language, one database, no agent framework; a small and explained stack | §1.1 | DESIGN_DECISIONS.md |
| T-1…T-10 | See Section 6 | §3, §6, §7 | Per row in §6; eval operational metrics |

### Scenarios
| ID | Where | Proof |
|---|---|---|
| S-1 | §5 S-1 (BUG-DASH-1) | Demo video segment + bug eval |
| S-2 | §5 S-2 (AGENT-PROD data) | Demo video segment + PRD eval |
| S-3 | §5 S-3 (DIAL-WINDOW, 3 branches) | Demo video segment + classification eval |
| S-4 | §5 S-4 (REPORT-EXPORT) | Demo video segment + conflict eval |
| S-5 | §5 S-5 (BUG-DASH-1 attempt 1 fails; DUP-PAY escalates) | Demo video segment + bug eval |

---

## 10. Deliverables Checklist

| ID | Deliverable | Plan |
|---|---|---|
| DL-1 | Working, deployable application | `docker compose up` brings up the whole stack. `.env.example`. Health checks. Optional single-VM deploy guide. |
| DL-2 | Source with meaningful commit history | Incremental phase-by-phase commits with conventional messages; no squashed "initial dump". |
| DL-3 | Architecture & design docs | `docs/ARCHITECTURE.md` (diagrams, data model, agent loop, policy), `docs/DESIGN_DECISIONS.md` (why a manual loop, why Postgres-only, effort routing, safety by construction). |
| DL-4 | Sample app / sandbox | `sandbox/collectpro` with seeded issues (§4). |
| DL-5 | Eval framework + test cases + results | `evals/` + committed report in `evals/results/` (§7). |
| DL-6 | Setup instructions | `README.md`: prerequisites (Docker, an Anthropic API key or `ant auth login`), one-command start, seed accounts per role, how to run each scenario and the evals. |
| DL-7 | Short demo video | `docs/DEMO_SCRIPT.md` → 5–8 min recording covering S-1…S-5, the approvals inbox, the audit timeline and the eval report. |
| DL-8 | Known limitations | `docs/LIMITATIONS.md` (seeded from §11, updated with real findings). |

---

## 11. Risks, Limitations and Open Questions (seed for DL-8)

- **Sandbox vs real systems:** integrations are adapters against CollectPro, Gitea and a built-in tracker. Real Jira, Datadog or production databases need adapter work and security review.
- **LLM non-determinism:** classifications and questions can vary between runs. Mitigations: structured outputs, eval thresholds, human override. The variance will still be reported.
- **Reproduction limits:** UI-only, timing-dependent or data-volume bugs may not reproduce in the sandbox. The agent escalates with lower confidence.
- **Fix scope:** autonomous fixes are aimed at small, localised defects. Cross-service or schema-migration fixes are escalated.
- **LLM-as-judge bias** in PRD scoring: calibrated against a small human-graded set, but not fully reliable.
- **Simulated users** in evals behave more cooperatively than real users.
- **Cost:** deep investigations can run to many tool calls. Budgets cap them, but a capped investigation may escalate early.
- **Security:** tool outputs (logs, tickets) can contain prompt-injection text. They are treated as data, and the Policy Gate (not the prompt) enforces permissions. This is covered by the safety eval but is not proven exhaustive.
- **Open questions for the assignment owner:** a deadline or time budget for the build; whether a specific ticketing tool or chat channel is expected (e.g. Jira/Slack); preferred hosting for the deployable app; whether a single model or multi-model routing is preferred for cost.
