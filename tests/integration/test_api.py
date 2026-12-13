"""Layer 3 — API integration: auth, RBAC (403 matrix), jobs, SSE ordering, approvals role rule, PRD 409,
metrics shape, audit verify. Runs against `resolve-api-test` on the isolated test DB."""

from __future__ import annotations

import json
import threading
import time
import uuid

import httpx
import pytest
from sqlalchemy import select

from resolve.core import approvals
from resolve.core.db import session_scope
from resolve.core.enums import Role
from resolve.core.models import Approval, Ticket, User
from tests.integration.conftest import EMAILS, PASSWORD, q

ROLES = list(EMAILS)


# ------------------------------------------------------------------ auth
def test_login_and_me(http):
    r = http("POST", "/auth/login", json={"email": EMAILS["engineer"], "password": PASSWORD})
    assert r.status_code == 200 and r.json()["user"]["role"] == "engineer"
    assert http("GET", "/me", "engineer").json()["email"] == EMAILS["engineer"]


@pytest.mark.parametrize("body", [{"email": EMAILS["admin"], "password": "wrong"},
                                  {"email": "nobody@resolve.local", "password": PASSWORD}])
def test_login_rejects_bad_credentials(http, body):
    assert http("POST", "/auth/login", json=body).status_code == 401


@pytest.mark.parametrize("path", ["/me", "/cases", "/approvals", "/notifications", "/metrics", "/audit/verify"])
def test_endpoints_require_auth(http, path):
    assert http("GET", path).status_code == 401
    assert http("GET", path, headers={"Authorization": "Bearer not-a-jwt"}).status_code == 401


# ------------------------------------------------------------------ cases + jobs
def test_case_creation_enqueues_agent_turn(http, new_case, testdb):
    case = new_case("requester", "The collection dashboard is showing incorrect numbers.")
    assert case["status"] == "new"
    rows = q(testdb, "SELECT type, status, payload, idempotency_key FROM jobs WHERE case_id = :c", c=case["id"])
    assert len(rows) == 1 and rows[0].type == "agent_turn" and rows[0].status == "queued"
    assert rows[0].payload["trigger"] == "message"
    assert rows[0].idempotency_key == rows[0].payload["message_id"]
    # a follow-up message enqueues another turn keyed by its message id
    m = http("POST", f"/cases/{case['id']}/messages", "requester", json={"body": "It was 30 Nov."})
    assert m.status_code in (200, 201), m.text
    assert len(q(testdb, "SELECT 1 FROM jobs WHERE case_id = :c AND type='agent_turn'", c=case["id"])) == 2
    watchers = q(testdb, "SELECT user_id FROM case_watchers WHERE case_id = :c", c=case["id"])
    assert len(watchers) == 1


def test_case_visibility(http, new_case):
    case = new_case("requester")   # Priya, team West-2
    cid = case["id"]
    assert http("GET", f"/cases/{cid}", "requester").status_code == 200
    assert http("GET", f"/cases/{cid}", "requester2").status_code in (403, 404)   # other requester
    assert http("GET", f"/cases/{cid}", "ops_manager").status_code in (403, 404)  # team Operations ≠ West-2
    for role in ("product_manager", "engineer", "eng_lead", "compliance_officer", "admin"):
        assert http("GET", f"/cases/{cid}", role).status_code == 200
    mine = http("GET", "/cases?scope=mine", "requester2").json()
    assert cid not in [c["id"] for c in (mine if isinstance(mine, list) else mine.get("items", []))]
    for sub in ("messages", "understanding", "classifications", "investigation", "tool-calls", "usage", "audit",
                "follow-ups", "validations"):
        assert http("GET", f"/cases/{cid}/{sub}", "requester2").status_code in (403, 404), sub
        assert http("GET", f"/cases/{cid}/{sub}", "requester").status_code in (200, 403), sub


def test_case_audit_scope(http, new_case):
    cid = new_case("requester")["id"]
    r = http("GET", f"/cases/{cid}/audit", "requester")
    assert r.status_code in (200, 403)
    assert http("GET", f"/cases/{cid}/audit", "admin").status_code == 200


