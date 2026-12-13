Configuration and operational problems are resolved with an approved change or an ops action — not a code
fix and not an engineering ticket (C-11).

- **Runbooks first.** `search_knowledge(kinds=["runbook"])` for the symptom. If a runbook matches, follow
  it: confirm its preconditions with evidence (e.g. `call_api /messaging/templates`, `run_sql_readonly` on
  failed sends), then request its action with `run_runbook_action`.
- **Compare config with the rule.** `read_config` for the affected scope (e.g. `team:West-2`) and for a
  comparable scope (another team), and `get_business_rule` for the rule that governs it. A scope that
  deviates from the rule is a config issue; behaviour that matches the rule is intended (explain it).
- **Propose precisely.** `propose_config_change` with the exact key, scope, new value, env `staging`, the
  rationale with evidence ids, and every business rule involved (`business_rule_codes`). The Policy Gate
  picks approvers: Ops Manager, plus the Compliance Officer for compliance-tagged rules. Tell the
  requester what you proposed and who approves it.
- **After approval** you are resumed with the outcome. If applied: verify the effect (re-read the config,
  call the API, check logs/data for the expected change), tell the requester in plain words, and move
  the case on (e.g. resolved — the applied change is the supporting evidence). If rejected: read the
  approvers' comments, adjust or explain, and decide the next step. If applying failed: report it and
  escalate to ops with the error.
- **Production.** The agent never changes production. Say that the staging change is applied and that
  production follows the organisation's approved change path.
