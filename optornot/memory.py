"""
EverOS Memory Layer
-------------------
Wraps EverOS (cloud or local) to store and retrieve conversation memories.
The proxy checks here FIRST — if memory has the answer, we skip the full LLM call.
"""

import os
import hashlib
import httpx
from dotenv import load_dotenv

load_dotenv()

# --- Config ---
EVEROS_CLOUD_KEY = os.getenv("EVEROS_CLOUD_API_KEY")
EVEROS_LOCAL_URL = os.getenv("EVEROS_URL", "http://127.0.0.1:8000")
USE_CLOUD = bool(EVEROS_CLOUD_KEY)

APP_ID = "optornot"
PROJECT_ID = "hackathon"


def semantic_hash(text: str) -> str:
    """Quick hash of query text for dedup / cache key lookup."""
    return hashlib.sha256(text.strip().lower().encode()).hexdigest()[:16]


# ──────────────────────────────────────────────
# Cloud SDK path
# ──────────────────────────────────────────────

def _cloud_add(user_id: str, session_id: str, messages: list[dict]) -> dict:
    """Store messages in EverOS Cloud."""
    from everos_cloud_sdk import EverOSClient
    client = EverOSClient(api_key=EVEROS_CLOUD_KEY)
    return client.memory.add(
        user_id=user_id,
        session_id=session_id,
        messages=messages,
    )


def _cloud_search(user_id: str, query: str, top_k: int = 5) -> list[dict]:
    """Search EverOS Cloud memory."""
    from everos_cloud_sdk import EverOSClient
    client = EverOSClient(api_key=EVEROS_CLOUD_KEY)
    return client.memory.search(
        user_id=user_id,
        query=query,
        top_k=top_k,
    )


# ──────────────────────────────────────────────
# Local API path
# ──────────────────────────────────────────────

def _local_add(user_id: str, session_id: str, messages: list[dict]) -> dict:
    """Store messages in local EverOS server."""
    import time
    ts = int(time.time() * 1000)
    formatted = [
        {"sender_id": user_id, "role": m["role"], "timestamp": ts, "content": m["content"]}
        for m in messages
    ]
    # Add memory
    r = httpx.post(f"{EVEROS_LOCAL_URL}/api/v2/memory/add", json={
        "session_id": session_id,
        "app_id": APP_ID,
        "project_id": PROJECT_ID,
        "messages": formatted,
    })
    # Force extraction (flush makes EverOS process the messages into searchable memory)
    httpx.post(f"{EVEROS_LOCAL_URL}/api/v2/memory/flush", json={
        "session_id": session_id,
        "app_id": APP_ID,
        "project_id": PROJECT_ID,
    })
    return r.json()


def _local_search(user_id: str, query: str, top_k: int = 5) -> list[dict]:
    """Search local EverOS memory."""
    r = httpx.post(f"{EVEROS_LOCAL_URL}/api/v2/memory/search", json={
        "user_id": user_id,
        "app_id": APP_ID,
        "project_id": PROJECT_ID,
        "query": query,
        "top_k": top_k,
    })
    return r.json()


# ──────────────────────────────────────────────
# Public API (auto-picks cloud vs local)
# ──────────────────────────────────────────────

def add_memory(user_id: str, session_id: str, messages: list[dict]) -> dict:
    """Store conversation turn in EverOS. Call after every proxy response."""
    if USE_CLOUD:
        return _cloud_add(user_id, session_id, messages)
    return _local_add(user_id, session_id, messages)


def search_memory(user_id: str, query: str, top_k: int = 5) -> list[dict]:
    """
    Search EverOS for relevant past context.
    Returns list of memory hits — if non-empty, we might skip the full LLM call.
    """
    if USE_CLOUD:
        return _cloud_search(user_id, query, top_k)
    return _local_search(user_id, query, top_k)


def check_memory_hit(user_id: str, query: str, threshold: float = 0.85) -> dict | None:
    """
    High-level check: is this query answerable from memory alone?
    Returns the best hit if confidence is above threshold, else None.
    
    threshold = how similar the stored memory needs to be (0-1 scale).
    0.85 = very similar queries get cached, novel ones go to the LLM.
    """
    results = search_memory(user_id, query, top_k=1)

    if not results:
        return None

    # EverOS returns results with a score field (higher = more relevant)
    # Exact field name depends on cloud vs local — normalize here
    best = results[0] if isinstance(results, list) else None
    if best and isinstance(best, dict):
        score = best.get("score", best.get("relevance", 0))
        if score >= threshold:
            return best

    return None
