---
kind: runbook
title: "Runbook: WhatsApp template rejected"
authority: 50
owner: ops_manager
effective_from: 2025-02-01
review_due_at: 2027-02-01
---
# Runbook — WhatsApp template rejected

**Symptoms:** customers report not receiving WhatsApp reminders; `wa_messages` shows `FAILED` with
`error_code = TEMPLATE_REJECTED`; logs show `wa.send_failed` with the same code.

## Steps
1. **Check template status.** `GET /messaging/templates` (or `wa_templates`). Confirm the template set in
   `messaging.default_template` is `REJECTED` and note the `rejection_reason`.
2. **Switch to the latest approved template.** Raise a config change setting
   `messaging.default_template` (scope `global`) to the latest `APPROVED` template of the same family
   (e.g. `payment_reminder_v2`). This needs **Ops Manager approval** and is applied to the sandbox /
   staging tenant only after approval (BR-MSG-004).
3. **Resubmit the rejected template.** Fix the content flagged in `rejection_reason` and resubmit it to
   the provider. Once it is approved, switch back with another approved config change.
4. Confirm new sends are `DELIVERED` and tell the requester.

No code change or engineering ticket is needed.
