from src.agents.governance import GovernanceInputs, GovernancePolicy, apply_governance


def test_governance_keeps_promote_when_all_gates_green() -> None:
    policy = GovernancePolicy()
    decision = apply_governance(
        requested_decision="promote",
        inputs=GovernanceInputs(
            confidence=0.91,
            robustness_accepted=True,
            regime_state="ok",
            daily_drawdown_bps=45,
        ),
        policy=policy,
    )

    assert decision.decision == "promote"
    assert decision.reasons == ()


def test_governance_downgrades_promote_to_monitor_on_regime_monitor() -> None:
    policy = GovernancePolicy()
    decision = apply_governance(
        requested_decision="promote",
        inputs=GovernanceInputs(
            confidence=0.88,
            robustness_accepted=True,
            regime_state="monitor",
            daily_drawdown_bps=65,
        ),
        policy=policy,
    )

    assert decision.decision == "monitor"
    assert "regime_monitor" in decision.reasons


def test_governance_rejects_when_robustness_or_drawdown_gate_fails() -> None:
    policy = GovernancePolicy(max_daily_drawdown_bps=120)
    decision = apply_governance(
        requested_decision="promote",
        inputs=GovernanceInputs(
            confidence=0.95,
            robustness_accepted=False,
            regime_state="ok",
            daily_drawdown_bps=180,
        ),
        policy=policy,
    )

    assert decision.decision == "reject"
    assert "robustness_failed" in decision.reasons
    assert "drawdown_limit_exceeded" in decision.reasons
