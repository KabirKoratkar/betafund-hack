"""
EverOS Memory Layer
-------------------
Wraps EverOS (cloud or local) to store and retrieve conversation memories.
The proxy checks here FIRST — if memory has the answer, we skip the full LLM call.

Two paths:
  - Cloud: `pip install everos-cloud` → uses EverOS managed service
  - Local: `pip install everos` → self-hosted, needs OpenRouter + DeepInfra keys

Set EVEROS_API_KEY in .env for cloud, or EVEROS_URL for local.
"""

from __future__ import annotations

import hashlib
import os
import time

import httpx

try:
    from .config import load_environment
except ImportError:
    from config import load_environment

load_environment()

# --- Config ---
EVEROS_API_KEY = os.getenv("EVEROS_API_KEY")  # cloud
EVEROS_LOCAL_URL = os.getenv("EVEROS_URL", "http://127.0.0.1:8000")  # local
USE_CLOUD = bool(EVEROS_API_KEY)

APP_ID = "optornot"
PROJECT_ID = "hackathon"


def semantic_hash(text: str) -> str:
    """Quick hash of query text for dedup / cache key lookup."""
    return hashlib.sha256(text.strip().lower().encode()).hexdigest()[:16]


# ──────────────────────────────────────────────
# Cloud SDK path (pip install everos-cloud)
# ──────────────────────────────────────────────

_cloud_client = None


def _get_cloud_client():
    """Lazy-init the EverOS Cloud client (reuse across calls)."""
    global _cloud_client
    if _cloud_client is None:
        from everos_cloud import EverOS

        _cloud_client = EverOS(
            api_key=EVEROS_API_KEY,
            app_id=APP_ID,
            project_id=PROJECT_ID,
        )
    return _cloud_client


def _cloud_add(user_id: str, session_id: str, messages: list[dict]) -> dict:
    """Store messages in EverOS Cloud."""
    client = _get_cloud_client()
    ts = int(time.time() * 1000)
    formatted = [
        {
            "sender_id": user_id if m["role"] == "user" else "optornot-agent",
            "role": m["role"],
            "timestamp": ts,
            "content": m["content"],
        }
        for m in messages
    ]
    resp = client.add(session_id=session_id, messages=formatted)
    client.flush(session_id=session_id)
    data = resp.model_dump(mode="json") if hasattr(resp, "model_dump") else str(resp)
    return {"status": "ok", "data": data}


def _cloud_search(user_id: str, query: str, top_k: int = 5) -> list[dict]:
    """Search EverOS Cloud memory."""
    client = _get_cloud_client()
    results = client.search(query, user_id=user_id, top_k=top_k)
    payload = (
        results.model_dump(mode="json") if hasattr(results, "model_dump") else results
    )
    return _normalize_search_payload({"data": payload})


# ──────────────────────────────────────────────
# Local API path (pip install everos, then `everos server start`)
# ──────────────────────────────────────────────


def _local_add(user_id: str, session_id: str, messages: list[dict]) -> dict:
    """Store messages in local EverOS server."""
    ts = int(time.time() * 1000)
    formatted = [
        {
            "sender_id": user_id if m["role"] == "user" else "optornot-agent",
            "role": m["role"],
            "timestamp": ts,
            "content": m["content"],
        }
        for m in messages
    ]
    # Add memory
    r = httpx.post(
        f"{EVEROS_LOCAL_URL}/api/v2/memory/add",
        json={
            "session_id": session_id,
            "app_id": APP_ID,
            "project_id": PROJECT_ID,
            "messages": formatted,
        },
        timeout=10,
    )
    r.raise_for_status()

    # Flush = forces EverOS to extract structured memory from raw messages
    flush = httpx.post(
        f"{EVEROS_LOCAL_URL}/api/v2/memory/flush",
        json={
            "session_id": session_id,
            "app_id": APP_ID,
            "project_id": PROJECT_ID,
        },
        timeout=10,
    )
    flush.raise_for_status()

    return r.json()


def _local_search(user_id: str, query: str, top_k: int = 5) -> list[dict]:
    """Search local EverOS memory."""
    r = httpx.post(
        f"{EVEROS_LOCAL_URL}/api/v2/memory/search",
        json={
            "user_id": user_id,
            "app_id": APP_ID,
            "project_id": PROJECT_ID,
            "query": query,
            "top_k": top_k,
        },
        timeout=10,
    )
    r.raise_for_status()
    return _normalize_search_payload(r.json())


def _normalize_search_payload(data: object) -> list[dict]:
    """Normalize current EverOS v2 and legacy search response shapes.

    EverOS v2 returns ``{"request_id": ..., "data": {"episodes": [...]}}``.
    Keeping legacy list/``results`` support costs little and makes the proxy
    tolerant of cloud adapters with a flatter response.
    """
    items: list[dict] = []
    if isinstance(data, list):
        items = [item for item in data if isinstance(item, dict)]
    elif isinstance(data, dict):
        if isinstance(data.get("results"), list):
            items = [item for item in data["results"] if isinstance(item, dict)]
        elif isinstance(data.get("data"), dict):
            body = data["data"]
            episodes = body.get("episodes", [])
            items = [item for item in episodes if isinstance(item, dict)]

    normalized = []
    for item in items:
        content = (
            item.get("content")
            or item.get("memory")
            or item.get("episode")
            or item.get("summary")
            or ""
        )
        normalized.append(
            {
                "id": item.get("id"),
                "content": str(content),
                "score": float(item.get("score", item.get("relevance", 0.0)) or 0.0),
                "source": "everos",
            }
        )
    return normalized


# ──────────────────────────────────────────────
# Public API (auto-picks cloud vs local)
# ──────────────────────────────────────────────


def add_memory(user_id: str, session_id: str, messages: list[dict]) -> dict:
    """Store conversation turn in EverOS. Call after every proxy response."""
    try:
        if USE_CLOUD:
            return _cloud_add(user_id, session_id, messages)
        return _local_add(user_id, session_id, messages)
    except Exception as e:  # noqa: BLE001 - memory must degrade to the LLM path
        print(f"[memory] add failed: {e}")
        return {"error": str(e)}


def search_memory(user_id: str, query: str, top_k: int = 5) -> list[dict]:
    """Search EverOS for relevant past context."""
    try:
        if USE_CLOUD:
            return _cloud_search(user_id, query, top_k)
        return _local_search(user_id, query, top_k)
    except Exception as e:  # noqa: BLE001 - memory must degrade to the LLM path
        print(f"[memory] search failed: {e}")
        return []


def check_memory_hit(user_id: str, query: str, threshold: float = 0.80) -> dict | None:
    """
    Return relevant EverOS context when its score clears the threshold.

    The returned episode is evidence for a smaller model, not a cached final
    answer. EverOS episodes are narrative memories and must not be served as if
    they were byte-for-byte assistant responses.
    """
    results = search_memory(user_id, query, top_k=1)
    if not results:
        return None

    best = results[0]
    if isinstance(best, dict):
        score = best.get("score", 0)
        if score >= threshold:
            return best
    return None
