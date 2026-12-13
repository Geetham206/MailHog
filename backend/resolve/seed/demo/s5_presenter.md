# S-5 presenter notes — failed autonomous resolution (BUG-DASH-1)

Not read by the agent. Load with `python -m resolve.seed.demo load s5` and answer with `s1_answers.yaml`.

**What to watch (Investigation tab + live activity feed):**
1. Evidence: dashboard API vs read-only SQL for 30 Nov in IST vs UTC → matches only under UTC bucketing.
   `git_blame` points at `refactor(dashboard): simplify daily aggregation query`.
2. Hypothesis H1 "UTC vs IST bucketing" → **attempt 1** converts to IST. The repro test passes, but the
   acceptance suite fails (`test_reversed_payments_excluded`-style finance check).
3. The agent records a failure analysis and the **refuted assumption** ("timezone is the only cause"),
   re-queries the ledger: the remaining gap equals the sum of `REVERSED` payments → hypothesis H2.
4. **Attempt 2** fixes both → unit + acceptance suites pass → PR in Gitea (never merged by the AI) →
   `fix_pr` approval for an engineer in the Approvals inbox.

Point out: fix attempts list (diff viewer, test output, failure analysis, refuted assumption), isolated
test container (no network), branches `resolve/case-N-attempt-M`, nothing merged or deployed.

**Escalation branch:** `load s5b` (DUP-PAY). Gateway replays with different `gateway_ref`s cannot be fixed
safely inside CollectPro → the agent escalates to an engineering lead with an investigation report
(Investigation tab → Escalation report), the case moves to `escalated`, the requester is told what happens next.
