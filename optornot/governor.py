"""
OptOrNot Governor
-----------------
The brain of the system. Decides whether spending tokens now to consolidate
a tracked demand cohort is economically justified.

Core formula:
  Expected Net Value (ENV) =
    (expected_future_uses × savings_per_use + quality_improvement)
    - (optimization_cost + maintenance_cost + damage_risk)

    If risk is acceptable AND ENV > 0 AND confidence > threshold → APPROVE
  Otherwise → LEAVE IT ALONE

Example:
  - Reflection costs 2,000 tokens
  - Each future retrieval saves 200 tokens
  - Used 2x later → saves 400 → NET = -1,600 (bad investment)
  - Used 20x later → saves 4,000 → NET = +2,000 (good investment)
"""

from __future__ import annotations

import math
import os
import time
from dataclasses import dataclass, field


@dataclass
class ClusterStats:
    """Tracks usage stats for one demand cohort."""

    cluster_id: str
    user_id: str
    hit_count: int = 0  # how many times this cluster has been retrieved
    hit_timestamps: list[float] = field(default_factory=list)  # when each hit happened
    total_tokens_retrieved: int = 0  # cumulative tokens pulled from this cluster
    avg_retrieval_tokens: int = 0  # average tokens per retrieval
    created_at: float = field(default_factory=time.time)
    last_hit_at: float = 0
    last_optimized_at: float = 0  # 0 = never optimized
    cluster_size_tokens: int = 0  # current size of the raw cluster
    baseline_samples: int = 0  # provider calls establishing normal cost
    baseline_tokens_total: int = 0
    baseline_cost_total: float = 0.0
    savings_samples: int = 0  # memory hits with a known baseline
    observed_savings_tokens: int = 0


@dataclass
class OptimizationDecision:
    """The governor's advisory verdict for a demand cohort."""

    cluster_id: str
    approve: bool  # True = recommend, False = leave it alone
    env: float  # Expected Net Value (positive = profitable)
    confidence: float  # 0-1, how confident we are in the prediction
    expected_future_uses: float  # predicted number of future retrievals
    savings_per_use: int  # tokens saved per retrieval after optimization
    optimization_cost: int  # tokens the reflection itself costs
    savings_source: str  # measured or configured fallback
    optimization_cost_source: str  # measured or configured
    reasoning: str  # human-readable explanation


# ── Configuration ──

# How many tokens a reflection (EverOS memory consolidation) typically costs
REFLECTION_COST_TOKENS = int(os.getenv("EVEROS_REFLECTION_COST_TOKENS", "2000"))

# How much a reflection typically saves per future retrieval
# (compressed/cleaner memory = smaller context window = fewer tokens)
SAVINGS_PER_RETRIEVAL = 200

# Quality improvement bonus (cleaner memory = better answers = fewer retries)
# Expressed as equivalent token savings
QUALITY_BONUS_TOKENS = 100

# Maintenance cost (bookkeeping overhead of tracking the optimized cluster)
MAINTENANCE_COST_TOKENS = 50

# Risk penalty — chance the reflection corrupts/loses useful context
# Expressed as expected token cost of damage (probability × cost_if_damaged)
DAMAGE_RISK_TOKENS = 150

# Minimum confidence to approve (0-1)
CONFIDENCE_THRESHOLD = 0.6

# Minimum data points (hits) before we'll even consider optimizing
MIN_HITS_TO_EVALUATE = 3

# Forecast guardrails. A burst of demo traffic must not extrapolate to
# thousands of future uses merely because it arrived within a few seconds.
MIN_OBSERVATION_HOURS = 6.0
MAX_EXPECTED_USES = 50.0

# Risk is a veto, not something sufficiently large savings can buy through.
RISK_CEILING_TOKENS = 2500


