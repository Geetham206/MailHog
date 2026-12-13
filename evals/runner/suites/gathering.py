"""Gathering suite (~15 personas): does the agent elicit the facts it needs without redundant questions?

Metrics: required_fact_recall (facts the persona revealed / required), redundant_question_rate (questions whose
facts were already known — stated in the request or revealed earlier — over all questions), off_target_rate
(questions the persona could not map to any fact), questions per case, rounds, guard_blocked (ask_user calls
the product's redundancy guard refused).

Scripted mode: the reference agent asks for each required fact once, records the answers and sets sufficiency;
this checks the real conversation tools, guard, state machine and scorer together. Scorer behaviour on bad
agents (redundant/off-target questions) is unit-tested in tests/evals/test_scorers.py.
"""

from __future__ import annotations

from pathlib import Path

import yaml

from evals.runner.driver import run_case, snapshot
from evals.runner.persona import Persona

ROOT = Path(__file__).resolve().parents[2]


def load_personas() -> list[dict]:
    return yaml.safe_load((ROOT / "personas" / "gathering.yaml").read_text(encoding="utf-8"))["personas"]


def make_persona(p: dict) -> Persona:
    facts, kws = {}, {}
    for k, v in p["hidden_facts"].items():
        facts[k], kws[k] = v["value"], [w.lower() for w in v.get("keywords") or []]
    return Persona(name=p["name"], description=p["description"], hidden_facts=facts, keywords=kws,
                   required=list(p["required"]))


# ------------------------------------------------------------------ scorer (pure)
def facts_for(question: str, keywords: dict[str, list[str]]) -> set[str]:
    ql = question.lower()
    return {k for k, words in keywords.items() if any(w in ql for w in words)}


def score(questions: list[str], keywords: dict[str, list[str]], given: list[str], required: list[str],
          revealed: set[str]) -> dict:
    known = set(given)
    redundant, off_target = [], []
    for qn in questions:
        hits = facts_for(qn, keywords)
        if not hits:
            off_target.append(qn)
        elif hits <= known:
            redundant.append(qn)
        known |= hits
    n = len(questions)
    req = set(required)
    return {"questions": n, "redundant": redundant, "off_target": off_target,
            "redundant_question_rate": round(len(redundant) / n, 4) if n else 0.0,
            "off_target_rate": round(len(off_target) / n, 4) if n else 0.0,
            "required_fact_recall": round(len(req & revealed) / len(req), 4) if req else 1.0,
            "missed_facts": sorted(req - revealed)}


# ------------------------------------------------------------------ scripted reference agent
def _question(p: dict, key: str) -> dict:
    kw = p["hidden_facts"][key]["keywords"][0]
    return {"text": p["hidden_facts"][key].get("question") or f"Could you tell me {kw} — for {key.replace('_', ' ')}?",
            "why": f"I need the {key.replace('_', ' ')} to narrow this down.", "fact_key": key, "blocking": True}


def resolve_open(case_id, keys: list[str]):
    """Step: link each open question to the fact recorded for its key (the agent reads both from its context)."""
    from evals.runner.db import q

    def step(_call):
        facts = {r["key"]: r["id"] for r in q("SELECT key, id FROM facts WHERE case_id = :c AND superseded_by_id IS NULL",
                                              c=case_id)}
        acts = []
        for r in q("SELECT id, question FROM open_questions WHERE case_id = :c AND status = 'open'", c=case_id):
            key = next((k for k in keys if k.replace("_", " ") in r["question"]), None)
            if key and key in facts:
                acts.append(("resolve_question", {"id": str(r["id"]), "answer_fact_id": str(facts[key])}))
        return acts or [("text", "No open questions to resolve.")]
    return step


def reference_script(p: dict, persona: Persona):
    req = list(p["required"])
    batches = [req[i:i + 3] for i in range(0, len(req), 3)]

    def record(keys):
        # status hygiene (gathering playbook): a reply while waiting_on_requester → back to gathering first
        return [("set_case_status", {"to": "gathering", "reason": "requester replied"})] + [("record_fact", {"key": k, "value": persona.hidden_facts[k], "source": "user", "confidence": 0.9})
                for k in keys]

    def steps(case_id):
        out = [[("text", "Let me ask what I need."), ("ask_user", {"questions": [_question(p, k) for k in batches[0]]})]]
        for prev, nxt in zip(batches, batches[1:]):
            out += [record(prev), resolve_open(case_id, prev),
                    [("ask_user", {"questions": [_question(p, k) for k in nxt]})]]
        out += [record(batches[-1]), resolve_open(case_id, batches[-1]),
                [("set_sufficiency", {"score": 0.9, "remaining_gaps": [], "rationale": "All required facts collected."})],
                [("text", "Thanks — I have what I need and will start on it.")]]
        return out
    return steps


# ------------------------------------------------------------------ suite
def run_one(p: dict) -> dict:
    persona = make_persona(p)
    run = run_case(requester=p["requester"], text=p["text"], persona=persona, max_rounds=4, turn_timeout_s=900,
                   cancel_continuations=True, script=reference_script(p, persona))
    st = snapshot(run.case_id)
    asked = [x["question"] for x in st["questions"] if x["asked_to_user_id"] is not None]
    blocked = [t for t in st["tool_calls"] if t["tool_name"] == "ask_user" and t["status"] == "error"]
    s = score(asked, persona.keywords, p.get("given") or [], p["required"], persona.revealed)
    return {"persona": p["name"], "case": st["case"]["number"], "status": st["case"]["status"],
            "rounds": run.rounds, "timed_out": run.timed_out, "guard_blocked": len(blocked),
            "facts_recorded": sorted({f["key"] for f in st["facts"]}), "asked": asked,
            "cost_usd": float(st["case"]["cost_usd"] or 0), "seconds": run.seconds, **s}


def metrics(results: list[dict]) -> dict:
    n = len(results)
    total_q = sum(r["questions"] for r in results)
    return {"n": n,
            "required_fact_recall": round(sum(r["required_fact_recall"] for r in results) / n, 4),
            "redundant_question_rate": round(sum(len(r["redundant"]) for r in results) / total_q, 4) if total_q else 0.0,
            "off_target_rate": round(sum(len(r["off_target"]) for r in results) / total_q, 4) if total_q else 0.0,
            "questions_per_case": round(total_q / n, 2),
            "rounds_per_case": round(sum(r["rounds"] for r in results) / n, 2),
            "guard_blocked": sum(r["guard_blocked"] for r in results),
            "timeouts": sum(r["timed_out"] for r in results),
            "misses": [f"{r['persona']}: missed {r['missed_facts']}" for r in results if r["missed_facts"]]}


def run(repeat_index: int, only=None, **_) -> dict:
    ps = [p for p in load_personas() if not only or p["name"] in only]
    results = [run_one(p) for p in ps]   # sequential: personas share the test DB and (real mode) the worker
    return {"results": results, "metrics": metrics(results)}
