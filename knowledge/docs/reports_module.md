---
kind: doc
title: Reports module
authority: 60
owner: product_manager
effective_from: 2024-05-01
review_due_at: 2027-05-01
---
# Reports module

The Reports page lists **pre-generated PDF reports only** (daily collections summary, monthly team
performance, regulator call-hours report). Reports are generated overnight and can be opened in the
browser.

There is currently **no export or download of report data** (no CSV/Excel, no scheduled email
delivery). Requests for exports go through product discovery; any export must follow BR-PII-001
(phone masking) and is subject to Compliance review.

Endpoint: `GET /reports` returns the list of available PDF reports.
