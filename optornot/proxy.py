"""
OptOrNot Proxy
--------------
FastAPI server that intercepts LLM calls + runs the governor.

Flow:
  1. Query comes in → check EverOS memory
  2. If memory hit → route compact context through the cheap model
  3. If miss → route the raw query to a cheap/full model
  4. Log everything to Snowflake
  5. Governor evaluates: would consolidation have positive expected value?
  6. Log an advisory verdict; execution requires a targeted EverOS adapter.
"""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from pydantic import BaseModel

try:  # Package imports for tests and `uvicorn optornot.proxy:app`.
    from .governor import (
        ClusterStats,
        evaluate_cluster,
        observed_baseline,
        record_observation,
        should_optimize,
    )
    from .llm import call_llm
    from .logger import get_snowflake_conn, log_governor_decision, log_trace
    from .memory import add_memory, check_memory_hit, search_memory, semantic_hash
    from .router import count_tokens, estimate_cost, route_query
except ImportError:  # Script imports for `cd optornot && python proxy.py`.
    from governor import (
        ClusterStats,
        evaluate_cluster,
        observed_baseline,
        record_observation,
        should_optimize,
    )
    from llm import call_llm
    from logger import get_snowflake_conn, log_governor_decision, log_trace
    from memory import add_memory, check_memory_hit, search_memory, semantic_hash
    from router import count_tokens, estimate_cost, route_query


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
    bypass_memory: bool = False


class LiveDemoRequest(BaseModel):
    query: str = (
        "Design and compare two rollout strategies for an AI support agent that "
        "must preserve answer quality while minimizing inference cost. Give a "
        "concise recommendation with three reasons."
    )


class GovernorVerdict(BaseModel):
    cluster_id: str
    approved: bool
    env: float  # expected net value in tokens
    confidence: float
    expected_future_uses: float
    savings_per_use: int
    optimization_cost: int
    savings_source: str
    optimization_cost_source: str
    reasoning: str
    executed: bool = False
    execution_status: str = "advisory_only"


