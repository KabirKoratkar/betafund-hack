"""
OptOrNot Dashboard
------------------
Streamlit app showing live token savings + governor decisions.

Run:  streamlit run dashboard.py
"""

import hmac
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

DEMO_ACCESS_CODE = os.getenv("DEMO_ACCESS_CODE")
if DEMO_ACCESS_CODE:
    st.title("⚡ OptOrNot — Shared Demo")
    supplied_code = st.text_input("Demo access code", type="password")
    if not supplied_code or not hmac.compare_digest(supplied_code, DEMO_ACCESS_CODE):
        st.caption("Enter the temporary access code supplied by the demo host.")
        st.stop()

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

live_tab, tab1, tab2 = st.tabs(
    ["⚡ Live Demo", "📊 Token Savings", "🧠 Governor Decisions"]
)

# ── Live Demo ──

with live_tab:
    st.subheader("Verified Cold → Warm Cost Proof")
    st.caption(
        "Both provider calls are live. The first bypasses a verified pre-warmed "
        "EverOS episode to establish the large-model baseline; the second performs "
        "a real memory retrieval and routes the identical workload through the "
        "small model. Both calls are logged to Snowflake."
    )

    demo_query = st.text_area(
        "Demo workload",
        value=(
            "Design and compare two rollout strategies for an AI support agent "
            "that must preserve answer quality while minimizing inference cost. "
            "Give a concise recommendation with three reasons."
        ),
        height=110,
        disabled=True,
    )

    if st.button("▶ Run verified live demo", type="primary", use_container_width=True):
        if not demo_query.strip():
            st.warning("Enter a workload before running the demo.")
        else:
            try:
                with st.spinner(
                    "Running the live cold baseline and verified warm route…"
                ):
                    demo_resp = requests.post(
                        f"{PROXY_URL}/demo/run",
                        json={"query": demo_query},
                        timeout=120,
                    )
                    demo_resp.raise_for_status()
                    st.session_state["latest_live_demo"] = demo_resp.json()
            except requests.RequestException as exc:
                st.error(f"Live demo request failed: {exc}")

    demo_result = st.session_state.get("latest_live_demo")
    if demo_result:
        cold = demo_result.get("cold")
        warm = demo_result.get("warm")

        if demo_result.get("status") == "memory_not_ready":
            st.warning(
                "The pre-warmed EverOS episode is not currently visible. No provider "
                "tokens were spent and the dashboard did not invent a result."
            )
        elif demo_result.get("status") != "ok":
            st.error(demo_result.get("message", "The warm proof did not complete."))
        else:
            st.success(
                f"Verified {warm['cost_savings_pct']:.1f}% lower inference cost "
                f"with an EverOS memory score of "
                f"{demo_result['memory_score']:.4f}."
            )

        if cold:
            cold_col, warm_col = st.columns(2)
            with cold_col:
                st.markdown("#### Cold baseline")
                st.metric("Provider cost", f"${cold['provider_cost']:.8f}")
                st.write(f"**Tier:** `{cold['tier']}`")
                st.write(f"**Model:** `{cold['model_used']}`")
                st.write(f"**Tokens:** {cold['actual_tokens']:,}")
                st.write("**EverOS:** miss")

            with warm_col:
                st.markdown("#### Warm optimized route")
                if warm:
                    st.metric(
                        "Provider cost",
                        f"${warm['provider_cost']:.8f}",
                        delta=f"-{warm['cost_savings_pct']:.1f}%",
                        delta_color="inverse",
                    )
                    st.write(f"**Tier:** `{warm['tier']}`")
                    st.write(f"**Model:** `{warm['model_used']}`")
                    st.write(f"**Tokens:** {warm['actual_tokens']:,}")
                    st.write("**EverOS:** verified hit")
                else:
                    st.info("Waiting for a successful warm proof.")

        if warm:
            if warm["actual_tokens"] > warm["baseline_tokens"]:
                st.warning(
                    "Dollar cost fell because model routing became cheaper, while "
                    "raw token count increased due to retrieved memory context. The "
                    "governor evaluates that tradeoff instead of blindly optimizing."
                )

            verdict = warm.get("governor")
            if verdict:
                decision = "APPROVE" if verdict["approved"] else "HOLD"
                st.markdown(f"#### Governor verdict: **{decision}**")
                st.code(verdict["reasoning"], language=None)

            with st.expander("Compare answer previews"):
                st.markdown("**Cold answer**")
                st.write(cold["response"][:800])
                st.markdown("**Warm answer**")
                st.write(warm["response"][:800])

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
