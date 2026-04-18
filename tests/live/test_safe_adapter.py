import math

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
