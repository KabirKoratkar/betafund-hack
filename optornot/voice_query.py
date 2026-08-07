"""
Voice Query Interface
---------------------
Takes natural language (from VoiceCursor or typed) → converts to a Snowflake query
→ returns the answer in plain English.

Usage: Run as a simple CLI or integrate into the Streamlit dashboard.

  python voice_query.py "How much have you saved me?"
"""

import os
import sys

import snowflake.connector

try:
    from .config import load_environment
except ImportError:
    from config import load_environment

load_environment()


def get_conn():
    return snowflake.connector.connect(
        account=os.getenv("SNOWFLAKE_ACCOUNT"),
        user=os.getenv("SNOWFLAKE_USER"),
        password=os.getenv("SNOWFLAKE_PASSWORD"),
        database=os.getenv("SNOWFLAKE_DATABASE", "OPT_OR_NOT"),
        schema=os.getenv("SNOWFLAKE_SCHEMA", "PROXY"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
    )


# Pre-built queries for common natural language questions
QUERY_MAP = {
    "saved": """
        SELECT SUM(tokens_saved) as tokens, ROUND(SUM(cost_original - cost_optimized), 4) as dollars
        FROM token_traces
    """,
    "hit rate": """
        SELECT ROUND(SUM(CASE WHEN memory_hit THEN 1 ELSE 0 END)::FLOAT / COUNT(*) * 100, 1) as pct
        FROM token_traces
    """,
    "queries": """
        SELECT COUNT(*) as total FROM token_traces
    """,
    "breakdown": """
        SELECT tier, COUNT(*) as count, SUM(tokens_saved) as tokens_saved
        FROM token_traces GROUP BY tier ORDER BY count DESC
    """,
}


def match_query(natural_input: str) -> str:
    """Simple keyword matching to pick the right SQL query."""
    lower = natural_input.lower()
    if any(w in lower for w in ["saved", "save", "cost", "money", "dollar"]):
        return QUERY_MAP["saved"]
    if any(w in lower for w in ["hit rate", "cache", "memory hit"]):
        return QUERY_MAP["hit rate"]
    if any(w in lower for w in ["how many", "total", "queries", "count"]):
        return QUERY_MAP["queries"]
    if any(w in lower for w in ["breakdown", "tier", "distribution"]):
        return QUERY_MAP["breakdown"]
    # Default: show savings
    return QUERY_MAP["saved"]


def answer(natural_input: str) -> str:
    """Take a natural language question, run the SQL, return plain English."""
    sql = match_query(natural_input)
    conn = get_conn()
    cursor = conn.cursor()
    cursor.execute(sql)
    cols = [desc[0] for desc in cursor.description]
    rows = cursor.fetchall()
    conn.close()

    if not rows or rows[0][0] is None:
        return "No data yet — send some queries through the proxy first."

    # Format the answer
    row = rows[0]
    if "tokens" in cols and "dollars" in cols:
        return f"I've saved you {int(row[0]):,} tokens — that's ${row[1]:.4f} so far."
    if "pct" in cols:
        return f"Memory hit rate is {row[0]}%."
    if "total" in cols:
        return f"{int(row[0]):,} queries processed."
    # Breakdown
    lines = [f"  {r[0]}: {r[1]} queries, {int(r[2]):,} tokens saved" for r in rows]
    return "Tier breakdown:\n" + "\n".join(lines)


if __name__ == "__main__":
    question = (
        " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "How much have you saved me?"
    )
    print(answer(question))
