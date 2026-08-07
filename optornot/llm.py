"""
LLM Client (OpenRouter)
------------------------
All LLM calls go through OpenRouter. No Cortex dependency.
OpenRouter = unified API that lets you call any model (Mistral, Llama, GPT, Claude, etc.)
via one endpoint. You pick the model string and it routes for you.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass

import httpx

try:
    from .config import load_environment
except ImportError:
    from config import load_environment

load_environment()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY") or os.getenv("EVEROS_LLM__API_KEY")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Current OpenRouter model IDs; environment overrides protect against catalog drift.
MODELS = {
    "cheap": os.getenv(
        "OPENROUTER_CHEAP_MODEL",
        "mistralai/mistral-small-24b-instruct-2501",
    ),
    "full": os.getenv(
        "OPENROUTER_FULL_MODEL",
        "mistralai/mistral-large-2512",
    ),
}


@dataclass(frozen=True)
class LLMResult:
    """Text plus the provider's economic receipt for one generation."""

    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    cost: float | None
    usage_source: str


def _usage_from_response(data: dict) -> dict:
    """Extract OpenRouter's native-tokenizer usage receipt."""
    usage = data.get("usage") or {}
    prompt_tokens = int(usage.get("prompt_tokens") or 0)
    completion_tokens = int(usage.get("completion_tokens") or 0)
    total_tokens = int(usage.get("total_tokens") or 0)
    if not total_tokens:
        total_tokens = prompt_tokens + completion_tokens

    raw_cost = usage.get("cost")
    cost = float(raw_cost) if raw_cost is not None else None
    return {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": total_tokens,
        "cost": cost,
        "usage_source": "openrouter" if total_tokens else "missing",
    }


def call_llm(prompt: str, model_tier: str = "full") -> LLMResult:
    """
    Call an LLM via OpenRouter.

    model_tier: "cheap" or "full" — maps to the MODELS dict above.
    Returns the text plus provider-reported tokens and cost.
    """
    model = MODELS.get(model_tier, MODELS["full"])

    resp = None
    retryable_statuses = {429, 500, 502, 503, 504}
    for attempt in range(4):
        resp = httpx.post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                "Content-Type": "application/json",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "max_tokens": 1024,
            },
            timeout=30.0,
        )
        if resp.status_code not in retryable_statuses or attempt == 3:
            break

        retry_after = resp.headers.get("Retry-After")
        try:
            provider_delay = float(retry_after) if retry_after else 0.0
        except ValueError:
            provider_delay = 0.0
        delay = min(max(provider_delay, 1.5 * (2**attempt)), 6.0)
        time.sleep(delay)

    assert resp is not None
    resp.raise_for_status()
    data = resp.json()

    # OpenRouter returns OpenAI-compatible text plus a usage receipt.
    usage = _usage_from_response(data)
    return LLMResult(
        text=data["choices"][0]["message"]["content"],
        model=data.get("model", model),
        **usage,
    )