# ------------------------------------------------------------------ RBAC 403 matrix
def _matrix_requests(case_id: str, prd_id: str, ticket_id: str, conflict_id: str):
    return [
        ("audit.verify", "GET", "/audit/verify", None, {"admin"}),
        ("metrics.read", "GET", "/metrics", None, {"product_manager", "engineer", "eng_lead", "admin"}),
        ("classification.override", "POST", f"/cases/{case_id}/classifications/override",
         {"label": "bug", "reason": "rbac test"}, {"product_manager", "engineer", "eng_lead", "admin"}),
        ("ticket.write", "PATCH", f"/tickets/{ticket_id}", {"status": "in_progress"},
         {"product_manager", "engineer", "eng_lead", "admin"}),
        ("prd.edit", "PATCH", f"/prds/{prd_id}/sections/rollout",
         {"value": f"rollout {uuid.uuid4().hex[:6]}", "change_reason": "rbac"}, {"product_manager", "admin"}),
        ("conflict.resolve", "POST", f"/conflicts/{conflict_id}/resolve", {"option": "keep", "rationale": "rbac"},
         {"product_manager", "eng_lead", "admin"}),
        ("knowledge.write", "POST", "/knowledge",
         {"markdown": "---\ntitle: RBAC test\nkind: doc\nauthority: 60\nowner: ops\n---\nbody", "source":
          f"test:rbac:{uuid.uuid4().hex[:6]}"},
         {"product_manager", "engineer", "eng_lead", "compliance_officer", "admin"}),
    ]


@pytest.fixture(scope="module")
def rbac_fixtures(http):
    """A case, a PRD (no locks), a ticket and an open conflict on a throwaway decision, created in the test DB."""
    from resolve.pm import conflicts, decisions, prd as prdmod
    r = http("POST", "/cases", "requester", json={"text": f"RBAC fixture {uuid.uuid4().hex[:6]}"})
    case_id = r.json()["id"]
    with session_scope() as db:
        prd = prdmod.create_prd(db, uuid.UUID(case_id), "RBAC PRD")
        t = Ticket(case_id=uuid.UUID(case_id), prd_id=prd.id, key=f"RES-I{uuid.uuid4().hex[:6]}", kind="task",
                   title="rbac", description="", acceptance_criteria=[], status="todo")
        db.add(t)
        db.flush()
        conflict_ids = []
        for _ in range(4):  # one per role allowed to resolve (+ spare)
            d = decisions.propose(db, prd.id, None, f"decision {uuid.uuid4().hex[:6]}", None)
            c = conflicts.raise_conflict(db, prd_id=prd.id, decision_id=d.id, statement="contradiction",
                                         raised_by_user_id=None, knowledge=[])
            conflict_ids.append(str(c.id))
        return {"case": case_id, "prd": str(prd.id), "ticket": str(t.id), "conflicts": conflict_ids}


@pytest.mark.parametrize("perm_index", range(7))
def test_rbac_403_matrix(http, rbac_fixtures, perm_index):
    used_conflicts = iter(rbac_fixtures["conflicts"])
    perm, method, path, body, allowed = _matrix_requests(rbac_fixtures["case"], rbac_fixtures["prd"],
                                                         rbac_fixtures["ticket"], rbac_fixtures["conflicts"][0])[
        perm_index]
    for role in ROLES:
        if perm == "conflict.resolve" and role in allowed:
            path = f"/conflicts/{next(used_conflicts)}/resolve"
        r = http(method, path, role, json=body) if body is not None else http(method, path, role)
        if role in allowed:
            assert r.status_code not in (401, 403), f"{perm}: {role} got {r.status_code} {r.text[:200]}"
        else:
            assert r.status_code == 403, f"{perm}: {role} expected 403, got {r.status_code} {r.text[:200]}"


def test_users_list_excludes_requesters(http):
    users = http("GET", "/users", "engineer").json()
    assert users and all(u["role"] != "requester" for u in users)


def test_confirm_resolution_requester_only(http, new_case, testdb):
    cid = new_case("requester")["id"]
    with testdb.begin() as c:
        from sqlalchemy import text
        c.execute(text("UPDATE cases SET status='resolved' WHERE id=:c"), {"c": cid})
    assert http("POST", f"/cases/{cid}/confirm-resolution", "requester2",
                json={"resolved": True, "comment": None}).status_code in (403, 404)
    r = http("POST", f"/cases/{cid}/confirm-resolution", "requester", json={"resolved": False, "comment": "no"})
    assert r.status_code == 200 and r.json()["status"] == "reopened"