def estimate_future_uses(stats: ClusterStats, horizon_hours: float = 24.0) -> float:
    """
    Predict how many times this cluster will be hit in the next `horizon_hours`.

    Uses simple frequency extrapolation:
      - Calculate hits per hour from historical data
      - Multiply by horizon
      - Apply recency weighting (recent hits count more)

    More sophisticated version could use exponential smoothing or Bayesian estimation,
    but this is good enough for a hackathon.
    """
    if stats.hit_count < 2:
        return float(stats.hit_count)  # not enough data, assume ~same

    # Time span over which we've observed hits
    age_hours = (time.time() - stats.created_at) / 3600
    age_hours = max(age_hours, MIN_OBSERVATION_HOURS)

    # Base rate: hits per hour
    base_rate = stats.hit_count / age_hours

    # Recency boost: if hits are accelerating, weight recent ones more
    if len(stats.hit_timestamps) >= 2:
        recent = stats.hit_timestamps[-3:]  # last 3 hits
        if len(recent) >= 2:
            recent_span = (recent[-1] - recent[0]) / 3600
            if recent_span > 0.001:
                recent_rate = (len(recent) - 1) / recent_span
                # Blend: 60% recent rate, 40% base rate
                blended_rate = 0.6 * recent_rate + 0.4 * base_rate
            else:
                blended_rate = base_rate
        else:
            blended_rate = base_rate
    else:
        blended_rate = base_rate

    return min(MAX_EXPECTED_USES, blended_rate * horizon_hours)


def calculate_confidence(stats: ClusterStats) -> float:
    """
    How confident are we in our future-use prediction?
    More hits + more consistent pattern = higher confidence.

    Returns 0-1.
    """
    # Bayesian-shaped saturation: confidence rises quickly enough to be useful
    # in a demo, while never treating a handful of samples as certainty.
    data_confidence = 1.0 - math.exp(-stats.hit_count / 5.0)

    # Consistency: are hits evenly spaced or bursty?
    if len(stats.hit_timestamps) >= 3:
        gaps = [
            stats.hit_timestamps[i + 1] - stats.hit_timestamps[i]
            for i in range(len(stats.hit_timestamps) - 1)
        ]
        avg_gap = sum(gaps) / len(gaps)
        if avg_gap > 0:
            # CV (coefficient of variation) — lower = more consistent
            variance = sum((g - avg_gap) ** 2 for g in gaps) / len(gaps)
            cv = math.sqrt(variance) / avg_gap
            consistency = max(0.1, 1.0 - cv)  # low CV = high consistency
        else:
            consistency = 0.5
    else:
        consistency = 0.5

    return min(1.0, data_confidence * consistency)


def evaluate_cluster(
    stats: ClusterStats,
    *,
    optimization_cost: int = REFLECTION_COST_TOKENS,
    savings_per_use: int | None = None,
    quality_bonus: int = QUALITY_BONUS_TOKENS,
    maintenance_cost: int = MAINTENANCE_COST_TOKENS,
    damage_risk: int = DAMAGE_RISK_TOKENS,
) -> OptimizationDecision:
    """
    Decide whether consolidation is economically justified for this cohort.

    Returns an OptimizationDecision with the verdict and reasoning.
    """
    measured_savings = (
        round(stats.observed_savings_tokens / stats.savings_samples)
        if stats.savings_samples
        else None
    )
    effective_savings = (
        savings_per_use
        if savings_per_use is not None
        else measured_savings
        if measured_savings is not None
        else SAVINGS_PER_RETRIEVAL
    )
    savings_source = (
        "override"
        if savings_per_use is not None
        else "measured"
        if measured_savings is not None
        else "configured_fallback"
    )

    # Not enough data yet — don't optimize
    if stats.hit_count < MIN_HITS_TO_EVALUATE:
        return OptimizationDecision(
            cluster_id=stats.cluster_id,
            approve=False,
            env=0,
            confidence=0,
            expected_future_uses=0,
            savings_per_use=effective_savings,
            optimization_cost=optimization_cost,
            savings_source=savings_source,
            optimization_cost_source="configured",
            reasoning=f"Not enough data ({stats.hit_count}/{MIN_HITS_TO_EVALUATE} hits needed)",
        )

    # Already optimized recently — don't re-optimize
    if stats.last_optimized_at > 0:
        hours_since = (time.time() - stats.last_optimized_at) / 3600
        if hours_since < 1.0:
            return OptimizationDecision(
                cluster_id=stats.cluster_id,
                approve=False,
                env=0,
                confidence=0,
                expected_future_uses=0,
                savings_per_use=effective_savings,
                optimization_cost=optimization_cost,
                savings_source=savings_source,
                optimization_cost_source="configured",
                reasoning=f"Already optimized {hours_since:.1f}h ago, cooldown active",
            )

    # ── Calculate Expected Net Value ──

    expected_uses = estimate_future_uses(stats)
    confidence = calculate_confidence(stats)

    gross_savings = expected_uses * effective_savings + quality_bonus
    total_cost = optimization_cost + maintenance_cost + damage_risk
    env = gross_savings - total_cost

    safe = damage_risk <= RISK_CEILING_TOKENS
    approve = safe and env > 0 and confidence >= CONFIDENCE_THRESHOLD

    # Build reasoning string
    if not safe:
        reasoning = (
            f"REJECT (risk veto): estimated damage risk {damage_risk} exceeds "
            f"hard ceiling {RISK_CEILING_TOKENS}. Savings cannot override safety."
        )
    elif approve:
        reasoning = (
            f"APPROVE: {expected_uses:.1f} expected uses × {effective_savings} saved/use "
            f"= {gross_savings:.0f} gross savings - {total_cost} cost = {env:.0f} net tokens. "
            f"Confidence: {confidence:.0%}. Savings source: {savings_source}."
        )
    elif env <= 0:
        reasoning = (
            f"REJECT (negative ROI): {expected_uses:.1f} expected uses × {effective_savings} saved/use "
            f"= {gross_savings:.0f} gross - {total_cost} cost = {env:.0f} net. Not worth it."
        )
    else:
        reasoning = (
            f"REJECT (low confidence): ENV is +{env:.0f} but confidence is only "
            f"{confidence:.0%} (need {CONFIDENCE_THRESHOLD:.0%}). Need more data."
        )

    return OptimizationDecision(
        cluster_id=stats.cluster_id,
        approve=approve,
        env=env,
        confidence=confidence,
        expected_future_uses=expected_uses,
        savings_per_use=effective_savings,
        optimization_cost=optimization_cost,
        savings_source=savings_source,
        optimization_cost_source="configured",
        reasoning=reasoning,
    )


