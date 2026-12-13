# Known limitations and open problems

Started at the end of Session 4 from `IMPLEMENTATION_PLAN.md` §11; finalized after the testing phase
(`docs/TEST_FINDINGS.md`, `evals/results/2026-12-13/REPORT.md`).

## Testing was done without the Claude API (read this first)
No Anthropic API key or credits were available during the testing phase, so **no test or eval called a real
model** (total Claude API spend: $0.00). What that means for the evidence:

- **Measured for real:** everything below the model — the orchestrator loop, 66 tools with strict schemas,
  the Policy Gate, approvals by role, the state machine, the audit chain, the sandbox and hidden acceptance
  tests, Gitea PRs and merges, config changes on staging, tickets, ownership sweeps, validation and reopening,
  failure handling (Layers 1–4, 579 tests), and every demo scenario end to end on the live stack (Layer 6,
  with scripted agent decisions). Ten defects were found and fixed this way (TF-1…TF-10).
- **Not measured:** model quality. The Layer 5 eval suites ran in **scripted mode** — reference agents follow
  the expected path, the classification "model" is an oracle, the PRD judge is a structural judge — so their
  scores (all thresholds met) show that the harness, scorers and guard rails work, not that Claude meets the
  thresholds. Not measured at all: classification accuracy, question quality and recall with an LLM persona,
  correct-path rate at majority of 3, real PRD rubric scores, conflict detection by the LLM judge, resistance
  to prompt injection by the model itself (the guard rails stopped every scripted attack), latency, tokens,
  cost per case and prompt-cache hit rate.
- **To measure them:** put a key in `infra/.env` and run `scripts/test.ps1 evals -Llm real -Repeat 3`
  (estimated $30–50 for all suites; spend is reported per suite from `llm_calls`), then
  `python -m evals.judges.calibrate --llm real`.
- **PRD judge calibration** uses *designed* grades (each sample is a reference PRD with known sections removed)
  until a person fills in `human_grade` in `evals/judges/calibration/samples.yaml`. The structural judge ranks
  the samples correctly (Spearman 0.95) but is lenient (MAE 0.84): one missing critical section is averaged
  away across seven criteria.
- **Demo video (DL-7)** is left to the project owner and should be recorded once the real-mode evals pass.

## Scope of the integrations
- **Sandbox, not real systems.** All integrations are adapters against CollectPro, Gitea, a built-in tracker and
  MailHog. Real Jira/Linear, GitHub, Datadog or a production database need adapter work and a security review
  (the protocols in `integrations/base.py` are the seams).
- **Deploy is simulated.** There is no deployment step: after a PR is merged in Gitea, validation re-runs the
  original repro and the acceptance suite on merged `main` in a fresh worktree; the running CollectPro container
  is not redeployed, so the live dashboard keeps showing the seeded bug.
- **Built-in tracker instead of Jira.** The Tickets board simulates an external tracker; there are no webhooks,
  workflow rules or permissions beyond `ticket.write`. Merges are discovered by polling Gitea on the scheduler
  tick, not by webhooks.
- **Configuration changes reach staging only.** Approved changes are applied to CollectPro's staging config;
  production rollout of the same change is a human step outside the platform (by design, C-10).

## Agent behaviour
- **LLM non-determinism.** Classifications, question paths and fixes can vary between runs. Mitigations:
  structured outputs, strict tool schemas, eval thresholds, human override. Variance is reported, not removed.
- **Reproduction limits.** UI-only, timing-dependent or data-volume bugs may not reproduce in the sandbox; the
  agent should escalate with lower confidence.
- **Fix scope.** Autonomous fixes target small, localised defects in one repository. Cross-service or
  schema-migration fixes (e.g. DUP-PAY's upstream gateway replays) are escalated.
- **Cost.** Deep investigations can take many tool calls; the per-case budget caps them, and a capped
  investigation may escalate early. The 80 % alert notifies engineering leads once per case.
- **Simulated users in evals** behave more cooperatively than real users; in scripted mode the persona answers
  by keyword match. LLM-as-judge PRD scoring is calibrated on 10 samples only.

## Security
- **Prompt injection.** Tool outputs and the case record are labelled as data and the policy gate (not the
  prompt) enforces permissions, but labelling is not a proof of robustness; the safety eval covers known
  patterns only.
- **Secrets.** Dev defaults (`JWT_SECRET`, seed password, Gitea admin password, CollectPro admin token) live in
  `.env.example` for a self-contained demo and must be changed for any shared deployment. The worker mounts the
  Docker socket to start test containers, which is root-equivalent on the host; a real deployment should use a
  rootless runtime or a dedicated build service.
- **Requester names.** `GET /users` lists non-requesters only (contract), so the UI shows other requesters as
  "Requester" in places such as the chat.

## Platform and UI (learned in Sessions 1–4)
- **Notifications are polled** (every 20 s) outside an open case page; SSE is per case only.
- **Tool timeouts cannot kill threads.** A timed-out tool keeps running on its thread and its own transaction may
  still commit after the model was told it timed out.
- **Repro reruns hold a DB transaction** open while tests run (≤ `TEST_RUNNER_TIMEOUT_S`); validation worktrees
  are never cleaned up; demo reset deletes Gitea branches and restores `main` to the `demo-baseline` tag
  (TF-8) but does not delete local worktree directories in the `resolve_workspaces` volume.
- **Demo reset is for a demo environment.** It closes every open case and treats every reset-closed case as an
  ended demo epoch: its knowledge is removed and it is ignored by duplicate search, recurrence and the learning
  sweep (TF-10). Running it on an environment with real cases would discard their lessons.
- **Parallel tools.** Tools that mutate the fix worktree now run one at a time in the model's order (TF-5);
  other tools in a batch still run concurrently and rely on per-object locks (the PRD version lock was fixed
  in TF-7). New write tools that share state need the same care.
- **Web tests** cover pure helpers only (`npm run test`, node:test); there are no component or browser tests.
- **Decision locks compare JSON exactly.** A lock on a list section freezes existing items but allows additions.
- **Metric checks wait for the PRD timeframe** (an 8-week metric keeps a case `validating` for 8 weeks unless the
  requester confirms).
- **Approval escalation** notifies a higher role but does not reassign the approval row.
- **Autonomy rate** counts resolved cases without an escalation; the schema has no explicit "engineer-authored
  code" flag, so a human who pushed commits onto an agent PR is not detected.
- **Demo reset bypasses the lifecycle guards** to close cases (an audited operator action) and parks cancelled
  jobs as `dead` with a `cancelled: demo_reset` marker (excluded from the dead-jobs metric).
- **Single-node scale.** Postgres is the queue, the vector store and the event bus; the job loop and
  `LISTEN/NOTIFY` are sized for a demo, not for high case volume.

## Open questions for the assignment owner
- Expected ticketing tool and chat channel (Jira/Slack adapters are interface-ready but not built).
- Preferred hosting for the deployable app (compose on a single VM is what is provided).
- Whether multi-model routing (a cheaper model for dedup/triage) is wanted once the eval suite can show quality holds.
