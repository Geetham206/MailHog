---
kind: prd
title: "PRD: Bulk payment upload for branch collections (2025)"
authority: 80
owner: product_manager
effective_from: 2025-03-10
review_due_at: 2027-03-10
status: approved
---
# PRD — Bulk payment upload (approved v3, March 2025)

## Problem
Branch staff collect cash and cheque payments in the field and key them in one by one (about 900
payments per day across branches), which takes ~2 hours of supervisor time daily and causes typos.

## Goals
- Upload a day's branch payments from a CSV file in under 5 minutes.
- Zero duplicate postings from re-uploads.

## Non-goals
- Online payment gateways (already integrated).
- Editing posted payments (handled by Finance reversals).

## Solution
A CSV upload screen for supervisors: validate rows, preview, then post as `PENDING` payments that
Finance confirms to `SUCCESS` at end of day.

## Decision log
| Code | Decision | Status | Agreed by / date |
|---|---|---|---|
| D-1 | Uploads are limited to Collections Supervisors. | agreed | PM, Ops Head — 2025-02-20 |
| D-2 | Duplicate detection uses (account, amount, receipt number); re-uploaded rows are skipped, not rejected. | agreed | PM, Eng Lead — 2025-02-24 |
| D-3 | Maximum file size 5,000 rows. | **superseded by D-5** | PM — 2025-02-24 |
| D-4 | Uploaded payments start as PENDING and are confirmed by Finance. | agreed | PM, Finance — 2025-03-01 |
| D-5 | Maximum file size 20,000 rows (bigger branches consolidate weekly). Supersedes D-3. | agreed | PM, Eng Lead — 2025-03-08 |

## Acceptance criteria
- Given a valid CSV of 1,000 rows, when uploaded, then a preview appears within 30 s.
- Given a row already posted, when re-uploaded, then it is skipped and listed as a duplicate.

## Success metrics
- Supervisor time on payment entry: baseline 2 h/day → target < 15 min/day within 1 month.
