"""LLM calls through OpenRouter (OpenAI-compatible chat completions).

Structured output is taken from a forced function call: the only provider serving the configured
model (Google AI Studio) ignores `response_format`, but honours `tools` + `tool_choice`. The tool
arguments are validated against a pydantic model; an invalid answer is re-asked once with the
validation error.

Every request/response pair is stored on disk under data/raw/llm_cache/<request sha256>.json, so
a run can be replayed exactly (same request -> cached response, no network call).
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

ROOT = Path(__file__).resolve().parents[2]
CACHE_DIR = ROOT / "data" / "raw" / "llm_cache"
URL = "https://openrouter.ai/api/v1/chat/completions"
USER_AGENT = "scotus-evidence-map/0.1 (research project)"
RETRY_WAITS_S = (5, 15, 30, 60, 120, 240, 300)
MIN_INTERVAL_S = 1.0
# HTTP or upstream (error.code in a 200 body) statuses worth retrying
TRANSIENT = (408, 429, 500, 502, 503, 504)

_last_call = 0.0


class LLMError(RuntimeError):
    pass


@dataclass
class LLMResult:
    parsed: BaseModel
    request_hash: str
    model: str
    provider: str | None
    usage: dict | None
    cached: bool
    attempts: int


def _settings() -> tuple[str, str]:
    load_dotenv(ROOT / ".env")
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise LLMError("OPENROUTER_API_KEY is not set (see .env.example)")
    return key, os.environ.get("LLM_MODEL", "google/gemma-4-26b-a4b-it:free")


def default_model() -> str:
    return _settings()[1]


# Long-context calls (a whole transcript in one prompt: baseline (a), faithfulness judge) exceed the
# Google AI Studio free tier's 16,000 input tokens per minute. They go to the paid variant of the
# same model on OpenRouter, skipping the BYOK Google AI Studio key, cheapest provider that supports
# every request parameter (forced tool call). OpenRouter provider-routing docs, read 2026-12-12.
LONG_PROVIDER = {"ignore": ["google-ai-studio"], "require_parameters": True, "sort": "price"}


def long_context_model() -> str:
    _settings()
    return os.environ.get("LLM_LONG_MODEL") or default_model().removesuffix(":free")


def request_hash(body: dict) -> str:
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def _post(body: dict) -> tuple[dict, bool]:
    """POST with disk cache and retries on 429/5xx. Returns (response json, from_cache)."""
    global _last_call
    h = request_hash(body)
    path = CACHE_DIR / f"{h}.json"
    if path.exists():
        return json.loads(path.read_text("utf-8"))["response"], True

    key, _ = _settings()
    headers = {
        "Authorization": f"Bearer {key}",
        "User-Agent": USER_AGENT,
        "X-Title": "scotus-evidence-map",
    }
    last_err = None
    for wait in (0, *RETRY_WAITS_S):
        time.sleep(max(wait, MIN_INTERVAL_S - (time.monotonic() - _last_call)))
        try:
            r = httpx.post(URL, json=body, headers=headers, timeout=300)
        except httpx.HTTPError as e:
            last_err = repr(e)
            continue
        finally:
            _last_call = time.monotonic()
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code == 200 and "error" not in data:
            CACHE_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"request": body, "response": data}, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )
            return data, False
        last_err = f"HTTP {r.status_code}: {json.dumps(data.get('error', r.text))[:500]}"
        upstream = (data.get("error") or {}).get("code") if isinstance(data, dict) else None
        if r.status_code not in TRANSIENT and upstream not in TRANSIENT:
            break
    raise LLMError(f"OpenRouter call failed: {last_err}")


def call_tool[T: BaseModel](
    system: str,
    user: str,
    tool_name: str,
    tool_description: str,
    schema: type[T],
    model: str | None = None,
    max_tokens: int = 8000,
    provider: dict | None = None,
) -> LLMResult:
    """Ask the model to answer by calling one function whose arguments follow `schema`."""
    model = model or default_model()
    tool = {
        "type": "function",
        "function": {
            "name": tool_name,
            "description": tool_description,
            "parameters": schema.model_json_schema(),
        },
    }
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    for attempt in (1, 2):
        body = {
            "model": model,
            "messages": messages,
            "tools": [tool],
            "tool_choice": {"type": "function", "function": {"name": tool_name}},
            "temperature": 0,
            "seed": 7,
            "max_tokens": max_tokens,
        }
        if provider:  # left out otherwise, so earlier cached requests keep their hashes
            body["provider"] = provider
        data, cached = _post(body)
        msg = data["choices"][0]["message"]
        calls = [c for c in msg.get("tool_calls") or [] if c["function"]["name"] == tool_name]
        error = None
        if not calls:
            error = f"no {tool_name} call in the response"
        else:
            try:
                parsed = schema.model_validate_json(calls[0]["function"]["arguments"])
                return LLMResult(
                    parsed=parsed,
                    request_hash=request_hash(body),
                    model=data.get("model", model),
                    provider=data.get("provider"),
                    usage=data.get("usage"),
                    cached=cached,
                    attempts=attempt,
                )
            except ValidationError as e:
                error = str(e)[:1500]
        messages = messages + [
            {
                "role": "assistant",
                "content": msg.get("content") or "",
                "tool_calls": msg.get("tool_calls"),
            }
            if calls
            else {"role": "assistant", "content": msg.get("content") or ""},
        ]
        if calls:
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": calls[0].get("id", "call_0"),
                    "content": f"Invalid arguments: {error}. Call {tool_name} again with valid "
                    "arguments.",
                }
            )
        else:
            messages.append({"role": "user", "content": f"You must answer by calling {tool_name}."})
    raise LLMError(f"{tool_name}: no valid answer after 2 attempts: {error}")
