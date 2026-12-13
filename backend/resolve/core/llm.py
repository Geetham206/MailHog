"""LLM client wrapper + cost accounting (CONTRACTS §5, Session 2).

Claude is the default. When LLM_MODEL starts with "gemini", `complete`/`parse` use `llm_gemini` instead;
the notes below describe the Claude path.

- Official `anthropic` SDK only; model from LLM_MODEL (default claude-opus-5-5).
- Effort is always set explicitly per purpose (`EFFORT_ROUTES`); thinking is adaptive (the
  `thinking` param is omitted — never `disabled`, never `budget_tokens`).
- Tool choice is only ever `auto`; tools are sent with `strict: true` schemas by the registry.
- Agent turns stream (`messages.stream(...)` → `get_final_message()`).
- Server-side refusal fallback is enabled (`fallbacks="default"`). Callers must check
  `stop_reason` before reading content; `is_refusal()` / `refusal_category()` help.
- Caching: callers put a breakpoint at the end of the system prompt; this module adds top-level
  automatic caching, which places the second breakpoint on the latest message block without
  editing earlier content.
- Every call writes an `llm_calls` row and increments `cases.cost_usd/tokens_used` in the same
  transaction. Typed SDK errors are mapped to `LLMRetryableError` (job retry) or
  `LLMFatalError` (dead-letter).
"""

from __future__ import annotations

import json
import threading
import time
from decimal import Decimal
from typing import Any
from uuid import UUID

import anthropic
from pydantic import BaseModel
from sqlalchemy import update

from resolve.core import llm_gemini
from resolve.core.db import session_scope
from resolve.core.jobs import NonRetryableJobError
from resolve.core.logging import get_logger
from resolve.core.models import Case, LlmCall
from resolve.core.settings import get_settings
from resolve.core.tracing import current_trace_id, get_tracer

log = get_logger(__name__)

