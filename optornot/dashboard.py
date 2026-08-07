"""Stage-ready Streamlit dashboard for OptOrNot's live economic proof."""

from __future__ import annotations

import hmac
import html
import os

import altair as alt
import pandas as pd
import requests
import snowflake.connector
import streamlit as st

try:
    from .config import configured_value, load_environment
except ImportError:
    from config import configured_value, load_environment

load_environment()

st.set_page_config(
    page_title="OptOrNot — Agent Economics",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    :root {
        --oon-bg: #07090c;
        --oon-panel: #0f1318;
        --oon-panel-2: #131920;
        --oon-line: rgba(164, 185, 203, 0.16);
        --oon-text: #f4f7f8;
        --oon-muted: #8b98a5;
        --oon-cyan: #63e6ee;
        --oon-green: #b8ff5a;
        --oon-amber: #ffbf69;
        --oon-red: #ff6b6b;
    }

    .stApp {
        color: var(--oon-text);
        background:
            radial-gradient(circle at 82% -8%, rgba(38, 190, 204, 0.15), transparent 31rem),
            radial-gradient(circle at 4% 21%, rgba(184, 255, 90, 0.055), transparent 27rem),
            linear-gradient(rgba(255,255,255,0.018) 1px, transparent 1px),
            linear-gradient(90deg, rgba(255,255,255,0.018) 1px, transparent 1px),
            var(--oon-bg);
        background-size: auto, auto, 38px 38px, 38px 38px, auto;
    }

    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stToolbar"], #MainMenu, footer { display: none; }
    .block-container { max-width: 1280px; padding: 1.65rem 2.25rem 4rem; }

    h1, h2, h3, p, label, button, [data-testid="stMetricLabel"] {
        font-family: Inter, ui-sans-serif, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
    }

    .oon-topline {
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding-bottom: 1.15rem;
        border-bottom: 1px solid var(--oon-line);
    }
    .oon-brand { display: flex; align-items: center; gap: .8rem; }
    .oon-mark {
        width: 2.35rem; height: 2.35rem; display: grid; place-items: center;
        color: #071014; background: var(--oon-cyan); border-radius: .58rem;
        font: 800 .74rem/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        box-shadow: 0 0 34px rgba(99,230,238,.22);
    }
    .oon-wordmark { font-size: 1.03rem; font-weight: 760; letter-spacing: -.025em; }
    .oon-wordmark span { color: var(--oon-muted); font-weight: 500; }
    .oon-live {
        display: inline-flex; align-items: center; gap: .48rem; color: #c8d0d6;
        font: 650 .68rem/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        letter-spacing: .09em; text-transform: uppercase;
    }
    .oon-dot { width: .48rem; height: .48rem; border-radius: 50%; background: var(--oon-green); box-shadow: 0 0 14px var(--oon-green); }
    .oon-dot.offline { background: var(--oon-red); box-shadow: 0 0 14px var(--oon-red); }

    .oon-hero { padding: 3.4rem 0 2.4rem; max-width: 920px; }
    .oon-kicker, .oon-section-kicker {
        color: var(--oon-cyan); font: 700 .7rem/1.2 ui-monospace, SFMono-Regular, Menlo, monospace;
        letter-spacing: .14em; text-transform: uppercase;
    }
    .oon-hero h1 {
        margin: .9rem 0 1rem; color: var(--oon-text); font-size: clamp(3rem, 6vw, 5.8rem);
        line-height: .94; letter-spacing: -.066em; font-weight: 760;
    }
    .oon-hero h1 em { color: var(--oon-green); font-style: normal; }
    .oon-hero p { max-width: 720px; color: #aab4bd; font-size: 1.08rem; line-height: 1.65; }

    .oon-stack { display: flex; flex-wrap: wrap; gap: .55rem; margin-top: 1.35rem; }
    .oon-chip {
        border: 1px solid var(--oon-line); background: rgba(14,18,23,.82); border-radius: 999px;
        padding: .48rem .72rem; color: #b8c2ca;
        font: 600 .66rem/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        letter-spacing: .055em; text-transform: uppercase;
    }
    .oon-chip strong { color: var(--oon-text); }

    .stTabs [data-baseweb="tab-list"] {
        gap: .25rem; padding: .3rem; border: 1px solid var(--oon-line);
        background: rgba(13,17,22,.78); border-radius: .75rem; width: fit-content;
    }
    .stTabs [data-baseweb="tab"] {
        height: 2.55rem; padding: 0 1.15rem; border-radius: .52rem;
        color: var(--oon-muted); font: 700 .67rem/1 ui-monospace, SFMono-Regular, Menlo, monospace;
        letter-spacing: .07em;
    }
    .stTabs [aria-selected="true"] { color: var(--oon-text); background: #1a222a; }
    .stTabs [data-baseweb="tab-highlight"] { display: none; }

    .oon-section-head { margin: 2.25rem 0 1rem; }
    .oon-section-head h2 { margin: .55rem 0 .4rem; font-size: 1.8rem; letter-spacing: -.035em; }
    .oon-section-head p { color: var(--oon-muted); max-width: 760px; line-height: 1.55; }

    .oon-workload {
        margin: 1.2rem 0 1rem; padding: 1rem 1.1rem; border-radius: .72rem;
        border: 1px solid var(--oon-line); border-left: 3px solid var(--oon-cyan);
        background: linear-gradient(105deg, rgba(99,230,238,.07), rgba(15,19,24,.78));
        color: #c9d2d9; font: 500 .84rem/1.6 ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    .oon-workload span { display: block; color: var(--oon-cyan); font-size: .63rem; letter-spacing: .1em; margin-bottom: .35rem; }

    .stButton > button {
        min-height: 3.15rem; border: 1px solid rgba(99,230,238,.5); border-radius: .68rem;
        background: linear-gradient(90deg, #5ad9e2, #9ff3d0); color: #061014;
        font-weight: 820; letter-spacing: -.01em; box-shadow: 0 8px 34px rgba(86,222,232,.15);
    }
    .stButton > button:hover { border-color: white; color: #061014; transform: translateY(-1px); }

    .oon-proof-banner {
        display: flex; justify-content: space-between; align-items: end; gap: 1rem;
        margin: 1.45rem 0 1rem; padding: 1.2rem 1.3rem; border: 1px solid rgba(184,255,90,.3);
        border-radius: .8rem; background: linear-gradient(110deg, rgba(184,255,90,.1), rgba(15,19,24,.82));
    }
    .oon-proof-banner small { color: var(--oon-green); font: 700 .66rem/1 ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .12em; }
    .oon-proof-banner strong { display: block; margin-top: .35rem; font-size: 1.05rem; }
    .oon-proof-banner .number { color: var(--oon-green); font-size: 3.25rem; line-height: .9; font-weight: 780; letter-spacing: -.06em; }

    .oon-route-card {
        min-height: 258px; padding: 1.25rem; border: 1px solid var(--oon-line); border-radius: .85rem;
        background: linear-gradient(145deg, rgba(21,27,34,.98), rgba(11,14,18,.96));
    }
    .oon-route-card.warm { border-color: rgba(184,255,90,.28); box-shadow: inset 0 1px 0 rgba(184,255,90,.08); }
    .oon-route-label { color: var(--oon-muted); font: 700 .65rem/1 ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .1em; }
    .oon-route-cost { margin: 1.1rem 0 .8rem; font-size: 2.25rem; font-weight: 760; letter-spacing: -.055em; }
    .oon-route-card.warm .oon-route-cost { color: var(--oon-green); }
    .oon-route-row { display: flex; justify-content: space-between; gap: 1rem; padding: .48rem 0; border-top: 1px solid rgba(164,185,203,.1); color: var(--oon-muted); font-size: .76rem; }
    .oon-route-row b { color: #d5dde2; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-weight: 600; text-align: right; }
    .oon-delta { min-height: 258px; display: grid; place-items: center; text-align: center; color: var(--oon-muted); }
    .oon-delta strong { display: block; color: var(--oon-green); font-size: 1.65rem; }
    .oon-delta span { display: block; font: 700 1.45rem/1 ui-monospace, SFMono-Regular, Menlo, monospace; color: var(--oon-cyan); margin: .5rem 0; }

    .oon-governor-card {
        margin-top: 1rem; padding: 1.1rem 1.25rem; border: 1px solid rgba(255,191,105,.28);
        border-radius: .78rem; background: rgba(255,191,105,.055);
    }
    .oon-verdict { color: var(--oon-amber); font: 800 .71rem/1 ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .11em; }
    .oon-governor-card p { color: #c8d0d6; margin: .65rem 0 0; line-height: 1.55; }
    .oon-approve-card {
        margin: 1rem 0 1.4rem; padding: 1.2rem 1.3rem; border: 1px solid rgba(184,255,90,.3);
        border-radius: .8rem; background: linear-gradient(115deg, rgba(184,255,90,.1), rgba(13,18,19,.88));
    }
    .oon-approve-top { display: flex; justify-content: space-between; gap: 1rem; align-items: start; }
    .oon-approve-badge { color: var(--oon-green); font: 800 .72rem/1 ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .12em; }
    .oon-approve-card h3 { margin: .55rem 0 .25rem; font-size: 1.25rem; }
    .oon-approve-card p { color: #aab5bc; margin: 0; font-size: .82rem; }
    .oon-benchmark-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: .6rem; margin-top: 1rem; }
    .oon-benchmark-stat { padding: .75rem; border: 1px solid rgba(184,255,90,.14); border-radius: .55rem; background: rgba(5,10,8,.42); }
    .oon-benchmark-stat span { display: block; color: var(--oon-muted); font: 650 .6rem/1.2 ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .07em; }
    .oon-benchmark-stat strong { display: block; color: var(--oon-text); margin-top: .38rem; font-size: 1.18rem; }
    .oon-disclosure { margin-top: .85rem; color: #7f8d85; font: 550 .66rem/1.45 ui-monospace, SFMono-Regular, Menlo, monospace; }

    [data-testid="stMetric"] {
        min-height: 118px; padding: 1rem 1.05rem; border: 1px solid var(--oon-line);
        border-radius: .78rem; background: linear-gradient(145deg, rgba(20,26,33,.92), rgba(11,14,18,.92));
    }
    [data-testid="stMetricLabel"] { color: var(--oon-muted); font-size: .73rem; }
    [data-testid="stMetricValue"] { color: var(--oon-text); font-size: 2rem; letter-spacing: -.045em; }
    [data-testid="stMetricDelta"] { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }

    [data-testid="stAlert"] { border-radius: .72rem; border-color: var(--oon-line); background: rgba(18,23,29,.9); }
    [data-testid="stExpander"] { border: 1px solid var(--oon-line); border-radius: .72rem; background: rgba(14,18,23,.75); }
    .oon-formula {
        margin: 1rem 0 1.25rem; padding: 1rem 1.1rem; border: 1px solid var(--oon-line); border-radius: .72rem;
        background: #0b0e12; color: #b7c0c7; font: 600 .78rem/1.6 ui-monospace, SFMono-Regular, Menlo, monospace;
    }
    .oon-formula strong { color: var(--oon-cyan); }
    .oon-footer { margin-top: 3.5rem; padding-top: 1.1rem; border-top: 1px solid var(--oon-line); color: #66727d; font: 600 .63rem/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing: .08em; }

    @media (max-width: 720px) {
        .block-container { padding: 1rem 1rem 3rem; }
        .oon-hero { padding-top: 2.4rem; }
        .oon-proof-banner { align-items: start; flex-direction: column; }
        .oon-topline { align-items: start; gap: 1rem; }
        .oon-benchmark-grid { grid-template-columns: repeat(2, 1fr); }
    }
    </style>
    """,
    unsafe_allow_html=True,
)

DEMO_ACCESS_CODE = os.getenv("DEMO_ACCESS_CODE")
if DEMO_ACCESS_CODE:
    st.markdown(
        """
        <div class="oon-hero" style="padding-bottom:.5rem">
          <div class="oon-kicker">Protected live environment</div>
          <h1 style="font-size:3.6rem">Enter the<br><em>control plane.</em></h1>
          <p>This shared environment executes real model calls and records real economic receipts.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    supplied_code = st.text_input("Demo access code", type="password")
    if not supplied_code or not hmac.compare_digest(supplied_code, DEMO_ACCESS_CODE):
        st.caption("Use the temporary access code supplied by the demo host.")
        st.stop()

PROXY_URL = os.getenv("PROXY_URL", "http://localhost:8080")


@st.cache_resource
def get_conn():
    """Create one cached Snowflake connection for dashboard reads."""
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


def route_card(label: str, result: dict, *, warm: bool = False) -> str:
    """Render a compact, escaped economic receipt card."""
    card_class = "oon-route-card warm" if warm else "oon-route-card"
    memory = "VERIFIED HIT" if result.get("memory_hit") else "BYPASSED"
    return f"""
    <div class="{card_class}">
      <div class="oon-route-label">{html.escape(label)}</div>
      <div class="oon-route-cost">${result['provider_cost']:.8f}</div>
      <div class="oon-route-row"><span>ROUTE</span><b>{html.escape(str(result['tier']))}</b></div>
      <div class="oon-route-row"><span>MODEL</span><b>{html.escape(str(result['model_used']))}</b></div>
      <div class="oon-route-row"><span>TOKENS</span><b>{result['actual_tokens']:,}</b></div>
      <div class="oon-route-row"><span>EVEROS</span><b>{memory}</b></div>
    </div>
    """


conn = get_conn()
try:
    proxy_online = requests.get(f"{PROXY_URL}/health", timeout=2).ok
except requests.RequestException:
    proxy_online = False

status_class = "oon-dot" if proxy_online and conn is not None else "oon-dot offline"
status_text = "SYSTEM LIVE" if proxy_online and conn is not None else "DEGRADED"

st.markdown(
    f"""
    <div class="oon-topline">
      <div class="oon-brand"><div class="oon-mark">O/N</div><div class="oon-wordmark">OptOrNot <span>/ agent economics</span></div></div>
      <div class="oon-live"><i class="{status_class}"></i>{status_text}</div>
    </div>
    <div class="oon-hero">
      <div class="oon-kicker">Economic control plane for agent memory</div>
      <h1>Spend intelligence<br><em>only when it pays.</em></h1>
      <p>OptOrNot measures the real cost of repeated agent work, routes recalled context through cheaper models, and refuses optimizations whose expected value is negative.</p>
      <div class="oon-stack">
        <div class="oon-chip"><strong>EverOS</strong> memory</div>
        <div class="oon-chip"><strong>OpenRouter</strong> receipts</div>
        <div class="oon-chip"><strong>Snowflake</strong> ledger</div>
        <div class="oon-chip"><strong>Advisory</strong> governor</div>
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

live_tab, economics_tab, governor_tab = st.tabs(
    ["01  LIVE PROOF", "02  ECONOMICS", "03  GOVERNOR"]
)

demo_query = (
    "Design and compare two rollout strategies for an AI support agent that "
    "must preserve answer quality while minimizing inference cost. Give a "
    "concise recommendation with three reasons."
)

with live_tab:
    st.markdown(
        """
        <div class="oon-section-head">
          <div class="oon-section-kicker">Same workload / real provider calls</div>
          <h2>Cold baseline versus memory-aware routing</h2>
          <p>The first call bypasses memory and establishes the large-model cost. The second retrieves a verified EverOS episode and routes the identical job through the smaller model. Both receipts land in Snowflake.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<div class="oon-workload"><span>FIXED WORKLOAD</span>{html.escape(demo_query)}</div>',
        unsafe_allow_html=True,
    )

    if st.button("Run verified cold → warm proof", type="primary", use_container_width=True):
        try:
            with st.spinner("Calling both model routes and recording their receipts…"):
                demo_resp = requests.post(
                    f"{PROXY_URL}/demo/run",
                    json={"query": demo_query},
                    timeout=120,
                )
                demo_resp.raise_for_status()
                st.session_state["latest_live_demo"] = demo_resp.json()
        except requests.RequestException as exc:
            st.error(f"Live proof failed safely: {exc}")

    demo_result = st.session_state.get("latest_live_demo")
    if demo_result:
        cold = demo_result.get("cold")
        warm = demo_result.get("warm")
        status = demo_result.get("status")

        if status == "memory_not_ready":
            st.warning("EverOS memory is not visible. No provider tokens were spent and no result was fabricated.")
        elif status != "ok":
            st.error(demo_result.get("message", "The warm proof did not complete."))
        else:
            st.markdown(
                f"""
                <div class="oon-proof-banner">
                  <div><small>VERIFIED LIVE RECEIPT</small><strong>Memory-aware routing cut inference cost</strong></div>
                  <div class="number">{warm['cost_savings_pct']:.1f}%</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        if cold:
            cold_col, delta_col, warm_col = st.columns([1, .34, 1])
            with cold_col:
                st.markdown(route_card("COLD / LARGE MODEL", cold), unsafe_allow_html=True)
            with delta_col:
                delta = warm["cost_savings_pct"] if warm else 0
                st.markdown(
                    f'<div class="oon-delta"><div><strong>−{delta:.1f}%</strong><span>→</span>same job</div></div>',
                    unsafe_allow_html=True,
                )
            with warm_col:
                if warm:
                    st.markdown(route_card("WARM / SMALL MODEL", warm, warm=True), unsafe_allow_html=True)
                else:
                    st.info("Waiting for a verified warm receipt.")

        if warm:
            verdict = warm.get("governor")
            if verdict:
                decision = "APPROVE" if verdict["approved"] else "HOLD"
                st.markdown(
                    f"""
                    <div class="oon-governor-card">
                      <div class="oon-verdict">GOVERNOR VERDICT / {decision}</div>
                      <p>{html.escape(verdict['reasoning'])}</p>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

            if warm["actual_tokens"] > warm["baseline_tokens"]:
                st.caption(
                    "Cost fell through model routing while raw tokens increased from memory context. "
                    "The governor surfaces that tradeoff instead of calling every reduction an optimization."
                )

            with st.expander("Inspect answer quality"):
                answer_cols = st.columns(2)
                answer_cols[0].markdown("**Cold / large-model answer**")
                answer_cols[0].write(cold["response"][:900])
                answer_cols[1].markdown("**Warm / memory-aware answer**")
                answer_cols[1].write(warm["response"][:900])
    else:
        st.info("Ready. Run the proof to generate a fresh, auditable before/after receipt.")

with economics_tab:
    st.markdown(
        """
        <div class="oon-section-head">
          <div class="oon-section-kicker">Snowflake economic ledger</div>
          <h2>What the system has actually saved</h2>
          <p>Every metric below is aggregated from instrumented proxy traces—not estimated from a slide or invented for the demo.</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if conn is None:
        st.warning("Snowflake is not configured; live routing still works but the ledger is unavailable.")
        df = pd.DataFrame()
    else:
        df = pd.read_sql("SELECT * FROM cost_savings_dashboard LIMIT 100", conn)

    if df.empty:
        st.info("No traces yet. Run the live proof first.")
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
            total["MEMORY_HITS"] / total["TOTAL_QUERIES"] * 100
            if total["TOTAL_QUERIES"] > 0
            else 0
        )
        metric_cols = st.columns(4)
        metric_cols[0].metric("Instrumented calls", int(total["TOTAL_QUERIES"]))
        metric_cols[1].metric("Memory hit rate", f"{hit_rate:.1f}%")
        metric_cols[2].metric("Tokens avoided", f"{int(total['TOTAL_TOKENS_SAVED']):,}")
        metric_cols[3].metric("Provider cost saved", f"${total['TOTAL_SAVED']:.4f}")

        chart_cols = st.columns([1.55, 1])
        with chart_cols[0]:
            st.markdown("### Savings signal")
            line_df = df.sort_values("TIME_BUCKET")
            line_chart = (
                alt.Chart(line_df)
                .mark_area(
                    line={"color": "#63e6ee", "strokeWidth": 2.6},
                    color=alt.Gradient(
                        gradient="linear",
                        stops=[
                            alt.GradientStop(color="#63e6ee", offset=0),
                            alt.GradientStop(color="#10161c", offset=1),
                        ],
                        x1=1,
                        x2=1,
                        y1=0,
                        y2=1,
                    ),
                    opacity=.6,
                )
                .encode(
                    x=alt.X("TIME_BUCKET:T", title=None, axis=alt.Axis(format="%H:%M", grid=False)),
                    y=alt.Y("SAVINGS_PCT:Q", title="TOKENS SAVED (%)", scale=alt.Scale(zero=True)),
                    tooltip=[
                        alt.Tooltip("TIME_BUCKET:T", title="Time"),
                        alt.Tooltip("SAVINGS_PCT:Q", title="Saved", format=".1f"),
                    ],
                )
                .properties(height=285)
                .configure_view(strokeOpacity=0)
                .configure_axis(labelColor="#7f8b96", titleColor="#7f8b96", gridColor="#202831")
            )
            st.altair_chart(line_chart, use_container_width=True)

        with chart_cols[1]:
            st.markdown("### Route distribution")
            tier_df = pd.read_sql(
                "SELECT tier, COUNT(*) AS count FROM token_traces GROUP BY tier",
                conn,
            )
            tier_df.columns = [c.upper() for c in tier_df.columns]
            tier_chart = (
                alt.Chart(tier_df)
                .mark_bar(cornerRadiusEnd=5, color="#b8ff5a")
                .encode(
                    x=alt.X("COUNT:Q", title=None, axis=alt.Axis(grid=False)),
                    y=alt.Y("TIER:N", title=None, sort="-x"),
                    tooltip=["TIER:N", "COUNT:Q"],
                )
                .properties(height=285)
                .configure_view(strokeOpacity=0)
                .configure_axis(labelColor="#a9b3bb", gridColor="#202831")
            )
            st.altair_chart(tier_chart, use_container_width=True)

with governor_tab:
    st.markdown(
        """
        <div class="oon-section-head">
          <div class="oon-section-kicker">Optimization policy</div>
          <h2>The system is paid to say “no.”</h2>
          <p>Cheap inference is not automatically good economics. The governor recommends consolidation only when expected reuse covers optimization, maintenance, and risk.</p>
        </div>
        <div class="oon-formula"><strong>EXPECTED NET VALUE</strong> = future uses × measured savings + quality benefit − optimization cost − maintenance − damage risk</div>
        """,
        unsafe_allow_html=True,
    )

    try:
        benchmark_resp = requests.get(f"{PROXY_URL}/demo/approve-example", timeout=5)
        benchmark_resp.raise_for_status()
        benchmark = benchmark_resp.json()
        benchmark_decision = benchmark["decision"]
        benchmark_badge = "APPROVE" if benchmark_decision["approved"] else "HOLD"
        st.markdown(
            f"""
            <div class="oon-approve-card">
              <div class="oon-approve-top">
                <div>
                  <div class="oon-approve-badge">CONTROLLED BENCHMARK / {benchmark_badge}</div>
                  <h3>{html.escape(benchmark['scenario'])}</h3>
                  <p>{html.escape(benchmark_decision['reasoning'])}</p>
                </div>
              </div>
              <div class="oon-benchmark-grid">
                <div class="oon-benchmark-stat"><span>RAW → COMPACT</span><strong>{benchmark['raw_tokens']} → {benchmark['compact_tokens']}</strong></div>
                <div class="oon-benchmark-stat"><span>MEASURED SAVINGS / USE</span><strong>{benchmark['measured_savings_per_use']} tokens</strong></div>
                <div class="oon-benchmark-stat"><span>EXPECTED NET VALUE</span><strong>+{benchmark_decision['env']:.0f}</strong></div>
                <div class="oon-benchmark-stat"><span>CONFIDENCE</span><strong>{benchmark_decision['confidence']:.0%}</strong></div>
              </div>
              <div class="oon-disclosure">{html.escape(benchmark['disclosure'])}</div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    except requests.RequestException:
        st.info("The positive-ROI benchmark is unavailable while the proxy is offline.")

    try:
        resp = requests.get(f"{PROXY_URL}/governor/stats", timeout=5)
        resp.raise_for_status()
        clusters = resp.json().get("clusters", [])

        if not clusters:
            st.info("No active demand cohorts. Run the live proof to create one.")
        else:
            for index, cluster in enumerate(clusters):
                status = "APPROVE" if cluster["approved"] else "HOLD"
                icon = "●" if cluster["approved"] else "◆"
                with st.expander(
                    f"{icon} {status}  ·  {cluster['hit_count']} observations  ·  ENV {cluster['env']:+.0f}",
                    expanded=index == 0,
                ):
                    governor_cols = st.columns(3)
                    governor_cols[0].metric("Observations", cluster["hit_count"])
                    governor_cols[1].metric("Expected net value", f"{cluster['env']:+.0f}")
                    governor_cols[2].metric("Confidence", f"{cluster['confidence']:.0%}")
                    st.markdown(
                        f"**Measured input:** {cluster['savings_per_use']} tokens saved/use "
                        f"({cluster['savings_source']})  ·  **Declared cost:** "
                        f"{cluster['optimization_cost']} tokens ({cluster['optimization_cost_source']})"
                    )
                    st.write(cluster["reasoning"])
    except requests.RequestException:
        st.warning("The economic proxy is unavailable. Existing Snowflake receipts remain intact.")

st.markdown(
    """
    <div class="oon-footer">OPTORNOT / TRACK 1 — COST OF INTELLIGENCE / RECEIPTS BY OPENROUTER / MEMORY BY EVEROS / LEDGER BY SNOWFLAKE</div>
    """,
    unsafe_allow_html=True,
)

if st.button("Refresh economic state"):
    st.cache_resource.clear()
    st.rerun()
