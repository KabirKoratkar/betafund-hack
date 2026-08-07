# ⚡ OptOrNot — Complete Build Guide

## What You're Building

A proxy that sits between any app and an LLM (via OpenRouter). It uses EverOS (persistent memory system) to remember past conversations. Before every LLM call, it asks: "Have I seen this before?"

The twist — the **governor** — is the core IP. Memory systems can "reflect" (consolidate/clean up stored memories), but reflection costs tokens. The governor calculates whether reflection is worth it based on predicted future usage:

```
Expected Net Value =
    (expected_future_uses × savings_per_use + quality_improvement)
  - (optimization_cost + maintenance_cost + damage_risk)

Positive + confident → APPROVE (spend tokens to optimize)
Negative or unsure  → HOLD (leave memory alone)
```

---

## Architecture (what talks to what)

```
                         ┌──────────────┐
                         │   Your App   │
                         │  (or curl)   │
                         └──────┬───────┘
                                │ POST /v1/chat/completions
                                ▼
                     ┌──────────────────────┐
                     │   OptOrNot Proxy     │  ← FastAPI on :8080
                     │   (proxy.py)         │
                     └──┬───────┬───────┬───┘
                        │       │       │
            ┌───────────┘       │       └───────────┐
            ▼                   ▼                   ▼
   ┌─────────────┐    ┌──────────────┐    ┌──────────────┐
   │   EverOS    │    │  OpenRouter  │    │  Snowflake   │
   │  (memory)   │    │   (LLMs)    │    │  (logging)   │
   │             │    │             │    │             │
   │ check_hit() │    │ cheap model │    │ token_traces│
   │ add()       │    │ full model  │    │ dashboard   │
   │ search()    │    │             │    │ view        │
   └─────────────┘    └──────────────┘    └──────────────┘
                                                │
                                                ▼
                                       ┌──────────────┐
                                       │  Streamlit   │  ← :8501
                                       │  Dashboard   │
                                       └──────────────┘
```

**Files and what they do:**

| File | Purpose |
|------|---------|
| `proxy.py` | FastAPI server. Receives queries, orchestrates everything, returns responses |
| `memory.py` | Talks to EverOS (cloud or local). Stores and searches conversation memories |
| `llm.py` | Talks to OpenRouter. Sends prompts, gets responses. Picks cheap or full model |
| `router.py` | Classifies queries as simple/complex. Counts tokens. Estimates costs |
| `governor.py` | THE CORE IP. Tracks cluster usage, predicts future hits, decides optimize/hold |
| `logger.py` | Writes every trace to Snowflake (token counts, costs, tier, latency) |
| `dashboard.py` | Streamlit app. Reads from Snowflake + proxy to show live savings + governor decisions |
| `demo.py` | Automated script that sends 10 queries to show the system working end-to-end |

---

## Step 1: Get Your API Keys (10 min)

You need three services:

### 1a. EverOS Cloud (the memory layer)
- Go to https://everos.evermind.ai → sign up
- Get your API key from the console
- Use the credential exactly as issued; EverOS keys are not required to use an
  `sk-` prefix.
- This is where conversation memories are stored and searched

### 1b. OpenRouter (the LLM router)
- Go to https://openrouter.ai → sign up
- Dashboard → API Keys → Create Key
- This routes your LLM calls to Mistral models (or any model you want)
- Add $5 credits (more than enough for demo)

### 1c. Snowflake (the analytics database)
- Go to https://signup.snowflake.com → free 30-day trial
- Pick AWS US West (Oregon), Enterprise edition (free in trial)
- After signup, note three things:
  - **Account identifier**: looks like `abc12345.us-west-2.aws` (find in Snowsight → bottom left → Account)
  - **Username**: what you signed up with
  - **Password**: what you signed up with

---

## Step 2: Set Up Snowflake Tables (5 min)

