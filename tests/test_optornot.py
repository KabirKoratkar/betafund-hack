from __future__ import annotations

import os
import time
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi.testclient import TestClient

from optornot import proxy
from optornot.config import configured_value
from optornot.governor import (
    MAX_EXPECTED_USES,
    ClusterStats,
    calculate_confidence,
    estimate_future_uses,
    evaluate_cluster,
)
from optornot.llm import LLMResult, _usage_from_response, call_llm
from optornot.logger import log_governor_decision, log_trace
from optornot.memory import _cloud_add, _cloud_search, _normalize_search_payload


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
        low = ClusterStats(
            "low", "user", hit_count=3, hit_timestamps=[now - 3, now - 2, now - 1]
        )
        high = ClusterStats(
            "high",
            "user",
            hit_count=12,
            hit_timestamps=[now - i for i in range(12, 0, -1)],
        )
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

    def test_prefers_measured_savings_over_configured_fallback(self) -> None:
        now = time.time()
        stats = ClusterStats(
            "measured",
            "user",
            hit_count=10,
            hit_timestamps=[now - i * 60 for i in range(10, 0, -1)],
            created_at=now - 6 * 3600,
            savings_samples=4,
            observed_savings_tokens=1_000,
        )
        decision = evaluate_cluster(stats)
        self.assertEqual(decision.savings_per_use, 250)
        self.assertEqual(decision.savings_source, "measured")


class OpenRouterUsageTests(unittest.TestCase):
    def test_extracts_provider_usage_receipt(self) -> None:
        receipt = _usage_from_response(
            {
                "usage": {
                    "prompt_tokens": 120,
                    "completion_tokens": 30,
                    "total_tokens": 150,
                    "cost": 0.00042,
                }
            }
        )
        self.assertEqual(receipt["total_tokens"], 150)
        self.assertEqual(receipt["cost"], 0.00042)
        self.assertEqual(receipt["usage_source"], "openrouter")

    def test_marks_missing_provider_usage(self) -> None:
        receipt = _usage_from_response({})
        self.assertEqual(receipt["total_tokens"], 0)
        self.assertEqual(receipt["usage_source"], "missing")

    def test_retries_transient_rate_limit(self) -> None:
        rate_limited = Mock(status_code=429, headers={})
        success = Mock(status_code=200, headers={})
        success.json.return_value = {
            "model": "test/model",
            "choices": [{"message": {"content": "Recovered"}}],
            "usage": {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
                "cost": 0.0001,
            },
        }

        with (
            patch(
                "optornot.llm.httpx.post",
                side_effect=[rate_limited, success],
            ) as provider,
            patch("optornot.llm.time.sleep") as sleeper,
        ):
            result = call_llm("hello", "cheap")

        self.assertEqual(result.text, "Recovered")
        self.assertEqual(provider.call_count, 2)
        sleeper.assert_called_once_with(1.5)


class ProxyEconomicsTests(unittest.TestCase):
    def test_cold_call_then_memory_context_uses_observed_receipts(self) -> None:
        cold_result = LLMResult(
            text="Paris",
            model="test/provider-model",
            prompt_tokens=40,
            completion_tokens=60,
            total_tokens=100,
            cost=0.001,
            usage_source="openrouter",
        )
        warm_result = LLMResult(
            text="Paris",
            model="test/provider-model",
            prompt_tokens=30,
            completion_tokens=10,
            total_tokens=40,
            cost=0.0002,
            usage_source="openrouter",
        )
        request = {
            "messages": [
                {"role": "user", "content": "Unique test: capital of France?"}
            ],
            "user_id": "receipt-test-user",
            "session_id": "receipt-test-session",
        }

        with (
            patch.object(proxy, "get_snowflake_conn", return_value=None),
            patch.object(
                proxy,
                "check_memory_hit",
                side_effect=[None, {"content": "Paris", "score": 0.99}],
            ),
            patch.object(proxy, "search_memory", return_value=[]),
            patch.object(proxy, "add_memory", return_value={"status": "ok"}),
            patch.object(
                proxy, "call_llm", side_effect=[cold_result, warm_result]
            ) as provider,
            TestClient(proxy.app) as client,
        ):
            cold = client.post("/v1/chat/completions", json=request)
            warm = client.post("/v1/chat/completions", json=request)

        self.assertEqual(cold.status_code, 200)
        self.assertEqual(cold.json()["actual_tokens"], 100)
        self.assertEqual(cold.json()["usage_source"], "openrouter")
        self.assertEqual(warm.status_code, 200)
        self.assertEqual(warm.json()["baseline_tokens"], 100)
        self.assertEqual(warm.json()["actual_tokens"], 40)
        self.assertEqual(warm.json()["tokens_saved"], 60)
        self.assertEqual(warm.json()["baseline_cost"], 0.001)
        self.assertEqual(warm.json()["cost_savings_pct"], 80.0)
        self.assertEqual(warm.json()["governor"]["savings_source"], "measured")
        self.assertEqual(provider.call_count, 2)


