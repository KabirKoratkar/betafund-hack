"""
LLM Client (OpenRouter)
------------------------
All LLM calls go through OpenRouter. No Cortex dependency.
OpenRouter = unified API that lets you call any model (Mistral, Llama, GPT, Claude, etc.)
via one endpoint. You pick the model string and it routes for you.
"""

import os
import httpx
from dotenv import load_dotenv

load_dotenv()

OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY") or os.getenv("EVEROS_LLM__API_KEY")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Model strings on OpenRouter (cheaper model for simple stuff, bigger for complex)
MODELS = {
    "cheap":  "mistralai/mistral-7b-instruct",       # ~$0.06/M tokens
    "full":   "mistralai/mistral-large-latest",       # ~$2/M input, $6/M output
}


def call_llm(prompt: str, model_tier: str = "full") -> str:
    """
    Call an LLM via OpenRouter.
    
    model_tier: "cheap" or "full" — maps to the MODELS dict above.
    Returns the text response.
    """
    model = MODELS.get(model_tier, MODELS["full"])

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
    resp.raise_for_status()
    data = resp.json()

    # OpenRouter returns OpenAI-compatible response format
    return data["choices"][0]["message"]["content"]
