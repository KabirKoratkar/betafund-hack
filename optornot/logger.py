"""
Snowflake Trace Logger
----------------------
Logs every proxied LLM call to the token_traces table.
The Streamlit dashboard reads from this table to show live savings.
"""

import os

import snowflake.connector

try:
    from .config import configured_value, load_environment
except ImportError:
    from config import configured_value, load_environment

load_environment()


def get_snowflake_conn():
    """Create a Snowflake connection using env vars."""
    required = ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_PASSWORD")
    if not all(configured_value(name) for name in required):
        print("[snowflake] credentials missing; running without persistence")
        return None
    return snowflake.connector.connect(
        account=os.getenv("SNOWFLAKE_ACCOUNT"),
        user=os.getenv("SNOWFLAKE_USER"),
        password=os.getenv("SNOWFLAKE_PASSWORD"),
        database=os.getenv("SNOWFLAKE_DATABASE", "OPT_OR_NOT"),
        schema=os.getenv("SNOWFLAKE_SCHEMA", "PROXY"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
    )


def log_trace(conn, trace: dict):
    """
    Insert one trace row into token_traces.
    """
    if conn is None:
        return
    with conn.cursor() as cursor:
        cursor.execute(
            """
        INSERT INTO token_traces
        (user_id, session_id, query_hash, tier, original_tokens,
         optimized_tokens, tokens_saved, cost_original, cost_optimized,
         model_used, latency_ms, memory_hit, query_text, response_preview,
         prompt_tokens, completion_tokens, provider_cost, usage_source)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s)
        """,
            (
                trace.get("user_id", "anon"),
                trace.get("session_id", "default"),
                trace.get("query_hash", ""),
                trace.get("tier", "full_agent"),
                trace.get("original_tokens", 0),
                trace.get("optimized_tokens", 0),
                trace.get("tokens_saved", 0),
                trace.get("cost_original", 0.0),
                trace.get("cost_optimized", 0.0),
                trace.get("model_used", "unknown"),
                trace.get("latency_ms", 0),
                trace.get("memory_hit", False),
                trace.get("query_text", "")[:500],
                trace.get("response_preview", "")[:200],
                trace.get("prompt_tokens", 0),
                trace.get("completion_tokens", 0),
                trace.get("provider_cost", 0.0),
                trace.get("usage_source", "unknown"),
            ),
        )


def log_governor_decision(conn, decision: dict):
    """Persist one advisory governor verdict for auditability."""
    if conn is None:
        return
    with conn.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO governor_decisions
            (cluster_id, user_id, approved, env, confidence,
             expected_future_uses, optimization_cost, savings_per_use,
             savings_source, optimization_cost_source, execution_status,
             reasoning)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
            (
                decision.get("cluster_id", ""),
                decision.get("user_id", "anon"),
                decision.get("approved", False),
                decision.get("env", 0.0),
                decision.get("confidence", 0.0),
                decision.get("expected_future_uses", 0.0),
                decision.get("optimization_cost", 0),
                decision.get("savings_per_use", 0),
                decision.get("savings_source", "unknown"),
                decision.get("optimization_cost_source", "unknown"),
                decision.get("execution_status", "advisory_only"),
                decision.get("reasoning", "")[:1000],
            ),
        )
