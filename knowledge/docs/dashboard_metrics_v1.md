---
kind: doc
title: Collections dashboard metric definitions (v1)
authority: 60
owner: product_manager
effective_from: 2024-02-01
review_due_at: 2025-02-01
last_verified_at: 2024-02-01
---
# Collections dashboard — metric definitions (v1, 2024)

This page defines the KPIs shown on the CollectPro collections dashboard (`/dashboard/collections`).

## Collected today
**Collected = all payments received in the calendar day.** The tile sums the `amount` of every payment
row created on the selected date. Payment status is not considered: once the gateway reports a payment
it is counted.

## Payment count
Number of payment rows created on the selected date.

## PTP count
Number of promise-to-pay dispositions recorded by agents on the selected date.

## Recovery %
Collected amount divided by the total outstanding of accounts allocated to the team, as a percentage.

## Notes
- The dashboard refreshes every 5 minutes.
- Team filter uses the agent's team at the time of the call.
- Questions: product team (#collections-product).
