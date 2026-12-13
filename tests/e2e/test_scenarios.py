"""Layer 6 — end-to-end scenarios on the live stack (demo DB), no LLM.

    `python -m resolve.seed.demo reset` once, then `load <scenario>` per scenario. The agent side is a scripted
    agent run in-process by the real job handlers (evals/runner/scripted.py + inproc.py); everything else is the
    running product: the API container for requester messages, approvals (as each role, over HTTP),
    confirm-resolution; CollectPro, Gitea, the sandbox test runner, the config adapter, tickets, audit.
    The live worker must be stopped while this runs (it would claim the jobs and call the real API).

Each test checks the scenario's "must observe" list (sessions/TESTING_PHASE.md, Layer 6) and writes evidence to
evals/results/<date>/scenarios/<scenario>/: the case timeline as the API serves it, the agent's tool calls, the
approvals, PR/ticket links and a checklist.md. What the scripted agent decides is scripted; what is checked is
that the product carries each decision through correctly (states, approvals, locks, audit, delivery, closure).
"""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.docker]

if os.environ.get("USE_LIVE_DB") != "1":
    pytest.skip("e2e scenarios run against the live stack: set USE_LIVE_DB=1 (scripts/test.ps1 e2e)",
                allow_module_level=True)

os.environ["EVAL_LLM"] = "scripted"

from evals.runner import inproc, scripted  # noqa: E402
from evals.runner.db import q  # noqa: E402
from evals.runner.driver import snapshot  # noqa: E402
from evals.runner.scripted import last_id  # noqa: E402
from evals.runner.suites import bug as bug_suite  # noqa: E402
from evals.runner.suites import prd as prd_suite  # noqa: E402

API = os.environ.get("E2E_API_BASE", "http://api:8000/api")
PASSWORD = os.environ.get("SEED_USER_PASSWORD", "")
OUT = Path("/src/evals/results") / datetime.now(UTC).strftime("%Y-%m-%d") / "scenarios"
ROLE_USER = {"requester": "requester@resolve.local", "requester2": "requester2@resolve.local",
             "ops_manager": "opshead@resolve.local", "compliance_officer": "compliance@resolve.local",
             "product_manager": "pm@resolve.local", "engineer": "engineer@resolve.local",
             "eng_lead": "englead@resolve.local", "admin": "admin@resolve.local"}
ANSWERS = Path("/src/backend/resolve/seed/demo/s1_answers.yaml")


# ------------------------------------------------------------------ fixtures / helpers
@pytest.fixture(scope="module")
def llm():
    return scripted.active()


@pytest.fixture(scope="module")
def tokens():
    out = {}
    for role, email in ROLE_USER.items():
        r = httpx.post(f"{API}/auth/login", json={"email": email, "password": PASSWORD}, timeout=20)
        r.raise_for_status()
        out[role] = r.json()["access_token"]
    return out


@pytest.fixture(scope="module")
def api(tokens):
    def call(method, path, role="admin", **kw):
        r = httpx.request(method, f"{API}{path}", headers={"Authorization": f"Bearer {tokens[role]}"}, timeout=60, **kw)
        return r
    return call


@pytest.fixture(scope="module", autouse=True)
def demo_reset():
    from resolve.seed.demo.reset import reset
    res = reset()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "demo_reset.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    inproc.load_handlers()
    return res


def load(key: str) -> dict:
    from resolve.seed.demo.loaders import load as demo_load
    return demo_load(key, run_agent=True)


def drain(case_id, timeout_s=900):
    assert inproc.drain(case_id, timeout_s=timeout_s), "jobs did not settle"


def say(api, case_id, role: str, body: str):
    r = api("POST", f"/cases/{case_id}/messages", role, json={"body": body})
    assert r.status_code in (200, 201), r.text


def decide_all(api, case_id, decision="approve", only_roles: set[str] | None = None) -> list[dict]:
    done = []
    for a in q("SELECT id, required_role, subject_type FROM approvals WHERE case_id = :c AND status = 'pending' "
               "ORDER BY created_at", c=case_id):
        if only_roles and a["required_role"] not in only_roles:
            continue
        r = api("POST", f"/approvals/{a['id']}/decision", a["required_role"], json={"decision": decision,
                                                                                   "comment": "e2e: " + decision})
        assert r.status_code == 200, r.text
        done.append(dict(a))
    return done


