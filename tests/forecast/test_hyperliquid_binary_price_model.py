from __future__ import annotations

import pytest

from src.forecast.hyperliquid_binary_price_model import build_hyperliquid_binary_price_probability
from src.venues.hyperliquid_outcome_parser import HyperliquidOutcomeSpec


def _spec(*, target_price: float = 100.0, expiry_ts_utc: int = 1_700_086_400) -> HyperliquidOutcomeSpec:
    return HyperliquidOutcomeSpec(
        contract_class="priceBinary",
        underlying="BTC",
        expiry_ts_utc=expiry_ts_utc,
        target_price=target_price,
        period="1d",
    )


def test_build_hyperliquid_binary_price_probability_uses_lognormal_baseline_for_above_target() -> None:
    diagnostic = build_hyperliquid_binary_price_probability(
        _spec(),
        spot_price=105.0,
        annualized_volatility=0.80,
        now_ts_utc=1_700_000_000,
        side="above",
    )

    assert diagnostic["schema"] == "hyperliquid_binary_price_probability_v1"
    assert diagnostic["advisory_only"] is True
    assert diagnostic["compare_only"] is True
    assert diagnostic["not_for_runtime_policy"] is True
    assert diagnostic["generates_signals"] is False
    assert diagnostic["model"] == "lognormal_binary_baseline_v1"
    assert diagnostic["status"] == "available"
    assert diagnostic["probability_available"] is True
    assert diagnostic["probability_source"] == "lognormal_binary_baseline"
    assert diagnostic["forecast_probability"] == pytest.approx(0.873736, abs=1e-6)
    assert diagnostic["probability"] == diagnostic["forecast_probability"]
    assert diagnostic["time_to_expiry_seconds"] == 86_400
    assert diagnostic["price_model_inputs"] == {
        "spot_price": 105.0,
        "target_price": 100.0,
        "annualized_volatility": 0.8,
        "drift": 0.0,
        "time_to_expiry_years": pytest.approx(86_400 / (365.0 * 24.0 * 60.0 * 60.0)),
    }


def test_build_hyperliquid_binary_price_probability_reports_complement_for_below_target() -> None:
    above = build_hyperliquid_binary_price_probability(
        _spec(),
        spot_price=105.0,
        annualized_volatility=0.80,
        now_ts_utc=1_700_000_000,
        side="above",
    )
    below = build_hyperliquid_binary_price_probability(
        _spec(),
        spot_price=105.0,
        annualized_volatility=0.80,
        now_ts_utc=1_700_000_000,
        side="below",
    )

    assert below["status"] == "available"
    assert below["forecast_probability"] == pytest.approx(1.0 - above["forecast_probability"], abs=1e-8)
    assert below["side"] == "below"


def test_build_hyperliquid_binary_price_probability_fails_closed_without_valid_inputs() -> None:
    diagnostic = build_hyperliquid_binary_price_probability(
        _spec(expiry_ts_utc=1_699_999_999),
        spot_price=0.0,
        annualized_volatility=-0.1,
        now_ts_utc=1_700_000_000,
        side="confidence",  # must not be coerced into a probability-bearing side
    )

    assert diagnostic["status"] == "unavailable"
    assert diagnostic["probability_available"] is False
    assert diagnostic["forecast_probability"] is None
    assert diagnostic["probability"] is None
    assert diagnostic["unavailable_reasons"] == [
        "invalid_contract_class_or_side",
        "invalid_spot_price",
        "invalid_annualized_volatility",
        "expired_or_zero_time_to_expiry",
    ]
    assert diagnostic["probability_source"] == "missing"
    assert diagnostic["advisory_only"] is True
    assert diagnostic["not_for_runtime_policy"] is True



def test_hyperliquid_probability_requires_input_source_provenance() -> None:
    diagnostic = build_hyperliquid_binary_price_probability(
        _spec(),
        spot_price=105.0,
        spot_price_source="",
        annualized_volatility=0.80,
        annualized_volatility_source="volatility_snapshot:btc",
        now_ts_utc=1_700_000_000,
        now_ts_utc_source="collector_clock",
        side="above",
    )

    assert diagnostic["status"] == "unavailable"
    assert diagnostic["probability_available"] is False
    assert diagnostic["probability_provenance_ready"] is False
    assert diagnostic["unavailable_reasons"] == ["missing_spot_price_source"]
    assert diagnostic["input_provenance"] == {
        "spot_price_source": "",
        "annualized_volatility_source": "volatility_snapshot:btc",
        "now_ts_utc_source": "collector_clock",
        "drift_source": "default_zero_drift",
    }
    assert diagnostic["forecast_probability_not_for_runtime_policy"] is True
