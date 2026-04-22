import pytest

from src.signals.features import MarketFeature
from src.strategies.structural_monitor import annotate_structural_relations, generate_structural_monitor_rows


def test_generate_structural_monitor_rows_uses_book_vwap_for_pair_telemetry() -> None:
    rows = generate_structural_monitor_rows(
        [
            MarketFeature(
                market_id="m-rich",
                token_id="tok-rich",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-cheap",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.63,
                spread_bps=12.0,
                volume=8000.0,
                liquidity_score=0.85,
                bid_book_levels=((0.62, 20.0), (0.61, 30.0)),
            ),
            MarketFeature(
                market_id="m-cheap",
                token_id="tok-cheap",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-rich",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.54,
                spread_bps=9.0,
                volume=8200.0,
                liquidity_score=0.82,
                ask_book_levels=((0.55, 20.0), (0.56, 20.0)),
            ),
        ]
    )
    by_id = {row["id"]: row for row in rows}
    rich_row = by_id["structural_exact_equivalent_monitor:m-rich"]

    assert rich_row["structural_pair_displayed_edge_bps"] == pytest.approx(900.0, abs=0.001)
    assert rich_row["structural_pair_effective_spread_bps"] == pytest.approx(343.915, abs=0.001)
    assert rich_row["structural_pair_slippage_reserve_bps"] == pytest.approx(143.421, abs=0.001)
    assert rich_row["structural_pair_executable_notional"] == pytest.approx(20.0, abs=0.001)
    assert rich_row["structural_pair_unfilled_notional"] == pytest.approx(0.0, abs=0.001)
    assert rich_row["structural_pair_fill_ratio"] == pytest.approx(1.0, abs=0.001)
    assert rich_row["structural_pair_partial_fill_status"] == "full"
    assert rich_row["structural_pair_capacity_bottleneck_market_ids"] == []
    assert rich_row["structural_pair_recommended_notional"] == pytest.approx(18.87, abs=0.001)
    assert rich_row["structural_pair_recommended_edge_bps"] > rich_row["structural_pair_executable_edge_bps"]
    assert rich_row["structural_pair_executable_edge_bps"] == pytest.approx(400.664, abs=0.01)
    assert rich_row["structural_pair_viability_status"] == "thin"
    assert "depth_capacity_thin" in rich_row["structural_pair_viability_reasons"]
    assert rich_row["structural_leg_fill_assumptions"][0]["levels_consumed"] == 2
    assert rich_row["structural_leg_fill_assumptions"][0]["filled_notional"] == pytest.approx(20.0, abs=0.001)
    assert rich_row["structural_leg_fill_assumptions"][1]["levels_consumed"] == 2
    assert rich_row["structural_leg_fill_assumptions"][1]["filled_notional"] == pytest.approx(20.0, abs=0.001)


def test_generate_structural_monitor_rows_marks_clipped_partial_fill_for_complementary_bundle() -> None:
    rows = generate_structural_monitor_rows(
        annotate_structural_relations(
            [
                MarketFeature(
                    market_id="m-cut",
                    token_id="tok-cut",
                    claim_cluster_id="event:e-fed",
                    question="Will the Fed cut rates in June 2026?",
                    reference_price=0.62,
                    spread_bps=11.0,
                    volume=9000.0,
                    liquidity_score=0.76,
                    bid_book_levels=((0.61, 10.0), (0.60, 5.0)),
                ),
                MarketFeature(
                    market_id="m-hold",
                    token_id="tok-hold",
                    claim_cluster_id="event:e-fed",
                    question="Will the Fed hold rates in June 2026?",
                    reference_price=0.46,
                    spread_bps=10.0,
                    volume=9100.0,
                    liquidity_score=0.78,
                    bid_book_levels=((0.45, 40.0), (0.44, 40.0)),
                ),
            ]
        )
    )
    by_id = {row["id"]: row for row in rows}
    cut_row = by_id["structural_complementary_action_monitor:m-cut"]

    assert cut_row["structural_pair_partial_fill_status"] == "clipped"
    assert cut_row["structural_pair_executable_notional"] == pytest.approx(9.1, abs=0.001)
    assert cut_row["structural_pair_unfilled_notional"] == pytest.approx(13.4, abs=0.001)
    assert cut_row["structural_pair_fill_ratio"] == pytest.approx(0.404, abs=0.001)
    assert cut_row["structural_pair_capacity_bottleneck_market_ids"] == ["m-cut"]
    assert cut_row["structural_pair_recommended_notional"] == pytest.approx(9.1, abs=0.001)
    assert cut_row["structural_pair_recommended_edge_bps"] == pytest.approx(355.561, abs=0.01)
    assert cut_row["structural_pair_depth_asymmetry_ratio"] == pytest.approx(3.912088, abs=0.000001)
    assert cut_row["structural_pair_resize_driver"] == "hard_clip_to_bottleneck"
    assert cut_row["structural_pair_resize_driver_market_ids"] == ["m-cut"]
    assert "pair_partial_fill_clipped" in cut_row["structural_pair_viability_reasons"]
    assert "bundle_depth_asymmetry_thin" in cut_row["structural_pair_viability_reasons"]