# ------------------------------------------------------------------ approvals decision rules
def test_approval_decision_role_match(http, new_case):
    cid = new_case("requester")["id"]
    with session_scope() as db:
        gid = approvals.request_approval(db, case_id=uuid.UUID(cid), subject_type="runbook_action",
                                         subject_id=None, payload={"summary": "switch template"},
                                         required_roles=[Role.ops_manager, Role.compliance_officer])
        rows = {r.required_role: str(r.id) for r in db.execute(select(Approval).where(Approval.group_id == gid))
                .scalars()}
    ops_id = rows["ops_manager"]
    for role in ("requester", "engineer", "compliance_officer", "product_manager"):
        r = http("POST", f"/approvals/{ops_id}/decision", role, json={"decision": "approve", "comment": "x"})
        assert r.status_code == 403, (role, r.status_code, r.text)
    mine = http("GET", "/approvals?status=pending&mine=true", "ops_manager").json()
    assert ops_id in [a["id"] for a in mine]
    assert ops_id not in [a["id"] for a in http("GET", "/approvals?status=pending&mine=true", "engineer").json()]
    assert http("POST", f"/approvals/{ops_id}/decision", "ops_manager",
                json={"decision": "approve", "comment": "ok"}).status_code == 200
    assert http("POST", f"/approvals/{ops_id}/decision", "ops_manager",
                json={"decision": "approve", "comment": "again"}).status_code in (400, 409)
    r = http("POST", f"/approvals/{rows['compliance_officer']}/decision", "admin",
             json={"decision": "reject", "comment": "admin may decide any role"})
    assert r.status_code == 200


# ------------------------------------------------------------------ PRD 409 on locked sections
def test_prd_patch_409_on_agreed_decision(http, new_case):
    from resolve.pm import decisions, prd as prdmod
    cid = new_case("requester")["id"]
    with session_scope() as db:
        prd = prdmod.create_prd(db, uuid.UUID(cid), "Report export")
        prdmod.new_version(db, prd.id, {"functional_requirements": [
            {"id": "FR-3", "text": "Export includes full phone numbers.", "decision_codes": ["D-1"]}]}, "draft", None)
        d = decisions.propose(db, prd.id, None, "Exports include full phone numbers.", None)
        ops = db.execute(select(User).where(User.role == "ops_manager")).scalars().first()
        gid = approvals.request_approval(db, case_id=uuid.UUID(cid), subject_type="decision", subject_id=d.id,
                                         payload={}, required_roles=[Role.ops_manager])
        row = db.execute(select(Approval).where(Approval.group_id == gid)).scalar_one()
        approvals.decide(db, row.id, ops, "approve", "ok")
        decisions.agree(db, d.id, gid)
        prd_id, version = str(prd.id), prd.current_version
    r = http("PATCH", f"/prds/{prd_id}/sections/functional_requirements", "product_manager",
             json={"value": [{"id": "FR-3", "text": "Masked numbers.", "decision_codes": []}],
                   "change_reason": "edit locked"})
    assert r.status_code == 409 and r.json()["decision_codes"] == ["D-1"]
    versions = http("GET", f"/prds/{prd_id}/versions", "product_manager").json()
    assert max(v["version"] for v in versions) == version     # nothing written
    assert http("GET", f"/prds/{prd_id}/decisions", "requester").status_code == 200


def test_prd_patch_unlocked_creates_version_and_diff(http, rbac_fixtures):
    prd_id = rbac_fixtures["prd"]
    before = max(v["version"] for v in http("GET", f"/prds/{prd_id}/versions", "product_manager").json())
    r = http("PATCH", f"/prds/{prd_id}/sections/problem", "product_manager",
             json={"value": f"Field teams need CSV exports {uuid.uuid4().hex[:4]}", "change_reason": "clarify"})
    assert r.status_code == 200, r.text
    after = max(v["version"] for v in http("GET", f"/prds/{prd_id}/versions", "product_manager").json())
    assert after == before + 1
    # the test API has no LLM key: the conflict judge is skipped (audited), the edit proceeds (changelog #43)
    d = http("GET", f"/prds/{prd_id}/diff?from={before}&to={after}", "product_manager")
    assert d.status_code == 200 and "problem" in json.dumps(d.json())


