# Known limitations and open problems (draft)

Draft written at the end of Session 4 from `IMPLEMENTATION_PLAN.md` §11 and what was learned while building.
The testing phase finalizes it with measured results.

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
- **Simulated users in evals** behave more cooperatively than real users; LLM-as-judge PRD scoring is calibrated
  on a small set only.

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
  are never cleaned up; demo reset deletes Gitea branches but not local worktree directories in the
  `resolve_workspaces` volume.
- **Decision locks compare JSON exactly.** A lock on a list section freezes existing items but allows additions.
- **Metric checks wait for the PRD timeframe** (an 8-week metric keeps a case `validating` for 8 weeks unless the
  requester confirms).
- **Approval escalation** notifies a higher role but does not reassign the approval row.
- **Autonomy rate** counts resolved cases without an escalation; the schema has no explicit "engineer-authored
  code" flag, so a human who pushed commits onto an agent PR is not detected.
- **Demo reset bypasses the lifecycle guards** to close cases (an audited operator action) and parks cancelled
  jobs as `dead` with a `cancelled: demo_reset` marker (excluded from the dead-jobs metric).
- **The `anthropic` dependency floor** in `pyproject.toml` is still `>=0.40` although `>=2.20` is required
  (the image ships 2.20.0; see changelog #19).
- **Single-node scale.** Postgres is the queue, the vector store and the event bus; the job loop and
  `LISTEN/NOTIFY` are sized for a demo, not for high case volume.

## Open questions for the assignment owner
- Expected ticketing tool and chat channel (Jira/Slack adapters are interface-ready but not built).
- Preferred hosting for the deployable app (compose on a single VM is what is provided).
- Whether multi-model routing (a cheaper model for dedup/triage) is wanted once the eval suite can show quality holds.
