from src.validation.regime_guardrails import RegimeInputs, evaluate_regime_state


def test_regime_ok_when_all_metrics_inside_bounds() -> None:
    result = evaluate_regime_state(
        RegimeInputs(
            volatility=0.35,
            spread_bps=35,
            depth_score=0.65,
            fill_rate=0.72,
            edge_decay_bps=18,
        )
    )

    assert result.state == "ok"
    assert result.reasons == ()
    assert result.cooldown_cycles == 0


def test_regime_monitor_when_soft_limits_exceeded() -> None:
    result = evaluate_regime_state(
        RegimeInputs(
            volatility=0.62,
            spread_bps=78,
            depth_score=0.45,
            fill_rate=0.58,
            edge_decay_bps=36,
        )
    )

    assert result.state == "monitor"
    assert "high_volatility" in result.reasons
    assert "wide_spread" in result.reasons
    assert result.cooldown_cycles == 0


def test_regime_halt_with_cooldown_when_hard_limits_exceeded() -> None:
    result = evaluate_regime_state(
        RegimeInputs(
            volatility=0.92,
            spread_bps=130,
            depth_score=0.12,
            fill_rate=0.18,
            edge_decay_bps=95,
        )
    )

    assert result.state == "halt"
    assert "extreme_volatility" in result.reasons
    assert "extreme_spread" in result.reasons
    assert "liquidity_breakdown" in result.reasons
    assert result.cooldown_cycles >= 2