EFFORT_ROUTES = {
    "classification": "low",
    "dedup": "low",
    "summary": "low",
    "conversation": "medium",
    "investigation": "high",
    "fix": "high",
    "prd": "high",
    "judge": "medium",
}
MODEL_PRICES_PER_MTOK = {
    "claude-opus-5-5": {"in": 4.00, "out": 20.00, "cache_read": 0.20, "cache_write": 5.00},
    "claude-haiku-5-5": {"in": 0.10, "out": 0.50, "cache_read": 0.01, "cache_write": 0.125},
    # Gemini paid-tier list prices (the free tier bills nothing; these keep the per-case budget meaningful).
    "gemini-3.8-flash": {"in": 0.75, "out": 3.75, "cache_read": 0.075, "cache_write": 0.0},
    "gemini-3.6-flash": {"in": 0.75, "out": 3.75, "cache_read": 0.075, "cache_write": 0.0},
    "gemini-3.5-flash-lite": {"in": 0.30, "out": 2.50, "cache_read": 0.03, "cache_write": 0.0},
    "gemini-3.1-flash-lite": {"in": 0.25, "out": 1.50, "cache_read": 0.025, "cache_write": 0.0},
}
VALID_EFFORTS = {"low", "medium", "high", "xhigh", "max"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_JSON_REISSUES = 2  # eager-streamed tool input the SDK could not parse at all


class LLMError(Exception):
    pass


class LLMRetryableError(LLMError):
    """Transient (rate limit, overload, network): let the job runner retry with backoff."""


class LLMFatalError(NonRetryableJobError, LLMError):
    """Request can never succeed as sent (bad request, auth, config): dead-letter the job."""


# ---------------------------------------------------------------- client
_client: anthropic.Anthropic | None = None
_client_lock = threading.Lock()


def get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        with _client_lock:
            if _client is None:
                key = get_settings().anthropic_api_key or None
                # Credentials resolve from ANTHROPIC_API_KEY (settings) or the SDK's own env lookup.
                _client = anthropic.Anthropic(api_key=key, max_retries=3, timeout=900.0)
    return _client


def model_name() -> str:
    return get_settings().llm_model or "claude-opus-5-5"


_overrides_cache: tuple[str, dict[str, str]] | None = None


def effort_overrides() -> dict[str, str]:
    """`LLM_EFFORT_OVERRIDES` (JSON purpose → effort). Invalid JSON or values are logged and ignored."""
    global _overrides_cache
    raw = (get_settings().llm_effort_overrides or "").strip()
    if _overrides_cache is not None and _overrides_cache[0] == raw:
        return _overrides_cache[1]
    parsed: dict[str, str] = {}
    if raw:
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            for k, v in data.items():
                if str(v) in VALID_EFFORTS:
                    parsed[str(k)] = str(v)
                else:
                    log.warning("ignoring invalid LLM_EFFORT_OVERRIDES entry", extra={"purpose": k, "effort": v})
        except ValueError as exc:
            log.warning("LLM_EFFORT_OVERRIDES is not valid JSON; ignored", extra={"error": str(exc)})
    _overrides_cache = (raw, parsed)
    return parsed


def effort_for(purpose: str, effort: str | None = None) -> str:
    """Explicit argument > LLM_EFFORT_OVERRIDES > EFFORT_ROUTES > "medium"."""
    eff = effort or effort_overrides().get(purpose) or EFFORT_ROUTES.get(purpose, "medium")
    if eff not in VALID_EFFORTS:
        raise ValueError(f"invalid effort {eff!r}")
    return eff


# ---------------------------------------------------------------- cost
def cost_usd(model: str, usage: Any) -> Decimal:
    prices = MODEL_PRICES_PER_MTOK.get(model) or MODEL_PRICES_PER_MTOK.get(model_name()) or MODEL_PRICES_PER_MTOK[
        "claude-opus-5-5"
    ]
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    cr = getattr(usage, "cache_read_input_tokens", 0) or 0
    cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
    total = (inp * prices["in"] + out * prices["out"] + cr * prices["cache_read"] + cw * prices["cache_write"]) / 1e6
    return Decimal(str(round(total, 6)))


def _record_call(
    *,
    case_id: UUID | None,
    job_id: UUID | None,
    purpose: str,
    model: str,
    effort: str,
    usage: Any,
    latency_ms: int,
    stop_reason: str | None,
    status: str,
    error: str | None,
    trace_id: str | None,
) -> Decimal:
    cost = cost_usd(model, usage) if usage is not None else Decimal("0")
    inp = (getattr(usage, "input_tokens", 0) or 0) if usage is not None else 0
    out = (getattr(usage, "output_tokens", 0) or 0) if usage is not None else 0
    cr = (getattr(usage, "cache_read_input_tokens", 0) or 0) if usage is not None else 0
    cw = (getattr(usage, "cache_creation_input_tokens", 0) or 0) if usage is not None else 0
    try:
        with session_scope() as db:
            db.add(
                LlmCall(
                    case_id=case_id,
                    job_id=job_id,
                    purpose=purpose,
                    model=model,
                    effort=effort,
                    input_tokens=inp,
                    output_tokens=out,
                    cache_read_tokens=cr,
                    cache_write_tokens=cw,
                    cost_usd=cost,
                    latency_ms=latency_ms,
                    stop_reason=stop_reason,
                    status=status,
                    error=(error or None) and error[:2000],
                    trace_id=trace_id,
                )
            )
            if case_id is not None and (cost or inp or out or cr or cw):
                db.execute(
                    update(Case)
                    .where(Case.id == case_id)
                    .values(
                        cost_usd=Case.cost_usd + cost,
                        tokens_used=Case.tokens_used + int(inp + out + cr + cw),
                    )
                )
    except Exception:  # accounting must never hide the model's answer
        log.exception("failed to record llm call")
    return cost


# ---------------------------------------------------------------- error mapping
def _map_error(exc: Exception) -> LLMError:
    # Most specific first (the SDK has already retried transient failures `max_retries` times).
    if isinstance(exc, anthropic.RateLimitError):
        return LLMRetryableError(f"rate limited: {exc}")
    if isinstance(exc, anthropic.APIStatusError):
        code = exc.status_code
        if code in (408, 409, 429) or code >= 500:
            return LLMRetryableError(f"API error {code}: {exc.message}")
        return LLMFatalError(f"API error {code}: {exc.message}")
    if isinstance(exc, anthropic.APIConnectionError):  # includes APITimeoutError
        return LLMRetryableError(f"connection error: {exc}")
    return LLMRetryableError(f"{exc.__class__.__name__}: {exc}")


# Raised by the SDK before any request is sent when no credentials are configured (TypeError
# "Could not resolve authentication method") or the client is otherwise unusable (AnthropicError that is not
# an APIError). Mapped to LLMFatalError so callers degrade instead of crashing with a 500 (TF-3).
_CLIENT_CONFIG_ERRORS = (TypeError, anthropic.AnthropicError)


def uses_gemini(model: str) -> bool:
    return model.startswith("gemini")


def _call_gemini(*, purpose: str, model: str, effort: str, body: dict, case_id: UUID | None,
                 job_id: UUID | None) -> Any:
    """One Gemini request with the same accounting and error mapping as the Claude path."""
    tracer = get_tracer("resolve.llm")
    with tracer.start_as_current_span("llm.call", attributes={"llm.model": model, "llm.effort": effort,
                                                              "llm.purpose": purpose}) as span:
        trace_id = current_trace_id()
        started = time.monotonic()
        try:
            message = llm_gemini.generate(api_key=get_settings().gemini_api_key, model=model, body=body)
        except llm_gemini.GeminiError as exc:
            _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=model, effort=effort, usage=None,
                         latency_ms=int((time.monotonic() - started) * 1000), stop_reason=None, status="error",
                         error=str(exc), trace_id=trace_id)
            span.set_attribute("llm.error", str(exc)[:200])
            raise (LLMRetryableError if exc.retryable else LLMFatalError)(str(exc)) from exc
        cost = _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=model, effort=effort,
                            usage=message.usage, latency_ms=int((time.monotonic() - started) * 1000),
                            stop_reason=message.stop_reason, status="ok", error=None, trace_id=trace_id)
        span.set_attribute("llm.input_tokens", message.usage.input_tokens)
        span.set_attribute("llm.output_tokens", message.usage.output_tokens)
        span.set_attribute("llm.cost_usd", float(cost))
        span.set_attribute("llm.stop_reason", message.stop_reason)
        return message


