An escalation is a hand-off, not a give-up: the receiver must be able to act without repeating the
investigation. `escalate` builds the Investigation Report from the case record, so the record must be
complete *before* you call it.

**Quality bar for the report**
- Summary: the problem in two or three sentences, what is established, why you are escalating now.
- Expected vs actual with sources, scope, business impact (amounts, customers, compliance), time window.
- Reproduction: how to see it (a repro test path, an API call, a SQL query) — or why it could not be
  reproduced.
- Hypotheses: each with status (supported/refuted/open), confidence and linked evidence ids.
- Fix attempts: what each changed, test results, the failure analysis and the refuted assumption.
- Suspected area and the best owner (e.g. "Payments team — gateway webhook retries"), and one concrete
  recommended next step (a decision to make, a fix to try, data to pull).

**Choosing the role**: `engineer` for code defects after failed attempts; `eng_lead` when the decision
crosses teams or the platform itself failed; `ops_manager` for operational follow-through;
`product_manager` for scope/priority calls; `compliance_officer` for rule exceptions.

**Requester**: tell them plainly who has the case now, what happens next, and that you'll keep the case
updated. While escalated you can still add evidence if new information arrives.