def test_generate_structural_monitor_rows_marks_asymmetric_bundle_resize_buffer() -> None:
    rows = generate_structural_monitor_rows(
        annotate_structural_relations(
            [
                MarketFeature(
                    market_id="m-cut",
                    token_id="tok-cut",
                    claim_cluster_id="event:e-fed",
                    question="Will the Fed cut rates in June 2026?",
                    reference_price=0.62,
                    spread_bps=8.0,
                    volume=8000.0,
                    liquidity_score=0.9,
                    bid_depth_notional=22.0,
                ),
                MarketFeature(
                    market_id="m-hold",
                    token_id="tok-hold",
                    claim_cluster_id="event:e-fed",
                    question="Will the Fed hold rates in June 2026?",
                    reference_price=0.46,
                    spread_bps=8.0,
                    volume=8000.0,
                    liquidity_score=0.9,
                    bid_depth_notional=80.0,
                ),
            ]
        )
    )
    by_id = {row["id"]: row for row in rows}
    cut_row = by_id["structural_complementary_action_monitor:m-cut"]

    assert cut_row["structural_pair_partial_fill_status"] == "full"
    assert cut_row["structural_pair_depth_asymmetry_ratio"] == pytest.approx(3.636364, abs=0.000001)
    assert cut_row["structural_pair_recommended_notional"] == pytest.approx(15.895, abs=0.001)
    assert cut_row["structural_pair_resize_driver"] == "asymmetric_bundle_buffer"
    assert cut_row["structural_pair_resize_driver_market_ids"] == ["m-cut"]
    assert "pair_resized_for_asymmetry" in cut_row["structural_pair_viability_reasons"]


def test_generate_structural_monitor_rows_reranks_candidates_by_recommended_notional() -> None:
    rows = generate_structural_monitor_rows(
        [
            MarketFeature(
                market_id="m-rich-thin",
                token_id="tok-rich-thin",
                claim_cluster_id="semantic:claim-thin",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-cheap-thin",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.70,
                spread_bps=8.0,
                volume=9000.0,
                liquidity_score=0.85,
                bid_book_levels=((0.69, 20.0), (0.68, 20.0)),
            ),
            MarketFeature(
                market_id="m-cheap-thin",
                token_id="tok-cheap-thin",
                claim_cluster_id="semantic:claim-thin",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-rich-thin",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.55,
                spread_bps=8.0,
                volume=9000.0,
                liquidity_score=0.85,
                ask_book_levels=((0.56, 5.0), (0.57, 4.0)),
            ),
            MarketFeature(
                market_id="m-rich-solid",
                token_id="tok-rich-solid",
                claim_cluster_id="semantic:claim-solid",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-cheap-solid",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.63,
                spread_bps=8.0,
                volume=9000.0,
                liquidity_score=0.9,
                bid_book_levels=((0.62, 40.0), (0.61, 40.0)),
            ),
            MarketFeature(
                market_id="m-cheap-solid",
                token_id="tok-cheap-solid",
                claim_cluster_id="semantic:claim-solid",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-rich-solid",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.54,
                spread_bps=8.0,
                volume=9000.0,
                liquidity_score=0.9,
                ask_book_levels=((0.55, 40.0), (0.56, 40.0)),
            ),
        ]
    )
    by_id = {row["id"]: row for row in rows}
    thin_row = by_id["structural_exact_equivalent_monitor:m-rich-thin"]
    solid_row = by_id["structural_exact_equivalent_monitor:m-rich-solid"]

    assert thin_row["structural_net_edge_bps"] > solid_row["structural_net_edge_bps"]
    assert thin_row["structural_pair_recommended_notional"] < solid_row["structural_pair_recommended_notional"]
    assert thin_row["structural_opportunity_score"] < solid_row["structural_opportunity_score"]
    assert solid_row["structural_opportunity_rank"] == 1
    assert thin_row["structural_opportunity_rank"] == 2
