from __future__ import annotations

import math
from types import MappingProxyType

from src.agents.discovery_agent import Hypothesis
from src.forecast.features import build_forecast_feature_vector
from src.validation.feedback import FeedbackStats, FeedbackSummary


def test_build_forecast_feature_vector_normalizes_feedback_and_structural_signals() -> None:
    hypothesis = Hypothesis(
        hypothesis_id="h-1",
        title="candidate",
        rationale="test",
        confidence=0.74,
        metadata={
            "market_id": "m-1",
            "family": "spread_dislocation_mean_reversion",
            "reference_price": "0.43",
            "signal_strength": "0.71",
            "spread_bps": "45",
            "liquidity_score": "0.82",
            "volume": "25000",
            "semantic_risk_score": "0.10",
            "semantic_ambiguity_score": "0.15",
            "semantic_claim_confidence": "0.88",
            "semantic_risk_flags": "late_source",
            "structural_opportunity_score": "0.76",
            "structural_pair_executable_edge_bps": "120",
            "structural_pair_fill_ratio": "0.92",
            "structural_pair_stress_driver_reasons": "depth_exhausted,partial_fill",
            "structural_pair_comparison_reasons": "reference_bundle_degraded",
            "monitor_only": "true",
        },
    )
    summary = FeedbackSummary(
        family=MappingProxyType(
            {
                "spread_dislocation_mean_reversion": FeedbackStats(
                    samples=5,
                    mean_markout_bps=35.0,
                    win_rate=0.8,
                    score=0.72,
                )
            }
        ),
        market=MappingProxyType(
            {
                "m-1": FeedbackStats(
                    samples=4,
                    mean_markout_bps=42.0,
                    win_rate=0.75,
                    score=0.76,
                )
            }
        ),
    )

    vector = build_forecast_feature_vector(hypothesis, feedback_summary=summary)

    assert vector.market_prior == 0.43
    assert vector.family == "spread_dislocation_mean_reversion"
    assert vector.feature_values["feedback_edge"] > 0.0
    assert vector.feature_values["structural_edge"] > 0.0
    assert vector.feature_values["semantic_support"] > 0.0
    assert vector.feature_values["stress_penalty"] > 0.0
    assert vector.feature_values["monitor_penalty"] == 1.0


def test_build_forecast_feature_vector_clamps_invalid_inputs() -> None:
    hypothesis = Hypothesis(
        hypothesis_id="h-2",
        title="fallback",
        rationale="test",
        confidence=1.4,
        metadata={
            "reference_price": "nan",
            "signal_strength": "inf",
            "spread_bps": "-10",
            "liquidity_score": "oops",
            "volume": "-1",
            "semantic_risk_score": "nan",
            "semantic_ambiguity_score": "inf",
            "semantic_claim_confidence": "-5",
        },
    )

    vector = build_forecast_feature_vector(hypothesis)

    assert vector.family == "unknown"
    assert 0.0 <= vector.market_prior <= 1.0
    assert all(math.isfinite(value) for value in vector.feature_values.values())
    assert 0.0 <= vector.feature_values["spread_penalty"] <= 1.0
