"""
OptOrNot Dashboard
------------------
Streamlit app showing live token savings + governor decisions.

Run:  streamlit run dashboard.py
"""

import os

import pandas as pd
import requests
import snowflake.connector
import streamlit as st

try:
    from .config import configured_value, load_environment
except ImportError:
    from config import configured_value, load_environment

load_environment()

st.set_page_config(page_title="OptOrNot", page_icon="⚡", layout="wide")
st.title("⚡ OptOrNot — To Optimize or Not")

PROXY_URL = os.getenv("PROXY_URL", "http://localhost:8080")

# ── Snowflake Connection ──


@st.cache_resource
def get_conn():
    required = ("SNOWFLAKE_ACCOUNT", "SNOWFLAKE_USER", "SNOWFLAKE_PASSWORD")
    if not all(configured_value(name) for name in required):
        return None
    return snowflake.connector.connect(
        account=os.getenv("SNOWFLAKE_ACCOUNT"),
        user=os.getenv("SNOWFLAKE_USER"),
        password=os.getenv("SNOWFLAKE_PASSWORD"),
        database=os.getenv("SNOWFLAKE_DATABASE", "OPT_OR_NOT"),
        schema=os.getenv("SNOWFLAKE_SCHEMA", "PROXY"),
        warehouse=os.getenv("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
    )


conn = get_conn()

# ── Tab Layout ──

tab1, tab2 = st.tabs(["📊 Token Savings", "🧠 Governor Decisions"])

# ── Tab 1: Token Savings ──

with tab1:
    col1, col2, col3, col4 = st.columns(4)

    if conn is None:
        st.warning("Snowflake is not configured yet; live proxy economics still work.")
        df = pd.DataFrame()
    else:
        df = pd.read_sql("SELECT * FROM cost_savings_dashboard LIMIT 100", conn)

    if df.empty:
        st.info("No traces yet — send queries through the proxy first.")
    else:
        df.columns = [c.upper() for c in df.columns]
        total = df.agg(
            {
                "TOTAL_TOKENS_SAVED": "sum",
                "TOTAL_SAVED": "sum",
                "TOTAL_QUERIES": "sum",
                "MEMORY_HITS": "sum",
            }
        )
        hit_rate = (
            (total["MEMORY_HITS"] / total["TOTAL_QUERIES"] * 100)
            if total["TOTAL_QUERIES"] > 0
            else 0
        )

        col1.metric("Total Queries", int(total["TOTAL_QUERIES"]))
        col2.metric("Memory Hit Rate", f"{hit_rate:.1f}%")
        col3.metric("Tokens Saved", f"{int(total['TOTAL_TOKENS_SAVED']):,}")
        col4.metric("Cost Saved", f"${total['TOTAL_SAVED']:.4f}")

        st.subheader("Savings % Over Time")
        if "SAVINGS_PCT" in df.columns and "TIME_BUCKET" in df.columns:
            chart_df = df.set_index("TIME_BUCKET")[["SAVINGS_PCT"]].sort_index()
            st.line_chart(chart_df)

        st.subheader("Tier Breakdown")
        tier_df = pd.read_sql(
            "SELECT tier, COUNT(*) as count FROM token_traces GROUP BY tier", conn
        )
        if not tier_df.empty:
            tier_df.columns = [c.upper() for c in tier_df.columns]
            st.bar_chart(tier_df.set_index("TIER"))

# ── Tab 2: Governor Decisions ──

with tab2:
    st.subheader("Memory Cluster Optimization Decisions")
    st.caption(
        "The governor evaluates each memory cluster: is it worth spending tokens "
        "NOW to optimize it, based on predicted future usage?"
    )

    try:
        resp = requests.get(f"{PROXY_URL}/governor/stats", timeout=5)
        clusters = resp.json().get("clusters", [])

        if not clusters:
            st.info("No clusters tracked yet. Send some queries first.")
        else:
            for c in clusters:
                status = "✅ APPROVED" if c["approved"] else "⏸️ HOLD"
                with st.expander(
                    f"{status}  `{c['cluster_id']}`  —  {c['hit_count']} hits,  ENV: {c['env']}"
                ):
                    gcol1, gcol2, gcol3 = st.columns(3)
                    gcol1.metric("Hits", c["hit_count"])
                    gcol2.metric("Expected Net Value", f"{c['env']:+.0f} tokens")
                    gcol3.metric("Confidence", f"{c['confidence']:.0%}")
                    st.caption(
                        f"Savings/use: {c['savings_per_use']} tokens "
                        f"({c['savings_source']}) · Optimization cost: "
                        f"{c['optimization_cost']} tokens "
                        f"({c['optimization_cost_source']})"
                    )
                    st.write(c["reasoning"])
    except requests.exceptions.ConnectionError:
        st.warning("Can't reach the proxy — make sure it's running on :8080")

# ── Refresh ──

if st.button("🔄 Refresh"):
    st.cache_resource.clear()
    st.rerun()
