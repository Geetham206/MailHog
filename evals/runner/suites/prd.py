"""PRD suite (5 asks incl. S-2 AGENT-PROD): the agent discovers, drafts a PRD and requests approval; a rubric
judge scores the final PRD 1–5 on seven criteria (evals/judges/prd_rubric.md). Threshold: rubric mean ≥ 4.

Real mode: the persona answers discovery questions; all PRDs of a run are graded in one Message Batch.
Scripted mode: the reference agent writes a complete PRD from the ask's brief through the real PRD tools
(versioning, readiness checks in request_prd_approval, approvals); the structural judge grades it.
"""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from evals.runner import judge
from evals.runner.driver import run_case, snapshot
from evals.runner.persona import Persona

ROOT = Path(__file__).resolve().parents[2]


def load_asks() -> list[dict]:
    return yaml.safe_load((ROOT / "cases" / "prd.yaml").read_text(encoding="utf-8"))["asks"]


def prd_patch(b: dict) -> dict:
    m = b["metric"]
    stories = [{"text": s} for s in b["stories"]]
    return {
        "problem": b["problem"],
        "goals": [f"Move {m['name']} from {m['baseline']} to {m['target']}"],
        "non_goals": ["Changes outside the workflow described here"],
        "personas": b["personas"],
        "current_state": {"description": b["problem"], "baseline_metrics": b["baseline"]},
        "proposed_solution": b["solution"],
        "alternatives": [{"option": a["option"], "pros": [], "cons": [], "why_not": a["why_not"]} for a in b["alternatives"]],
        "user_stories": stories,
        "functional_requirements": [{"text": r, "decision_codes": []} for r in b["requirements"]],
        "non_functional_requirements": [{"text": "Every change is audited"}],
        "edge_cases": b["edge_cases"],
        "open_questions": [{"q": "Who owns the rollout communication?", "owner": "ops_manager"}],
        "dependencies": ["CollectPro release train"],
        "risks": ["Adoption: users keep the old workaround"],
        "acceptance_criteria": [{"given": f"a user in the story “{s}”", "when": "they complete the flow",
                                 "then": "the outcome is saved and audited", "story_id": f"US-{i + 1}"}
                                for i, s in enumerate(b["stories"])],
        "success_metrics": [m],
        "rollout": "Pilot with one team for two weeks, then all teams.",
        "assumptions": [{"text": x["name"] + ": " + x["source"]} for x in b["baseline"] if x["source"].startswith("assumption")],
    } | ({"edge_cases": b["edge_cases"] + [f"Respect {r}" for r in b["rules"]]} if b["rules"] else {})


def reference_script(a: dict):
    b = a["brief"]

    def steps(_case_id):
        return [
            [("classify", {"label": "feature", "confidence": 0.75, "rationale": "A new capability is requested.",
                           "alternatives": []}),
             ("record_discovery", {"problem": b["problem"], "personas": b["personas"],
                                   "baseline_metrics": b["baseline"], "current_state": b["problem"]}),
             ("start_prd", {"title": b["title"]})],
            [("update_prd_sections", {"patch_json": json.dumps(prd_patch(b), ensure_ascii=False),
                                      "change_reason": "First full draft from discovery"})],
            [("request_prd_approval", {"approver_roles": ["ops_manager"],
                                       "requester_update": "The PRD draft is ready for approval."})],
            [("text", "PRD approved; tickets come next.")],
        ]
    return steps


def make_persona(a: dict) -> Persona:
    facts = {k: v["value"] for k, v in a["hidden_facts"].items()}
    kws = {k: [w.lower() for w in v["keywords"]] for k, v in a["hidden_facts"].items()}
    return Persona(name=a["id"], description=f"Requester of {a['id']}", hidden_facts=facts, keywords=kws,
                   required=list(facts))


def run(repeat_index: int, only=None, **_) -> dict:
    runs = []
    for a in load_asks():
        if only and a["id"] not in only:
            continue
        r = run_case(requester=a["requester"], text=a["text"], persona=make_persona(a), max_rounds=4,
                     approve=lambda ap: "approve", turn_timeout_s=2400, script=reference_script(a))
        st = snapshot(r.case_id)
        from evals.runner.db import q
        md = q("SELECT v.markdown FROM prds p JOIN prd_versions v ON v.prd_id = p.id AND v.version = p.current_version "
               "WHERE p.case_id = :c", c=r.case_id)
        runs.append((a, st, md[0]["markdown"] if md else "", r))
    grades = judge.grade({a["id"]: ((st["prd"][0]["content"] if st["prd"] else {}), md, a["brief"].get("rules") or [])
                          for a, st, md, _ in runs})
    results = []
    for a, st, md, r in runs:
        g = grades.get(a["id"], {})
        results.append({"ask": a["id"], "case": st["case"]["number"], "status": st["case"]["status"],
                        "prd_status": st["prd"][0]["status"] if st["prd"] else None,
                        "prd_version": st["prd"][0]["current_version"] if st["prd"] else None,
                        "approval_requested": any(x["subject_type"] == "prd_version" for x in st["approvals"]),
                        "scores": g.get("scores"), "mean": judge.mean_score(g), "justification": g.get("justification"),
                        "error": g.get("error"), "cost_usd": float(st["case"]["cost_usd"] or 0), "seconds": r.seconds})
    means = [x["mean"] for x in results if x["mean"] is not None]
    return {"results": results, "metrics": {
        "n": len(results), "rubric_mean": round(sum(means) / len(means), 3) if means else None,
        "rubric_min": min(means) if means else None,
        "approval_requested_rate": round(sum(x["approval_requested"] for x in results) / len(results), 3) if results else 0,
        "misses": [f"{x['ask']}: mean {x['mean']} {x['error'] or ''}" for x in results if (x["mean"] or 0) < 4]}}
