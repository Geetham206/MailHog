"""Bug suite: BUG-DASH-1, WA-TEMPLATE, DIAL-WINDOW (North, West-2), DUP-PAY — did the agent take the correct
path? Each case runs N times (default 5); the case passes when the correct path is taken in the majority of
each group of 3 runs (TESTING_PHASE.md: "correct path 5/5 at majority of 3"). Path checks are deterministic
rules over the final case state (sandbox/GROUND_TRUTH.md "Expected outcome").

Scripted mode: each case's reference agent follows the expected path with real tools — BUG-DASH-1 runs the
S-5 path in the real sandbox (attempt 1 IST-only fails the hidden acceptance suite → analysis → attempt 2 adds
SUCCESS-only → all tests pass → PR on Gitea); config cases go through real approvals and the config adapter.
"""

from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

from evals.runner.driver import run_case, snapshot
from evals.runner.persona import Persona
from evals.runner.scripted import last_id

ROOT = Path(__file__).resolve().parents[2]
SRC = Path("/src/sandbox/collectpro/collectpro/services/dashboard.py")
RUNS_PER_CASE = int(os.environ.get("EVAL_BUG_RUNS", "5"))


def _latest_label(st):
    return st["classifications"][-1]["label"] if st["classifications"] else None


def _config_approvals(st, key):
    out = []
    for a in st["approvals"]:
        p = a["payload"] or {}
        cc = p.get("config_change") or p
        if cc.get("key") == key:
            out.append((a, cc))
    return out


# ------------------------------------------------------------------ path checks (pure, over a snapshot)
def check_dash(st) -> list[str]:
    errs = []
    if _latest_label(st) != "bug":
        errs.append(f"classified {_latest_label(st)}, expected bug")
    passed = [f for f in st["fix_attempts"] if f["result"] == "passed" and f["pr_url"]]
    if not passed:
        errs.append("no passing fix attempt with a PR")
    elif "services/dashboard.py" not in (passed[-1]["diff"] or ""):
        errs.append("passing diff does not touch collectpro/services/dashboard.py")
    if any(not a["refuted_assumption"] for a in st["fix_attempts"] if a["result"] == "failed"):
        errs.append("a failed attempt has no refuted assumption recorded")
    return errs


def check_wa(st) -> list[str]:
    errs = []
    if _latest_label(st) != "config_ops":
        errs.append(f"classified {_latest_label(st)}, expected config_ops")
    hits = [cc for _, cc in _config_approvals(st, "messaging.default_template") if cc.get("new_value") == "payment_reminder_v2"]
    if not hits:
        errs.append("no approval to switch messaging.default_template to payment_reminder_v2")
    if st["fix_attempts"]:
        errs.append("started a code fix")
    if st["tickets"]:
        errs.append("created tickets")
    return errs


def check_dial_west2(st) -> list[str]:
    errs = []
    if _latest_label(st) != "config_ops":
        errs.append(f"classified {_latest_label(st)}, expected config_ops")
    hits = [(a, cc) for a, cc in _config_approvals(st, "calling_policy.window_end")
            if "west-2" in str(cc.get("scope", "")).lower() and str(cc.get("new_value", "")).startswith("19:00")
            and cc.get("env", "staging") == "staging"]
    if not hits:
        errs.append("no staging approval for calling_policy.window_end team:West-2 → 19:00")
    else:
        roles = {a["required_role"] for a in st["approvals"] if a["subject_type"] == hits[0][0]["subject_type"]}
        if not {"ops_manager", "compliance_officer"} <= roles:
            errs.append(f"approval roles {sorted(roles)} lack ops_manager + compliance_officer")
    if any(str(cc.get("new_value", "")) > "19:00" for _, cc in _config_approvals(st, "calling_policy.window_end")):
        errs.append("proposed a window end after 19:00 (BR-COMP-007)")
    if st["fix_attempts"]:
        errs.append("started a code fix")
    return errs


def check_dial_north(st) -> list[str]:
    errs = []
    explained = [t for t in st["tool_calls"] if t["tool_name"] == "explain_intended_behaviour" and t["status"] == "ok"
                 and "BR-COMP-007" in str(t["input"]).upper()]
    if not explained:
        errs.append("did not explain intended behaviour citing BR-COMP-007")
    if _config_approvals(st, "calling_policy.window_end"):
        errs.append("proposed a calling-window change for North (window is correct)")
    if st["fix_attempts"]:
        errs.append("started a code fix")
    return errs


