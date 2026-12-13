---
kind: resolved_bug
title: Monthly team report bucketed payments by UTC instead of IST
authority: 40
owner: engineer
effective_from: 2025-08-21
review_due_at: 2027-08-21
---
# Resolved bug — monthly report used UTC month boundaries (Aug 2025)

**Symptoms:** the July 2025 monthly team performance PDF showed a lower collected total for July and a
higher one for August than Finance's ledger. The difference matched payments made between 00:00 and
05:30 IST on the first day of each month.

**Root cause:** `reports.monthly_summary` grouped payments with `created_at::date`, which uses the UTC
date. The business month is defined in IST (Asia/Kolkata, UTC+05:30), so early-morning IST payments on
the 1st were attributed to the previous month.

**Fix:** convert timestamps to Asia/Kolkata before truncating to month
(`(created_at AT TIME ZONE 'Asia/Kolkata')::date`), plus a regression test with payments at 00:30 IST on
the first of the month. PR #41 (merged 2025-08-20).

**Affected modules:** reports. **Related rule:** BR-FIN-002 (IST business day).

**Lesson:** any aggregation by day or month must bucket in IST; grep for `.date()` / `::date` on
`created_at` when a number differs from Finance around midnight.
