from __future__ import annotations

from scripts.build_tiny_live_canary_prep import build_tiny_live_canary_prep_package


def _ready_snapshot() -> dict:
    return {
        "paper_only_monetization_shortlist_package": {
            "ready": True,
            "candidates": [
                {
                    "candidate_key": "pm:market:yes",
                    "family": "crypto_barrier",
                    "market_id": "market-1",
                    "token_id": "token-yes",
                    "trade_side": "buy",
                    "paper_review_candidate": True,
                    "mean_net_paper_pnl": 0.12,
                    "median_net_paper_pnl": 0.01,
                    "lower_confidence_bound_net_paper_pnl": 0.0,
                    "drawdown_proxy": 0.04,
                    "drawdown_cap": 0.05,
                    "capacity_p10_notional": 2.0,
                    "live_vs_shadow_divergence_telemetry_ready": True,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                },
                {
                    "candidate_key": "pm:market:no",
                    "family": "crypto_barrier",
                    "market_id": "market-2",
                    "token_id": "token-no",
                    "trade_side": "sell",
                    "paper_review_candidate": True,
                    "mean_net_paper_pnl": 0.03,
                    "median_net_paper_pnl": 0.0,
                    "lower_confidence_bound_net_paper_pnl": 0.0,
                    "drawdown_proxy": 0.01,
                    "drawdown_cap": 0.05,
                    "capacity_p10_notional": 1.5,
                    "live_vs_shadow_divergence_telemetry_ready": True,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                },
            ],
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    }


def test_tiny_live_canary_prep_requires_a1_a6_b1_and_explicit_approval() -> None:
    payload = build_tiny_live_canary_prep_package(
        money_snapshot=_ready_snapshot(),
        b1_readiness={"ready": True},
        env={"AI_SCREENER_TINY_CANARY_USER_APPROVED": "true"},
        intended_order_size=1.0,
    )

    assert payload["ready_for_operator_review"] is True
    assert payload["ready_for_live_submit"] is False
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["runtime_policy_changed"] is False
    assert payload["paper_execution_authorized"] is False
    assert payload["live_execution_authorized"] is False
    assert payload["candidate_limit"] == 1
    assert payload["ready_candidate_count"] == 1
    assert payload["candidate_manifests"][0]["candidate_key"] == "pm:market:yes"
    assert payload["candidate_manifests"][0]["live_execution_authorized"] is False
    assert "unexpected_submit_count_nonzero" in payload["hard_stop_conditions"]


def test_tiny_live_canary_prep_blocks_missing_approval_and_b1_readiness() -> None:
    payload = build_tiny_live_canary_prep_package(
        money_snapshot=_ready_snapshot(),
        b1_readiness={"ready": False},
        env={},
        intended_order_size=1.0,
    )

    assert payload["ready_for_operator_review"] is False
    assert payload["ready_for_live_submit"] is False
    assert payload["blockers"] == [
        "b1_dryrun_readiness_not_ready",
        "explicit_user_approval_missing",
    ]
    assert payload["paper_execution_authorized"] is False
    assert payload["live_execution_authorized"] is False


def test_tiny_live_canary_prep_blocks_candidate_with_missing_metrics_or_prior_authorization() -> None:
    snapshot = _ready_snapshot()
    candidate = snapshot["paper_only_monetization_shortlist_package"]["candidates"][0]
    candidate["lower_confidence_bound_net_paper_pnl"] = -0.01
    candidate["capacity_p10_notional"] = 0.5
    candidate["live_vs_shadow_divergence_telemetry_ready"] = False
    candidate["live_execution_authorized"] = True
    snapshot["paper_only_monetization_shortlist_package"]["candidates"] = [candidate]

    payload = build_tiny_live_canary_prep_package(
        money_snapshot=snapshot,
        b1_readiness={"ready": True},
        env={"AI_SCREENER_TINY_CANARY_USER_APPROVED": "true"},
        intended_order_size=1.0,
    )

    assert payload["ready_for_operator_review"] is False
    assert payload["ready_for_live_submit"] is False
    assert payload["blockers"] == ["no_candidate_passes_tiny_canary_prep_gates"]
    blocked = payload["candidate_count"]
    assert blocked == 1
    assert payload["paper_execution_authorized"] is False
    assert payload["live_execution_authorized"] is False
    rejected_blockers = payload["rejected_candidate_manifests"][0]["blockers"]
    assert "candidate_authorization_must_be_false_in_prep" in rejected_blockers
    assert "lower_confidence_bound_negative_or_missing" in rejected_blockers
    assert "capacity_p10_below_intended_order_size" in rejected_blockers
    assert "live_vs_shadow_divergence_telemetry_missing" in rejected_blockers


def test_tiny_live_canary_prep_blocks_invalid_intended_order_size() -> None:
    payload = build_tiny_live_canary_prep_package(
        money_snapshot=_ready_snapshot(),
        b1_readiness={"ready": True},
        env={"AI_SCREENER_TINY_CANARY_USER_APPROVED": "true"},
        intended_order_size=float("nan"),
    )

    assert payload["ready_for_operator_review"] is False
    assert payload["ready_for_live_submit"] is False
    assert "intended_order_size_invalid" in payload["blockers"]
    assert payload["paper_execution_authorized"] is False
    assert payload["live_execution_authorized"] is False
