"""Layer 2 — LLM wrapper error mapping and cost accounting (no network)."""

from __future__ import annotations

from types import SimpleNamespace

import anthropic
import httpx
import pytest
from pydantic import BaseModel

from resolve.core import llm


class _Out(BaseModel):
    x: int


def _client(exc):
    def boom(**kw):
        raise exc

    beta = SimpleNamespace(messages=SimpleNamespace(parse=boom, stream=boom))
    return SimpleNamespace(beta=beta)


def _status_error(cls, code):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("err", response=httpx.Response(code, request=req), body=None)


def test_missing_credentials_maps_to_fatal(monkeypatch):
    """Regression (TF-3): a TypeError from an unconfigured client used to escape as a 500."""
    monkeypatch.setattr(llm, "get_client", lambda: _client(TypeError("Could not resolve authentication method")))
    with pytest.raises(llm.LLMFatalError):
        llm.parse(purpose="judge", system="s", messages=[{"role": "user", "content": "x"}], output_model=_Out)
    with pytest.raises(llm.LLMFatalError):
        llm.complete(purpose="conversation", system=[], messages=[{"role": "user", "content": "x"}], tools=None)


@pytest.mark.parametrize("exc,expected", [
    (lambda: _status_error(anthropic.RateLimitError, 429), llm.LLMRetryableError),
    (lambda: _status_error(anthropic.InternalServerError, 529), llm.LLMRetryableError),
    (lambda: _status_error(anthropic.BadRequestError, 400), llm.LLMFatalError),
    (lambda: _status_error(anthropic.AuthenticationError, 401), llm.LLMFatalError),
    (lambda: anthropic.APIConnectionError(request=httpx.Request("POST", "https://x")), llm.LLMRetryableError),
])
def test_api_errors_are_typed(monkeypatch, exc, expected):
    monkeypatch.setattr(llm, "get_client", lambda: _client(exc()))
    with pytest.raises(expected):
        llm.complete(purpose="investigation", system=[], messages=[{"role": "user", "content": "x"}], tools=None)


def test_fatal_is_non_retryable_job_error():
    from resolve.core.jobs import NonRetryableJobError
    assert issubclass(llm.LLMFatalError, NonRetryableJobError)
    assert not issubclass(llm.LLMRetryableError, NonRetryableJobError)


def test_cost_formula_uses_contract_prices():
    u = SimpleNamespace(input_tokens=1_000_000, output_tokens=1_000_000, cache_read_input_tokens=1_000_000,
                        cache_creation_input_tokens=1_000_000)
    assert float(llm.cost_usd("claude-opus-5-5", u)) == pytest.approx(4 + 20 + 0.2 + 5)
    assert float(llm.cost_usd("claude-haiku-5-5", u)) == pytest.approx(0.1 + 0.5 + 0.01 + 0.125)


def test_effort_routes_and_overrides(monkeypatch):
    assert llm.effort_for("classification") == "low"
    assert llm.effort_for("investigation") == "high"
    assert llm.effort_for("conversation", "max") == "max"
    from resolve.core.settings import get_settings
    monkeypatch.setattr(get_settings(), "llm_effort_overrides", '{"conversation": "high", "fix": "bogus"}')
    assert llm.effort_for("conversation") == "high"
    assert llm.effort_for("fix") == "high"  # invalid override ignored → route default