1. Log into Snowsight (Snowflake's web UI)
2. Click **Worksheets** → **+ New Worksheet**
3. Paste the entire contents of `init.sql` into the worksheet
4. Click **Run All** (or Cmd+Enter)

This creates:
- Database `OPT_OR_NOT`
- Table `token_traces` (every proxied call gets logged here)
- Table `governor_decisions` (every optimize/hold decision)
- View `cost_savings_dashboard` (pre-aggregated stats for Streamlit)

You should see green checkmarks on each statement.

---

## Step 3: Set Up Your Local Environment (5 min)

```bash
# Navigate to the repo
cd ~/betafund-hack

# Create a virtual environment (keeps deps isolated)
python3 -m venv .venv
source .venv/bin/activate

# Install everything
pip install -r requirements.txt
```

**If `pip install` fails on `snowflake-connector-python`:**
```bash
# Sometimes needs this on Mac
pip install --upgrade pip setuptools wheel
pip install snowflake-connector-python
```

**If you're using EverOS Local instead of Cloud:**
```bash
# Uncomment `everos` and comment out `everos-cloud` in requirements.txt first
pip install everos
everos init          # creates .env with EverOS-specific fields
everos server start  # starts local server on :8000
```

---

## Step 4: Fill In Your .env (2 min)

```bash
cp .env.example .env
```

Open `.env` in any editor and fill in your real keys:

```env
EVEROS_API_KEY=sk-your-actual-everos-key
OPENROUTER_API_KEY=sk-or-your-actual-openrouter-key
SNOWFLAKE_ACCOUNT=abc12345.us-west-2.aws
SNOWFLAKE_USER=KABIR
SNOWFLAKE_PASSWORD=yourpassword
SNOWFLAKE_DATABASE=OPT_OR_NOT
SNOWFLAKE_SCHEMA=PROXY
SNOWFLAKE_WAREHOUSE=COMPUTE_WH
```

---

## Step 5: Start the Proxy (1 min)

```bash
cd optornot
python proxy.py
```

You should see:
```
INFO:     Uvicorn running on http://0.0.0.0:8080 (Press CTRL+C to stop)
```

**Test it:**
```bash
# In another terminal tab (Cmd+T)
curl http://localhost:8080/health
```

Should return: `{"status":"ok","service":"optornot-proxy"}`

**If it crashes on startup**, the most likely issue is Snowflake connection. Check:
- Is your `SNOWFLAKE_ACCOUNT` in the right format? (`abc12345.us-west-2.aws`)
- Did you run `init.sql` in Step 2?
- Is `COMPUTE_WH` the name of your warehouse? (Check in Snowsight → Admin → Warehouses)

---

## Step 6: Run the Demo (3 min)

```bash
# In a second terminal tab, same venv
cd ~/betafund-hack/optornot
source ../.venv/bin/activate
python demo.py
```

What you'll see in the terminal:

**Phase 1 — Cold queries:** First time seeing these questions. No memory exists yet. Goes to full OpenRouter model. Governor says HOLD (not enough data).

**Phase 2 — Repeat queries:** Same question sent 4 more times. EverOS starts recognizing it (memory hits). Governor tracks the hit count climbing.

**Phase 3 — Governor decides:** After enough hits, the governor uses the
provider receipt from the cold call and the zero-LLM memory hits to calculate
measured savings per use. The response labels that input `measured`; the
Reflection budget remains explicitly `configured`.

**Phase 4 — Stats dump:** Prints all tracked clusters with their ENV (expected net value) and confidence scores.

---

## Step 7: Start the Dashboard (1 min)

```bash
# Third terminal tab
cd ~/betafund-hack/optornot
source ../.venv/bin/activate
streamlit run dashboard.py
```

Opens in browser at `http://localhost:8501`. Two tabs:

**📊 Token Savings tab:**
- Total queries processed
- Memory hit rate (should be climbing)
- Tokens saved (cumulative)
- Cost saved ($)
- Line chart of savings % over time
- Bar chart of tier breakdown (memory_context vs compressed vs full_agent)

**🧠 Governor Decisions tab:**
- Each memory cluster listed with its hit count
- Expected Net Value (positive = worth optimizing)
- Confidence score
- APPROVED or HOLD status with reasoning

Click 🔄 Refresh to update after running more queries.

---

## Step 8: Manual Testing (send your own queries)

```bash
# Simple query (routes to cheap model)
curl -X POST http://localhost:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "messages": [{"role": "user", "content": "What is 2+2?"}],
    "user_id": "kabir",
    "session_id": "test-1"
  }'

# Complex query (routes to full model)
curl -X POST http://localhost:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "messages": [{"role": "user", "content": "Analyze the tradeoffs between microservices and monolithic architectures for a startup"}],
    "user_id": "kabir",
    "session_id": "test-1"
  }'

# Send the same query again — should be a memory hit
curl -X POST http://localhost:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "messages": [{"role": "user", "content": "What is 2+2?"}],
    "user_id": "kabir",
    "session_id": "test-1"
  }'
```

Look at the JSON response — it includes `tier`, `tokens_saved`, `cost_saved`, `memory_hit`, and the full `governor` verdict.

---

## Troubleshooting

**"ModuleNotFoundError: No module named 'everos_cloud'"**
→ Wrong package installed. Run: `pip install everos-cloud`

**"snowflake.connector.errors.DatabaseError: ... Account not found"**
→ Your `SNOWFLAKE_ACCOUNT` format is wrong. It should be like `abc12345.us-west-2.aws`. Find it in Snowsight → click your name → Account.

**"httpx.ConnectError ... OpenRouter"**
→ Check `OPENROUTER_API_KEY` in `.env`. Make sure it starts with `sk-or-`.

**Dashboard says "No traces yet"**
→ Send some queries through the proxy first (Step 6 or 8). Then click Refresh.

**Governor never approves anything**
→ Default needs 3+ hits before it even evaluates. Send the same query 5+ times. Or lower `MIN_HITS_TO_EVALUATE` in `governor.py` to `2`.

---

## What to Build Next (if you have time)

1. **Wire targeted EverOS execution when available:** The public Reflection
trigger is global, while OptOrNot cohorts are exact-query keys. Keep verdicts
advisory until an adapter can prove which memory set was consolidated and
return its actual cost.

2. **Persist forecast state to Snowflake:** Decisions and their economic inputs
are logged already; the in-process hit timestamps still reset on restart.

3. **VoiceCursor integration:** Run `voice_query.py` as a microservice, hook VoiceCursor up to it, voice-ask "how much have you saved me?" live in the demo.

4. **Replace the declared Reflection budget:** Savings/use is measured from
traffic. Replace the default 2,000-token optimization budget when EverOS
provides an execution receipt.
