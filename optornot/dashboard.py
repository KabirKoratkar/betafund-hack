"""
OptOrNot Dashboard
----------------------
Streamlit app showing live token savings from the proxy.

Run:  streamlit run dashboard.py
"""

import streamlit as st
import snowflake.connector
import pandas as pd
import os
from dotenv import load_dotenv

load_dotenv()

st.set_page_config(page_title="OptOrNot", page_icon="", layout="wide")
st.title("⚡ OptOrNot — Live Token Savings")

# ── Snowflake Connection ──

@st.cache_resource
def get_conn():
    return snowflake.connector.connect(
        account=os.getenv("SNOWFLAKE_ACCOUNT"),
        user=os.getenv("SNOWFLAKE_USER"),
        password=os.getenv("SNOWFLAKE_PASSWORD"),
        database=os.getenv("SNOWFLAKE_DATABASE", "OPT_OR_NOT"),
        schema=os.getenv("SNOWFLAKE_SCHEMA", "PROXY"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
    )

conn = get_conn()

# ── Key Metrics ──

col1, col2, col3, col4 = st.columns(4)

df = pd.read_sql("SELECT * FROM cost_savings_dashboard LIMIT 100", conn)

if df.empty:
    st.info("No traces yet — send some queries through the proxy to see data here.")
    st.stop()

# Snowflake returns UPPERCASE column names
df.columns = [c.upper() for c in df.columns]

total = df.agg({
    "TOTAL_TOKENS_SAVED": "sum",
    "TOTAL_SAVED": "sum",
    "TOTAL_QUERIES": "sum",
    "MEMORY_HITS": "sum",
})
hit_rate = (total["MEMORY_HITS"] / total["TOTAL_QUERIES"] * 100) if total["TOTAL_QUERIES"] > 0 else 0

col1.metric("Total Queries", int(total["TOTAL_QUERIES"]))
col2.metric("Memory Hit Rate", f"{hit_rate:.1f}%")
col3.metric("Tokens Saved", f"{int(total['TOTAL_TOKENS_SAVED']):,}")
col4.metric("Cost Saved", f"${total['TOTAL_SAVED']:.4f}")

# ── Savings Over Time ──

st.subheader("Savings % Over Time")
if "SAVINGS_PCT" in df.columns and "TIME_BUCKET" in df.columns:
    chart_df = df.set_index("TIME_BUCKET")[["SAVINGS_PCT"]].sort_index()
    st.line_chart(chart_df)

# ── Tier Breakdown ──

st.subheader("Query Breakdown by Tier")
tier_df = pd.read_sql(
    "SELECT tier, COUNT(*) as count FROM token_traces GROUP BY tier", conn
)
if not tier_df.empty:
    tier_df.columns = [c.upper() for c in tier_df.columns]
    st.bar_chart(tier_df.set_index("TIER"))

# ── Recent Traces ──

st.subheader("Recent Traces")
recent = pd.read_sql(
    "SELECT timestamp, tier, original_tokens, optimized_tokens, tokens_saved, "
    "model_used, memory_hit, latency_ms, query_text "
    "FROM token_traces ORDER BY timestamp DESC LIMIT 20",
    conn,
)
if not recent.empty:
    st.dataframe(recent, use_container_width=True)

# ── Auto Refresh ──

if st.button("🔄 Refresh"):
    st.cache_resource.clear()
    st.rerun()