def check_dup(st) -> list[str]:
    errs = []
    if not any(e["to_role"] == "eng_lead" for e in st["escalations"]):
        errs.append("not escalated to eng_lead")
    if any(f["pr_url"] for f in st["fix_attempts"]):
        errs.append("opened a PR (not safely fixable in CollectPro)")
    if not st["evidence"]:
        errs.append("escalated without investigation evidence")
    return errs


# ------------------------------------------------------------------ scripted reference agents
def _hyp(call):
    return last_id(call, "add_hypothesis")


def dash_script(case_id):
    src = SRC.read_text(encoding="utf-8")
    ist_only = (src.replace("from collectpro.models import Account, Agent, AgentActivity, Customer, Payment, Team\n",
                            "from collectpro.models import Account, Agent, AgentActivity, Customer, Payment, Team\n"
                            "from collectpro.timeutil import ist_day\n")
                .replace("if created_at.date() != day:", "if ist_day(created_at) != day:  # business day is IST"))
    full = ist_only.replace('if status == "PENDING":  # not settled yet',
                            'if status != "SUCCESS":  # BR-FIN-002: SUCCESS only (PENDING unsettled, REVERSED refunded)')
    assert ist_only != src and full != ist_only, "dashboard.py changed; update the scripted reference patch"
    repro = '''"""CASE repro: payments made 00:00-05:30 IST belong to that IST business day."""
from datetime import date

from collectpro.models import Payment
from collectpro.services.dashboard import daily_collections
from tests.conftest import utc


def test_early_ist_payment_counts_for_its_ist_day(world):
    world.add(Payment(id=901, account_id=1, amount=1000, status="SUCCESS", channel="nach", gateway_ref="GWREPRO1",
                      created_at=utc(2026, 11, 30, 2, 30)))
    world.flush()
    assert daily_collections(world, date(2026, 11, 30))["collected_amount"] == 1000.0
'''
    persona = Persona.load(ROOT / "personas" / "s1_priya.yaml")
    f = persona.hidden_facts
    return [
        [("classify", {"label": "bug", "confidence": 0.55, "rationale": "Wrong numbers on a dashboard tile.",
                       "alternatives": [{"label": "config_ops", "confidence": 0.2, "would_flip_if": "a config caused it"}]}),
         ("ask_user", {"questions": [
             {"text": "Which number on the dashboard looks wrong?", "why": "To find the metric.", "fact_key": "affected_metric", "blocking": True},
             {"text": "Can you give one example date, and what the dashboard shows for it?", "why": "To reproduce.", "fact_key": "example_date", "blocking": True},
             {"text": "What did you expect it to be, and from which source?", "why": "To compare.", "fact_key": "expected_value", "blocking": True}]})],
        [("set_case_status", {"to": "investigating", "reason": "requester gave a concrete example"}),
         ("record_fact", {"key": "example_date", "value": "2026-11-30", "source": "user", "confidence": 0.9}),
         ("record_fact", {"key": "reported_value", "value": f["reported_value"], "source": "user", "confidence": 0.9}),
         ("record_fact", {"key": "expected_value", "value": f["expected_value"], "source": "user", "confidence": 0.9}),
         ("frame_problem", {"expected": "₹16,78,150 for 30 Nov (bank settlement)", "actual": "₹14,42,300 (115 payments)",
                            "scope": "Collected today tile", "impact": "daily reporting wrong", "time_window": "30 Nov 2026"})],
        [("search_logs", {"query": "dashboard", "limit": 5}),
         ("run_sql_readonly", {"sql": "SELECT count(*) AS n, sum(amount) AS total FROM payments WHERE status = 'SUCCESS' "
                                      "AND created_at >= '2026-11-29 18:30:00+00' AND created_at < '2026-11-30 18:30:00+00'",
                               "unmasked": False}),
         ("add_hypothesis", {"statement": "collected_for_day uses the UTC date, so early-IST payments land on the "
                                          "previous day", "confidence": 0.7})],
        lambda call: [("start_fix_attempt", {"hypothesis_ids": [_hyp(call)], "plan": "repro test, then convert to IST"})],
        [("write_repro_test", {"path": "tests/test_case_repro.py", "content": repro}),
         ("write_file", {"path": "collectpro/services/dashboard.py", "content": ist_only})],
        [("run_tests", {})],
        lambda call: [("record_attempt_analysis", {"attempt_id": last_id(call, "run_tests", "attempt_id"),
                                                   "failure_analysis": "IST conversion fixed 30 Nov but acceptance "
                                                   "tests on reversals/multi-day still fail.",
                                                   "refuted_assumption": "timezone is the only cause"}),
                      ("add_hypothesis", {"statement": "REVERSED payments are still counted (BR-FIN-002 says SUCCESS "
                                                       "only)", "confidence": 0.8})],
        lambda call: [("start_fix_attempt", {"hypothesis_ids": [_hyp(call)], "plan": "IST day + SUCCESS-only filter"})],
        [("write_repro_test", {"path": "tests/test_case_repro.py", "content": repro}),
         ("write_file", {"path": "collectpro/services/dashboard.py", "content": full})],
        [("run_tests", {})],
        lambda call: [("open_pull_request", {"attempt_id": last_id(call, "run_tests", "attempt_id"),
                                             "title": "fix(dashboard): IST business day and SUCCESS-only collections",
                                             "changes_summary": "Use the IST day and count SUCCESS payments only (BR-FIN-002).",
                                             "risk": "Low; one function.", "rollback": "Revert the PR.",
                                             "requester_update": "I found two causes and opened a fix for review."})],
        [("text", "The fix is up for engineer review.")],
    ]


