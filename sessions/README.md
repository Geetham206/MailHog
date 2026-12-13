# Execution Sessions — Index

The implementation in `IMPLEMENTATION_PLAN.md` is split into **four sequential coding sessions** followed by a **testing phase**. Each session starts cold. Its only inputs are its own file, the frozen `CONTRACTS.md`, the plan and whatever the earlier sessions left in the repo (code plus `docs/handoff/SESSION_N.md`). A session never needs another session's conversation.

| Order | File | Builds | Gate to start |
|---|---|---|---|
| 0 | [CONTRACTS.md](CONTRACTS.md) | Shared, frozen contracts: layout/ownership, env, schema, interfaces, hooks, policy, RBAC, API, sandbox spec | Read by everyone |
| 1 | [SESSION_1_FOUNDATIONS_AND_SANDBOX.md](SESSION_1_FOUNDATIONS_AND_SANDBOX.md) | Infra, DB, auth/RBAC, audit, jobs, policy, approvals, base API + SSE, knowledge store, read adapters, CollectPro sandbox, Gitea | — |
| 2 | [SESSION_2_AGENT_CORE_AND_BUG_PIPELINE.md](SESSION_2_AGENT_CORE_AND_BUG_PIPELINE.md) | Claude client, orchestrator, tool registry, context, gathering, classification/duplicates, bug investigation → fix → tests → PR/escalation, config path | tag `session-1-done` |
| 3 | [SESSION_3_PRODUCT_OWNERSHIP_AND_LEARNING.md](SESSION_3_PRODUCT_OWNERSHIP_AND_LEARNING.md) | PRDs, decisions, conflicts, approvals, tickets, follow-ups, tracking, validation/reopen, learning loop | tag `session-2-done` |
| 4 | [SESSION_4_UI_DEMO_AND_DOCS.md](SESSION_4_UI_DEMO_AND_DOCS.md) | Web UI, metrics, demo loaders, hardening, all written docs | tag `session-3-done` |
| 5 | [TESTING_PHASE.md](TESTING_PHASE.md) | All tests, eval framework + results, E2E scenarios, fix loop, traceability evidence, demo video | tag `session-4-done` |

**Testing rule:** Sessions 1–4 write **no** tests and run **no** test suites or evals. They only do build/lint/boot checks. All testing happens in the testing phase.

## How independence is ensured
- **Frozen contracts:** schema, function signatures, env vars, endpoints, SSE events, job types and enums are fixed up front, so no session has to guess what another one built.
- **Ownership map:** every file/module has exactly one owning session. Later sessions extend only through named hooks: `register_approval_action`, `register_context_provider`, the `integrations/registry.py` adapter slots, tool auto-discovery, `playbooks/index.yaml`, `policy.yaml` tool entries and router registration.
- **Additive-only changes:** later sessions add migrations, tables, tools and endpoints. Unavoidable deviations go to `docs/CONTRACTS_CHANGELOG.md`.
- **Handoff notes:** each session ends with `docs/handoff/SESSION_N.md` and a git tag, which the next session checks before starting.

## Requirement → session map
| Requirement IDs (see `IMPLEMENTATION_PLAN.md` §0) | S1 | S2 | S3 | S4 | Test |
|---|---|---|---|---|---|
| P-1…P-3 problem, G-1/G-2 platform | sandbox issues, API intake | agent ownership | closure loop | UI intake | E2E |
| A-1…A-8 requirement gathering | | ✓ | | UI understanding tab | gathering evals |
| B-1…B-7 classification | | ✓ | | UI history/override | classification evals |
| C-0…C-11 bug resolution | read adapters, prod guard, sandbox | ✓ | PR tracking | UI investigation tab | bug evals, S-1/S-5 |
| D-0…D-12 product requirements | | | ✓ | UI PRD/decisions/conflicts | PRD + conflict evals, S-2/S-4 |
| E-0…E-9 ownership & follow-ups | audit log | escalation | ✓ | UI timeline/notifications | unit + E2E closure |
| F-0…F-7 knowledge & learning | store, rules, authority, staleness | retrieval in decisions | ✓ learning loop | knowledge page | unit + evals |
| T-1 context, T-2 dynamic, T-3 tools | | ✓ | ✓ (playbooks/tools) | | unit (fake LLM) |
| T-4 persistence, T-8 failure handling | ✓ jobs/retries | ✓ checkpoints | | hardening | resilience layer |
| T-5 HITL, T-6 RBAC | ✓ approvals/RBAC/policy | ✓ pause/resume | ✓ PRD/decision approvals | ✓ UI | unit + integration |
| T-7 observability, T-10 latency/cost | ✓ audit/logging/tracing | ✓ llm_calls, caching, effort, budgets | | ✓ metrics, tuning | operational evals |
| T-9 evaluation | | | | | ✓ eval framework |
| S-1…S-5 scenarios | seeded data | S-1, S-3, S-5 logic | S-2, S-4 logic | demo loaders + script | E2E evidence |
| DL-1 deployable, DL-2 commits | ✓ | ✓ | ✓ | ✓ web container | tag v1.0.0 |
| DL-3 architecture, DL-6 setup | | | | ✓ | verified clean setup |
| DL-4 sandbox | ✓ | | | | ground-truth layer |
| DL-5 eval framework + results | | | | | ✓ |
| DL-7 demo video | | | | script | ✓ recording |
| DL-8 limitations | | | | draft | ✓ final |
