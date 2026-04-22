from src.signals.features import MarketFeature
from src.strategies.structural_monitor import generate_structural_monitor_rows


def test_generate_structural_monitor_rows_emits_monitor_only_rows_for_claim_graph_relations() -> None:
    rows = generate_structural_monitor_rows(
        [
            MarketFeature(
                market_id="m-a",
                token_id="tok-a",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-b",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.51,
                spread_bps=18.0,
                volume=5000.0,
                liquidity_score=0.71,
            ),
            MarketFeature(
                market_id="m-b",
                token_id="tok-b",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-a",),
                claim_graph_relation_types=("exact_equivalent",),
                reference_price=0.49,
                spread_bps=16.0,
                volume=4700.0,
                liquidity_score=0.69,
            ),
            MarketFeature(
                market_id="m-c",
                token_id="tok-c",
                claim_cluster_id="semantic-subject:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-d",),
                claim_graph_relation_types=("near_equivalent",),
                reference_price=0.52,
                spread_bps=20.0,
                volume=5200.0,
                liquidity_score=0.66,
            ),
            MarketFeature(
                market_id="m-d",
                token_id="tok-d",
                claim_cluster_id="semantic-subject:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids=("m-c",),
                claim_graph_relation_types=("near_equivalent",),
                reference_price=0.48,
                spread_bps=21.0,
                volume=4800.0,
                liquidity_score=0.64,
            ),
        ]
    )

    by_id = {row["id"]: row for row in rows}

    exact_row = by_id["structural_exact_equivalent_monitor:m-a"]
    near_row = by_id["structural_near_equivalent_monitor:m-c"]

    assert exact_row["monitor_only"] is True
    assert exact_row["trade_side"] == ""
    assert exact_row["claim_relation_type"] == "exact_equivalent"
    assert exact_row["claim_relation_peer_count"] == 1
    assert exact_row["claim_relation_peer_market_ids"] == ["m-b"]
    assert 0.0 < exact_row["signal_strength"] < 1.0

    assert near_row["monitor_only"] is True
    assert near_row["claim_relation_type"] == "near_equivalent"
    assert near_row["claim_relation_peer_market_ids"] == ["m-d"]
