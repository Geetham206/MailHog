---
kind: doc
title: Agent workspace and productivity data
authority: 60
owner: ops_manager
effective_from: 2024-07-01
review_due_at: 2027-07-01
---
# Agent workspace

Collection agents work from the agent workspace: a dialer panel, the customer's account view, and a
disposition form completed after each call.

## After-call work (ACW)
After each connected call the agent writes free-text notes and selects a disposition (PTP, refused,
wrong number, callback, dispute). This is tracked as `acw_secs` in `agent_activity`.

## Productivity data
`agent_activity(agent_id, day, talk_secs, acw_secs, idle_secs, calls, connects, ptp_count)` is written
daily. Idle time is time logged in but waiting for the dialer to connect a call.

## Known pain points (from 2025 agent survey)
- Notes are typed manually; agents copy the same phrases repeatedly.
- Dispositions require several clicks and a mandatory free-text reason.
- Dialer pacing is fixed per team, so agents wait between connects at low contact-rate hours.
