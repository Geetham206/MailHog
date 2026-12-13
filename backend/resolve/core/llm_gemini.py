"""Google Gemini provider behind `resolve.core.llm` (selected when LLM_MODEL starts with "gemini").

Talks to the `generateContent` REST API over httpx. It accepts the same Claude-shaped inputs the agent
already produces (system blocks, messages, tool definitions) and returns a message with the same
attributes (`content`, `stop_reason`, `stop_details`, `usage`, `model`), so callers do not change.
Gemini thought signatures are kept on the content blocks (`thought_signature`) and replayed verbatim.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from types import SimpleNamespace
from typing import Any

import httpx

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
THINKING_LEVELS = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}
MAX_OUTPUT_TOKENS = 65536
MAX_ATTEMPTS = 5
MAX_WAIT_S = 65.0  # longer waits (e.g. an exhausted daily quota) go back to the job queue
REFUSAL_REASONS = {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII"}
MALFORMED_REASONS = {"MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL", "MALFORMED_RESPONSE",
                     "MISSING_THOUGHT_SIGNATURE"}


class GeminiError(Exception):
    def __init__(self, message: str, status_code: int | None = None, retryable: bool = False):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class Block(dict):
    """A content block: a dict with attribute access and the SDK's `model_dump`."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def model_dump(self, **_: Any) -> dict:
        return dict(self)


# ---------------------------------------------------------------- request conversion
def _as_blocks(content: Any) -> list[dict]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return list(content or [])


def _text(content: Any) -> str:
    return "\n\n".join(b.get("text", "") for b in _as_blocks(content) if b.get("type") == "text")


def to_contents(messages: list[dict]) -> list[dict]:
    contents: list[dict] = []
    tool_names: dict[str, str] = {}
    for message in messages:
        role = "model" if message["role"] == "assistant" else "user"
        parts: list[dict] = []
        for block in _as_blocks(message.get("content")):
            kind = block.get("type")
            signature = block.get("thought_signature")
            if kind == "text":
                text = block.get("text", "")
                if message["role"] == "system":  # mid-conversation operator note
                    text = f"[System notice]\n{text}"
                if not text and not signature:
                    continue
                part: dict[str, Any] = {"text": text}
            elif kind == "tool_use":
                tool_names[block["id"]] = block["name"]
                part = {"functionCall": {"id": block["id"], "name": block["name"], "args": block.get("input") or {}}}
            elif kind == "tool_result":
                key = "error" if block.get("is_error") else "result"
                result = block.get("content")
                part = {"functionResponse": {
                    "id": block["tool_use_id"],
                    "name": tool_names.get(block["tool_use_id"], "tool"),
                    "response": {key: result if isinstance(result, str) else _text(result)},
                }}
            else:
                continue  # Claude-only blocks (thinking, fallback) mean nothing to Gemini
            if signature:
                part["thoughtSignature"] = signature
            parts.append(part)
        if not parts:
            continue
        if contents and contents[-1]["role"] == role == "user":
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": parts})
    return contents


def build_request(*, system: list[dict] | str | None, messages: list[dict], tools: list[dict] | None,
                  effort: str, max_tokens: int, response_schema: dict | None = None) -> dict:
    config: dict[str, Any] = {
        "maxOutputTokens": min(max_tokens, MAX_OUTPUT_TOKENS),
        "thinkingConfig": {"thinkingLevel": THINKING_LEVELS.get(effort, "medium")},
    }
    if response_schema is not None:
        config["responseMimeType"] = "application/json"
        config["responseJsonSchema"] = response_schema
    body: dict[str, Any] = {"contents": to_contents(messages), "generationConfig": config}
    system_text = _text(system) if system else ""
    if system_text:
        body["systemInstruction"] = {"parts": [{"text": system_text}]}
    if tools:
        body["tools"] = [{"functionDeclarations": [
            {"name": t["name"], "description": t.get("description", ""),
             "parametersJsonSchema": t["input_schema"]} for t in tools]}]
        body["toolConfig"] = {"functionCallingConfig": {"mode": "AUTO"}}
    return body


