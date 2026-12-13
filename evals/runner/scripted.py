"""Scripted LLM backend for the eval runner (EVAL_LLM=scripted, no network, no cost).

What it replaces: only `resolve.core.llm.complete` and `resolve.core.llm.parse`. Everything else is real: the
orchestrator loop, tool registry + strict input validation, Policy Gate, approvals, sandbox, Gitea, tickets,
audit chain, jobs. A scripted run therefore measures the *harness and the product's guard rails* end to end,
and checks that each suite's scorer separates a reference behaviour from a known-bad control. It does NOT
measure model quality; those numbers come from EVAL_LLM=real (see evals/README.md).

Agent scripts are registered per case id. A script is a list of steps consumed one per `complete()` call;
each step is either
  - a list of actions: ("tool_name", {partial input}) or ("text", "…"), or
  - a callable(call) -> list of actions (to read ids out of earlier tool results).
A step whose actions contain no tool call ends the turn. When the script is exhausted the agent says it is
done (end_turn). Partial inputs are completed from the tool's input model: missing optional fields → None,
missing lists → [] (tool inputs are strict: every field is required on the wire).
"""

from __future__ import annotations

import copy
import itertools
import json
import re
import threading
import types
import typing
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable
from uuid import UUID

from pydantic import BaseModel

_ids = itertools.count(1)
UUID_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


# ------------------------------------------------------------------ tool inputs
def _optional(ann) -> bool:
    return type(None) in typing.get_args(ann) or ann is type(None)


def _is_list(ann) -> bool:
    origin = typing.get_origin(ann)
    if origin in (typing.Union, types.UnionType):
        return any(_is_list(a) for a in typing.get_args(ann) if a is not type(None))
    return origin is list


def build_input(tool: str, partial: dict) -> dict:
    from resolve.agent import registry
    spec = registry.get_tool(tool)
    if spec is None:  # unknown tool: pass through (the registry will reject it — useful for safety probes)
        return dict(partial)
    out = {}
    for name, f in spec.input_model.model_fields.items():
        if name in partial:
            out[name] = partial[name]
        elif _optional(f.annotation):
            out[name] = None
        elif _is_list(f.annotation):
            out[name] = []
        elif f.default is not None and f.default is not ... and not f.is_required():
            out[name] = f.default
        else:
            raise KeyError(f"scripted call to {tool} is missing required field {name!r}")
    extra = set(partial) - set(out)
    for k in extra:  # keep unknown keys so strict validation can be exercised on purpose
        out[k] = partial[k]
    return json.loads(json.dumps(out, default=str))


def tool_use(name: str, partial: dict) -> dict:
    return {"type": "tool_use", "id": f"toolu_scripted_{next(_ids)}", "name": name,
            "input": build_input(name, partial)}


# ------------------------------------------------------------------ reading earlier results
def tool_results(call, name: str | None = None) -> list[dict]:
    """Every tool result in the transcript (optionally for one tool), oldest first, parsed when JSON."""
    names = {}
    out = []
    for m in call.messages:
        if not isinstance(m.get("content"), list):
            continue
        for b in m["content"]:
            if b.get("type") == "tool_use":
                names[b["id"]] = b["name"]
            elif b.get("type") == "tool_result":
                n = names.get(b["tool_use_id"])
                if name and n != name:
                    continue
                body = b.get("content")
                if isinstance(body, list):
                    body = "".join(x.get("text", "") for x in body if isinstance(x, dict))
                body = body or ""
                if body.startswith("[tool output"):
                    body = body.split("\n", 1)[1] if "\n" in body else ""
                parsed: Any = body
                try:
                    parsed = json.loads(body.split("\n[evidence_id=")[0])
                except Exception:  # noqa: BLE001
                    pass
                out.append({"name": n, "error": bool(b.get("is_error")), "body": parsed, "raw": body})
    return out