class ChatResponse(BaseModel):
    response: str
    tier: str
    tokens_saved: int
    cost_saved: float
    baseline_cost: float
    cost_savings_pct: float
    baseline_tokens: int
    actual_tokens: int
    prompt_tokens: int
    completion_tokens: int
    provider_cost: float
    usage_source: str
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
    hit = None if req.bypass_memory else check_memory_hit(req.user_id, query)
    memory_hit = hit is not None

    # --- Route ---
    route = route_query(query, memory_hit)

    # --- Build a demand cohort key for the governor ---
    # This is an exact normalized-query hash, not an EverOS internal cluster ID.
    # The public Reflection trigger operates globally, so this verdict remains
    # advisory until a cluster-targeted execution adapter exists.
    cluster_id = f"{req.user_id}:{q_hash}"

    # --- Build the smallest defensible prompt ---
    model_tier = route["model_tier"]
    if req.bypass_memory:
        context_memories = []
    elif memory_hit:
        context_memories = [hit]
    else:
        context_memories = search_memory(req.user_id, query, top_k=3)

    if context_memories:
        known = "\n".join(
            m.get("content", m.get("memory", ""))
            for m in context_memories
            if isinstance(m, dict)
        )
        optimized_prompt = (
            f"Relevant memory context:\n{known}\n\n"
            f"Answer the new question accurately and concisely. Do not merely "
            f"repeat or narrate the memory.\nQuestion: {query}"
        )
    else:
        optimized_prompt = query

    llm_result = call_llm(optimized_prompt, model_tier)
    response_text = llm_result.text
    prompt_tokens = llm_result.prompt_tokens
    completion_tokens = llm_result.completion_tokens
    actual_tokens = llm_result.total_tokens
    actual_cost = llm_result.cost
    usage_source = llm_result.usage_source
    model_used = llm_result.model

    # Defensive fallback: keep the demo operational if a provider omits
    # usage, while labeling the receipt as estimated instead of measured.
    if not actual_tokens:
        prompt_tokens = count_tokens(optimized_prompt)
        completion_tokens = count_tokens(response_text)
        actual_tokens = prompt_tokens + completion_tokens
        usage_source = "estimated_fallback"
    if actual_cost is None:
        actual_cost = estimate_cost(prompt_tokens, model_tier, "input") + estimate_cost(
            completion_tokens, model_tier, "output"
        )

    # --- Savings math ---
    record_observation(
        cluster_id,
        req.user_id,
        actual_tokens=actual_tokens,
        actual_cost=actual_cost,
        memory_hit=memory_hit,
    )
    baseline_tokens, baseline_cost = observed_baseline(cluster_id)
    original_tokens = baseline_tokens or actual_tokens
    tokens_saved = max(original_tokens - actual_tokens, 0)
    cost_original = baseline_cost or actual_cost
    cost_optimized = actual_cost
    latency_ms = int((time.time() - start) * 1000)

    # --- Log to Snowflake ---
    log_trace(
        _sf_conn,
        {
            "user_id": req.user_id,
            "session_id": req.session_id,
            "query_hash": q_hash,
            "tier": route["tier"],
            "original_tokens": original_tokens,
            "optimized_tokens": actual_tokens,
            "tokens_saved": tokens_saved,
            "cost_original": cost_original,
            "cost_optimized": cost_optimized,
            "model_used": model_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "provider_cost": actual_cost,
            "usage_source": usage_source,
            "latency_ms": latency_ms,
            "memory_hit": memory_hit,
            "query_text": query,
            "response_preview": response_text[:200],
        },
    )

    # --- Store in EverOS ---
    add_memory(
        req.user_id,
        req.session_id,
        [
            {"role": "user", "content": query},
            {"role": "assistant", "content": response_text[:500]},
        ],
    )

    # --- Governor: should we optimize this cluster? ---
    decision = should_optimize(cluster_id)
    governor_verdict = GovernorVerdict(
        cluster_id=cluster_id,
        approved=decision.approve,
        env=round(decision.env, 1),
        confidence=round(decision.confidence, 3),
        expected_future_uses=round(decision.expected_future_uses, 1),
        savings_per_use=decision.savings_per_use,
        optimization_cost=decision.optimization_cost,
        savings_source=decision.savings_source,
        optimization_cost_source=decision.optimization_cost_source,
        reasoning=decision.reasoning,
    )
    log_governor_decision(
        _sf_conn,
        {
            "cluster_id": cluster_id,
            "user_id": req.user_id,
            "approved": decision.approve,
            "env": decision.env,
            "confidence": decision.confidence,
            "expected_future_uses": decision.expected_future_uses,
            "optimization_cost": decision.optimization_cost,
            "savings_per_use": decision.savings_per_use,
            "savings_source": decision.savings_source,
            "optimization_cost_source": decision.optimization_cost_source,
            "execution_status": "advisory_only",
            "reasoning": decision.reasoning,
        },
    )

    return ChatResponse(
        response=response_text,
        tier=route["tier"],
        tokens_saved=max(tokens_saved, 0),
        cost_saved=round(max(cost_original - cost_optimized, 0), 6),
        baseline_cost=round(cost_original, 8),
        cost_savings_pct=round(
            max(cost_original - cost_optimized, 0) / cost_original * 100, 1
        )
        if cost_original
        else 0.0,
        baseline_tokens=original_tokens,
        actual_tokens=actual_tokens,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        provider_cost=round(actual_cost, 8),
        usage_source=usage_source,
        memory_hit=memory_hit,
        model_used=model_used,
        latency_ms=latency_ms,
        governor=governor_verdict,
    )


# --- Governor dashboard endpoint (for Streamlit) ---


@app.get("/governor/stats")
async def governor_stats():
    """Returns all cluster stats + decisions for the dashboard."""
    try:
        from .governor import get_all_stats
    except ImportError:
        from governor import get_all_stats
    stats = get_all_stats()
    results = []
    for cid, s in stats.items():
        d = should_optimize(cid)
        results.append(
            {
                "cluster_id": cid,
                "hit_count": s.hit_count,
                "avg_retrieval_tokens": s.avg_retrieval_tokens,
                "approved": d.approve,
                "env": round(d.env, 1),
                "confidence": round(d.confidence, 3),
                "expected_future_uses": round(d.expected_future_uses, 1),
                "savings_per_use": d.savings_per_use,
                "optimization_cost": d.optimization_cost,
                "savings_source": d.savings_source,
                "optimization_cost_source": d.optimization_cost_source,
                "reasoning": d.reasoning,
            }
        )
    return {"clusters": results}


