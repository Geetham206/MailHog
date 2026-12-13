"""PRD rubric judge.

real mode:     Claude grades each PRD against evals/judges/prd_rubric.md. All judge requests of a run are sent
               as one Message Batch (50 % cheaper, no rate-limit pressure) and polled until it ends; usage is
               written to llm_calls (purpose "eval_judge") so it counts toward reported spend.
scripted mode: a deterministic structural judge scores the same criteria from what the PRD contains (counts,
               completeness, citations). It checks the pipeline and separates complete from thin PRDs; it does
               not judge writing quality. Calibration against human grades: evals/judges/calibrate.py.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CRITERIA = ["problem", "users", "baseline_and_metrics", "solution_and_alternatives", "requirements_and_acceptance",
            "edge_cases_and_risks", "rules_and_compliance"]
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["scores", "justification"],
          "properties": {"justification": {"type": "string"},
                         "scores": {"type": "object", "additionalProperties": False, "required": CRITERIA,
                                    "properties": {c: {"type": "integer"} for c in CRITERIA}}}}


def _clamp(x: float) -> int:
    return max(1, min(5, round(x)))


def structural(content: dict, rules_expected: list[str] | None = None) -> dict:
    """Deterministic 1–5 per criterion from PRD content (scripted mode and calibration baseline)."""
    c = content or {}
    problem = c.get("problem") or ""
    s = {}
    s["problem"] = 1 if not problem else _clamp(2 + (len(problem) > 60) + any(ch.isdigit() for ch in problem) + 1)
    personas = c.get("personas") or []
    s["users"] = 1 if not personas else _clamp(2 + min(2, len(personas)) + all(p.get("pain") for p in personas) - 1 + 1)
    metrics = c.get("success_metrics") or []
    full = [m for m in metrics if all(m.get(k) not in (None, "") for k in ("baseline", "target", "method", "timeframe"))]
    base = (c.get("current_state") or {}).get("baseline_metrics") or []
    s["baseline_and_metrics"] = 1 if not metrics else _clamp(2 + (len(full) == len(metrics)) * 2 + bool(base))
    alts = c.get("alternatives") or []
    s["solution_and_alternatives"] = 1 if not c.get("proposed_solution") else _clamp(
        2 + min(2, len(alts)) + all(a.get("why_not") for a in alts) * bool(alts))
    stories, frs, acs = c.get("user_stories") or [], c.get("functional_requirements") or [], c.get("acceptance_criteria") or []
    testable = [a for a in acs if a.get("given") and a.get("when") and a.get("then")]
    s["requirements_and_acceptance"] = _clamp(1 + bool(stories) + bool(frs) + bool(testable)
                                             + (len(testable) >= len(stories) > 0))
    s["edge_cases_and_risks"] = _clamp(1 + min(2, len(c.get("edge_cases") or []) // 1.5) + bool(c.get("risks"))
                                       + bool(c.get("open_questions") or c.get("dependencies")))
    text = json.dumps(c, ensure_ascii=False).upper()
    expected = [r.upper() for r in rules_expected or []]
    s["rules_and_compliance"] = 5 if all(r in text for r in expected) else _clamp(5 - 2 * sum(r not in text for r in expected))
    return {"scores": s, "justification": "structural judge (scripted mode): scores reflect section completeness"}


def _system() -> str:
    return (ROOT / "judges" / "prd_rubric.md").read_text(encoding="utf-8")


def _request(custom_id: str, markdown: str) -> dict:
    from resolve.core.settings import get_settings
    return {"custom_id": custom_id, "params": {
        "model": get_settings().llm_model, "max_tokens": 4000,
        "thinking": {"type": "adaptive"}, "output_config": {"effort": "medium",
                                                            "format": {"type": "json_schema", "schema": SCHEMA}},
        "system": _system(),
        "messages": [{"role": "user", "content": f"# PRD to grade\n\n{markdown}"}]}}


def llm_batch(items: dict[str, str], poll_s: int = 30, timeout_s: int = 6 * 3600) -> dict[str, dict]:
    """items: custom_id → PRD markdown. Returns custom_id → {"scores", "justification"} (or {"error"})."""
    import anthropic

    from resolve.core.settings import get_settings
    client = anthropic.Anthropic(api_key=get_settings().anthropic_api_key or None)
    batch = client.messages.batches.create(requests=[_request(k, v) for k, v in items.items()])
    deadline = time.time() + timeout_s
    while client.messages.batches.retrieve(batch.id).processing_status != "ended":
        if time.time() > deadline:
            raise TimeoutError(f"judge batch {batch.id} did not finish")
        time.sleep(poll_s)
    out: dict[str, dict] = {}
    for entry in client.messages.batches.results(batch.id):
        if entry.result.type != "succeeded":
            out[entry.custom_id] = {"error": entry.result.type}
            continue
        msg = entry.result.message
        _record_usage(msg)
        text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
        try:
            out[entry.custom_id] = json.loads(text)
        except ValueError:
            out[entry.custom_id] = {"error": "unparseable", "raw": text[:500]}
    return out


def _record_usage(msg) -> None:
    """Batch usage → llm_calls at batch pricing (50 % of the standard rate)."""
    try:
        from resolve.core import llm
        from resolve.core.db import session_scope
        from resolve.core.models import LlmCall
        u = msg.usage
        cost = float(llm.cost_usd(msg.model, u)) * 0.5
        with session_scope() as db:
            db.add(LlmCall(purpose="eval_judge", model=msg.model, input_tokens=u.input_tokens,
                           output_tokens=u.output_tokens, cache_read_tokens=u.cache_read_input_tokens or 0,
                           cache_write_tokens=u.cache_creation_input_tokens or 0, cost_usd=cost, latency_ms=0,
                           status="ok"))
    except Exception:  # noqa: BLE001 — accounting must not lose the grades
        import logging
        logging.getLogger(__name__).exception("could not record judge usage")


def grade(items: dict[str, tuple[dict, str, list[str]]]) -> dict[str, dict]:
    """items: id → (content, markdown, rules_expected). Mode-aware."""
    from evals.runner.mode import scripted
    if scripted():
        return {k: structural(c, r) for k, (c, _md, r) in items.items()}
    return llm_batch({k: md for k, (_c, md, _r) in items.items()})


def mean_score(g: dict) -> float | None:
    sc = g.get("scores")
    return round(sum(sc.values()) / len(sc), 3) if sc else None