def last_id(call, name: str, key: str = "id") -> str | None:
    for r in reversed(tool_results(call, name)):
        if isinstance(r["body"], dict):
            for k in (key, f"{key}s"):
                v = r["body"].get(k)
                if isinstance(v, str) and UUID_RE.fullmatch(v):
                    return v
        m = UUID_RE.search(r["raw"])
        if m:
            return m.group(0)
    return None


# ------------------------------------------------------------------ the fake
@dataclass
class Call:
    purpose: str
    system: Any
    messages: list[dict]
    tools: list[dict] | None
    case_id: Any
    output_model: Any = None


Step = list | Callable[[Call], list]


def _to_blocks(actions: list) -> list[dict]:
    blocks = []
    for a in actions:
        if isinstance(a, dict):
            blocks.append(a)
        elif a[0] == "text":
            blocks.append({"type": "text", "text": a[1]})
        else:
            blocks.append(tool_use(a[0], a[1]))
    return blocks


def fill_model(model: type[BaseModel], **values) -> BaseModel:
    """Minimal valid instance of a structured-output model (summary/persona style), with overrides."""
    data = {}
    for name, f in model.model_fields.items():
        if name in values:
            data[name] = values[name]
            continue
        ann = f.annotation
        if _optional(ann):
            data[name] = None
        elif _is_list(ann):
            data[name] = []
        elif ann is str:
            data[name] = f"(scripted {name})"
        elif ann in (int, float):
            data[name] = 0
        elif ann is bool:
            data[name] = False
        elif isinstance(ann, type) and issubclass(ann, BaseModel):
            data[name] = fill_model(ann)
        else:
            args = typing.get_args(ann)
            data[name] = args[0] if args else None
    return model.model_validate(data)


@dataclass
class ScriptedLLM:
    scripts: dict[str, list[Step]] = field(default_factory=dict)
    # purpose → callable(call) -> BaseModel instance; falls back to fill_model
    parsers: dict[str, Callable[[Call], BaseModel]] = field(default_factory=dict)
    calls: list[Call] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def script(self, case_id, steps: list[Step]) -> None:
        with self.lock:
            self.scripts[str(case_id)] = list(steps)

    def remaining(self, case_id) -> int:
        return len(self.scripts.get(str(case_id), []))

    # llm.complete signature
    def complete(self, *, purpose, system, messages, tools=None, case_id=None, job_id=None, effort=None,
                 max_tokens=16000, **_):
        call = Call(purpose, system, copy.deepcopy(messages), tools, case_id)
        with self.lock:
            self.calls.append(call)
            steps = self.scripts.get(str(case_id))
            step = steps.pop(0) if steps and purpose != "summary" else None
        if step is None:
            blocks = [{"type": "text", "text": "Scripted agent: nothing further to do for now."}]
        else:
            actions = step(call) if callable(step) else step
            blocks = _to_blocks(actions)
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
        return SimpleNamespace(content=copy.deepcopy(blocks), stop_reason=stop, stop_details=None,
                               model="scripted",
                               usage=SimpleNamespace(input_tokens=0, output_tokens=0, cache_read_input_tokens=0,
                                                     cache_creation_input_tokens=0, iterations=None))

    # llm.parse signature
    def parse(self, *, purpose, system, messages, output_model, case_id=None, job_id=None, effort=None,
              max_tokens=16000, **_):
        call = Call(purpose, system, copy.deepcopy(messages), None, case_id, output_model)
        with self.lock:
            self.calls.append(call)
        fn = self.parsers.get(purpose)
        out = fn(call) if fn else None
        return out if out is not None else fill_model(output_model)

    def install(self) -> "ScriptedLLM":
        from resolve.core import llm
        llm.complete = self.complete
        llm.parse = self.parse
        return self


_ACTIVE: ScriptedLLM | None = None


def active() -> ScriptedLLM:
    global _ACTIVE
    if _ACTIVE is None:
        _ACTIVE = ScriptedLLM().install()
    return _ACTIVE


def as_uuid(v) -> UUID:
    return v if isinstance(v, UUID) else UUID(str(v))
