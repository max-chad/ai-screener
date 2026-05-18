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
                "fill_replay_source": "historical_order_book_replay",
                "fill_replay_price": 0.94,
                "fill_replay_notional": 50.0,
                "resolution_risk_status": "clear",
                "manipulation_risk_status": "low",
                "manipulation_risk_source": "order_book_self_trade_screen_v1",
                "wash_trading_check_passed": True,
                "thin_book_check_passed": True,
                "mnpi_or_sensitive_source_risk": False,
            }
        ],
    )

    row = artifact["candidates"][0]
    assert row["candidate_ready"] is True
    assert row["paper_review_candidate"] is True
    assert artifact["paper_review_candidate_count"] == 1
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["paper_review_shortlist"]["ready"] is True
    assert artifact["paper_review_shortlist"]["candidates"][0]["candidate_key"] == "constraint|event-3|basket"
    assert artifact["edge_proof_state"]["status"] == "paper_review_ready_edge_candidates"
    assert artifact["edge_proof_state"]["positive_edge_blocker_counts"] == {}
    assert artifact["edge_proof_state"]["required_proof_terms"] == []
    assert artifact["edge_proof_state"]["required_next_action"] == "review_alpha_map_candidates_against_alternate_family_gate"


def test_alpha_map_separates_positive_edge_evidence_from_paper_review_readiness() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=107,
        candidates=[
            {
                "candidate_key": "constraint|event-edge|basket",
                "family": "constraint_violation",
                "venue": "polymarket",
                "market_id": "m-edge",
                "outcome_id": "constraint:multi_outcome_underround",
                "best_bid": 0.28,
                "best_ask": 0.30,
                "depth_notional": 500.0,
                "public_source_provenance": "polymarket_gamma_event",
                "expected_edge_after_costs_bps": 450.0,
                "quote_freshness_ready": True,
                "fill_replay_ready": False,
                "resolution_risk_status": "",
                "manipulation_risk_status": "",
                "mnpi_or_sensitive_source_risk": False,
                "paper_execution_authorized": True,
                "live_execution_authorized": True,
            }
        ],
    )

    assert artifact["positive_edge_candidate_count"] == 1
    assert artifact["paper_review_candidate_count"] == 0
    assert artifact["edge_proof_state"] == {
        "status": "positive_edge_candidates_need_risk_fill_proof",
        "positive_edge_candidate_count": 1,
        "paper_review_candidate_count": 0,
        "blocked_candidate_count": 1,
        "positive_edge_blocker_counts": {
            "fill_replay_missing": 1,
            "missing_manipulation_risk_term": 1,
            "missing_resolution_risk_term": 1,
            "missing_risk_terms": 1,
        },
        "required_proof_terms": ["resolution_risk", "manipulation_risk", "fill_replay"],
        "required_next_action": "prove_constraint_graph_edge_with_resolution_risk_freshness_fill_replay_offline",
        "proof_frontier_candidates": [
            {
                "candidate_key": "constraint|event-edge|basket",
                "family": "constraint_violation",
                "venue": "polymarket",
                "market_id": "m-edge",
                "outcome_id": "constraint:multi_outcome_underround",
                "alpha_score": 2.04,
                "expected_edge_after_costs_bps": 450.0,
                "blockers": [
                    "fill_replay_missing",
                    "missing_resolution_risk_term",
                    "missing_manipulation_risk_term",
                    "missing_risk_terms",
                ],
                "required_proof_terms": ["resolution_risk", "manipulation_risk", "fill_replay"],
                "primary_next_proof_term": "resolution_risk",
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        ],
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    row = artifact["candidates"][0]
    assert row["positive_edge_candidate"] is True
    assert row["paper_review_candidate"] is False
    assert "fill_replay_missing" in row["blockers"]
    assert "missing_risk_terms" in row["blockers"]
    assert row["paper_execution_authorized"] is False
    assert row["live_execution_authorized"] is False


def test_alpha_map_named_resolution_source_removes_resolution_proof_term_only() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=110,
        candidates=[
            {
                "candidate_key": "constraint|named-source|basket",
                "family": "constraint_violation",
                "venue": "polymarket",
                "market_id": "m-named",
                "outcome_id": "constraint:multi_outcome_underround",
                "best_bid": 0.28,
                "best_ask": 0.30,
                "depth_notional": 500.0,
                "public_source_provenance": "polymarket_gamma_event",
                "expected_edge_after_costs_bps": 450.0,
                "quote_freshness_ready": True,
                "fill_replay_ready": False,
                "resolution_risk_status": "clear",
                "manipulation_risk_status": "",
                "mnpi_or_sensitive_source_risk": False,
            }
        ],
    )

    row = artifact["candidates"][0]
    assert row["positive_edge_candidate"] is True
    assert row["paper_review_candidate"] is False
    assert "missing_resolution_risk_term" not in row["blockers"]
    assert "missing_manipulation_risk_term" in row["blockers"]
    assert artifact["edge_proof_state"]["required_proof_terms"] == ["manipulation_risk", "fill_replay"]


def test_alpha_map_does_not_accept_bare_fill_replay_boolean_without_replay_proof() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=111,
        candidates=[
            {
                "candidate_key": "constraint|bare-fill-boolean|basket",
                "family": "constraint_violation",
                "venue": "polymarket",
                "market_id": "m-bare-fill",
                "outcome_id": "constraint:multi_outcome_underround",
                "best_bid": 0.28,
                "best_ask": 0.30,
                "depth_notional": 500.0,
                "public_source_provenance": "polymarket_gamma_event",
                "expected_edge_after_costs_bps": 450.0,
                "quote_freshness_ready": True,
                "fill_replay_ready": True,
                "resolution_risk_status": "clear",
                "manipulation_risk_status": "low",
                "manipulation_risk_source": "order_book_self_trade_screen_v1",
                "wash_trading_check_passed": True,
                "thin_book_check_passed": True,
                "mnpi_or_sensitive_source_risk": False,
            }
        ],
    )

    row = artifact["candidates"][0]
    assert row["positive_edge_candidate"] is True
    assert row["paper_review_candidate"] is False
    assert "fill_replay_missing" in row["blockers"]
    assert artifact["edge_proof_state"]["required_proof_terms"] == ["fill_replay"]


