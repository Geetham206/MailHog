import assert from "node:assert/strict";
import { test } from "node:test";

import { configChangeView } from "./approvalPayload.ts";

test("config_change payload: top-level fields", () => {
  const v = configChangeView({ key: "calling_policy.window_end", scope: "team:West-2", env: "staging",
    old_value: "18:00", new_value: "19:00", rationale: "BR-COMP-007" });
  assert.equal(v.key, "calling_policy.window_end");
  assert.equal(v.env, "staging");
  assert.equal(v.before, "18:00");
  assert.equal(v.after, "19:00");
});

test("runbook_action payload: nested config_change is shown (TF-9 regression)", () => {
  // Shape written by agent/tools/config.py::run_runbook_action.
  const v = configChangeView({
    runbook_id: "runbooks/whatsapp_template_rejected.md", runbook_title: "Runbook: WhatsApp template rejected",
    action: "switch_default_template", params: { template: "payment_reminder_v2" }, rationale: "v3 rejected",
    config_change: { key: "messaging.default_template", scope: "global", new_value: "payment_reminder_v2",
      old_value: "payment_reminder_v3", env: "staging" },
  });
  assert.equal(v.key, "messaging.default_template");
  assert.equal(v.scope, "global");
  assert.equal(v.env, "staging");
  assert.equal(v.before, "payment_reminder_v3");
  assert.equal(v.after, "payment_reminder_v2");
  assert.equal(v.runbook, "Runbook: WhatsApp template rejected");
  assert.deepEqual(v.params, [["template", "payment_reminder_v2"]]);
});

test("manual runbook step: no config change, no before/after", () => {
  const v = configChangeView({ runbook_title: "Resubmit template", action: "manual_step", params: {} });
  assert.equal(v.before, undefined);
  assert.equal(v.after, undefined);
  assert.equal(v.action, "manual_step");
});
