# Session 4 — Web UI, Metrics, Demo Tooling, Hardening and Documentation

> **Run order:** 4 of 4 (last implementation session). **Requires:** Sessions 1–3 complete (`git tag -l "session-*-done"` shows three tags). **Next:** the Testing Phase (`sessions/TESTING_PHASE.md`).
> **You start cold.** Read these in full before writing code:
> 1. This file.
> 2. `sessions/CONTRACTS.md` (frozen; binding). Especially §0, §2, §8, §11 (endpoints + SSE events), §12.
> 3. `docs/handoff/SESSION_1.md` … `SESSION_3.md` and `docs/CONTRACTS_CHANGELOG.md`.
> 4. The running API's `/api/openapi.json`. This is the source of truth for request/response shapes; generate the TS types from it.
> 5. `IMPLEMENTATION_PLAN.md` (all of it — you write the final docs).
>
> **No testing in this session** (CONTRACTS §0.3). Do not create `tests/` or `evals/` and do not run pytest, evals or scenario runs. `npm run build`, `tsc --noEmit`, lint and booting the stack are allowed.

---

## 1. Mission
Make the platform **usable and demonstrable**:
- a React web app covering every user-facing capability (chat intake, live agent progress, case understanding, classification history, investigation trail, PRD editor/diff/decisions/conflicts, approvals inbox, tickets board, notifications, audit timeline, knowledge, metrics);
- the metrics endpoint;
- demo scenario loaders for S-1…S-5;
- a hardening pass on failure handling and cost/latency;
- all written deliverables (README/setup, architecture, design decisions, limitations draft, demo script).

## 2. Requirements covered
G-1 (natural-language entry point) · T-5 HITL surfaces · T-6 RBAC-aware UI · T-7 observability (timeline, metrics, traces) · T-8 hardening · T-10 cost/latency visibility and tuning · E-6/E-9 user-visible progress and audit · DL-1 deployable app (web container) · DL-3 architecture docs · DL-6 setup · DL-7 demo script (the video is recorded in the testing phase) · DL-8 limitations (draft).

## 3. Out of scope
New agent behaviour (S2/S3 own it; small bug fixes in their code are allowed if they block the UI — record them in the changelog). Tests, evals and the final eval report (testing phase).

---

## 4. Tasks (commit after each numbered task)

### 4.1 Metrics API — `resolve/api/routers/metrics.py` (`metrics.read`)
`GET /api/metrics?from=&to=` returns:
- cases by status and type;
- **autonomy rate** (resolved without escalation or engineer-authored code — i.e. resolved via config/explanation/agent PR, as a share of resolved);
- median/p90 time-to-first-response, time-to-classification and time-to-resolution;
- reopen rate;
- approvals pending (count + oldest age);
- classification override rate (feedback-derived);
- questions asked per case and redundant-question rejections (from `tool_calls` errors of `ask_user`);
- LLM cost per case (avg/p90), tokens, **cache-hit ratio** (`cache_read / (cache_read + input)`), p50/p95 LLM latency by purpose;
- tool error rate;
- dead jobs.

Register the router in `api/main.py`.

