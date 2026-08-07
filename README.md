# ⚡ OptOrNot

**Cloudflare for AI tokens.** A transparent proxy that uses persistent memory (EverOS) to eliminate redundant LLM calls and route simple queries to cheaper models via OpenRouter.

> "62% of agent spend is re-reading known context. We eliminate that."

## Architecture

```
Your App → OptOrNot Proxy → EverOS Memory Check
                                    ├── HIT  → Return cached (0 tokens, $0)
                                    └── MISS → Route via OpenRouter
                                                ├── Simple → mistral-7b (cheap)
                                                └── Complex → mistral-large (full)
                                              ↓
                                         Log to Snowflake → Streamlit Dashboard
```

## Quick Start

```bash
# 1. Install deps
pip install -r requirements.txt

# 2. Copy and fill in your keys
cp .env.example .env

# 3. Run the Snowflake init SQL (paste init.sql into Snowsight)

# 4. Start the proxy
cd optornot
python proxy.py
# → http://localhost:8080

# 5. Dashboard (separate terminal)
streamlit run optornot/dashboard.py

# 6. Test query
curl -X POST http://localhost:8080/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{
    "messages": [{"role": "user", "content": "What is the capital of France?"}],
    "user_id": "demo-user",
    "session_id": "demo-001"
  }'
```

## Stack

| Component | Tool | Role |
|-----------|------|------|
| LLM | OpenRouter | Routes to Mistral models (or any model) |
| Memory | EverOS | Stores + retrieves conversation context |
| Proxy | FastAPI | Intercepts calls, routes, optimizes |
| Logging | Snowflake | Stores traces for analytics |
| Dashboard | Streamlit | Live savings visualization |
| Voice | VoiceCursor | Natural language dashboard queries |
