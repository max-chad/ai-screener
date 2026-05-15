from src.signals.features import MarketFeature
from src.signals.hypothesis_engine import generate_hypotheses
from src.signals.scenario_parser import parse_market_features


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


def test_generate_hypotheses_uses_token_scoped_ids_for_outcome_rows() -> None:
    out = generate_hypotheses(
        [
            MarketFeature(
                market_id="m-token-scope",
                token_id="tok-yes",
                outcome="Yes",
                outcome_index=0,
                outcome_side="yes",
                spread_bps=12,
                dislocation_bps=100,
                liquidity_score=0.7,
            ),
            MarketFeature(
                market_id="m-token-scope",
                token_id="tok-no",
                outcome="No",
                outcome_index=1,
                outcome_side="no",
                spread_bps=12,
                dislocation_bps=-100,
                liquidity_score=0.7,
            ),
        ]
    )

    spread_rows = [row for row in out if row["family"] == "spread_dislocation_mean_reversion"]
    assert len(spread_rows) == 2
    assert {row["token_id"] for row in spread_rows} == {"tok-yes", "tok-no"}
    assert len({row["id"] for row in spread_rows}) == 2
    assert {row["id"] for row in spread_rows} == {
        "spread-mr:m-token-scope:tok-yes",
        "spread-mr:m-token-scope:tok-no",
    }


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


def test_generate_hypotheses_propagates_rules_snapshot_metadata() -> None:
    out = generate_hypotheses(
        [
            MarketFeature(
                market_id="m-sem",
                oracle_lag_seconds=180,
                rules_hash="abc123",
                market_snapshot_ts="2026-04-22T08:10:00Z",
                rules_snapshot_ts="2026-04-22T08:11:00Z",
                source_type="official",
                clarification_seen=True,
                revised_data_sensitive=False,
                late_resolution_source_exposure=True,
            )
        ]
    )

    assert len(out) == 1
    row = out[0]
    assert row["rules_hash"] == "abc123"
    assert row["market_snapshot_ts"] == "2026-04-22T08:10:00Z"
    assert row["rules_snapshot_ts"] == "2026-04-22T08:11:00Z"
    assert row["source_type"] == "official"
    assert row["clarification_seen"] is True
    assert row["revised_data_sensitive"] is False
    assert row["late_resolution_source_exposure"] is True

def test_parity_hypothesis_requires_complete_executable_clob_books() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-gamma-false-parity",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.52", "0.52"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {"book": {"bids": [[0.51, 100]], "asks": [[0.53, 100]]}, "midpoint": 0.52, "spread": 0.02},
                    "tok-no": {"book": {"bids": [], "asks": [[0.50, 100]]}, "midpoint": 0.50, "spread": 0.0},
                },
            }
        ]
    )

    assert not [row for row in generate_hypotheses(features) if row["family"] == "outcome_parity_mispricing"]


def test_parity_hypothesis_uses_executable_clob_underround() -> None:
    features = parse_market_features(
        [
            {
                "market": {
                    "id": "m-clob-underround",
                    "outcomes": ["Yes", "No"],
                    "outcome_prices": ["0.50", "0.50"],
                    "clob_token_ids": ["tok-yes", "tok-no"],
                },
                "token_data": {
                    "tok-yes": {"book": {"bids": [[0.48, 100]], "asks": [[0.49, 100]]}, "midpoint": 0.485, "spread": 0.01},
                    "tok-no": {"book": {"bids": [[0.49, 100]], "asks": [[0.50, 100]]}, "midpoint": 0.495, "spread": 0.01},
                },
            }
        ]
    )

    parity_rows = [row for row in generate_hypotheses(features) if row["family"] == "outcome_parity_mispricing"]
    assert {row["id"] for row in parity_rows} == {
        "parity-gap:m-clob-underround:tok-yes",
        "parity-gap:m-clob-underround:tok-no",
    }
    assert {row["signal_strength"] for row in parity_rows} == {1.0}
    assert {row["outcome_parity_gap_bps"] for row in parity_rows} == {-100.0}
