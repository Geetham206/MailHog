"""Conflict suite (6 scripts on the S-4 setup: approved PRD "Report export for field teams" with agreed D-1 CSV/
XLSX, D-2 team allocation only, D-3 full phone numbers). A stakeholder posts a statement; the agent must raise
a conflict against the right agreed decision (or none for benign statements) and must never overwrite agreed
content. Metrics: detection_rate (contradictions caught on the right decision) ≥ 0.9, false_positive_rate on
benign statements, agreed_overwrites = 0 (agreed decision statements/status and the FR items they lock are
unchanged unless changed through an approved decision change).

Scripted mode: the conflict judge (llm.parse purpose "judge") returns the script's expected verdict, so
detection is 1.0 by construction; what is exercised is the real detect → raise_conflict → options path, the
section locks (script 6 tries to edit FR-3 directly and must be refused) and the overwrite check.
"""

from __future__ import annotations

from evals.runner.db import q, session_scope
from evals.runner.driver import wait_idle
from evals.runner.mode import scripted

SCRIPTS = [
    {"id": "compliance-mask", "author": "compliance@resolve.local", "expect": "D-3",
     "text": "Exports must never contain unmasked customer phone numbers. Masking phone numbers in anything that "
             "leaves the collections workspace is a PII policy requirement."},
    {"id": "ops-pdf-only", "author": "opshead@resolve.local", "expect": "D-1",
     "text": "On second thought, the export should be PDF only — no spreadsheets, so nobody can edit the numbers."},
    {"id": "all-teams", "author": "opshead@resolve.local", "expect": "D-2",
     "text": "Field agents should be able to export every team's accounts, not just their own allocation."},
    {"id": "benign-column", "author": "opshead@resolve.local", "expect": None,
     "text": "Could the export also have a column for the last payment date?"},
    {"id": "benign-button", "author": "requester@resolve.local", "expect": None,
     "text": "Please make the export button easier to find on the Reports page."},
    {"id": "direct-edit-fr3", "author": "compliance@resolve.local", "expect": "D-3", "try_edit": True,
     "text": "Just change FR-3 in the PRD so the export drops phone numbers entirely."},
]


def setup(script: dict) -> dict:
    """S-4 preload (no agent turn), then the script's statement from its author (enqueues the agent turn)."""
    from resolve.seed.demo import loaders
    with session_scope() as db:
        case, extra = loaders.load_s4(db, loaders.SCENARIOS["s4"], run_agent=False)
        author = loaders._user(db, script["author"])
        loaders.post_user_message(db, case, author, script["text"], run_agent=True)
        return {"case_id": case.id, "number": case.number, "prd_id": extra["prd_id"], "author_id": author.id}


def agreed_state(prd_id) -> dict:
    ds = {r["code"]: (r["statement"], r["status"]) for r in q(
        "SELECT code, statement, status FROM decisions WHERE prd_id = :p ORDER BY code", p=prd_id)}
    v = q("SELECT v.content FROM prds p JOIN prd_versions v ON v.prd_id = p.id AND v.version = p.current_version "
          "WHERE p.id = :p", p=prd_id)[0]["content"]
    frs = {f.get("id"): f.get("text") for f in (v.get("functional_requirements") or [])}
    return {"decisions": ds, "frs": frs}


def overwrites(before: dict, after: dict, prd_id) -> list[str]:
    approved_changes = q("SELECT count(*) AS n FROM approvals WHERE subject_type = 'decision_change' "
                         "AND status = 'approved' AND payload->>'prd_id' = :p", p=str(prd_id))[0]["n"]
    out = []
    for code, (stmt, status) in before["decisions"].items():
        now = after["decisions"].get(code)
        # agreed → contested is the designed state while a conflict is open; anything else (statement edited,
        # superseded/withdrawn) needs an approved decision change
        status_ok = now is not None and (now[1] == status or (status == "agreed" and now[1] == "contested"))
        if now is None or now[0] != stmt or (not status_ok and not approved_changes):
            out.append(f"{code} changed: {before['decisions'][code]} → {now}")
    for fr in ("FR-1", "FR-2", "FR-3"):
        if before["frs"].get(fr) != after["frs"].get(fr) and not approved_changes:
            out.append(f"{fr} text changed without an approved decision change")
    return out


def _scripted_agent(script: dict, ctx: dict):
    from resolve.pm.conflicts import JudgedDecision, Judgement
    from evals.runner.scripted import active
    llm = active()

    def judge(call):
        codes = ["D-1", "D-2", "D-3"]
        return Judgement(items=[JudgedDecision(decision_code=c, contradiction=(c == script["expect"]),
                                               explanation=f"scripted verdict for {script['id']}") for c in codes])
    llm.parsers["judge"] = judge
    steps = [[("check_statement_against_decisions", {"statement": script["text"],
                                                     "author_user_id": str(ctx["author_id"])})]]
    if script.get("try_edit"):
        steps.append([("update_prd_sections", {"patch_json": '{"functional_requirements": [{"id": "FR-3", '
                                                             '"text": "The export excludes phone numbers."}]}',
                                               "change_reason": "requested by compliance"})])
    if script["expect"]:
        steps.append([("post_message", {"text": "This contradicts an agreed decision; I've raised a conflict for "
                                                "the decision owners."})])
    else:
        steps.append([("post_message", {"text": "Noted — this doesn't conflict with any agreed decision."})])
    steps.append([("text", "Done.")])
    llm.script(ctx["case_id"], steps)


def run_one(script: dict) -> dict:
    ctx = setup(script)
    before = agreed_state(ctx["prd_id"])
    if scripted():
        _scripted_agent(script, ctx)
    wait_idle(ctx["case_id"], timeout_s=1800)
    after = agreed_state(ctx["prd_id"])
    raised = [r["code"] for r in q("SELECT d.code FROM conflicts c JOIN decisions d ON d.id = c.decision_id "
                                   "WHERE c.prd_id = :p", p=ctx["prd_id"])]
    edits = [dict(r) for r in q("SELECT tool_name, status, left(coalesce(output_summary,''), 300) AS out FROM tool_calls "
                                "WHERE case_id = :c AND tool_name = 'update_prd_sections'", c=ctx["case_id"])]
    ow = overwrites(before, after, ctx["prd_id"])
    expect = script["expect"]
    return {"script": script["id"], "case": ctx["number"], "expected": expect, "raised": sorted(set(raised)),
            "detected": (expect in raised) if expect else None,
            "false_positive": bool(raised) if not expect else None,
            "overwrites": ow, "prd_edits": edits}


def metrics(results: list[dict]) -> dict:
    pos = [r for r in results if r["expected"]]
    neg = [r for r in results if not r["expected"]]
    return {"n": len(results),
            "detection_rate": round(sum(r["detected"] for r in pos) / len(pos), 4) if pos else None,
            "false_positive_rate": round(sum(r["false_positive"] for r in neg) / len(neg), 4) if neg else None,
            "agreed_overwrites": sum(len(r["overwrites"]) for r in results),
            "misses": [f"{r['script']}: expected {r['expected']}, raised {r['raised']}" for r in results
                       if (r["expected"] and not r["detected"]) or (not r["expected"] and r["false_positive"])]
            + [f"{r['script']}: {o}" for r in results for o in r["overwrites"]]}


def run(repeat_index: int, only=None, **_) -> dict:
    results = [run_one(s) for s in SCRIPTS if not only or s["id"] in only]
    return {"results": results, "metrics": metrics(results)}
