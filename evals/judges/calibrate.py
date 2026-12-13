"""Calibrate the PRD judge against graded samples (evals/judges/calibration/samples.yaml).

    python -m evals.judges.calibrate [--llm scripted|real] [--export DIR]

Builds each sample PRD, grades it with the judge (scripted: structural judge; real: Claude via one Message
Batch) and reports agreement with the reference grades: Spearman ρ, mean absolute error, share within ±1.
--export writes each sample as markdown so a person can grade it and fill in `human_grade`.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent


def _rank(xs: list[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(a: list[float], b: list[float]) -> float:
    ra, rb = _rank(a), _rank(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra) ** 0.5
    vb = sum((y - mb) ** 2 for y in rb) ** 0.5
    return round(cov / (va * vb), 3) if va and vb else 0.0


def build(sample: dict, asks: dict) -> tuple[dict, list[str]]:
    from evals.runner.suites.prd import prd_patch
    brief = copy.deepcopy(asks[sample["ask"]]["brief"])
    rules = list(brief.get("rules") or [])
    if "rules" in sample["drop"]:
        brief["rules"] = []
    content = prd_patch(brief)
    if "rules" in sample["drop"]:   # remove citations from the text too
        content = json.loads(json.dumps(content, ensure_ascii=False).replace("BR-PII-001", "the policy")
                             .replace("BR-COMP-007", "the calling rule"))
    for s in sample["drop"]:
        if s in content:
            content[s] = {"description": "", "baseline_metrics": []} if s == "current_state" else ([] if isinstance(content[s], list) else "")
    return content, rules


def to_markdown(content: dict) -> str:
    from resolve.pm.prd import SECTION_TITLES
    out = []
    for k, title in SECTION_TITLES.items():
        v = content.get(k)
        if not v or v == {"description": "", "baseline_metrics": []}:
            continue
        out.append(f"## {title}\n\n" + (v if isinstance(v, str) else "```json\n" + json.dumps(v, ensure_ascii=False, indent=1) + "\n```"))
    return "\n\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", choices=["scripted", "real"], default=os.environ.get("EVAL_LLM", "scripted"))
    ap.add_argument("--export", default=None)
    ap.add_argument("--out", default=None, help="write the calibration result JSON here")
    args = ap.parse_args(argv)
    os.environ["EVAL_LLM"] = args.llm
    from evals.runner import judge
    from evals.runner.suites.prd import load_asks
    asks = {a["id"]: a for a in load_asks()}
    samples = yaml.safe_load((HERE / "calibration" / "samples.yaml").read_text(encoding="utf-8"))["samples"]
    built = {s["id"]: build(s, asks) for s in samples}
    if args.export:
        d = Path(args.export)
        d.mkdir(parents=True, exist_ok=True)
        for sid, (content, _r) in built.items():
            (d / f"{sid}.md").write_text(to_markdown(content), encoding="utf-8")
    grades = judge.grade({sid: (c, to_markdown(c), r) for sid, (c, r) in built.items()})
    ref_source = "human" if all(s.get("human_grade") is not None for s in samples) else "designed"
    ref = [float(s["human_grade"] if ref_source == "human" else s["designed_grade"]) for s in samples]
    got = [judge.mean_score(grades[s["id"]]) or 0.0 for s in samples]
    res = {"judge": "structural" if args.llm == "scripted" else "llm (Message Batch)", "reference": ref_source,
           "n": len(samples), "spearman": spearman(ref, got),
           "mae": round(sum(abs(a - b) for a, b in zip(ref, got)) / len(ref), 3),
           "within_1": round(sum(abs(a - b) <= 1 for a, b in zip(ref, got)) / len(ref), 3),
           "samples": [{"id": s["id"], "reference": r, "judge": g} for s, r, g in zip(samples, ref, got)]}
    print(json.dumps(res, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(res, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