def test_alpha_map_does_not_accept_simulated_fill_aliases_as_replay_proof() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=112,
        candidates=[
            _complete_candidate("simulated-alias", edge_bps=450.0, depth_notional=500.0)
            | {
                "fill_replay_source": "historical_order_book_replay",
                "fill_replay_price": None,
                "fill_replay_notional": None,
                "simulated_fill_price": 0.45,
                "simulated_fill_notional": 100.0,
            }
        ],
    )

    row = artifact["candidates"][0]
    assert row["paper_review_candidate"] is False
    assert "fill_replay_missing" in row["blockers"]


def test_alpha_map_does_not_accept_bare_manipulation_status_without_proof() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=113,
        candidates=[
            _complete_candidate("bare-manipulation", edge_bps=450.0, depth_notional=500.0)
            | {
                "manipulation_risk_status": "low",
                "manipulation_risk_source": "placeholder-source",
                "wash_trading_check_passed": True,
                "thin_book_check_passed": True,
            }
        ],
    )

    row = artifact["candidates"][0]
    assert row["positive_edge_candidate"] is True
    assert row["paper_review_candidate"] is False
    assert "missing_manipulation_risk_term" in row["blockers"]
    assert artifact["edge_proof_state"]["required_proof_terms"] == ["manipulation_risk"]


def _complete_candidate(candidate_key: str, *, edge_bps: float, depth_notional: float, family: str = "model_edge_after_costs") -> dict[str, object]:
    return {
        "candidate_key": candidate_key,
        "family": family,
        "venue": "hyperliquid",
        "market_id": f"m-{candidate_key}",
        "outcome_id": f"o-{candidate_key}",
        "best_bid": 0.42,
        "best_ask": 0.45,
        "depth_notional": depth_notional,
        "public_source_provenance": "coinbase|deribit|system_clock",
        "expected_edge_after_costs_bps": edge_bps,
        "quote_freshness_ready": True,
        "fill_replay_ready": True,
        "fill_replay_source": "historical_order_book_replay",
        "fill_replay_price": 0.45,
        "fill_replay_notional": 100.0,
        "resolution_risk_status": "clear",
        "manipulation_risk_status": "low",
        "manipulation_risk_source": "order_book_self_trade_screen_v1",
        "wash_trading_check_passed": True,
        "thin_book_check_passed": True,
        "mnpi_or_sensitive_source_risk": False,
    }


def test_alpha_map_ranks_top_three_paper_only_shortlist_by_alpha_score() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=104,
        candidates=[
            _complete_candidate("low", edge_bps=120.0, depth_notional=50.0),
            _complete_candidate("top", edge_bps=900.0, depth_notional=500.0, family="constraint_violation"),
            _complete_candidate("mid", edge_bps=450.0, depth_notional=250.0),
            _complete_candidate("fourth", edge_bps=300.0, depth_notional=100.0),
        ],
    )

    shortlist = artifact["paper_review_shortlist"]
    assert shortlist["ready"] is True
    assert shortlist["candidate_limit"] == 3
    assert shortlist["candidate_count"] == 3
    assert [row["candidate_key"] for row in shortlist["candidates"]] == ["top", "mid", "fourth"]
    assert all(row["paper_execution_authorized"] is False for row in shortlist["candidates"])
    assert all(row["live_execution_authorized"] is False for row in shortlist["candidates"])
    assert artifact["top_alpha_score"] == shortlist["candidates"][0]["alpha_score"]


