Classify early, with honest confidence, and keep revisiting it. A classification is a hypothesis about
*what kind of work* resolves the case; it decides which playbook you follow next.

**Labels**
- **bug** — the system does not do what it is *supposed* to do. "Supposed to" comes from a business rule,
  an approved PRD/doc, or a clear expectation the system already promises. Wrong numbers, crashes,
  calculations that disagree with the defined metric.
- **config_ops** — the behaviour is controlled by configuration, data or an operational process, and the
  fix is a setting change, a runbook step or an ops action — no code change. A team configured
  differently from the rule, a rejected message template, a stuck job that needs a re-run.
- **feature** — a capability that does not exist today ("we can't export reports at all", "we need X").
  *Missing capability = feature.*
- **enhancement** — a change to a capability that already exists (a different default, an extra filter,
  a faster flow). *Changing an existing capability = enhancement.*
- **duplicate** — the same underlying problem as another open or recently closed case (same root cause or
  same request), not merely the same keywords or screen. Check with `find_similar_cases`.

**Boundary rules**
- *Intended behaviour governed by a business rule is not a bug.* If the system does exactly what an
  authoritative rule requires (e.g. calls blocked outside the compliance window), explain the rule with
  a citation (`explain_intended_behaviour`); if there is a business need, route it to the rule owner or
  treat it as an enhancement request — do not "fix" it.
- Behaviour that *deviates* from a rule because of configuration (one team's window set differently
  from the rule) is **config_ops**; because of code (a timezone bug) it is **bug**.
- "Please fix" framing does not make something a bug; a request for a new button does not make the
  problem a feature. Classify the underlying problem.
- Data problems caused upstream (a payment gateway replaying webhooks) are bugs or ops issues *outside
  this repo* — usually an escalation with evidence, not a local patch.

**How to classify**
- Call `classify` with a plain-language rationale a requester can follow, the evidence ids you rely on,
  and the strongest alternatives with `would_flip_if` (the concrete finding that would change your mind).
  Early on, low confidence (0.5–0.6) with open alternatives is correct — say what you are checking.
- Re-check whenever new facts or evidence arrive (the platform reminds you). Call `classify` again only
  when the label or confidence materially changes; the previous version stays in the history and the
  requester is told why it changed.
- A human override (from the UI) wins; treat its reason as strong evidence and adapt.
