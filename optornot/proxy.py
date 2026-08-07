"""
OptOrNot Proxy
------------------
FastAPI server that sits between your app and any LLM (via OpenRouter).

Flow:
  1. Incoming query hits /v1/chat/completions
  2. Check EverOS memory — if seen before, return cached (Tier 0, zero tokens)
  3. If not cached, classify complexity → route to cheap or full model (Tier 1 or 2)
  4. Strip redundant context (stuff EverOS already knows) to shrink the prompt
  5. Call LLM via OpenRouter with the optimized prompt
  6. Log the trace to Snowflake (tokens saved, cost delta, latency)
  7. Store the new Q&A pair in EverOS for future hits
  8. Return the response
"""

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from memory import semantic_hash, check_memory_hit, add_memory, search_memory
from router import route_query, count_tokens, estimate_cost
from logger import get_snowflake_conn, log_trace
from llm import call_llm


_sf_conn = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _sf_conn
    _sf_conn = get_snowflake_conn()
    yield
    if _sf_conn:
        _sf_conn.close()


app = FastAPI(title="OptOrNot Proxy", lifespan=lifespan)


class Message(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[Message]
    user_id: str = "anon"
    session_id: str = "default"
    model: str | None = None  # ignored — we pick the model


class ChatResponse(BaseModel):
    response: str
    tier: str
    tokens_saved: int
    cost_saved: float
    memory_hit: bool
    model_used: str | None
    latency_ms: int


@app.post("/v1/chat/completions", response_model=ChatResponse)
async def proxy_chat(req: ChatRequest):
    start = time.time()

    query = next(
        (m.content for m in reversed(req.messages) if m.role == "user"),
        "",
    )
    q_hash = semantic_hash(query)

    # Step 1: Check EverOS memory
    hit = check_memory_hit(req.user_id, query)
    memory_hit = hit is not None

    # Step 2: Route
    route = route_query(query, memory_hit)

    # Step 3: Get response
    if memory_hit:
        response_text = hit.get("content", hit.get("memory", str(hit)))
        optimized_tokens = 0
        model_tier = None
    else:
        model_tier = route["model_tier"]
        # Build optimized prompt — inject known context compactly
        context_memories = search_memory(req.user_id, query, top_k=3)
        if context_memories:
            known = "\n".join(
                m.get("content", m.get("memory", ""))
                for m in context_memories
                if isinstance(m, dict)
            )
            optimized_prompt = (
                f"Known context about this user:\n{known}\n\n"
                f"New question (answer concisely): {query}"
            )
        else:
            optimized_prompt = query

        optimized_tokens = count_tokens(optimized_prompt)
        response_text = call_llm(optimized_prompt, model_tier)

    # Step 4: Calculate savings
    original_tokens = route["original_tokens"]
    tokens_saved = original_tokens - (optimized_tokens or 0)
    cost_original = estimate_cost(original_tokens, "full", "input")
    cost_optimized = estimate_cost(optimized_tokens, model_tier or "full", "input") if not memory_hit else 0.0
    latency_ms = int((time.time() - start) * 1000)

    # Step 5: Log to Snowflake
    log_trace(_sf_conn, {
        "user_id": req.user_id,
        "session_id": req.session_id,
        "query_hash": q_hash,
        "tier": route["tier"],
        "original_tokens": original_tokens,
        "optimized_tokens": optimized_tokens,
        "tokens_saved": tokens_saved,
        "cost_original": cost_original,
        "cost_optimized": cost_optimized,
        "model_used": model_tier or "memory",
        "latency_ms": latency_ms,
        "memory_hit": memory_hit,
        "query_text": query,
        "response_preview": response_text[:200],
    })

    # Step 6: Store in EverOS
    add_memory(req.user_id, req.session_id, [
        {"role": "user", "content": query},
        {"role": "assistant", "content": response_text[:500]},
    ])

    return ChatResponse(
        response=response_text,
        tier=route["tier"],
        tokens_saved=max(tokens_saved, 0),
        cost_saved=round(max(cost_original - cost_optimized, 0), 6),
        memory_hit=memory_hit,
        model_used=model_tier or "memory",
        latency_ms=latency_ms,
    )


@app.get("/health")
async def health():
    return {"status": "ok", "service": "optornot-proxy"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("proxy:app", host="0.0.0.0", port=8080, reload=True)
