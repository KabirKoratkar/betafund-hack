from __future__ import annotations

import time
import unittest

from optornot.governor import (
    MAX_EXPECTED_USES,
    ClusterStats,
    calculate_confidence,
    estimate_future_uses,
    evaluate_cluster,
)
from optornot.memory import _normalize_search_payload


class GovernorTests(unittest.TestCase):
    def test_short_burst_forecast_is_bounded(self) -> None:
        now = time.time()
        stats = ClusterStats(
            cluster_id="cohort",
            user_id="user",
            hit_count=20,
            hit_timestamps=[now - i for i in range(20, 0, -1)],
            created_at=now - 20,
        )
        self.assertLessEqual(estimate_future_uses(stats), MAX_EXPECTED_USES)

    def test_confidence_rises_with_more_observations(self) -> None:
        now = time.time()
        low = ClusterStats("low", "user", hit_count=3, hit_timestamps=[now-3, now-2, now-1])
        high = ClusterStats("high", "user", hit_count=12, hit_timestamps=[now-i for i in range(12, 0, -1)])
        self.assertGreater(calculate_confidence(high), calculate_confidence(low))

    def test_risk_veto_overrides_positive_roi(self) -> None:
        now = time.time()
        stats = ClusterStats(
            "risky",
            "user",
            hit_count=20,
            hit_timestamps=[now - i * 3600 for i in range(20, 0, -1)],
            created_at=now - 24 * 3600,
        )
        decision = evaluate_cluster(
            stats,
            savings_per_use=10_000,
            damage_risk=3_000,
        )
        self.assertFalse(decision.approve)
        self.assertIn("risk veto", decision.reasoning)


class EverOSNormalizationTests(unittest.TestCase):
    def test_normalizes_v2_episode_envelope(self) -> None:
        payload = {
            "request_id": "req-1",
            "data": {
                "episodes": [
                    {"id": "ep-1", "episode": "Kabir likes tea", "score": 0.91}
                ],
                "profiles": [],
            },
        }
        self.assertEqual(
            _normalize_search_payload(payload),
            [{
                "id": "ep-1",
                "content": "Kabir likes tea",
                "score": 0.91,
                "source": "everos",
            }],
        )


if __name__ == "__main__":
    unittest.main()
