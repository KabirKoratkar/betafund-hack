"""
Query Router
------------
Classifies incoming queries by complexity → routes to the cheapest model that works.

Tiers:
  - Tier 0 (memory_context): EverOS context → cheap model
  - Tier 1 (compressed):  Simple query → cheap model via OpenRouter
  - Tier 2 (full_agent):  Complex query → full model via OpenRouter
"""

import tiktoken

# tiktoken = fast token counter (originally OpenAI's, works as a general tokenizer)
_enc = tiktoken.get_encoding("cl100k_base")

# --- Fallback pricing ($ per 1M tokens, from OpenRouter's 2026-08-07 catalog) ---
# Normal requests use the provider-reported cost receipt instead.
MODEL_COSTS = {
    "cheap": {"input": 0.05, "output": 0.08},
    "full": {"input": 0.50, "output": 1.50},
}

COMPLEX_KEYWORDS = [
    "analyze",
    "compare",
    "explain why",
    "step by step",
    "summarize the entire",
    "write a",
    "generate",
    "create",
    "multi-step",
    "reasoning",
    "evaluate",
    "design",
]


def count_tokens(text: str) -> int:
    return len(_enc.encode(text))


def classify_complexity(query: str) -> str:
    """Simple vs complex heuristic. Returns 'compressed' or 'full_agent'."""
    q_lower = query.lower()
    if count_tokens(query) > 200:
        return "full_agent"
    for kw in COMPLEX_KEYWORDS:
        if kw in q_lower:
            return "full_agent"
    return "compressed"


def estimate_cost(token_count: int, model_tier: str, direction: str = "input") -> float:
    """Estimate $ cost. direction = 'input' or 'output'."""
    rate = MODEL_COSTS.get(model_tier, MODEL_COSTS["full"])
    return (token_count / 1_000_000) * rate[direction]


def route_query(query: str, memory_hit: bool) -> dict:
    """
    Main routing function. Returns tier, model_tier, token counts, cost estimate.
    """
    original_tokens = count_tokens(query)

    if memory_hit:
        return {
            "tier": "memory_context",
            "model_tier": "cheap",
            "original_tokens": original_tokens,
            "optimized_tokens": original_tokens,
            "cost_estimate": estimate_cost(original_tokens, "cheap", "input"),
        }

    tier = classify_complexity(query)
    model_tier = "cheap" if tier == "compressed" else "full"

    return {
        "tier": tier,
        "model_tier": model_tier,
        "original_tokens": original_tokens,
        "optimized_tokens": original_tokens,
        "cost_estimate": estimate_cost(original_tokens, model_tier, "input"),
    }