### 4.2 Web app — `web/` (React + Vite + TypeScript + Tailwind + TanStack Query + react-router)
- `npm create vite` (React TS). Generate API types with `openapi-typescript` from `/api/openapi.json` into `src/api/schema.d.ts`. Build a thin typed fetch client with JWT handling. Add an SSE hook `useCaseEvents(caseId)` (EventSource with `?token=`, auto-reconnect, invalidates the relevant queries by event type per CONTRACTS §11.1).
- **Pages:**
  1. **Login** (seed users listed on the page in dev mode only, `import.meta.env.DEV`).
  2. **Home / New request:** a single large textbox "Describe the problem in your own words", with example chips taken from the problem statement. Submitting creates a case and routes to it.
  3. **Cases list/board:** filters (mine/team/all, status, type), columns by status group, badges for type + confidence, cost.
  4. **Case detail:** left = chat thread (agent messages render markdown; questions show their *why* on hover; live "agent is working…" with streaming `agent.progress`/`tool.*` events). Right = tabs:
     - **Understanding:** facts (source chips), open questions (asked-to), assumptions (status), sufficiency meter.
     - **Classification:** version history with rationale, confidence, alternatives and "would flip if"; override button (permission-gated) with reason.
     - **Investigation:** hypotheses (supported/refuted), evidence list (expandable payloads: log lines, SQL result tables, API JSON, code snippets), fix attempts (diff viewer, test results, failure analysis, refuted assumption), PR link, escalation report (markdown).
     - **PRD:** rendered markdown; version selector + side-by-side diff; decisions table with status badges (agreed / contested / superseded with links); conflicts panel with options and a resolve action (permission-gated); comment box per section; PM section edit (409 decision-lock errors shown clearly).
     - **Tickets:** tree epic → story → task with status, blockers and dependencies.
     - **Validation & follow-ups.**
     - **Timeline:** the audit trail with actor, action and payload drill-down, plus an "integrity verified ✓" badge from `/audit/verify` for admins.
     - **Cost:** tokens, cost and LLM calls by purpose, with latency.
  5. **Approvals inbox:** pending items for my role, with age, subject-specific detail (config before/after; PRD version diff; decision text; PR link), approve/reject with comment.
  6. **Tickets board:** kanban for engineers/PMs. Drag to change status (PATCH → triggers ownership flows). This simulates an external tracker.
  7. **Notifications** dropdown with unread count (SSE `notification.created`).
  8. **Knowledge:** browse/search items with authority, effective dates and stale flags; business rules table; upload markdown (permission-gated).
  9. **Metrics dashboard** (4.1 data): KPI tiles + a few simple charts. Keep the design clean and accessible: consistent palette, labelled axes, light/dark friendly.
- RBAC in the UI hides actions the role lacks. The API remains the enforcement point.
- `web/Dockerfile` (multi-stage build → nginx) + `infra/nginx/web.conf` (SPA fallback, proxy `/api` → `api:8000` with SSE-friendly settings: `proxy_buffering off`, long read timeout). Add the `web` service to compose on port 8080 (extension point).

### 4.3 Demo tooling — `backend/resolve/seed/demo/`
`python -m resolve.seed.demo reset`: deletes nothing. It starts a **new demo epoch**:
- closes every open case with reason `demo_reset` (audited) and cancels its pending approvals, follow-ups and queued jobs;
- resets CollectPro's `calling_policy`/`app_config` to the seeded values (West-2 back to 18:00, the default template back to v3);
- deletes `resolve/case-*` branches and open PRs in Gitea;
- keeps users, knowledge and the append-only audit log intact.

Old cases stay visible under "all" with status closed. Then `python -m resolve.seed.demo load <scenario>`:
- `s1`: creates the case "The collection dashboard is showing incorrect numbers." as requester@ (Priya, West-2) and enqueues the agent turn. Includes a **scripted-answers file** (`s1_answers.yaml`) used by the demo presenter (not by the agent): example answers like "Collected today for 30 Nov 2026 shows ₹X but our bank settlement shows ₹Y".
- `s2`: "We need AI to improve agent productivity." as opshead@.
- `s3a/s3b`: "The system is not allowing agents to call customers after 7 PM. Please fix this." as requester2@ (North → compliance branch) and as requester@ (West-2 → config branch, blocked from 18:00).
- `s4`: preloads the REPORT-EXPORT case with an approved PRD v2 containing **agreed D-3** ("export includes full customer phone numbers", agreed by opshead@ via a recorded approval). Then posts compliance@'s contradicting message to trigger conflict handling.
- `s5`: same as s1 but with a prompt hint file for the presenter explaining what to watch (attempt 1 fixes timezone only → acceptance failure → revised hypothesis → attempt 2). Also `s5b`: a DUP-PAY case "We are seeing duplicate collections for some accounts" to show the escalation branch.
- `wa`: "Customers are not receiving WhatsApp messages" (config/runbook resolution without a ticket).
- `docs/DEMO_SCRIPT.md` (below) references these commands. Add PowerShell-friendly wrappers in `README.md`.

