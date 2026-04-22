from src.signals.features import MarketFeature
from src.signals.hypothesis_engine import generate_hypotheses


def test_generate_all_hypothesis_families() -> None:
    features = [MarketFeature(market_id="m1", oracle_lag_seconds=120, dislocation_bps=90, spread_bps=6, cross_market_gap_bps=100, catalyst_lag_seconds=10, catalyst_price_move_bps=20)]
    out = generate_hypotheses(features)
    families = {x["family"] for x in out}
    assert families == {
        "oracle_lag_update_lag",
        "spread_dislocation_mean_reversion",
        "cross_market_coupling_divergence",
        "catalyst_to_price_lag_window",
    }


def test_boundaries() -> None:
    out = generate_hypotheses([MarketFeature(market_id="m1", oracle_lag_seconds=119, dislocation_bps=79, spread_bps=5, catalyst_lag_seconds=4, catalyst_price_move_bps=20)])
    assert out == []


def test_generate_extended_market_microstructure_families() -> None:
    out = generate_hypotheses([
        MarketFeature(
            market_id="m2",
            spread_bps=12,
            dislocation_bps=95,
            orderbook_imbalance_ratio=0.82,
            liquidity_score=0.2,
            trade_pressure_ratio=0.75,
            short_term_momentum_bps=55,
            outcome_parity_gap_bps=45,
        )
    ])
    families = {x["family"] for x in out}
    assert {
        "orderbook_imbalance_reversion",
        "liquidity_vacuum_dislocation",
        "momentum_exhaustion_reversal",
        "outcome_parity_mispricing",
    }.issubset(families)


def test_liquidity_bucket_scales_thresholds_to_reduce_thin_book_false_positives() -> None:
    out = generate_hypotheses([
        MarketFeature(
            market_id="thin",
            spread_bps=5,
            dislocation_bps=80,
            liquidity_score=0.1,
            orderbook_imbalance_ratio=0.6,
            trade_pressure_ratio=0.6,
            short_term_momentum_bps=40,
        ),
        MarketFeature(
            market_id="deep",
            spread_bps=5,
            dislocation_bps=80,
            liquidity_score=0.8,
            orderbook_imbalance_ratio=0.6,
            trade_pressure_ratio=0.6,
            short_term_momentum_bps=40,
        ),
    ])

    families_by_market: dict[str, set[str]] = {}
    for row in out:
        families_by_market.setdefault(row["market_id"], set()).add(row["family"])

    assert "spread_dislocation_mean_reversion" in families_by_market["deep"]
    assert "orderbook_imbalance_reversion" in families_by_market["deep"]
    assert "momentum_exhaustion_reversal" in families_by_market["deep"]

    assert "spread_dislocation_mean_reversion" not in families_by_market.get("thin", set())
    assert "orderbook_imbalance_reversion" not in families_by_market.get("thin", set())
    assert "momentum_exhaustion_reversal" not in families_by_market.get("thin", set())


def test_generate_hypotheses_propagates_token_id() -> None:
    out = generate_hypotheses([MarketFeature(market_id="m1", token_id="tok-1", oracle_lag_seconds=180)])
    assert len(out) == 1
    assert out[0]["token_id"] == "tok-1"


def test_generate_hypotheses_emits_direction_and_signal_strength_when_inferable() -> None:
    out = generate_hypotheses(
        [
            MarketFeature(
                market_id="m-dir",
                token_id="tok-dir",
                spread_bps=12,
                dislocation_bps=-120,
                reference_price=0.41,
                liquidity_score=0.6,
                volume=15000,
            )
        ]
    )

    assert len(out) == 1
    row = out[0]
    assert row["trade_side"] == "buy"
    assert row["reference_price"] == 0.41
    assert row["liquidity_score"] == 0.6
    assert row["volume"] == 15000
    assert 0.0 < row["signal_strength"] <= 1.0


def test_generate_hypotheses_propagates_semantic_risk_metadata() -> None:
    out = generate_hypotheses(
        [
            MarketFeature(
                market_id="m-risk",
                token_id="tok-risk",
                oracle_lag_seconds=180,
                semantic_risk_score=0.82,
                semantic_risk_level="blocked",
                semantic_risk_flags=("rules_missing", "resolution_source_missing"),
                semantic_risk_blocked=True,
            )
        ]
    )

    assert len(out) == 1
    row = out[0]
    assert row["semantic_risk_score"] == 0.82
    assert row["semantic_risk_level"] == "blocked"
    assert row["semantic_risk_flags"] == ["rules_missing", "resolution_source_missing"]
    assert row["semantic_risk_blocked"] is True



def test_generate_hypotheses_propagates_claim_graph_metadata() -> None:
    out = generate_hypotheses(
        [
            MarketFeature(
                market_id="m-graph",
                token_id="tok-graph",
                oracle_lag_seconds=180,
                claim_cluster_id="event:e-fed",
                claim_graph_peer_count=2,
                claim_graph_peer_market_ids=("m-peer-a", "m-peer-b"),
                claim_graph_flags=("event_cluster_multi_market", "event_cluster_neg_risk"),
            )
        ]
    )

    assert len(out) == 1
    row = out[0]
    assert row["claim_cluster_id"] == "event:e-fed"
    assert row["claim_graph_peer_count"] == 2
    assert row["claim_graph_peer_market_ids"] == ["m-peer-a", "m-peer-b"]
    assert row["claim_graph_flags"] == ["event_cluster_multi_market", "event_cluster_neg_risk"]



def test_generate_hypotheses_propagates_claim_relation_metadata() -> None:
    out = generate_hypotheses(
        [
            MarketFeature(
                market_id="m-rel",
                token_id="tok-rel",
                oracle_lag_seconds=180,
                claim_relation_count=2,
                claim_relation_peer_market_ids=("m-peer-a", "m-peer-b"),
                claim_relation_types=("comparator_split", "threshold_ladder"),
            )
        ]
    )

    assert len(out) == 1
    row = out[0]
    assert row["claim_relation_count"] == 2
    assert row["claim_relation_peer_market_ids"] == ["m-peer-a", "m-peer-b"]
    assert row["claim_relation_types"] == ["comparator_split", "threshold_ladder"]
