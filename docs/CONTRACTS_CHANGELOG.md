# Contracts changelog

Deviations from / additions to `sessions/CONTRACTS.md`. All entries are additive or backward compatible
unless stated.

## 2026-12-13 — Session 1

| # | Change | Reason | Migration / impact |
|---|---|---|---|
| 1 | New compose service **`gitea-init`** (one-shot, `gitea/gitea:1.22` image) creates the Gitea admin user with the Gitea CLI. `bootstrap` depends on it (`service_completed_successfully`). | The Gitea API cannot create the first admin user; `bootstrap` has no Docker access to run the CLI inside the `gitea` container. | None. `bootstrap_gitea.py` does everything else via the API. |
| 2 | `ValidationResult` member for value `"pass"` is named **`passed`** (`ValidationResult.passed == "pass"`). | `pass` is a Python keyword. | Stored values are exactly as contracted (`pending`, `pass`, `fail`). Use `ValidationResult("pass")` or `.passed`. |
| 3 | Extra settings with defaults (not in `.env.example`, which stays exactly as §2.1): `POLICY_FILE`, `KNOWLEDGE_DIR`, `COLLECTPRO_SOURCE_DIR`, `FASTEMBED_CACHE_PATH`, `WORKER_CONCURRENCY` (4), `OTEL_EXPORTER` (`none`), `LOG_LEVEL`, `JWT_EXPIRY_HOURS` (12), `GITEA_BOT_USER` (`resolve-bot`), `GITEA_BOT_PASSWORD`. | Operational knobs. | Set in the backend image / compose; override via env. |
| 4 | Job status **`failed`** means "last attempt failed, retry scheduled at `run_at`". Claimable statuses: `queued`, `failed` (when `run_at <= now()`), and `running` with an expired lease. `dead` after `max_attempts`. | Distinguishes never-run from retrying jobs. | `jobs.NonRetryableJobError` dead-letters immediately. |
| 5 | `rbac.can_view_case` also grants read access to a user whose role is the `required_role` of an approval on that case. | Approvers (e.g. Ops Head, team "Operations") must see the case they decide on. | Additive. Plus helper `rbac.can_decide_approval(user, required_role)`. |
| 6 | `POST /cases` enqueues `agent_turn` with idempotency key = the first message id (same convention as `POST /cases/{id}/messages`). | Consistency. | — |
| 7 | `case_state` "closed as abandoned" is recognised from the `reason` text (contains `abandoned` or `follow-ups exhausted`). | Signature of `transition` is frozen; no flag available. | S3: pass e.g. `reason="abandoned: follow-ups exhausted"`. |
| 8 | `POST /knowledge` accepts multipart `file` (.md with front-matter) **or** JSON `{markdown, source}`; validates front-matter, then enqueues `ingest_knowledge` and returns **202** `{job_id, status}`. `GET /knowledge` also accepts `as_of` and `k`. | Embedding is done by the worker. | Additive. |
| 9 | Additional audit actions: `auth.login`, `message.created`, `case.watcher_added`, `approval.group_completed`, `knowledge.upload`, `knowledge.ingested`, `users.seeded`, `job.dead`. Additional SSE events: `ready` (stream opened) and `notification.created` (fallback notifications from `approvals.request_approval`). | Observability. | Additive. |
| 10 | `KnowledgeHit` carries two extra optional fields: `owner`, `review_due_at`. | Lets the agent tell the owner to re-verify stale items (F-7). | Additive. |
| 11 | `AppApiAdapter.call` refuses `/admin/*` paths (use `ConfigAdapter`), absolute URLs and `..`. `ConfigAdapter.apply` raises `ApprovalRequired` (a `PermissionError`) when the group is not approved. | Keep config access policy-checked; defence in depth. | — |
| 12 | `policy.check_tool`: if `policy.yaml` `tools:` registers a tier for the tool, that tier overrides the caller's; `args.env` falls back to `PolicyContext.env` when the args carry no env; unknown matcher keys fail closed; extra matcher keys `role_in` and `tier`. | Robustness. | Additive. |
| 13 | CollectPro: `customers.region` holds the collections **team** the account is allocated to (used by the dashboard `team=` filter). Config keys `calling_policy.window_start` / `calling_policy.window_end` with scope `team:<name>` read/write the `calling_policy` table via `/admin/config`. `GET /admin/config` needs no token (PUT does). `/reports` also returns `export_supported: false`; `/messaging/templates` returns `{default_template, templates}`. | Lets the DIAL-WINDOW fix be a config change like any other. | — |
| 14 | `bootstrap` does **not** seed the CollectPro DB; the CollectPro container seeds itself on first start (session file §4.12 overrides CONTRACTS §2 here). | Keeps the sandbox self-contained. | — |
| 15 | `collectpro-test` image entrypoint `/usr/local/bin/run_tests` honours env `TEST_SELECTION` (pytest args for the unit run, default `tests`) and `INCLUDE_ACCEPTANCE` (`1`/`0`). JUnit XML: `/repo/.results/unit.xml`, `/repo/.results/acceptance.xml`. Exit 0 only when both runs pass. | For S2's `TestRunnerAdapter.run(selection, include_acceptance)`. | — |
| 16 | `0001_initial` was corrected in place (stray BOM removed) during the S1 boot check, before it had ever been applied. | Boot failure. | None: no database ever had the revision applied. From here on, 0001 is frozen. |