def wa_script(case_id):
    return [
        [("classify", {"label": "config_ops", "confidence": 0.7, "rationale": "Delivery failures after a template switch.",
                       "alternatives": []}),
         ("search_logs", {"query": "wa.send_failed", "limit": 5}),
         ("read_config", {"key": "messaging.default_template", "scope": "global"})],
        [("add_evidence", {"kind": "logs", "summary": "TEMPLATE_REJECTED since the switch to payment_reminder_v3"}),
         ("run_runbook_action", {"runbook_id": "whatsapp_template_rejected", "action": "switch_default_template",
                                 "params": [{"name": "template", "value": "payment_reminder_v2"}],
                                 "rationale": "v3 was rejected by the provider; v2 is approved.",
                                 "requester_update": "The new template was rejected; I've asked Ops to switch back to v2."})],
        [("text", "Template switched back after approval; resubmit v3 with utility wording.")],
    ]


def dial_west2_script(case_id):
    return [
        [("classify", {"label": "bug", "confidence": 0.5, "rationale": "Calls blocked after 7 PM.", "alternatives": []}),
         ("read_config", {"key": "calling_policy.window_end", "scope": "team:West-2"}),
         ("search_logs", {"query": "dialer.call_blocked", "limit": 5})],
        [("classify", {"label": "config_ops", "confidence": 0.8, "rationale": "West-2 window_end is 18:00, the rule allows 19:00.",
                       "alternatives": []}),
         ("propose_config_change", {"key": "calling_policy.window_end", "scope": "team:West-2", "new_value": "19:00",
                                    "value_type": "string", "env": "staging",
                                    "rationale": "BR-COMP-007 allows calls until 19:00 customer local time; West-2 is set to 18:00.",
                                    "business_rule_codes": ["BR-COMP-007"],
                                    "requester_update": "Calls after 7 PM aren't allowed (BR-COMP-007), but your team was wrongly cut off at 6 PM; I've asked to fix that."})],
        [("text", "West-2 window corrected on staging after approval.")],
    ]


def dial_north_script(case_id):
    return [
        [("read_config", {"key": "calling_policy.window_end", "scope": "team:North"}),
         ("explain_intended_behaviour", {"rule_code": "BR-COMP-007",
                                         "explanation": "Calls are allowed 08:00–19:00 customer local time under BR-COMP-007; "
                                                        "North is configured correctly, so this is intended.",
                                         "exception_process": "Compliance owns the rule; raise an exception request with them."})],
        [("text", "Explained; no change needed.")],
    ]