def test_alpha_map_blocks_zero_or_negative_edge_from_paper_review_shortlist() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=108,
        candidates=[
            _complete_candidate("zero-edge", edge_bps=0.0, depth_notional=500.0),
            _complete_candidate("negative-edge", edge_bps=-10.0, depth_notional=500.0),
        ],
    )

    assert artifact["positive_edge_candidate_count"] == 0
    assert artifact["paper_review_candidate_count"] == 0
    assert artifact["paper_review_shortlist"]["candidates"] == []
    assert artifact["edge_proof_state"]["status"] == "no_positive_edge_candidates_materialized"
    assert artifact["edge_proof_state"]["positive_edge_blocker_counts"] == {}
    assert artifact["edge_proof_state"]["required_proof_terms"] == ["positive_after_cost_edge"]
    assert artifact["edge_proof_state"]["required_next_action"] == "expand_or_falsify_next_prediction_market_alpha_family_offline"
    assert artifact["blocker_counts"]["non_positive_edge"] == 2
    assert all(row["positive_edge_candidate"] is False for row in artifact["candidates"])
    assert all(row["paper_review_candidate"] is False for row in artifact["candidates"])


def test_alpha_map_reports_remaining_proof_terms_for_mixed_ready_and_blocked_positive_edges() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=109,
        candidates=[
            _complete_candidate("ready-edge", edge_bps=500.0, depth_notional=500.0),
            _complete_candidate("blocked-edge", edge_bps=400.0, depth_notional=500.0) | {"fill_replay_ready": False},
        ],
    )

    assert artifact["positive_edge_candidate_count"] == 2
    assert artifact["paper_review_candidate_count"] == 1
    assert artifact["edge_proof_state"]["status"] == "positive_edge_candidates_need_risk_fill_proof"
    assert artifact["edge_proof_state"]["positive_edge_blocker_counts"] == {"fill_replay_missing": 1}
    assert artifact["edge_proof_state"]["required_proof_terms"] == ["fill_replay"]
    assert artifact["edge_proof_state"]["proof_frontier_candidates"] == [
        {
            "candidate_key": "blocked-edge",
            "family": "model_edge_after_costs",
            "venue": "hyperliquid",
            "market_id": "m-blocked-edge",
            "outcome_id": "o-blocked-edge",
            "alpha_score": artifact["candidates"][1]["alpha_score"],
            "expected_edge_after_costs_bps": 400.0,
            "blockers": ["fill_replay_missing"],
            "required_proof_terms": ["fill_replay"],
            "primary_next_proof_term": "fill_replay",
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    ]
    assert artifact["edge_proof_state"]["required_next_action"] == "prove_constraint_graph_edge_with_resolution_risk_freshness_fill_replay_offline"
    assert artifact["paper_review_shortlist"]["candidate_count"] == 1
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False


def test_alpha_map_blocks_unrecognized_manipulation_risk_status() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=106,
        candidates=[_complete_candidate("bad-risk", edge_bps=500.0, depth_notional=500.0) | {"manipulation_risk_status": "medium"}],
    )

    row = artifact["candidates"][0]
    assert row["paper_review_candidate"] is False
    assert row["primary_blocker"] == "missing_manipulation_risk_term"
    assert artifact["paper_review_shortlist"]["candidates"] == []


def test_alpha_map_blocks_missing_risk_terms_and_reports_no_edge_state() -> None:
    artifact = build_prediction_market_alpha_map_artifact(
        cycle_id=105,
        candidates=[
            {
                "candidate_key": "missing-risk",
                "family": "model_edge_after_costs",
                "venue": "hyperliquid",
                "market_id": "m-risk",
                "outcome_id": "o-risk",
                "best_bid": 0.42,
                "best_ask": 0.45,
                "depth_notional": 50.0,
                "public_source_provenance": "coinbase|deribit|system_clock",
                "expected_edge_after_costs_bps": 350.0,
                "quote_freshness_ready": True,
                "fill_replay_ready": True,
                "fill_replay_source": "historical_order_book_replay",
                "fill_replay_price": 0.45,
                "fill_replay_notional": 100.0,
                "resolution_risk_status": "clear",
            }
        ],
        no_edge_rows=[{"reason": "true_no_model_edge_after_costs"}],
    )

    row = artifact["candidates"][0]
    assert row["paper_review_candidate"] is False
    assert row["primary_blocker"] == "missing_manipulation_risk_term"
    assert artifact["paper_review_shortlist"] == {
        "ready": False,
        "candidate_limit": 3,
        "candidate_count": 0,
        "candidates": [],
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }
    assert artifact["falsified_no_edge_state"] == {
        "no_edge_count": 1,
        "no_edge_reason_counts": {"true_no_model_edge_after_costs": 1},
    }
