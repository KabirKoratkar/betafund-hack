"""
OptOrNot Demo Script
--------------------
Sends a scripted sequence of queries to the proxy to demonstrate:
  1. Cold queries (Tier 2 — full model, no memory)
  2. Repeated queries (Tier 0 — EverOS context + cheap model)
  3. Governor flipping from HOLD → APPROVE as hit count rises

Run the proxy first (`python proxy.py`), then:
  python demo.py
"""

import sys
import time

import requests

PROXY = "http://localhost:8080"
USER = "demo-user"
SESSION = "demo-session"

# Color helpers for terminal output
GREEN = "\033[92m"
YELLOW = "\033[93m"
RED = "\033[91m"
CYAN = "\033[96m"
BOLD = "\033[1m"
RESET = "\033[0m"


def send(query: str, label: str = ""):
    """Send a query to the proxy and print the result."""
    resp = requests.post(
        f"{PROXY}/v1/chat/completions",
        json={
            "messages": [{"role": "user", "content": query}],
            "user_id": USER,
            "session_id": SESSION,
        },
        timeout=30,
    )
    data = resp.json()

    tier = data["tier"]
    tier_color = (
        GREEN if tier == "memory_context" else (YELLOW if tier == "compressed" else RED)
    )

    print(f"\n{'=' * 70}")
    if label:
        print(f"{BOLD}{label}{RESET}")
    print(f"  Query:       {query[:60]}")
    print(f"  Tier:        {tier_color}{tier}{RESET}")
    print(f"  Memory hit:  {'✅ YES' if data['memory_hit'] else '❌ no'}")
    print(f"  Tokens saved: {data['tokens_saved']}")
    print(f"  Cost saved:  ${data['cost_saved']:.6f}")
    print(f"  Cost cut:    {data['cost_savings_pct']:.1f}%")
    print(
        f"  Receipt:     {data['actual_tokens']} actual / "
        f"{data['baseline_tokens']} baseline tokens ({data['usage_source']})"
    )
    print(f"  Latency:     {data['latency_ms']}ms")

    gov = data.get("governor")
    if gov:
        status = (
            f"{GREEN}✅ APPROVED{RESET}"
            if gov["approved"]
            else f"{YELLOW}⏸️ HOLD{RESET}"
        )
        print(
            f"  Governor:    {status}  (ENV: {gov['env']:+.0f} tokens, confidence: {gov['confidence']:.0%})"
        )
        print(
            f"  Inputs:      {gov['savings_per_use']} saved/use "
            f"({gov['savings_source']}); {gov['optimization_cost']} optimization cost "
            f"({gov['optimization_cost_source']})"
        )
        print(f"  Reasoning:   {CYAN}{gov['reasoning'][:80]}{RESET}")

    print(f"  Response:    {data['response'][:80]}...")
    return data


def main():
    # Check proxy is running
    try:
        requests.get(f"{PROXY}/health", timeout=3)
    except requests.exceptions.ConnectionError:
        print(f"{RED}ERROR: Proxy not running. Start it first: python proxy.py{RESET}")
        sys.exit(1)

    print(f"\n{BOLD}{'=' * 70}")
    print("  ⚡ OptOrNot Demo — To Optimize or Not")
    print(f"{'=' * 70}{RESET}")

    # ── Phase 1: Cold queries (no memory yet) ──
    print(f"\n{BOLD}📡 PHASE 1: Cold queries — no memory, full model cost{RESET}")
    time.sleep(0.5)

    send(
        "What were the key factors behind the 2008 financial crisis?",
        "Query 1 — Complex question (Tier 2: full model)",
    )
    time.sleep(1)

    send(
        "What is the capital of Japan?",
        "Query 2 — Simple question (Tier 1: cheap model)",
    )
    time.sleep(1)

    # ── Phase 2: Repeat to build memory ──
    print(
        f"\n\n{BOLD}🧠 PHASE 2: Repeating queries — building memory, governor watching{RESET}"
    )
    time.sleep(0.5)

    for i in range(4):
        send(
            "What were the key factors behind the 2008 financial crisis?",
            f"Query {3 + i} — Same question again (hit #{i + 1})",
        )
        time.sleep(0.8)

    # ── Phase 3: Governor should approve by now ──
    print(
        f"\n\n{BOLD}🏛️ PHASE 3: Governor decision point — enough data to decide{RESET}"
    )
    time.sleep(0.5)

    for i in range(3):
        send(
            "What were the key factors behind the 2008 financial crisis?",
            f"Query {7 + i} — Governor should have enough hits to approve",
        )
        time.sleep(0.8)

    # ── Phase 4: Show the dashboard stats ──
    print(f"\n\n{BOLD}📊 PHASE 4: Pulling governor stats{RESET}")
    time.sleep(0.5)

    resp = requests.get(f"{PROXY}/governor/stats", timeout=5)
    clusters = resp.json().get("clusters", [])
    print(f"\n  Tracked clusters: {len(clusters)}")
    for c in clusters:
        status = "✅ APPROVED" if c["approved"] else "⏸️ HOLD"
        print(
            f"  {status}  hits={c['hit_count']}  ENV={c['env']:+.0f}  confidence={c['confidence']:.0%}"
        )
        print(f"    → {c['reasoning'][:100]}")

    # ── Summary ──
    print(f"\n{'=' * 70}")
    print(f"{BOLD}  ⚡ Demo complete!{RESET}")
    print("  Open the Streamlit dashboard to see the live graphs:")
    print(f"  {CYAN}streamlit run dashboard.py{RESET}")
    print(f"{'=' * 70}\n")


if __name__ == "__main__":
    main()
