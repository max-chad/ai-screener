import datetime as dt
import math

import pytest

from src.live.safe_adapter import LiveOrderRequest, LiveSafetyConfig, evaluate_live_order


def test_live_adapter_fails_closed_by_default() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m1", side="buy", notional=25.0),
        LiveSafetyConfig(),
    )

    assert decision.allowed is False
    assert "live_trading_disabled" in decision.reasons
    assert "kill_switch_enabled" in decision.reasons


def test_live_adapter_rejects_non_allowlisted_market_and_size() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-risky", side="buy", notional=250.0),
        LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",), max_order_notional=100.0),
    )

    assert decision.allowed is False
    assert "market_not_allowlisted" in decision.reasons
    assert "order_notional_too_large" in decision.reasons



def test_live_adapter_blocks_empty_allowlist_when_live_is_otherwise_enabled() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=1.0),
        LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=(), max_order_notional=100.0),
    )

    assert decision.allowed is False
    assert decision.reasons == ("market_allowlist_empty",)

def test_live_adapter_allows_order_only_when_all_guards_pass() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="sell", notional=80.0),
        LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",), max_order_notional=100.0),
    )

    assert decision.allowed is True
    assert decision.reasons == ()


def test_live_adapter_rejects_non_finite_notional() -> None:
    config = LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",), max_order_notional=100.0)

    nan_decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=math.nan),
        config,
    )
    inf_decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=math.inf),
        config,
    )

    assert nan_decision.allowed is False
    assert "order_notional_not_finite" in nan_decision.reasons
    assert inf_decision.allowed is False
    assert "order_notional_not_finite" in inf_decision.reasons


def test_live_adapter_rejects_invalid_max_order_notional_config() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=1.0),
        LiveSafetyConfig(enabled=True, kill_switch=False, allowed_markets=("m-safe",), max_order_notional=math.nan),
    )

    assert decision.allowed is False
    assert "invalid_max_order_notional_config" in decision.reasons


def test_live_adapter_blocks_when_required_freshness_timestamp_is_missing() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=1.0),
        LiveSafetyConfig(
            enabled=True,
            kill_switch=False,
            allowed_markets=("m-safe",),
            max_order_notional=100.0,
            require_freshness=True,
            max_data_age_seconds=300.0,
            freshness_reference_time=dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc),
        ),
    )

    assert decision.allowed is False
    assert decision.reasons == ("freshness_timestamp_missing",)


def test_live_adapter_blocks_invalid_or_stale_freshness_timestamps() -> None:
    config = LiveSafetyConfig(
        enabled=True,
        kill_switch=False,
        allowed_markets=("m-safe",),
        max_order_notional=100.0,
        require_freshness=True,
        max_data_age_seconds=300.0,
        freshness_reference_time=dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc),
    )

    invalid_decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=1.0, freshness_timestamp="not-a-timestamp"),
        config,
    )
    stale_decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=1.0, freshness_timestamp="2026-04-23T11:50:00Z"),
        config,
    )

    assert invalid_decision.allowed is False
    assert invalid_decision.reasons == ("freshness_timestamp_invalid",)
    assert stale_decision.allowed is False
    assert stale_decision.reasons == ("stale_data",)


def test_live_adapter_blocks_future_freshness_timestamp() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(
            market_id="m-safe",
            side="buy",
            notional=1.0,
            freshness_timestamp="2026-04-23T12:10:00Z",
        ),
        LiveSafetyConfig(
            enabled=True,
            kill_switch=False,
            allowed_markets=("m-safe",),
            max_order_notional=100.0,
            require_freshness=True,
            max_data_age_seconds=300.0,
            max_future_data_age_seconds=5.0,
            freshness_reference_time=dt.datetime(2026, 4, 23, 12, 0, tzinfo=dt.timezone.utc),
        ),
    )

    assert decision.allowed is False
    assert decision.reasons == ("freshness_timestamp_from_future",)


@pytest.mark.parametrize(
    "family",
    (
        "spread_dislocation_mean_reversion",
        "orderbook_imbalance_reversion",
        "liquidity_vacuum_dislocation",
        "momentum_exhaustion_reversal",
    ),
)
def test_live_adapter_blocks_batch_live_ineligible_microstructure_families_when_configured(family: str) -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=1.0, family=family),
        LiveSafetyConfig(
            enabled=True,
            kill_switch=False,
            allowed_markets=("m-safe",),
            max_order_notional=100.0,
            blocked_families=(
                "spread_dislocation_mean_reversion",
                "orderbook_imbalance_reversion",
                "liquidity_vacuum_dislocation",
                "momentum_exhaustion_reversal",
            ),
        ),
    )

    assert decision.allowed is False
    assert decision.reasons == ("family_batch_live_ineligible",)


def test_live_adapter_blocks_duplicate_orders_and_exposure_limit_breaches_when_enabled() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(
            market_id="m-safe",
            side="buy",
            notional=2.5,
            family="spread_dislocation_mean_reversion",
            duplicate_order_key="tok-1:buy",
            current_market_exposure=1.0,
            current_family_exposure=1.0,
        ),
        LiveSafetyConfig(
            enabled=True,
            kill_switch=False,
            allowed_markets=("m-safe",),
            max_order_notional=100.0,
            require_unique_order=True,
            seen_order_keys=("tok-1:buy",),
            enforce_market_exposure_limit=True,
            max_cumulative_market_notional=3.0,
            enforce_family_exposure_limit=True,
            max_cumulative_family_notional=3.0,
        ),
    )

    assert decision.allowed is False
    assert "duplicate_order_detected" in decision.reasons
    assert "market_exposure_limit_exceeded" in decision.reasons
    assert "family_exposure_limit_exceeded" in decision.reasons


def test_live_adapter_blocks_resting_order_mode_when_lifecycle_readiness_is_required() -> None:
    decision = evaluate_live_order(
        LiveOrderRequest(market_id="m-safe", side="buy", notional=1.0),
        LiveSafetyConfig(
            enabled=True,
            kill_switch=False,
            allowed_markets=("m-safe",),
            max_order_notional=100.0,
            require_resting_order_lifecycle_readiness=True,
            resting_order_lifecycle_ready=False,
        ),
    )

    assert decision.allowed is False
    assert decision.reasons == ("resting_order_mode_unsupported",)