# ---------------------------------------------------------------- response helpers
def is_refusal(message: Any) -> bool:
    return getattr(message, "stop_reason", None) == "refusal"


def refusal_category(message: Any) -> str | None:
    details = getattr(message, "stop_details", None)
    return getattr(details, "category", None) if details is not None else None


def fallback_ran(message: Any) -> bool:
    iterations = getattr(getattr(message, "usage", None), "iterations", None) or []
    return any(getattr(i, "type", None) == "fallback_message" for i in iterations)


def dump_blocks(content: list[Any]) -> list[dict]:
    """Serialize response content blocks for the transcript/checkpoint (replayed verbatim)."""
    out = []
    for b in content:
        out.append(b.model_dump(mode="json", by_alias=True, exclude_none=True) if hasattr(b, "model_dump") else dict(b))
    return out


def _last_fallback_index(blocks: list[dict]) -> int:
    idx = -1
    for i, b in enumerate(blocks):
        if b.get("type") == "fallback":
            idx = i
    return idx


_INTERNAL_BEFORE_FALLBACK = {"thinking", "redacted_thinking", "tool_use"}


def replayable_blocks(blocks: list[dict]) -> list[dict]:
    """Assistant content to echo back. After a mid-output fallback, thinking/tool_use blocks that
    appear before the final `fallback` block are omitted; the fallback block stays in place."""
    cut = _last_fallback_index(blocks)
    if cut < 0:
        return blocks
    kept = []
    for i, b in enumerate(blocks):
        if i < cut and b.get("type") in _INTERNAL_BEFORE_FALLBACK:
            continue
        kept.append(b)
    return kept


def executable_tool_uses(blocks: list[dict]) -> list[dict]:
    """tool_use blocks the client must answer: only those after the final fallback boundary."""
    cut = _last_fallback_index(blocks)
    return [b for i, b in enumerate(blocks) if b.get("type") == "tool_use" and i > cut]


def text_of(blocks: list[dict]) -> str:
    return "\n\n".join(b.get("text", "") for b in blocks if b.get("type") == "text" and b.get("text")).strip()


# ---------------------------------------------------------------- public API
def complete(
    *,
    purpose: str,
    system: list[dict],
    messages: list[dict],
    tools: list[dict] | None,
    case_id: UUID | None = None,
    job_id: UUID | None = None,
    effort: str | None = None,
    max_tokens: int = 16000,
) -> Any:
    """One model turn. Returns the final (beta) Message or its Gemini equivalent; never raises on refusal."""
    eff = effort_for(purpose, effort)
    model = model_name()
    if uses_gemini(model):
        body = llm_gemini.build_request(system=system, messages=messages, tools=tools, effort=eff,
                                        max_tokens=max_tokens)
        return _call_gemini(purpose=purpose, model=model, effort=eff, body=body, case_id=case_id, job_id=job_id)
    params: dict[str, Any] = {
        "model": model,
        "max_tokens": max_tokens,
        "system": system,
        "messages": messages,
        "output_config": {"effort": eff},
        "cache_control": {"type": "ephemeral"},  # automatic breakpoint on the latest message block
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
    }
    if tools:
        params["tools"] = tools
        params["tool_choice"] = {"type": "auto"}

    tracer = get_tracer("resolve.llm")
    with tracer.start_as_current_span("llm.call", attributes={"llm.model": model, "llm.effort": eff,
                                                              "llm.purpose": purpose}) as span:
        trace_id = current_trace_id()
        started = time.monotonic()
        reissues = 0
        while True:
            try:
                with get_client().beta.messages.stream(**params) as stream:
                    message = stream.get_final_message()
                break
            except ValueError as exc:
                # Eager-streamed tool input the SDK could not parse at all: re-issue the turn (bounded).
                reissues += 1
                if reissues > MAX_JSON_REISSUES:
                    _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=model, effort=eff,
                                 usage=None, latency_ms=int((time.monotonic() - started) * 1000), stop_reason=None,
                                 status="error", error=f"unparseable tool input: {exc}", trace_id=trace_id)
                    raise LLMRetryableError(f"unparseable tool input after {reissues} attempts") from exc
                log.warning("re-issuing turn after unparseable tool input", extra={"purpose": purpose})
            except anthropic.APIError as exc:
                mapped = _map_error(exc)
                _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=model, effort=eff, usage=None,
                             latency_ms=int((time.monotonic() - started) * 1000), stop_reason=None, status="error",
                             error=str(exc), trace_id=trace_id)
                span.set_attribute("llm.error", str(exc)[:200])
                raise mapped from exc
            except _CLIENT_CONFIG_ERRORS as exc:
                _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=model, effort=eff, usage=None,
                             latency_ms=int((time.monotonic() - started) * 1000), stop_reason=None, status="error",
                             error=str(exc), trace_id=trace_id)
                raise LLMFatalError(f"LLM client is not configured: {exc}") from exc

        latency = int((time.monotonic() - started) * 1000)
        served_model = getattr(message, "model", None) or model
        cost = _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=served_model, effort=eff,
                            usage=message.usage, latency_ms=latency, stop_reason=message.stop_reason, status="ok",
                            error=None, trace_id=trace_id)
        u = message.usage
        span.set_attribute("llm.served_model", served_model)
        span.set_attribute("llm.input_tokens", u.input_tokens or 0)
        span.set_attribute("llm.output_tokens", u.output_tokens or 0)
        span.set_attribute("llm.cache_read_tokens", u.cache_read_input_tokens or 0)
        span.set_attribute("llm.cost_usd", float(cost))
        span.set_attribute("llm.stop_reason", str(message.stop_reason))
        if fallback_ran(message):
            log.info("served by fallback model", extra={"served_model": served_model, "purpose": purpose})
        return message


