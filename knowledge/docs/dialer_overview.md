---
kind: doc
title: Dialer overview and calling-window policy
authority: 60
owner: ops_manager
effective_from: 2024-03-15
review_due_at: 2027-03-15
---
# Dialer overview

The CollectPro dialer queues customers for agents and enforces the calling window before every call.

## Calling-window enforcement
- Each team has a row in `calling_policy` (`window_start`, `window_end`, `basis = customer_local`).
- Before a call, the dialer converts "now" into the **customer's** timezone (`customers.timezone`) and
  checks it against the team's window. Outside the window the attempt is recorded as
  `BLOCKED_POLICY` with `block_reason = outside_window`, and a `dialer.call_blocked` log line is written
  with the `window_end` that applied.
- The company-wide limits come from business rule BR-COMP-007 (08:00-19:00 customer local time).
  Teams may only narrow the window with Compliance sign-off.
- Endpoint for checks: `GET /dialer/can-call?agent_id=&customer_id=&at=ISO`.

## Configuration
Window changes are configuration, not code: Ops raises a config change for `calling_policy` and it is
applied after approval (Ops Manager, plus Compliance for anything touching BR-COMP-007).

## Teams
North and West-2 are the main field teams. Most customers are in IST; a small share are in other
timezones (Gulf and Singapore expats), which is why the window is evaluated in customer local time.