# ── In-Memory Stats Tracker ──
# (In production you'd persist this to Snowflake, but for the hackathon
# an in-memory dict is fine — it resets when the proxy restarts)

_cluster_stats: dict[str, ClusterStats] = {}


def record_observation(
    cluster_id: str,
    user_id: str,
    *,
    actual_tokens: int,
    actual_cost: float,
    memory_hit: bool,
):
    """Record one request and update its observed baseline/savings."""
    now = time.time()
    if cluster_id not in _cluster_stats:
        _cluster_stats[cluster_id] = ClusterStats(
            cluster_id=cluster_id,
            user_id=user_id,
            created_at=now,
        )
    s = _cluster_stats[cluster_id]
    s.hit_count += 1
    s.last_hit_at = now
    s.hit_timestamps.append(now)
    s.total_tokens_retrieved += actual_tokens
    if s.hit_count > 0:
        s.avg_retrieval_tokens = s.total_tokens_retrieved // s.hit_count

    if memory_hit:
        if s.baseline_samples:
            baseline = round(s.baseline_tokens_total / s.baseline_samples)
            s.observed_savings_tokens += max(baseline - actual_tokens, 0)
            s.savings_samples += 1
    else:
        s.baseline_tokens_total += actual_tokens
        s.baseline_cost_total += actual_cost
        s.baseline_samples += 1


def observed_baseline(cluster_id: str) -> tuple[int, float]:
    """Return average observed tokens and provider cost for a cohort."""
    stats = _cluster_stats.get(cluster_id)
    if not stats or not stats.baseline_samples:
        return 0, 0.0
    return (
        round(stats.baseline_tokens_total / stats.baseline_samples),
        stats.baseline_cost_total / stats.baseline_samples,
    )


def should_optimize(cluster_id: str) -> OptimizationDecision:
    """Return the advisory optimization verdict for a demand cohort."""
    if cluster_id not in _cluster_stats:
        return OptimizationDecision(
            cluster_id=cluster_id,
            approve=False,
            env=0,
            confidence=0,
            expected_future_uses=0,
            savings_per_use=SAVINGS_PER_RETRIEVAL,
            optimization_cost=REFLECTION_COST_TOKENS,
            savings_source="configured_fallback",
            optimization_cost_source="configured",
            reasoning="No stats recorded for this cluster yet",
        )
    return evaluate_cluster(_cluster_stats[cluster_id])


def mark_optimized(cluster_id: str):
    """Call after a successful reflection to update the cooldown timer."""
    if cluster_id in _cluster_stats:
        _cluster_stats[cluster_id].last_optimized_at = time.time()


def get_all_stats() -> dict[str, ClusterStats]:
    """Return all tracked clusters (for the dashboard)."""
    return _cluster_stats.copy()
