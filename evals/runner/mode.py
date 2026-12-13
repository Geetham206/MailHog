"""Which LLM the eval runner uses: EVAL_LLM=scripted (default; no network, no cost) or real (Claude API,
eval worker container from stack.py). Set by the CLI before suites are imported."""

from __future__ import annotations

import os


def mode() -> str:
    m = os.environ.get("EVAL_LLM", "scripted").strip().lower()
    if m not in ("scripted", "real"):
        raise SystemExit(f"EVAL_LLM must be 'scripted' or 'real', not {m!r}")
    return m


def scripted() -> bool:
    return mode() == "scripted"