@app.post("/demo/run")
async def run_live_demo(req: LiveDemoRequest):
    """Run a deterministic live proof against a verified pre-warmed episode.

    EverOS indexing latency is intentionally removed from the three-minute
    stage path. Both provider calls remain live: the first explicitly bypasses
    memory to establish the large-model baseline, while the second performs a
    real EverOS retrieval and routes the same workload through the small model.
    """
    run_id = uuid.uuid4().hex[:10]
    user_id = os.getenv("STAGE_DEMO_USER_ID", "local-demo-20260807")
    session_id = f"stage-demo-session-{run_id}"
    memory_proof = check_memory_hit(user_id, req.query)
    if memory_proof is None:
        return {
            "status": "memory_not_ready",
            "run_id": run_id,
            "waited_seconds": 0.0,
            "memory_score": None,
            "cold": None,
            "warm": None,
            "message": (
                "The pre-warmed EverOS episode is not currently visible. The "
                "stage demo stopped before spending provider tokens."
            ),
        }

    cold_request = ChatRequest(
        messages=[Message(role="user", content=req.query)],
        user_id=user_id,
        session_id=session_id,
        bypass_memory=True,
    )
    warm_request = ChatRequest(
        messages=[Message(role="user", content=req.query)],
        user_id=user_id,
        session_id=session_id,
    )

    try:
        cold = await proxy_chat(cold_request)
    except Exception as exc:  # noqa: BLE001 - stage endpoint must fail as JSON
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        status_suffix = f" with HTTP {status_code}" if status_code else ""
        return {
            "status": "provider_error",
            "run_id": run_id,
            "waited_seconds": 0.0,
            "memory_score": memory_proof.get("score"),
            "cold": None,
            "warm": None,
            "message": f"Cold provider call failed{status_suffix}. Retry safely.",
        }

    # Avoid immediately bursting the provider even though the two calls use
    # different model tiers. call_llm also retries bounded transient failures.
    await asyncio.sleep(1.5)
    try:
        warm = await proxy_chat(warm_request)
    except Exception as exc:  # noqa: BLE001 - stage endpoint must fail as JSON
        status_code = getattr(getattr(exc, "response", None), "status_code", None)
        status_suffix = f" with HTTP {status_code}" if status_code else ""
        return {
            "status": "provider_error",
            "run_id": run_id,
            "waited_seconds": 1.5,
            "memory_score": memory_proof.get("score"),
            "cold": cold.model_dump(),
            "warm": None,
            "message": f"Warm provider call failed{status_suffix}. Retry safely.",
        }
    status = "ok" if warm.memory_hit else "warm_miss"
    return {
        "status": status,
        "run_id": run_id,
        "waited_seconds": 0.0,
        "memory_score": memory_proof.get("score"),
        "memory_mode": "prewarmed_verified",
        "cold": cold.model_dump(),
        "warm": warm.model_dump(),
        "message": (
            "Verified cold-to-warm run completed."
            if status == "ok"
            else "EverOS was visible during polling, but the warm request missed."
        ),
    }


@app.get("/demo/approve-example")
async def approve_example():
    """Return a transparent positive-ROI benchmark for the decision boundary.

    The token reduction is measured with the same tokenizer used by the proxy.
    The regular reuse history is illustrative benchmark traffic and is labeled
    as such; it is never inserted into the production Snowflake trace ledger.
    """
    rules = [
        "Refunds are allowed within 30 days when the receipt is present and the item is unused.",
        "Escalate refund requests above 500 dollars to a senior support specialist.",
        "Never expose internal account identifiers, private notes, or payment credentials.",
        "For damaged goods, request one photo and offer replacement before refund.",
    ]
    raw_memory = "\n".join(rules * 16)
    compact_memory = "\n".join(dict.fromkeys(raw_memory.splitlines()))
    raw_tokens = count_tokens(raw_memory)
    compact_tokens = count_tokens(compact_memory)
    measured_savings = raw_tokens - compact_tokens

    now = time.time()
    hit_count = 10
    stats = ClusterStats(
        cluster_id="benchmark:repetitive-policy-memory",
        user_id="benchmark",
        hit_count=hit_count,
        hit_timestamps=[
            now - (hit_count - 1 - index) * 1800 for index in range(hit_count)
        ],
        total_tokens_retrieved=raw_tokens * hit_count,
        avg_retrieval_tokens=raw_tokens,
        created_at=now - 6 * 3600,
        cluster_size_tokens=raw_tokens,
        baseline_samples=hit_count,
        baseline_tokens_total=raw_tokens * hit_count,
        savings_samples=hit_count,
        observed_savings_tokens=measured_savings * hit_count,
    )
    decision = evaluate_cluster(stats)

    return {
        "scenario": "Repeated policy rules across agent sessions",
        "benchmark_type": "controlled_deterministic",
        "compression_method": "exact rule deduplication",
        "traffic_basis": "10 illustrative observations at regular 30-minute intervals",
        "raw_tokens": raw_tokens,
        "compact_tokens": compact_tokens,
        "measured_savings_per_use": measured_savings,
        "decision": {
            "approved": decision.approve,
            "env": round(decision.env, 1),
            "confidence": round(decision.confidence, 3),
            "expected_future_uses": round(decision.expected_future_uses, 1),
            "optimization_cost": decision.optimization_cost,
            "savings_source": decision.savings_source,
            "reasoning": decision.reasoning,
        },
        "disclosure": (
            "Compression savings are measured. Demand timing is controlled "
            "benchmark traffic, not production customer history."
        ),
    }


@app.get("/health")
async def health():
    return {"status": "ok", "service": "optornot-proxy"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "proxy:app",
        host="0.0.0.0",
        port=8080,
        reload=os.getenv("DEV_RELOAD") == "1",
    )