class LiveDemoTests(unittest.TestCase):
    def test_live_demo_guarantees_cold_then_verified_warm(self) -> None:
        cold = proxy.ChatResponse(
            response="Cold answer",
            tier="full_agent",
            tokens_saved=0,
            cost_saved=0.0,
            baseline_cost=0.001,
            cost_savings_pct=0.0,
            baseline_tokens=100,
            actual_tokens=100,
            prompt_tokens=40,
            completion_tokens=60,
            provider_cost=0.001,
            usage_source="openrouter",
            memory_hit=False,
            model_used="large-model",
            latency_ms=500,
        )
        warm = proxy.ChatResponse(
            response="Warm answer",
            tier="memory_context",
            tokens_saved=60,
            cost_saved=0.0008,
            baseline_cost=0.001,
            cost_savings_pct=80.0,
            baseline_tokens=100,
            actual_tokens=40,
            prompt_tokens=30,
            completion_tokens=10,
            provider_cost=0.0002,
            usage_source="openrouter",
            memory_hit=True,
            model_used="small-model",
            latency_ms=200,
        )

        orchestrated_chat = AsyncMock(side_effect=[cold, warm])
        with (
            patch.object(proxy, "get_snowflake_conn", return_value=None),
            patch.object(proxy, "proxy_chat", orchestrated_chat),
            patch.object(
                proxy,
                "check_memory_hit",
                return_value={"content": "episode", "score": 0.99},
            ),
            TestClient(proxy.app) as client,
        ):
            response = client.post("/demo/run", json={"query": "Design a plan"})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["memory_score"], 0.99)
        self.assertEqual(payload["cold"]["tier"], "full_agent")
        self.assertEqual(payload["warm"]["tier"], "memory_context")
        self.assertEqual(payload["warm"]["cost_savings_pct"], 80.0)
        self.assertEqual(orchestrated_chat.await_count, 2)
        cold_request = orchestrated_chat.await_args_list[0].args[0]
        warm_request = orchestrated_chat.await_args_list[1].args[0]
        self.assertTrue(cold_request.bypass_memory)
        self.assertFalse(warm_request.bypass_memory)
        self.assertEqual(cold_request.user_id, warm_request.user_id)

    def test_approve_example_uses_measured_compression_and_discloses_traffic(self) -> None:
        with (
            patch.object(proxy, "get_snowflake_conn", return_value=None),
            TestClient(proxy.app) as client,
        ):
            response = client.get("/demo/approve-example")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["benchmark_type"], "controlled_deterministic")
        self.assertGreater(payload["raw_tokens"], payload["compact_tokens"])
        self.assertEqual(
            payload["measured_savings_per_use"],
            payload["raw_tokens"] - payload["compact_tokens"],
        )
        self.assertTrue(payload["decision"]["approved"])
        self.assertEqual(payload["decision"]["savings_source"], "measured")
        self.assertIn("not production customer history", payload["disclosure"])


class SnowflakeLoggingTests(unittest.TestCase):
    class FakeCursor:
        def __init__(self):
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def execute(self, sql, params):
            self.calls.append((sql, params))

    class FakeConnection:
        def __init__(self):
            self.fake_cursor = SnowflakeLoggingTests.FakeCursor()

        def cursor(self):
            return self.fake_cursor

    def test_trace_and_governor_insert_shapes_match_schema(self) -> None:
        conn = self.FakeConnection()
        log_trace(conn, {})
        log_governor_decision(conn, {})

        trace_sql, trace_params = conn.fake_cursor.calls[0]
        decision_sql, decision_params = conn.fake_cursor.calls[1]
        self.assertIn("prompt_tokens, completion_tokens, provider_cost", trace_sql)
        self.assertEqual(len(trace_params), 18)
        self.assertIn("savings_source, optimization_cost_source", decision_sql)
        self.assertEqual(len(decision_params), 12)


class ConfigurationTests(unittest.TestCase):
    def test_template_snowflake_values_are_not_treated_as_credentials(self) -> None:
        with patch.dict(os.environ, {"SNOWFLAKE_USER": "your_username"}):
            self.assertIsNone(configured_value("SNOWFLAKE_USER"))

    def test_real_values_are_preserved(self) -> None:
        with patch.dict(os.environ, {"SNOWFLAKE_USER": "hackathon_user"}):
            self.assertEqual(configured_value("SNOWFLAKE_USER"), "hackathon_user")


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
            [
                {
                    "id": "ep-1",
                    "content": "Kabir likes tea",
                    "score": 0.91,
                    "source": "everos",
                }
            ],
        )

    def test_cloud_sdk_uses_public_add_flush_and_search_surface(self) -> None:
        class Result:
            def __init__(self, payload):
                self.payload = payload

            def model_dump(self, mode="python"):
                return self.payload

        class FakeEverOS:
            def __init__(self):
                self.calls = []

            def add(self, **kwargs):
                self.calls.append(("add", kwargs))
                return Result({"status": "accumulated", "message_count": 2})

            def flush(self, **kwargs):
                self.calls.append(("flush", kwargs))

            def search(self, query, **kwargs):
                self.calls.append(("search", {"query": query, **kwargs}))
                return Result(
                    {
                        "episodes": [
                            {
                                "id": "ep-cloud",
                                "episode": "Cloud memory",
                                "score": 0.96,
                            }
                        ]
                    }
                )

        fake = FakeEverOS()
        with patch("optornot.memory._get_cloud_client", return_value=fake):
            added = _cloud_add(
                "user",
                "session",
                [
                    {"role": "user", "content": "remember this"},
                    {"role": "assistant", "content": "remembered"},
                ],
            )
            found = _cloud_search("user", "remember", top_k=3)

        self.assertEqual(added["status"], "ok")
        self.assertEqual([name for name, _ in fake.calls], ["add", "flush", "search"])
        self.assertEqual(fake.calls[0][1]["messages"][1]["sender_id"], "optornot-agent")
        self.assertEqual(found[0]["content"], "Cloud memory")
        self.assertEqual(found[0]["score"], 0.96)


if __name__ == "__main__":
    unittest.main()