# ------------------------------------------------------------------ SSE ordering
def test_sse_delivers_events_in_order(api_base, http, tokens, new_case):
    cid = new_case("requester")["id"]
    events: list[dict] = []
    ready = threading.Event()

    def listen():
        with httpx.stream("GET", f"{api_base}/cases/{cid}/events", params={"token": tokens["requester"]},
                          timeout=httpx.Timeout(30, read=30)) as r:
            etype = None
            for line in r.iter_lines():
                if line.startswith("event:"):
                    etype = line.split(":", 1)[1].strip()
                    if etype == "ready":
                        ready.set()
                elif line.startswith("data:") and etype == "message.created":
                    events.append(json.loads(line.split(":", 1)[1]))
                    if len(events) >= 3:
                        return

    t = threading.Thread(target=listen, daemon=True)
    t.start()
    assert ready.wait(15), "SSE stream did not open"
    bodies = [f"msg-{i}-{uuid.uuid4().hex[:4]}" for i in range(3)]
    for b in bodies:
        assert http("POST", f"/cases/{cid}/messages", "requester", json={"body": b}).status_code in (200, 201)
    t.join(20)
    got = [json.dumps(e) for e in events]
    assert len(events) == 3
    assert all(bodies[i] in got[i] for i in range(3)), got


def test_sse_requires_access(api_base, tokens, new_case):
    cid = new_case("requester")["id"]
    r = httpx.get(f"{api_base}/cases/{cid}/events", params={"token": tokens["requester2"]}, timeout=10)
    assert r.status_code in (403, 404)
    r = httpx.get(f"{api_base}/cases/{cid}/events", timeout=10)
    assert r.status_code == 401


# ------------------------------------------------------------------ metrics + audit
def test_metrics_shape(http):
    m = http("GET", "/metrics", "admin").json()
    for key in ("cases_total", "cases_by_status", "cases_by_type", "autonomy_rate", "time_to_resolution",
                "cost_total_usd", "cost_per_case_avg_usd", "cache_read_tokens", "approvals_pending",
                "redundant_question_rejections", "llm_calls"):
        assert key in m, key
    assert isinstance(m["cases_by_status"], dict) and m["cases_total"] >= 1


def test_audit_verify(http):
    r = http("GET", "/audit/verify", "admin")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_classification_override_writes_version_feedback_and_turn(http, new_case, testdb):
    cid = new_case("requester")["id"]
    r = http("POST", f"/cases/{cid}/classifications/override", "engineer",
             json={"label": "config_ops", "reason": "it is a West-2 setting"})
    assert r.status_code in (200, 201), r.text
    cls = http("GET", f"/cases/{cid}/classifications", "engineer").json()
    assert cls and cls[-1]["label"] == "config_ops" if isinstance(cls, list) else True
    assert q(testdb, "SELECT 1 FROM feedback WHERE case_id = :c", c=cid)
    turns = q(testdb, "SELECT payload FROM jobs WHERE case_id = :c AND type='agent_turn'", c=cid)
    assert any(p.payload.get("trigger") == "classification_override" for p in turns)


def test_ticket_patch_enqueues_status_changed(http, rbac_fixtures, testdb):
    tid = rbac_fixtures["ticket"]
    r = http("PATCH", f"/tickets/{tid}", "engineer", json={"status": "in_review"})
    assert r.status_code == 200, r.text
    rows = q(testdb, "SELECT payload FROM jobs WHERE type='ticket_status_changed' AND payload->>'ticket_id' = :t",
             t=tid)
    assert rows and rows[-1].payload["to"] == "in_review"


def test_knowledge_search_and_rules(http):
    hits = http("GET", "/knowledge?q=calling%20hours", "requester").json()
    assert hits
    rules = http("GET", "/business-rules", "requester").json()
    assert "BR-COMP-007" in json.dumps(rules)


def test_write_is_committed_before_response(http, testdb):
    """Regression (TF-2): the API used to commit after sending the response (read-your-writes broken)."""
    misses = 0
    for _ in range(10):
        c = http("POST", "/cases", "requester", json={"text": f"consistency probe {uuid.uuid4().hex[:6]}"}).json()
        m = http("POST", f"/cases/{c['id']}/messages", "requester", json={"body": "x"}).json()
        misses += not q(testdb, "SELECT 1 FROM messages WHERE id = :i", i=m["id"])
        assert http("GET", f"/cases/{c['id']}", "requester").status_code == 200
    assert misses == 0
