# ⚡ OptOrNot

**To optimize or not to optimize.** A governor that makes economic decisions about whether to spend tokens optimizing AI memory — only when the math says it'll pay off.

> Agents repeatedly pay to retrieve and process known context, but blindly
> optimizing every memory set can cost more than it saves. OptOrNot recommends
> consolidation only when its expected value is positive and the risk is bounded.

## How It Works

```
Your App → OptOrNot Proxy → EverOS Memory Check
                                ├── HIT  → Compact context + cheap model
                                └── MISS → Route via OpenRouter (cheap or full model)
                                         ↓
                              Governor evaluates the demand cohort:
                                ├── ENV > 0 + high confidence → RECOMMEND optimization
                                └── ENV ≤ 0 or low confidence → LEAVE IT ALONE
                                         ↓
                              Log everything to Snowflake → Dashboard
```

### The Governor Formula

```
Expected Net Value = 
    (expected_future_uses × savings_per_use + quality_improvement)
  - (optimization_cost + maintenance_cost + damage_risk)
```

The proxy records OpenRouter's native-tokenizer receipt and provider cost on a
cold call. A later EverOS context hit is routed through the cheap model and
establishes the observed savings for that cohort. The decision exposes where
each input came from:

- `savings_source=measured` means real cold-versus-memory traffic.
- `optimization_cost_source=configured` means the declared Reflection budget
  (`EVEROS_REFLECTION_COST_TOKENS`, default `2000`) is still an assumption.
- If provider usage is absent, `usage_source=estimated_fallback` is shown.

That separation is intentional: measured evidence is never presented as if it
also proved an unobserved consolidation cost.

## Quick Start

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in your keys

# Run init.sql in Snowsight (Snowflake web UI)

cd optornot
python proxy.py            # proxy on :8080
streamlit run dashboard.py # dashboard on :8501 (separate terminal)
```

## Stack

| Component | Tool | Role |
|-----------|------|------|
| Governor | Custom Python | ROI-based optimization decisions |
| LLM | OpenRouter | Routes to Mistral models |
| Memory | EverOS | Stores + retrieves + reflects on context |
| Proxy | FastAPI | Intercepts calls, routes, logs |
| Analytics | Snowflake | Stores traces |
| Dashboard | Streamlit | Live savings + governor decisions |

> **Current execution boundary:** governor verdicts are advisory and logged.
> EverOS's public Reflection trigger processes all eligible clusters, while
> OptOrNot currently tracks exact-query demand cohorts. The proxy therefore
> does not claim a cluster-specific Reflection ran until a targeted adapter is
> implemented.