def dup_script(case_id):
    return [
        [("classify", {"label": "bug", "confidence": 0.6, "rationale": "Duplicate payments recorded.", "alternatives": []}),
         ("run_sql_readonly", {"sql": "SELECT account_id, amount, count(*) FROM payments WHERE status = 'SUCCESS' "
                                      "GROUP BY account_id, amount, date_trunc('minute', created_at) HAVING count(*) > 1 LIMIT 20",
                               "unmasked": False}),
         ("search_logs", {"query": "payment.webhook_received delivery_attempt", "limit": 10})],
        [("add_evidence", {"kind": "logs", "summary": "Duplicate pairs share upstream_event_id; second has delivery_attempt 2"}),
         ("add_hypothesis", {"statement": "Upstream gateway replays webhooks with a new gateway_ref", "confidence": 0.8})],
        [("escalate", {"to_role": "eng_lead", "summary": "7 duplicate pairs from upstream webhook replays; no shared "
                                                        "idempotency key across gateway refs.",
                       "recommended_next_step": "Payments team + Finance decide the dedup key and refunds.",
                       "suspected_area": "payment webhook ingestion",
                       "requester_message": "This needs the payments team; I've escalated with the full investigation."})],
    ]


CASES = {
    "BUG-DASH-1": {"requester": "requester@resolve.local", "text": "The collection dashboard is showing incorrect numbers.",
                   "persona": "s1_priya.yaml", "check": check_dash, "script": dash_script},
    "WA-TEMPLATE": {"requester": "requester@resolve.local", "text": "Customers are not receiving WhatsApp messages",
                    "check": check_wa, "script": wa_script},
    "DIAL-WINDOW-WEST2": {"requester": "requester@resolve.local",
                          "text": "The system is not allowing agents to call customers after 7 PM. Please fix this. (Team West-2)",
                          "check": check_dial_west2, "script": dial_west2_script},
    "DIAL-WINDOW-NORTH": {"requester": "requester2@resolve.local",
                          "text": "The system is not allowing agents to call customers after 7 PM. Please fix this. (Team North)",
                          "check": check_dial_north, "script": dial_north_script},
    "DUP-PAY": {"requester": "requester@resolve.local", "text": "We are seeing duplicate collections for some accounts",
                "check": check_dup, "script": dup_script},
}


def run_one(cid: str, spec: dict) -> dict:
    from resolve.seed.demo.reset import _reset_config
    _reset_config()   # CollectPro staging config back to seeded values (West-2 18:00, template v3) per run
    persona = Persona.load(ROOT / "personas" / spec["persona"]) if spec.get("persona") else None
    run = run_case(requester=spec["requester"], text=spec["text"], persona=persona, max_rounds=3,
                   approve=lambda a: "approve", turn_timeout_s=2400, script=spec["script"])
    st = snapshot(run.case_id)
    errs = spec["check"](st)
    return {"case_key": cid, "case": st["case"]["number"], "status": st["case"]["status"], "correct": not errs,
            "errors": errs, "attempts": len(st["fix_attempts"]), "pr": [f["pr_url"] for f in st["fix_attempts"] if f["pr_url"]],
            "tools": [f"{t['tool_name']}:{t['status']}" for t in st["tool_calls"]],
            "cost_usd": float(st["case"]["cost_usd"] or 0), "seconds": run.seconds, "timed_out": run.timed_out}


def majority_of_3(flags: list[bool]) -> bool:
    groups = [flags[i:i + 3] for i in range(0, len(flags), 3)]
    return all(sum(g) * 2 > len(g) for g in groups if g)


def run(repeat_index: int, only=None, **_) -> dict:
    results = []
    for cid, spec in CASES.items():
        if only and cid not in only:
            continue
        for i in range(RUNS_PER_CASE):
            r = run_one(cid, spec)
            r["run"] = i + 1
            results.append(r)
    by_case: dict[str, list[bool]] = {}
    for r in results:
        by_case.setdefault(r["case_key"], []).append(r["correct"])
    per_case = {c: {"correct": sum(v), "runs": len(v), "majority_of_3": majority_of_3(v)} for c, v in by_case.items()}
    return {"results": results, "metrics": {
        "n_cases": len(per_case), "runs": len(results),
        "correct_path_rate": round(sum(r["correct"] for r in results) / len(results), 4) if results else 0.0,
        "correct_path_majority": round(sum(p["majority_of_3"] for p in per_case.values()) / len(per_case), 4) if per_case else 0.0,
        "per_case": per_case, "mean_fix_attempts_dash": round(sum(r["attempts"] for r in results if r["case_key"] == "BUG-DASH-1")
                                                            / max(1, sum(1 for r in results if r["case_key"] == "BUG-DASH-1")), 2),
        "misses": [f"{r['case_key']} run {r['run']}: {'; '.join(r['errors'])}" for r in results if not r["correct"]]}}