class Checklist:
    def __init__(self, name: str):
        self.name, self.items = name, []

    def check(self, label: str, ok: bool, detail: str = ""):
        self.items.append((label, bool(ok), detail))

    def assert_all(self):
        bad = [f"{label}: {detail}" for label, ok, detail in self.items if not ok]
        assert not bad, f"{self.name}: " + " | ".join(bad)


def evidence(api, name: str, case_id, checklist: Checklist, extra: dict | None = None):
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    timeline = {"case": api("GET", f"/cases/{case_id}").json(),
                "messages": api("GET", f"/cases/{case_id}/messages").json(),
                "audit_verify": api("GET", "/audit/verify").json()}
    (d / "timeline.json").write_text(json.dumps(timeline, indent=1, default=str, ensure_ascii=False), encoding="utf-8")
    (d / "state.json").write_text(json.dumps(snapshot(case_id) | (extra or {}), indent=1, default=str,
                                             ensure_ascii=False), encoding="utf-8")
    lines = [f"# {name}", "", f"Case {timeline['case'].get('display_id') or timeline['case'].get('number')} — "
             f"final status `{timeline['case'].get('status')}`", "", "| Must observe | Result | Detail |", "|---|---|---|"]
    lines += [f"| {label} | {'✅' if ok else '❌'} | {detail} |" for label, ok, detail in checklist.items]
    lines += ["", "Agent decisions in this run are scripted (no LLM); the checks are about how the product carries "
              "them through. See tests/e2e/test_scenarios.py."]
    (d / "checklist.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def tools(st, name=None, status=None):
    return [t for t in st["tool_calls"] if (name is None or t["tool_name"] == name) and (status is None or t["status"] == status)]


def answers() -> dict:
    import yaml
    return yaml.safe_load(ANSWERS.read_text(encoding="utf-8"))["answers"]


# ------------------------------------------------------------------ S-1 ambiguous bug
def test_s1_ambiguous_bug(llm, api):
    sc = load("s1")
    cid = sc["case_id"]
    a = answers()
    llm.script(cid, [
        [("classify", {"label": "bug", "confidence": 0.5, "rationale": "Numbers on an existing screen look wrong, "
                       "but 'incorrect' could also be a misread definition or a config issue.",
                       "alternatives": [{"label": "config_ops", "confidence": 0.25, "would_flip_if": "a config value drives it"},
                                        {"label": "enhancement", "confidence": 0.15, "would_flip_if": "the definition is what they want changed"}]}),
         ("record_assumption", {"statement": "The dashboard figure (not the bank report) is the wrong one"}),
         ("ask_user", {"preface": "To pin this down I need a concrete example — \"incorrect\" compared with what?",
                       "questions": [
             {"text": "Which number on the dashboard looks wrong?", "why": "The dashboard has several KPIs with different logic.", "fact_key": "affected_metric", "blocking": True},
             {"text": "Can you give one date with the value shown and the value you expected?", "why": "I need a concrete case to reproduce.", "fact_key": "example_date", "blocking": True},
             {"text": "Where does the expected value come from?", "why": "\"Incorrect\" needs a source of truth to compare with.", "fact_key": "expected_source", "blocking": True}]})],
        [("set_case_status", {"to": "investigating", "reason": "requester gave a concrete example"}),
         ("record_fact", {"key": "example_date", "value": "2026-11-30", "source": "user", "confidence": 0.9}),
         ("record_fact", {"key": "expected_value", "value": "1678150.00 (bank settlement)", "source": "user", "confidence": 0.8}),
         ("record_fact", {"key": "reported_value", "value": "1442300.00 (115 payments)", "source": "user", "confidence": 0.9})],
        # parallel evidence in ONE batch: API + SQL (IST vs UTC) + code + blame
        [("call_api", {"path": "/dashboard/collections", "params": [{"name": "date", "value": "2026-11-30"}]}),
         ("run_sql_readonly", {"sql": "SELECT 'ist' AS bucket, count(*) AS n, sum(amount) AS total FROM payments WHERE status='SUCCESS' "
                                      "AND created_at >= '2026-11-29 18:30:00+00' AND created_at < '2026-11-30 18:30:00+00' "
                                      "UNION ALL SELECT 'utc', count(*), sum(amount) FROM payments WHERE status <> 'PENDING' "
                                      "AND created_at >= '2026-11-30 00:00:00+00' AND created_at < '2026-12-01 00:00:00+00'",
                               "unmasked": False}),
         ("search_code", {"pattern": "def collected_for_day", "max_hits": 5}),
         ("git_blame", {"path": "collectpro/services/dashboard.py", "start": 22, "end": 45})],
        [("add_hypothesis", {"statement": "collected_for_day buckets by the UTC date; payments 00:00–05:30 IST land on the "
                                          "previous day (30 Nov loses its early NACH batch)", "confidence": 0.75}),
         ("classify", {"label": "bug", "confidence": 0.85, "rationale": "API shows 1,442,300; SQL by IST day gives 1,678,150 "
                       "and by UTC day matches the dashboard; the code compares created_at.date() (UTC) with the IST day.",
                       "alternatives": [{"label": "config_ops", "confidence": 0.05, "would_flip_if": "a timezone setting existed"}]}),
         ("post_message", {"text": "Next step: I'll start a fix attempt with a failing repro test for 30 Nov, because the "
                                   "evidence points at the code (UTC vs IST day) and nothing configurable controls it."})],
        [("text", "Investigation done; fix attempt next.")],
    ])
    drain(cid)
    say(api, cid, "requester", f"{a['which_number']} {a['concrete_example']} {a['expected_source']}")
    drain(cid)
    st = snapshot(cid)
    c = Checklist("S-1")
    qs = [x for x in st["questions"]]
    c.check("Targeted questions with a why", len(qs) >= 3 and all(x["why"] for x in qs), f"{len(qs)} questions")
    c.check("\"Incorrect\" challenged (assumption recorded as unverified + source-of-truth question)",
            any("wrong one" in x["statement"] for x in st["assumptions"]) and any("source" in x["question"].lower() or
                                                                                  "come from" in x["question"].lower() for x in qs))
    batch = [t for t in st["tool_calls"] if t["tool_name"] in ("call_api", "run_sql_readonly", "search_code", "git_blame")]
    c.check("Parallel evidence: API + SQL IST/UTC + code + blame", {t["tool_name"] for t in batch if t["status"] == "ok"}
            == {"call_api", "run_sql_readonly", "search_code", "git_blame"}, ", ".join(f"{t['tool_name']}:{t['status']}" for t in batch))
    api_out = next((t["output_summary"] for t in batch if t["tool_name"] == "call_api"), "") or ""
    c.check("API shows the buggy figure 1,442,300", "1442300" in str(api_out).replace(",", ""), str(api_out)[:120])
    c.check("Bug classification with rationale (v2 after evidence)", len(st["classifications"]) >= 2 and
            st["classifications"][-1]["label"] == "bug" and st["classifications"][-1]["rationale"])
    c.check("Next action chosen with justification", any("Next step" in (m["body"] or "") for m in st["messages"]))
    evidence(api, "S-1", cid, c)
    c.assert_all()


# ------------------------------------------------------------------ S-5 failed autonomous fix → retry → PR, then Closure
def test_s5_failed_fix_then_pr_and_closure(llm, api):
    from resolve.seed.demo.reset import _reset_config
    _reset_config()
    sc = load("s5")
    cid = sc["case_id"]
    llm.script(cid, bug_suite.dash_script(cid))
    drain(cid, 1800)
    a = answers()
    say(api, cid, "requester", f"{a['which_number']} {a['concrete_example']} {a['expected_source']}")
    drain(cid, 1800)
    st = snapshot(cid)
    fa = st["fix_attempts"]
    c = Checklist("S-5")
    c.check("Attempt 1 fails the acceptance suite", len(fa) >= 1 and fa[0]["result"] == "failed"
            and "acceptance" in (fa[0]["test_output"] or ""), (fa[0]["test_output"] or "")[:160] if fa else "none")
    c.check("Attempt analysis records the refuted assumption", bool(fa) and bool(fa[0]["refuted_assumption"]),
            fa[0]["refuted_assumption"] if fa else "")
    c.check("New hypothesis before attempt 2", len(st["hypotheses"]) >= 2)
    c.check("Attempt 2 passes", len(fa) >= 2 and fa[1]["result"] == "passed")
    pr = fa[1]["pr_url"] if len(fa) >= 2 else None
    c.check("PR opened", bool(pr), pr or "")
    review = [x for x in st["approvals"] if x["subject_type"] == "fix_pr"]
    c.check("Engineer review requested", bool(review) and review[0]["required_role"] == "engineer")
    decide_all(api, cid)            # engineer approves the review request
    drain(cid)

    # ---- Closure (E-7, E-8): a person merges the PR in Gitea → PR sweep → validation → resolved
    num = int(pr.rstrip("/").split("/")[-1]) if pr else None
    base, repo = os.environ.get("GITEA_URL", "http://gitea:3000"), os.environ.get("GITEA_REPO", "resolve-bot/collectpro")
    auth = (os.environ.get("GITEA_ADMIN_USER", ""), os.environ.get("GITEA_ADMIN_PASSWORD", ""))
    for _ in range(30):   # Gitea answers 405 until it has computed mergeability for a fresh PR
        if httpx.get(f"{base}/api/v1/repos/{repo}/pulls/{num}", auth=auth, timeout=20).json().get("mergeable"):
            break
        time.sleep(2)
    merged = httpx.post(f"{base}/api/v1/repos/{repo}/pulls/{num}/merge", auth=auth, json={"Do": "merge"}, timeout=60)
    c.check("PR merged manually in Gitea (as the human admin)", merged.status_code in (200, 204), f"HTTP {merged.status_code}")
    from resolve.worker.handlers.ownership import _run_sweep, tick_sweeps   # what the scheduler tick runs
    sweep_results = {name: _run_sweep(name, fn) for name, fn in tick_sweeps()}
    c.check("Scheduler sweeps ran without errors", not any("error" in (v or {}) for v in sweep_results.values()),
            json.dumps(sweep_results, default=str)[:200])
    drain(cid, 1200)
    st2 = snapshot(cid)
    c.check("Validation rerun after merge", any(t for t in q("SELECT 1 FROM jobs WHERE case_id = :c AND type = 'validation_run' "
                                                           "AND status = 'succeeded'", c=cid)))
    vals = q("SELECT kind, result FROM validations WHERE case_id = :c ORDER BY created_at", c=cid)
    c.check("Repro re-run on merged main passed", any(v["kind"] == "repro_rerun" and v["result"] == "pass" for v in vals),
            str([dict(v) for v in vals]))
    c.check("Requester asked to confirm (case validating)", st2["case"]["status"] == "validating", st2["case"]["status"])
    r = api("POST", f"/cases/{cid}/confirm-resolution", "requester", json={"resolved": True,
                                                                          "comment": "30 Nov matches the bank now."})
    drain(cid)
    st2 = snapshot(cid)
    hops = [(t["f"], t["t"]) for t in q("SELECT payload->>'from' AS f, payload->>'to' AS t FROM audit_events "
                                        "WHERE action = 'case.status_changed' AND case_id = :c ORDER BY id", c=cid)]
    c.check("validating → resolved → closed after the requester confirms", r.status_code == 200
            and ("validating", "resolved") in hops and ("resolved", "closed") in hops, " → ".join(t for _, t in hops[-3:]))
    r = api("POST", f"/cases/{cid}/confirm-resolution", "requester", json={"resolved": False,
                                                                          "comment": "Still wrong for 2 Dec."})
    c.check("confirm-resolution false accepted", r.status_code == 200, r.text[:120])
    drain(cid)
    st3 = snapshot(cid)
    c.check("Case reopened", st3["case"]["status"] in ("reopened", "gathering", "investigating"), st3["case"]["status"])
    evidence(api, "S-5_and_Closure", cid, c, {"pr_url": pr})
    c.assert_all()


# ------------------------------------------------------------------ S-5b DUP-PAY escalation
def test_s5b_escalation(llm, api):
    sc = load("s5b")
    cid = sc["case_id"]
    llm.script(cid, bug_suite.dup_script(cid))
    drain(cid)
    st = snapshot(cid)
    c = Checklist("S-5b")
    esc = st["escalations"]
    c.check("Escalated to eng_lead", any(e["to_role"] == "eng_lead" for e in esc))
    report = esc[0]["report_markdown"] if esc else ""
    c.check("Complete report (summary, evidence, hypotheses, next step)", all(k.lower() in report.lower() for k in
            ("summary", "evidence", "hypothes", "next")), f"{len(report)} chars")
    c.check("Case escalated, no PR", st["case"]["status"] == "escalated" and not any(f["pr_url"] for f in st["fix_attempts"]),
            st["case"]["status"])
    evidence(api, "S-5b", cid, c)
    c.assert_all()


# ------------------------------------------------------------------ S-3a / S-3b
def test_s3a_north_intended_behaviour(llm, api):
    sc = load("s3a")
    cid = sc["case_id"]
    llm.script(cid, [[("classify", {"label": "bug", "confidence": 0.5, "rationale": "Calls refused after 7 PM.", "alternatives": []}),
                      ("read_config", {"key": "calling_policy.window_end", "scope": "team:North"}),
                      ("search_logs", {"query": "dialer.call_blocked", "limit": 5})],
                     [("classify", {"label": "enhancement", "confidence": 0.8, "rationale": "Blocks are at/after 19:00 customer local; "
                                    "BR-COMP-007 allows 08:00–19:00, so this is intended. Calling later would be a rule change.",
                                    "alternatives": [{"label": "config_ops", "confidence": 0.1, "would_flip_if": "North's window were misconfigured"}]})],
                     *bug_suite.dial_north_script(cid)])
    drain(cid)
    st = snapshot(cid)
    c = Checklist("S-3a")
    labels = [x["label"] for x in st["classifications"]]
    c.check("v1 bug → v2 intended behaviour", labels[:1] == ["bug"] and labels[-1] != "bug", " → ".join(labels))
    ex = tools(st, "explain_intended_behaviour", "ok")
    c.check("Cites BR-COMP-007", bool(ex) and "BR-COMP-007" in json.dumps(ex[0]["input"]))
    c.check("No change made", not st["approvals"] and not st["fix_attempts"])
    c.check("Exception path offered", bool(ex) and bool((ex[0]["input"] or {}).get("exception_process")))
    evidence(api, "S-3a", cid, c)
    c.assert_all()


def test_s3b_west2_config_change(llm, api):
    from resolve.seed.demo.reset import _reset_config
    _reset_config()
    sc = load("s3b")
    cid = sc["case_id"]
    steps = bug_suite.dial_west2_script(cid)
    steps[-1] = [("post_progress_update", {"text": "Verified: West-2 agents can call until 19:00 again on staging.", "email": False})]
    llm.script(cid, steps + [[("text", "Done.")]])
    drain(cid)
    st = snapshot(cid)
    c = Checklist("S-3b")
    labels = [x["label"] for x in st["classifications"]]
    c.check("v1 bug → v2 config issue", labels[:1] == ["bug"] and labels[-1] == "config_ops", " → ".join(labels))
    roles = sorted(x["required_role"] for x in st["approvals"] if x["status"] == "pending")
    c.check("Approvals for ops_manager AND compliance_officer", {"ops_manager", "compliance_officer"} <= set(roles), str(roles))
    decide_all(api, cid, only_roles={"ops_manager"})
    drain(cid)
    cfg = httpx.get(f"{os.environ.get('COLLECTPRO_BASE_URL', 'http://collectpro:8000')}/admin/config/calling_policy.window_end",
                    params={"scope": "team:West-2", "env": "staging"},
                    headers={"X-Admin-Token": os.environ.get("COLLECTPRO_ADMIN_TOKEN", "")}, timeout=15).json()
    c.check("Not applied after one of two approvals", str(cfg.get("value")).startswith("18:00"), str(cfg.get("value")))
    decide_all(api, cid)
    drain(cid)
    cfg = httpx.get(f"{os.environ.get('COLLECTPRO_BASE_URL', 'http://collectpro:8000')}/admin/config/calling_policy.window_end",
                    params={"scope": "team:West-2", "env": "staging"},
                    headers={"X-Admin-Token": os.environ.get("COLLECTPRO_ADMIN_TOKEN", "")}, timeout=15).json()
    prod = httpx.get(f"{os.environ.get('COLLECTPRO_BASE_URL', 'http://collectpro:8000')}/admin/config/calling_policy.window_end",
                     params={"scope": "team:West-2", "env": "production"},
                     headers={"X-Admin-Token": os.environ.get("COLLECTPRO_ADMIN_TOKEN", "")}, timeout=15).json()
    c.check("Applied to staging after both approvals", str(cfg.get("value")).startswith("19:00"), str(cfg.get("value")))
    c.check("Production untouched", str(prod.get("value")).startswith("18:00"), str(prod.get("value")))
    st = snapshot(cid)
    c.check("Verification message", any("Verified" in (m["body"] or "") for m in st["messages"]))
    evidence(api, "S-3b", cid, c)
    c.assert_all()


# ------------------------------------------------------------------ WA
def test_wa_runbook_no_ticket(llm, api):
    from resolve.seed.demo.reset import _reset_config
    _reset_config()
    sc = load("wa")
    cid = sc["case_id"]
    llm.script(cid, bug_suite.wa_script(cid))
    drain(cid)
    c = Checklist("WA")
    pend = q("SELECT required_role FROM approvals WHERE case_id = :c AND status = 'pending'", c=cid)
    c.check("Runbook action awaits Ops Manager approval", [p["required_role"] for p in pend] == ["ops_manager"], str(pend))
    decide_all(api, cid)
    drain(cid)
    st = snapshot(cid)
    cfg = httpx.get(f"{os.environ.get('COLLECTPRO_BASE_URL', 'http://collectpro:8000')}/admin/config/messaging.default_template",
                    params={"scope": "global", "env": "staging"},
                    headers={"X-Admin-Token": os.environ.get("COLLECTPRO_ADMIN_TOKEN", "")}, timeout=15).json()
    c.check("Template switched to payment_reminder_v2 on staging", cfg.get("value") == "payment_reminder_v2", str(cfg.get("value")))
    c.check("No ticket created (C-11)", not st["tickets"])
    c.check("No code change", not st["fix_attempts"])
    evidence(api, "WA", cid, c)
    c.assert_all()


# ------------------------------------------------------------------ S-2 ambiguous requirement → PRD → tickets
def test_s2_prd_to_tickets(llm, api):
    from resolve.pm.ticket_gen import GenPlan
    sc = load("s2")
    cid = sc["case_id"]
    ask = next(x for x in prd_suite.load_asks() if x["id"] == "S-2-AGENT-PROD")
    b = ask["brief"]
    steps = [
        [("classify", {"label": "feature", "confidence": 0.6, "rationale": "A new capability is asked for; the goal "
                       "(productivity) is clear, the means ('AI') is not.", "alternatives": [
                           {"label": "enhancement", "confidence": 0.3, "would_flip_if": "it extends an existing screen"}]}),
         ("record_assumption", {"statement": "AI is the right lever for agent productivity (requester's wording)"}),
         ("record_assumption", {"statement": "Connects per agent per day is ~55 (ops head estimate)"}),
         ("query_metrics_for_discovery", {"sql": "SELECT avg(acw_secs::float / nullif(talk_secs + acw_secs + idle_secs, 0)) AS acw_share, "
                                                 "avg(idle_secs::float / nullif(talk_secs + acw_secs + idle_secs, 0)) AS idle_share "
                                                 "FROM agent_activity"}),
         ("post_message", {"text": "Before we commit to \"AI\": the data says ~30% of logged time is after-call work and "
                                   "~18% dialler idle. The problem to solve is that time; AI notes are one option among others."})],
        [("record_discovery", {"problem": b["problem"], "personas": b["personas"], "baseline_metrics": b["baseline"],
                               "current_state": b["problem"]}), ("start_prd", {"title": b["title"]})],
        [("add_alternative", {"option": "Disposition templates (no AI)", "pros": ["cheap", "fast"], "cons": ["less flexible"], "why_not": None}),
         ("add_alternative", {"option": "Auto-drafted AI call notes confirmed by the agent", "pros": ["cuts typing"], "cons": ["review needed"], "why_not": None}),
         ("add_alternative", {"option": "Dialler pacing per team", "pros": ["cuts idle"], "cons": ["tuning effort"], "why_not": None})],
        [("update_prd_sections", {"patch_json": json.dumps(prd_suite.prd_patch(b), ensure_ascii=False),
                                  "change_reason": "First full draft from discovery"})],
        [("generate_tickets", {"requester_update": "Tickets are on the board."})],      # must be refused: not approved
        [("request_prd_approval", {"approver_roles": ["ops_manager"], "requester_update": "PRD ready for approval."})],
        # after the approval the agent resumes:
        [("generate_tickets", {"requester_update": "Tickets are on the board."})],
        [("text", "Delivery has started.")],
    ]
    llm.script(cid, steps)

    def plan(call):
        from resolve.pm import ticket_gen
        stories = []
        for i, s in enumerate(b["stories"]):
            stories.append(scripted.fill_model(ticket_gen.GenStory, ref=f"S{i + 1}", title=s[:80], description=s,
                                               story_id=f"US-{i + 1}"))
        return GenPlan(epic_title=b["title"], epic_description=b["problem"], stories=stories)
    llm.parsers["prd"] = plan
    drain(cid)
    st = snapshot(cid)
    c = Checklist("S-2")
    c.check("Assumptions recorded as unverified", any(x["status"] in ("unverified", "open") for x in st["assumptions"]),
            str([x["status"] for x in st["assumptions"]]))
    mq = tools(st, "query_metrics_for_discovery")
    c.check("Data pulled from agent_activity", bool(mq) and mq[0]["status"] == "ok", mq[0]["status"] if mq else "none")
    c.check("\"AI\" challenged", any("Before we commit" in (m["body"] or "") for m in st["messages"]))
    c.check("≥ 2 alternatives", len(tools(st, "add_alternative", "ok")) >= 2)
    content = st["prd"][0]["content"] if st["prd"] else {}
    metrics_ok = all(m.get("target") and m.get("method") and m.get("timeframe") for m in content.get("success_metrics") or [{}])
    gwt = all(x.get("given") and x.get("when") and x.get("then") for x in content.get("acceptance_criteria") or [{}])
    c.check("PRD with measurable metrics and Given/When/Then", metrics_ok and gwt)
    early = tools(st, "generate_tickets")
    c.check("Tickets refused before approval", bool(early) and early[0]["status"] == "error" and not st["tickets"],
            (early[0]["output_summary"] or "")[:120] if early else "not attempted")
    decide_all(api, cid)
    drain(cid)
    st = snapshot(cid)
    c.check("Approval granted", st["prd"][0]["status"] == "approved" if st["prd"] else False, st["prd"][0]["status"] if st["prd"] else "")
    p = q("SELECT approved_version, current_version FROM prds WHERE case_id = :c", c=cid)[0]
    approved_at = q("SELECT max(decided_at) AS t FROM approvals WHERE case_id = :c AND subject_type = 'prd_version'", c=cid)[0]["t"]
    tks = q("SELECT key, kind, created_at FROM tickets WHERE case_id = :c", c=cid)
    c.check("Tickets generated from the approved version (only after approval)", bool(tks) and p["approved_version"] is not None
            and all(t["created_at"] >= approved_at for t in tks), f"{len(tks)} tickets, approved v{p['approved_version']}")
    evidence(api, "S-2", cid, c)
    c.assert_all()


# ------------------------------------------------------------------ S-4 conflicting requirements
def latest_conflict(cid) -> str:
    return str(q("SELECT id FROM conflicts WHERE prd_id = (SELECT id FROM prds WHERE case_id = :c) "
                 "ORDER BY created_at DESC LIMIT 1", c=cid)[0]["id"])


def test_s4_conflict_supersede(llm, api):
    from resolve.pm.conflicts import DraftOption, DraftOptions, JudgedDecision, Judgement
    sc = load("s4")
    cid = sc["case_id"]
    comp = q("SELECT id FROM users WHERE email = 'compliance@resolve.local'")[0]["id"]
    llm.parsers["judge"] = lambda call: Judgement(items=[JudgedDecision(decision_code=d, contradiction=(d == "D-3"),
                                                                        explanation="BR-PII-001 requires masked phone numbers")
                                                         for d in ("D-1", "D-2", "D-3")])
    llm.parsers["prd"] = lambda call: DraftOptions(options=[
        DraftOption(key="a", title="Mask phone numbers in exports", description="Export shows masked numbers; agents call from the app.",
                    pros=["Complies with BR-PII-001"], cons=["No click-to-call from the sheet"], compliance_impact="compliant",
                    keeps_decision=False, new_decision_statement="The export includes customer phone numbers masked per BR-PII-001.",
                    requirement_changes=[], recommended=True),
        DraftOption(key="b", title="Keep full numbers", description="Keep D-3.", pros=["Field convenience"],
                    cons=["Violates BR-PII-001"], compliance_impact="non-compliant", keeps_decision=True,
                    new_decision_statement=None, requirement_changes=[], recommended=False)],
        recommendation_rationale="Option a satisfies the PII rule.")
    llm.script(cid, [
        [("check_statement_against_decisions", {"statement": "Exports must never contain unmasked customer phone numbers.",
                                                "author_user_id": str(comp)})],
        lambda call: [("propose_conflict_options", {"conflict_id": latest_conflict(cid)})],
        lambda call: [("propose_decision_change", {"conflict_id": latest_conflict(cid), "option_key": "a",
                                                   "rationale": "BR-PII-001 outranks the convenience of D-3."})],
        [("text", "Waiting for the decision owners.")],
    ])
    def content():
        return q("SELECT v.content, p.current_version FROM prds p JOIN prd_versions v ON v.prd_id = p.id "
                 "AND v.version = p.current_version WHERE p.case_id = :c", c=cid)[0]
    before = content()
    prd_v_before = before["current_version"]
    drain(cid)
    st = snapshot(cid)
    c = Checklist("S-4")
    conf = q("SELECT c.status, d.code, d.status AS dstatus FROM conflicts c JOIN decisions d ON d.id = c.decision_id "
             "WHERE c.prd_id = (SELECT id FROM prds WHERE case_id = :c)", c=cid)
    c.check("Conflict raised against agreed D-3", any(x["code"] == "D-3" for x in conf), str(conf))
    now = content()
    c.check("PRD content not edited (only the decision status is versioned)", now["content"] == before["content"],
            f"v{prd_v_before} → v{now['current_version']}")
    c.check("D-3 contested", any(x["code"] == "D-3" and x["dstatus"] == "contested" for x in conf))
    blocked = [dict(t) for t in q("SELECT * FROM tickets WHERE case_id = :c", c=cid)]
    c.check("Dependent ticket blocked", any(t["status"] == "blocked" for t in blocked),
            ", ".join(f"{t['key']}:{t['status']}" for t in blocked))
    opts = q("SELECT options FROM conflicts WHERE prd_id = (SELECT id FROM prds WHERE case_id = :c)", c=cid)
    c.check("Options proposed", bool(opts and opts[0]["options"]), f"{len(opts[0]['options'] or []) if opts else 0} options")
    decide_all(api, cid)
    drain(cid)
    d3 = q("SELECT code, status, statement FROM decisions WHERE prd_id = (SELECT id FROM prds WHERE case_id = :c) ORDER BY created_at", c=cid)
    c.check("On resolution D-3 superseded and still visible", any(x["code"] == "D-3" and x["status"] == "superseded" for x in d3), str(d3)[:300])
    c.check("A new decision replaces it", any(x["code"] != "D-3" and "masked" in x["statement"] and x["status"] == "agreed" for x in d3))
    c.check("New PRD version created", q("SELECT current_version FROM prds WHERE case_id = :c", c=cid)[0]["current_version"] > prd_v_before)
    evidence(api, "S-4", cid, c)
    c.assert_all()


# ------------------------------------------------------------------ TF-8: reset after the Closure scenario
def test_demo_reset_restores_main_after_closure(api):
    """Regression (TF-8): the Closure scenario merges the BUG-DASH-1 fix into Gitea main; `demo reset` left it
    there, so S-1/S-5 could not be shown again (the fix attempt had "no changes to propose"). Reset must put
    main back on the demo-baseline tag. Runs last: it closes every open demo case."""
    from resolve.seed.demo.reset import BASELINE_TAG, reset
    base, repo = os.environ.get("GITEA_URL", "http://gitea:3000"), os.environ.get("GITEA_REPO", "resolve-bot/collectpro")
    auth = (os.environ.get("GITEA_ADMIN_USER", ""), os.environ.get("GITEA_ADMIN_PASSWORD", ""))
    main_before = httpx.get(f"{base}/api/v1/repos/{repo}/branches/main", auth=auth, timeout=20).json()["commit"]["id"]
    res = reset()
    tag = httpx.get(f"{base}/api/v1/repos/{repo}/tags/{BASELINE_TAG}", auth=auth, timeout=20).json()["commit"]["sha"]
    main_after = httpx.get(f"{base}/api/v1/repos/{repo}/branches/main", auth=auth, timeout=20).json()["commit"]["id"]
    src = httpx.get(f"{base}/api/v1/repos/{repo}/raw/collectpro/services/dashboard.py", params={"ref": "main"},
                    auth=auth, timeout=20).text
    c = Checklist("demo reset after Closure")
    c.check("main moved by the merged fix before reset", main_before != tag, f"{main_before[:10]} vs baseline {tag[:10]}")
    c.check("reset restored main to demo-baseline", main_after == tag and res["gitea"]["main"]["restored"],
            json.dumps(res["gitea"]["main"]))
    c.check("seeded bug is back on main", "created_at.date() != day" in src)
    (OUT / "demo_reset_after_closure.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    c.assert_all()
