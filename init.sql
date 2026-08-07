-- Run this in Snowsight (Snowflake web UI) → Worksheets → New Worksheet
-- Sets up the entire OptOrNot database

CREATE DATABASE IF NOT EXISTS OPT_OR_NOT;
USE DATABASE OPT_OR_NOT;
CREATE SCHEMA IF NOT EXISTS PROXY;
USE SCHEMA PROXY;

-- Every intercepted LLM call gets logged here
CREATE TABLE IF NOT EXISTS token_traces (
    trace_id STRING DEFAULT UUID_STRING(),
    timestamp TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP(),
    user_id STRING,
    session_id STRING,
    query_hash STRING,
    tier STRING,                -- 'memory_context' | 'compressed' | 'full_agent'
    original_tokens INT,
    optimized_tokens INT,
    tokens_saved INT,
    cost_original FLOAT,
    cost_optimized FLOAT,
    model_used STRING,
    latency_ms INT,
    memory_hit BOOLEAN,
    query_text STRING,
    response_preview STRING,
    prompt_tokens INT,
    completion_tokens INT,
    provider_cost FLOAT,
    usage_source STRING
);

-- Safe upgrades for databases created by an earlier build.
ALTER TABLE token_traces ADD COLUMN IF NOT EXISTS prompt_tokens INT;
ALTER TABLE token_traces ADD COLUMN IF NOT EXISTS completion_tokens INT;
ALTER TABLE token_traces ADD COLUMN IF NOT EXISTS provider_cost FLOAT;
ALTER TABLE token_traces ADD COLUMN IF NOT EXISTS usage_source STRING;

-- Pre-built view for the Streamlit dashboard
CREATE OR REPLACE VIEW cost_savings_dashboard AS
SELECT
    DATE_TRUNC('minute', timestamp) as time_bucket,
    COUNT(*) as total_queries,
    SUM(CASE WHEN memory_hit THEN 1 ELSE 0 END) as memory_hits,
    ROUND(SUM(CASE WHEN memory_hit THEN 1 ELSE 0 END)::FLOAT / COUNT(*) * 100, 1) as hit_rate_pct,
    SUM(original_tokens) as total_original_tokens,
    SUM(optimized_tokens) as total_optimized_tokens,
    -- Older rehearsals could record negative token deltas. They are useful raw
    -- traces, but a negative value must not be presented as "tokens saved."
    SUM(GREATEST(tokens_saved, 0)) as total_tokens_saved,
    ROUND(SUM(GREATEST(tokens_saved, 0))::FLOAT / NULLIF(SUM(original_tokens), 0) * 100, 1) as savings_pct,
    ROUND(SUM(cost_original), 4) as total_cost_before,
    ROUND(SUM(cost_optimized), 4) as total_cost_after,
    ROUND(SUM(cost_original) - SUM(cost_optimized), 4) as total_saved
FROM token_traces
GROUP BY time_bucket
ORDER BY time_bucket DESC;

-- Governor decision log — tracks every optimize/hold decision
CREATE TABLE IF NOT EXISTS governor_decisions (
    decision_id STRING DEFAULT UUID_STRING(),
    timestamp TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP(),
    cluster_id STRING,
    user_id STRING,
    approved BOOLEAN,
    env FLOAT,                  -- expected net value in tokens
    confidence FLOAT,
    expected_future_uses FLOAT,
    optimization_cost INT,
    savings_per_use INT,
    savings_source STRING,
    optimization_cost_source STRING,
    execution_status STRING,
    reasoning STRING
);

ALTER TABLE governor_decisions ADD COLUMN IF NOT EXISTS savings_per_use INT;
ALTER TABLE governor_decisions ADD COLUMN IF NOT EXISTS savings_source STRING;
ALTER TABLE governor_decisions ADD COLUMN IF NOT EXISTS optimization_cost_source STRING;
ALTER TABLE governor_decisions ADD COLUMN IF NOT EXISTS execution_status STRING;
