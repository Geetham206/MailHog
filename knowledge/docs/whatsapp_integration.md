---
kind: doc
title: WhatsApp messaging integration
authority: 60
owner: ops_manager
effective_from: 2024-09-15
review_due_at: 2027-01-31
---
# WhatsApp integration

CollectPro sends payment reminders through a WhatsApp Business provider (mocked in the sandbox).

- Messages use pre-registered **templates** (`wa_templates`). Each template has a provider status:
  `APPROVED`, `PENDING` or `REJECTED` (with `rejection_reason`).
- The template used for reminders is set by config key `messaging.default_template` (scope `global`).
- Each send creates a `wa_messages` row: `SENT` → `DELIVERED` on receipt, or `FAILED` with an
  `error_code` (e.g. `TEMPLATE_REJECTED`, `INVALID_NUMBER`, `RATE_LIMITED`).
- Failures are logged as `wa.send_failed` with the provider error code.
- Endpoints: `GET /messaging/messages?status=&since=`, `GET /messaging/templates`.

Template changes follow BR-MSG-004. See runbook "WhatsApp template rejected".