def parse[T: BaseModel](
    *,
    purpose: str,
    system: list[dict] | str,
    messages: list[dict],
    output_model: type[T],
    case_id: UUID | None = None,
    job_id: UUID | None = None,
    effort: str | None = None,
    max_tokens: int = 8000,
) -> T:
    """Structured output (`output_config.format` via the SDK's Pydantic parse helper). Raises
    LLMRetryableError on refusal or unparseable output so callers can degrade gracefully."""
    eff = effort_for(purpose, effort)
    model = model_name()
    if uses_gemini(model):
        body = llm_gemini.build_request(system=system, messages=messages, tools=None, effort=eff,
                                        max_tokens=max_tokens, response_schema=output_model.model_json_schema())
        response = _call_gemini(purpose=purpose, model=model, effort=eff, body=body, case_id=case_id, job_id=job_id)
        if is_refusal(response):
            raise LLMRetryableError(f"refusal ({refusal_category(response)}) for purpose {purpose}")
        try:
            return output_model.model_validate_json(text_of(dump_blocks(response.content)))
        except ValueError as exc:
            raise LLMRetryableError(f"no structured output (stop_reason={response.stop_reason})") from exc
    tracer = get_tracer("resolve.llm")
    with tracer.start_as_current_span("llm.call", attributes={"llm.model": model, "llm.effort": eff,
                                                              "llm.purpose": purpose}) as span:
        trace_id = current_trace_id()
        started = time.monotonic()
        try:
            response = get_client().beta.messages.parse(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=messages,
                output_config={"effort": eff},
                output_format=output_model,
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.APIError as exc:
            mapped = _map_error(exc)
            _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=model, effort=eff, usage=None,
                         latency_ms=int((time.monotonic() - started) * 1000), stop_reason=None, status="error",
                         error=str(exc), trace_id=trace_id)
            raise mapped from exc
        except _CLIENT_CONFIG_ERRORS as exc:
            _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=model, effort=eff, usage=None,
                         latency_ms=int((time.monotonic() - started) * 1000), stop_reason=None, status="error",
                         error=str(exc), trace_id=trace_id)
            raise LLMFatalError(f"LLM client is not configured: {exc}") from exc
        latency = int((time.monotonic() - started) * 1000)
        served_model = getattr(response, "model", None) or model
        cost = _record_call(case_id=case_id, job_id=job_id, purpose=purpose, model=served_model, effort=eff,
                            usage=response.usage, latency_ms=latency, stop_reason=response.stop_reason,
                            status="ok", error=None, trace_id=trace_id)
        span.set_attribute("llm.input_tokens", response.usage.input_tokens or 0)
        span.set_attribute("llm.output_tokens", response.usage.output_tokens or 0)
        span.set_attribute("llm.cost_usd", float(cost))
        if is_refusal(response):
            raise LLMRetryableError(f"refusal ({refusal_category(response)}) for purpose {purpose}")
        parsed = getattr(response, "parsed_output", None)
        if parsed is None:
            raise LLMRetryableError(f"no structured output (stop_reason={response.stop_reason})")
        return parsed
