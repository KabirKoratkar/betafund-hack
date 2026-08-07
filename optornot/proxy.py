"""
OptOrNot Proxy
--------------
FastAPI server that intercepts LLM calls + runs the governor.

Flow:
  1. Query comes in → check EverOS memory
  2. If memory hit → return cached (Tier 0)
  3. If miss → route to cheap/full model via OpenRouter
  4. Log everything to Snowflake
  5. Governor evaluates: would consolidation have positive expected value?
  6. Log an advisory verdict; execution requires a targeted EverOS adapter.
"""

import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

from memory import semantic_hash, check_memory_hit, add_memory, search_memory
from router import route_query, count_tokens, estimate_cost
from logger import get_snowflake_conn, log_governor_decision, log_trace
from llm import call_llm
from governor import record_hit, should_optimize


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
    model: str | None = None


class GovernorVerdict(BaseModel):
    cluster_id: str
    approved: bool
    env: float          # expected net value in tokens
    confidence: float
    reasoning: str
    executed: bool = False
    execution_status: str = "advisory_only"


class ChatResponse(BaseModel):
    response: str
    tier: str
    tokens_saved: int
    cost_saved: float
    memory_hit: bool
    model_used: str | None
    latency_ms: int
    governor: GovernorVerdict | None = None  # included when governor runs


@app.post("/v1/chat/completions", response_model=ChatResponse)
async def proxy_chat(req: ChatRequest):
    start = time.time()

    query = next(
        (m.content for m in reversed(req.messages) if m.role == "user"),
        "",
    )
    q_hash = semantic_hash(query)

    # --- Memory check ---
    hit = check_memory_hit(req.user_id, query)
    memory_hit = hit is not None

    # --- Route ---
    route = route_query(query, memory_hit)

    # --- Build a demand cohort key for the governor ---
    # This is an exact normalized-query hash, not an EverOS internal cluster ID.
    # The public Reflection trigger operates globally, so this verdict remains
    # advisory until a cluster-targeted execution adapter exists.
    cluster_id = f"{req.user_id}:{q_hash}"

    # --- Get response ---
    if memory_hit:
        response_text = hit.get("content", hit.get("memory", str(hit)))
        optimized_tokens = 0
        model_tier = None
        # Record hit for governor tracking
        record_hit(cluster_id, req.user_id, tokens_retrieved=0)
    else:
        model_tier = route["model_tier"]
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

        # Record hit with actual tokens used
        record_hit(cluster_id, req.user_id, tokens_retrieved=optimized_tokens)

    # --- Savings math ---
    original_tokens = route["original_tokens"]
    tokens_saved = original_tokens - (optimized_tokens or 0)
    cost_original = estimate_cost(original_tokens, "full", "input")
    cost_optimized = estimate_cost(optimized_tokens, model_tier or "full", "input") if not memory_hit else 0.0
    latency_ms = int((time.time() - start) * 1000)

    # --- Log to Snowflake ---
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

    # --- Store in EverOS ---
    add_memory(req.user_id, req.session_id, [
        {"role": "user", "content": query},
        {"role": "assistant", "content": response_text[:500]},
    ])

    # --- Governor: should we optimize this cluster? ---
    decision = should_optimize(cluster_id)
    governor_verdict = GovernorVerdict(
        cluster_id=cluster_id,
        approved=decision.approve,
        env=round(decision.env, 1),
        confidence=round(decision.confidence, 3),
        reasoning=decision.reasoning,
    )
    log_governor_decision(_sf_conn, {
        "cluster_id": cluster_id,
        "user_id": req.user_id,
        "approved": decision.approve,
        "env": decision.env,
        "confidence": decision.confidence,
        "expected_future_uses": decision.expected_future_uses,
        "optimization_cost": decision.optimization_cost,
        "reasoning": decision.reasoning,
    })

    return ChatResponse(
        response=response_text,
        tier=route["tier"],
        tokens_saved=max(tokens_saved, 0),
        cost_saved=round(max(cost_original - cost_optimized, 0), 6),
        memory_hit=memory_hit,
        model_used=model_tier or "memory",
        latency_ms=latency_ms,
        governor=governor_verdict,
    )


# --- Governor dashboard endpoint (for Streamlit) ---

@app.get("/governor/stats")
async def governor_stats():
    """Returns all cluster stats + decisions for the dashboard."""
    from governor import get_all_stats
    stats = get_all_stats()
    results = []
    for cid, s in stats.items():
        d = should_optimize(cid)
        results.append({
            "cluster_id": cid,
            "hit_count": s.hit_count,
            "avg_retrieval_tokens": s.avg_retrieval_tokens,
            "approved": d.approve,
            "env": round(d.env, 1),
            "confidence": round(d.confidence, 3),
            "reasoning": d.reasoning,
        })
    return {"clusters": results}


@app.get("/health")
async def health():
    return {"status": "ok", "service": "optornot-proxy"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("proxy:app", host="0.0.0.0", port=8080, reload=True)
