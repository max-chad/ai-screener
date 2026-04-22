import pytest

from src.signals.features import MarketFeature
from src.strategies.structural_monitor import generate_structural_monitor_rows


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
    assert rich_row["structural_pair_executable_edge_bps"] == pytest.approx(400.664, abs=0.01)
    assert rich_row["structural_pair_viability_status"] == "thin"
    assert "depth_capacity_thin" in rich_row["structural_pair_viability_reasons"]
    assert rich_row["structural_leg_fill_assumptions"][0]["levels_consumed"] == 2
    assert rich_row["structural_leg_fill_assumptions"][0]["filled_notional"] == pytest.approx(20.0, abs=0.001)
    assert rich_row["structural_leg_fill_assumptions"][1]["levels_consumed"] == 2
    assert rich_row["structural_leg_fill_assumptions"][1]["filled_notional"] == pytest.approx(20.0, abs=0.001)
