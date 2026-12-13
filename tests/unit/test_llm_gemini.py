"""Gemini provider: request conversion, response mapping and retry behaviour (no network)."""

from __future__ import annotations

import httpx
import pytest

from resolve.core import llm_gemini

TOOLS = [{"name": "read_file", "description": "Read", "strict": True,
          "input_schema": {"type": "object", "properties": {"path": {"type": "string"}},
                           "required": ["path"], "additionalProperties": False}}]


def _reply(parts, finish="STOP"):
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": finish}],
            "usageMetadata": {"promptTokenCount": 100, "cachedContentTokenCount": 40,
                              "candidatesTokenCount": 7, "thoughtsTokenCount": 3}}


def test_tool_round_trip_keeps_thought_signature():
    first = llm_gemini.parse_response(_reply([
        {"functionCall": {"id": "c1", "name": "read_file", "args": {"path": "a.py"}}, "thoughtSignature": "sig"}]), "m")
    assert first.stop_reason == "tool_use"
    assert (first.usage.input_tokens, first.usage.output_tokens, first.usage.cache_read_input_tokens) == (60, 10, 40)

    body = llm_gemini.build_request(
        system=[{"type": "text", "text": "charter", "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": "hi"},
                  {"role": "assistant", "content": [b.model_dump(mode="json") for b in first.content]},
                  {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "c1", "content": "boom",
                                                "is_error": True}]},
                  {"role": "system", "content": "budget warning"}],
        tools=TOOLS, effort="xhigh", max_tokens=100_000)

    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    assert body["contents"][1]["parts"][0]["thoughtSignature"] == "sig"
    result, note = body["contents"][2]["parts"]
    assert result["functionResponse"] == {"id": "c1", "name": "read_file", "response": {"error": "boom"}}
    assert note == {"text": "[System notice]\nbudget warning"}
    assert body["systemInstruction"] == {"parts": [{"text": "charter"}]}
    assert body["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"] == TOOLS[0]["input_schema"]
    assert body["generationConfig"] == {"maxOutputTokens": 65536, "thinkingConfig": {"thinkingLevel": "high"}}


def test_blocked_reply_is_a_refusal():
    message = llm_gemini.parse_response({"promptFeedback": {"blockReason": "SAFETY"}}, "m")
    assert (message.stop_reason, message.stop_details.category) == ("refusal", "safety")


def test_rate_limit_waits_then_succeeds():
    replies = [httpx.Response(429, json={"error": {"message": "slow down", "details": [{"retryDelay": "7s"}]}}),
               httpx.Response(200, json=_reply([{"text": "OK"}]))]
    waits: list[float] = []
    client = httpx.Client(transport=httpx.MockTransport(lambda request: replies.pop(0)))
    message = llm_gemini.generate(api_key="k", model="m", body={}, client=client, sleep=waits.append)
    assert message.content[0].text == "OK" and waits == [8.0]


def test_bad_key_is_not_retried():
    client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": {"message": "API key not valid"}})))
    with pytest.raises(llm_gemini.GeminiError) as info:
        llm_gemini.generate(api_key="k", model="m", body={}, client=client)
    assert (info.value.status_code, info.value.retryable) == (400, False)
