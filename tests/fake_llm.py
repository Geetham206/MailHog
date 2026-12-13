"""Scripted fake LLM for agent-mechanics tests (no network, no cost).

A script is a list of steps; each step is either a list of content blocks (dicts), a `Reply`, or a callable
`fn(call) -> Reply` that can inspect the request. `summary`/`classification` purposes are answered with a
canned text and never consume script steps.
"""

from __future__ import annotations

import copy
import itertools
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

_ids = itertools.count(1)


def tool_use(name: str, input: dict, id: str | None = None) -> dict:
    return {"type": "tool_use", "id": id or f"toolu_fake_{next(_ids)}", "name": name, "input": input}


def text(t: str) -> dict:
    return {"type": "text", "text": t}


@dataclass
class Reply:
    content: list[dict]
    stop_reason: str | None = None


@dataclass
class Call:
    purpose: str
    messages: list[dict]
    system: Any
    tools: list[dict] | None
    case_id: Any


class Crash(RuntimeError):
    """Raised by a script step to simulate a worker crash mid-turn."""


@dataclass
class FakeLLM:
    script: list = field(default_factory=list)
    calls: list[Call] = field(default_factory=list)

    def complete(self, *, purpose, system, messages, tools=None, case_id=None, job_id=None, effort=None,
                 max_tokens=16000):
        call = Call(purpose, copy.deepcopy(messages), system, tools, case_id)
        if purpose in ("summary", "classification", "dedup"):
            return self._msg([text("Rolling summary (fake).")], "end_turn")
        self.calls.append(call)
        if not self.script:
            return self._msg([text("Done (script exhausted).")], "end_turn")
        step = self.script.pop(0)
        if callable(step):
            step = step(call)
        if isinstance(step, Reply):
            blocks, stop = step.content, step.stop_reason
        else:
            blocks, stop = step, None
        stop = stop or ("tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn")
        return self._msg(blocks, stop)

    @staticmethod
    def _msg(blocks, stop):
        return SimpleNamespace(content=copy.deepcopy(blocks), stop_reason=stop, stop_details=None,
                               model="claude-opus-5-5",
                               usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0, iterations=None))


def install(monkeypatch, fake: FakeLLM) -> FakeLLM:
    from resolve.core import llm
    monkeypatch.setattr(llm, "complete", fake.complete)
    return fake