### 4.4 Hardening pass (non-test review + fixes)
Review the code from S1–S3 against this checklist and fix gaps (record notable fixes in the changelog):
- Every external call (LLM, Docker, Gitea, CollectPro, SMTP) has a timeout and typed error handling; transient errors → job retry; permanent errors → tool error or escalation.
- Idempotency keys on ticket creation, PR creation, notification sends from sweeps and approval requests (no duplicates after a retry/resume).
- Worker crash mid-job → the lease expires → the job resumes from its checkpoint (verify the code path exists; do not test it).
- Graceful degradation: knowledge search failure → the agent continues with a `knowledge_unavailable` note; Gitea down → the fix attempt is marked `error` with a clear escalation path.
- Prompt-injection posture: tool outputs are wrapped/labelled as data in the context builder; the policy is enforced in code.
- Cost/latency:
  - confirm the system prompt and tool list are deterministic (sorted, no timestamps) so prompt caching hits;
  - confirm `EFFORT_ROUTES` are applied;
  - add `LLM_EFFORT_OVERRIDES` env (JSON) so effort can be tuned per purpose without code changes;
  - confirm parallel tool execution;
  - add a per-case cost alert notification at 80% budget (if S2 didn't).
- Structured logging includes `trace_id/case_id/job_id`. Add OTLP exporter docs (optional Jaeger service in a `docker-compose.observability.yml` override).

### 4.5 Documentation (DL-3, DL-6, DL-7, DL-8)
- `README.md` (final):
  - what it is; prerequisites (Docker Desktop, 8 GB RAM, an Anthropic API key or `ant auth login`);
  - setup steps in PowerShell (`copy infra\.env.example infra\.env`, set the key, `docker compose -f infra/docker-compose.yml up --build`);
  - URLs (web 8080, API docs 8000/api/docs, Gitea 3000, MailHog 8025);
  - seed accounts per role (point to the seed file, not the passwords in prose);
  - demo commands; troubleshooting (Docker socket on Windows, port conflicts, first-start model download);
  - repository map; links to the docs.
- `docs/ARCHITECTURE.md`: system diagram (mermaid), component responsibilities, data model (ER diagram in mermaid of the core tables), agent loop sequence diagram (message → job → LLM → policy gate → tool → approval → resume), case lifecycle state diagram, the knowledge/learning loop, security model (RBAC, policy gate, production guard, sandboxed test runner, audit hash chain), observability, failure handling, cost/latency strategy.
- `docs/DESIGN_DECISIONS.md` (ADR-style, short): manual tool loop vs Managed Agents/frameworks; Postgres-only (state, vectors, queue, audit); safety by construction (no production write tools, no merge); effort routing on one model vs multi-model; playbooks vs hardcoded workflows; decision lifecycle for PRDs; built-in tracker + Gitea for a self-contained demo; fastembed local embeddings.
- `docs/REQUIREMENTS_TRACEABILITY.md`: copy the coverage matrix from `IMPLEMENTATION_PLAN.md` §9 and replace "Where" with **actual file paths/modules** and "Proof" with the demo command or UI location. Leave a "Test/Eval evidence" column empty for the testing phase to fill.
- `docs/DEMO_SCRIPT.md`: a 6–8 minute walkthrough. Each scenario has setup command → what to type/click → what to point out (requirement IDs) → expected outcome. It also covers the approvals inbox, the audit timeline + integrity badge, the metrics page and (placeholder) the eval report.
- `docs/LIMITATIONS.md` (draft): start from `IMPLEMENTATION_PLAN.md` §11 and add what you learned in S1–S4 (e.g. deploy is simulated — validation re-runs tests on merged `main` rather than redeploying CollectPro; built-in tracker instead of Jira). The testing phase finalizes it.

### 4.6 Sanity checks and handoff
- `npm run build` and `tsc --noEmit` clean. `ruff check backend` clean. `docker compose up --build` boots all services including web. The UI loads and login works (manual boot check only — no scenario runs, no test files).
- `docs/handoff/SESSION_4.md`: UI map, demo commands, hardening changes, open issues for the testing phase. Commit, then `git tag session-4-done`.

---

## 5. Definition of Done
- [ ] `/api/metrics` implemented and registered.
- [ ] Web app with all 9 page areas, live SSE updates and RBAC-aware actions, served by nginx on 8080 via compose.
- [ ] Demo loaders for `s1, s2, s3a, s3b, s4, s5, s5b, wa` + reset (audit-safe).
- [ ] Hardening checklist reviewed; fixes committed and recorded.
- [ ] README, ARCHITECTURE, DESIGN_DECISIONS, REQUIREMENTS_TRACEABILITY (with an empty evidence column), DEMO_SCRIPT and LIMITATIONS (draft) written.
- [ ] Conventional commits, `session-4-done` tag, handoff note.