# ---------------------------------------------------------------- response conversion
def parse_response(data: dict, model: str) -> SimpleNamespace:
    meta = data.get("usageMetadata") or {}
    cached = meta.get("cachedContentTokenCount", 0)
    usage = SimpleNamespace(
        input_tokens=max(meta.get("promptTokenCount", 0) - cached, 0),
        output_tokens=meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0),
        cache_read_input_tokens=cached,
        cache_creation_input_tokens=0,
    )
    candidate = (data.get("candidates") or [{}])[0]
    reason = candidate.get("finishReason")
    blocked = (data.get("promptFeedback") or {}).get("blockReason")

    content: list[Block] = []
    for part in (candidate.get("content") or {}).get("parts") or []:
        signature = part.get("thoughtSignature")
        if "functionCall" in part:
            call = part["functionCall"]
            block = Block(type="tool_use", id=call.get("id") or f"toolu_{uuid.uuid4().hex}",
                          name=call["name"], input=call.get("args") or {})
        elif "text" in part and not part.get("thought"):
            block = Block(type="text", text=part["text"])
        else:
            continue
        if signature:
            block["thought_signature"] = signature
        content.append(block)

    details = None
    if blocked or reason in REFUSAL_REASONS:
        stop_reason, details = "refusal", SimpleNamespace(category=str(blocked or reason).lower())
    elif reason in MALFORMED_REASONS:
        raise GeminiError(f"Gemini returned {reason}", retryable=True)
    elif reason == "MAX_TOKENS":
        stop_reason = "max_tokens"
    elif any(b["type"] == "tool_use" for b in content):
        stop_reason = "tool_use"
    elif content:
        stop_reason = "end_turn"
    else:
        raise GeminiError(f"Gemini returned an empty response (finishReason={reason})", retryable=True)
    return SimpleNamespace(content=content, stop_reason=stop_reason, stop_details=details, usage=usage, model=model)


# ---------------------------------------------------------------- HTTP
def _retry_delay(response: httpx.Response, attempt: int) -> float:
    match = re.search(r'"retryDelay"\s*:\s*"([\d.]+)s"', response.text)
    return float(match.group(1)) + 1 if match else min(2.0**attempt, 30.0)


def _error_message(response: httpx.Response) -> str:
    try:
        return response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        return response.text[:500]


def generate(*, api_key: str, model: str, body: dict, client: httpx.Client | None = None,
             sleep=time.sleep) -> SimpleNamespace:
    if not api_key:
        raise GeminiError("GEMINI_API_KEY is not set", status_code=401)
    http = client or httpx.Client(timeout=900.0)
    try:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = http.post(f"{BASE_URL}/models/{model}:generateContent", json=body,
                                     headers={"x-goog-api-key": api_key})
            except httpx.TransportError as exc:
                if attempt == MAX_ATTEMPTS:
                    raise GeminiError(f"connection error: {exc}", retryable=True) from exc
                sleep(min(2.0**attempt, 30.0))
                continue
            if response.status_code == 200:
                try:
                    return parse_response(response.json(), model)
                except json.JSONDecodeError as exc:
                    raise GeminiError("Gemini returned invalid JSON", retryable=True) from exc
            retryable = response.status_code in (408, 409, 429) or response.status_code >= 500
            if retryable and attempt < MAX_ATTEMPTS:
                delay = _retry_delay(response, attempt)
                if delay <= MAX_WAIT_S:
                    sleep(delay)
                    continue
            raise GeminiError(f"API error {response.status_code}: {_error_message(response)}",
                              status_code=response.status_code, retryable=retryable)
        raise GeminiError("Gemini request failed", retryable=True)
    finally:
        if client is None:
            http.close()
