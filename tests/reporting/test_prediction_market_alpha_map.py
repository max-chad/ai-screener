from __future__ import annotations

from src.reporting.prediction_market_alpha_map import build_prediction_market_alpha_map_artifact


def test_alpha_map_blocks_candidate_without_public_source_provenance() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=101,
        candidates=[
            {
                "candidate_key": "constraint|event-1|basket",
                "family": "constraint_violation",
                "venue": "polymarket",
                "market_id": "m-1",
                "outcome_id": "basket",
                "best_bid": 0.41,
                "best_ask": 0.44,
                "depth_notional": 20.0,
                "public_source_provenance": "",
                "expected_edge_after_costs": 0.02,
            }
        ],
    )

    row = artifact["candidates"][0]
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["candidate_count"] == 1
    assert artifact["paper_review_candidate_count"] == 0
    assert row["candidate_ready"] is False
    assert "missing_public_source_provenance" in row["blockers"]


def test_alpha_map_blocks_candidate_without_executable_bid_ask() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=102,
        candidates=[
            {
                "candidate_key": "constraint|event-2|basket",
                "family": "constraint_violation",
                "venue": "polymarket",
                "market_id": "m-2",
                "outcome_id": "basket",
                "best_bid": None,
                "best_ask": 0.66,
                "depth_notional": 20.0,
                "public_source_provenance": "polymarket_gamma_event",
                "expected_edge_after_costs": 0.03,
            }
        ],
    )

    row = artifact["candidates"][0]
    assert row["candidate_ready"] is False
    assert "missing_executable_price" in row["blockers"]
    assert artifact["blocker_counts"]["missing_executable_price"] == 1


def test_alpha_map_accepts_complete_advisory_candidate_but_does_not_authorize_execution() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=103,
        candidates=[
            {
                "candidate_key": "constraint|event-3|basket",
                "family": "constraint_violation",
                "venue": "polymarket",
                "market_id": "m-3",
                "outcome_id": "basket",
                "best_bid": 0.91,
                "best_ask": 0.94,
                "depth_notional": 50.0,
                "public_source_provenance": "polymarket_gamma_event",
                "expected_edge_after_costs": 0.04,
                "quote_freshness_ready": True,
                "fill_replay_ready": True,
                "resolution_risk_status": "clear",
            }
        ],
    )

    row = artifact["candidates"][0]
    assert row["candidate_ready"] is True
    assert row["paper_review_candidate"] is True
    assert artifact["paper_review_candidate_count"] == 1
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
