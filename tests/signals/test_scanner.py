from dataclasses import dataclass

from src.signals.scanner import InefficiencyScanner


@dataclass(slots=True)
class DummyIngestor:
    bundles: list[dict]

    def ingest(self, limit: int = 50) -> list[dict]:
        return self.bundles[:limit]


def test_scanner_builds_hypotheses_from_bundles() -> None:
    bundles = [
        {
            "market": {"id": "m-scan", "outcome_prices": ["0.53", "0.49"], "clob_token_ids": ["tok-scan"]},
            "midpoint": 0.5,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
            "cross_market_gap_bps": 120,
            "catalyst_lag_seconds": 15,
            "catalyst_price_move_bps": 25,
            "book": {
                "bids": [[0.50, 900], [0.49, 700]],
                "asks": [[0.51, 100], [0.52, 90]],
            },
            "trades": [
                {"side": "buy", "price": 0.48, "size": 60},
                {"side": "buy", "price": 0.50, "size": 40},
                {"side": "sell", "price": 0.51, "size": 5},
            ],
        }
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)

    families = {h["family"] for h in hypotheses}
    assert "oracle_lag_update_lag" in families
    assert "cross_market_coupling_divergence" in families
    assert "catalyst_to_price_lag_window" in families
    assert "orderbook_imbalance_reversion" in families
    assert "liquidity_vacuum_dislocation" in families or "spread_dislocation_mean_reversion" in families
    assert "momentum_exhaustion_reversal" in families
    assert "outcome_parity_mispricing" in families
    assert all(h["token_id"] == "tok-scan" for h in hypotheses)
    inferable = [h for h in hypotheses if h["family"] == "spread_dislocation_mean_reversion"]
    assert inferable
    assert inferable[0]["trade_side"] in {"buy", "sell"}
    assert inferable[0]["reference_price"] > 0
    assert inferable[0]["signal_strength"] > 0


def test_scanner_uses_token_data_fallback_path() -> None:
    bundles = [
        {
            "market": {"id": "m-token", "outcome_prices": ["0.55", "0.47"]},
            "midpoint": 0.0,
            "spread": 0.0,
            "book": {},
            "trades": [],
            "oracle_lag_seconds": 150,
            "cross_market_gap_bps": 95,
            "catalyst_lag_seconds": 20,
            "catalyst_price_move_bps": 20,
            "token_data": {
                "yes": {
                    "midpoint": 0.56,
                    "spread": 0.02,
                    "book": {"bids": [[0.56, 700]], "asks": [[0.57, 50]]},
                    "trades": [
                        {"side": "buy", "price": 0.54, "size": 50},
                        {"side": "buy", "price": 0.56, "size": 60},
                    ],
                }
            },
        }
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)

    families = {h["family"] for h in hypotheses}
    assert "oracle_lag_update_lag" in families
    assert "cross_market_coupling_divergence" in families
    assert "catalyst_to_price_lag_window" in families
    assert "orderbook_imbalance_reversion" in families
    assert all(h["token_id"] == "yes" for h in hypotheses)
    assert all("reference_price" in h for h in hypotheses)



def test_scanner_propagates_claim_graph_metadata_for_same_event_markets() -> None:
    bundles = [
        {
            "market": {
                "id": "m-fed-a",
                "question": "Will the Fed cut rates in June 2026?",
                "event_id": "e-fed",
                "event_slug": "fed-2026",
                "event_title": "Fed 2026",
                "outcome_prices": ["0.50", "0.50"],
                "clob_token_ids": ["tok-fed-a"],
            },
            "midpoint": 0.50,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
        },
        {
            "market": {
                "id": "m-fed-b",
                "question": "Will the Fed hold rates in June 2026?",
                "event_id": "e-fed",
                "event_slug": "fed-2026",
                "event_title": "Fed 2026",
                "outcome_prices": ["0.50", "0.50"],
                "clob_token_ids": ["tok-fed-b"],
            },
            "midpoint": 0.50,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
        },
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)
    rows = {row["market_id"]: row for row in hypotheses}

    assert rows["m-fed-a"]["claim_cluster_id"] == "event:e-fed"
    assert rows["m-fed-b"]["claim_cluster_id"] == "event:e-fed"
    assert rows["m-fed-a"]["claim_graph_peer_count"] == 1
    assert rows["m-fed-a"]["claim_graph_peer_market_ids"] == ["m-fed-b"]
    assert "event_cluster_multi_market" in rows["m-fed-a"]["claim_graph_flags"]
    assert rows["m-fed-a"]["claim_relation_count"] == 1
    assert rows["m-fed-a"]["claim_relation_peer_market_ids"] == ["m-fed-b"]
    assert rows["m-fed-a"]["claim_relation_types"] == ["complementary_action"]



def test_scanner_emits_structural_monitor_rows_for_typed_relations() -> None:
    bundles = [
        {
            "market": {
                "id": "m-fed-a",
                "question": "Will the Fed cut rates in June 2026?",
                "event_id": "e-fed",
                "event_slug": "fed-2026",
                "event_title": "Fed 2026",
                "outcome_prices": ["0.50", "0.50"],
                "clob_token_ids": ["tok-fed-a"],
            },
            "midpoint": 0.50,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
        },
        {
            "market": {
                "id": "m-fed-b",
                "question": "Will the Fed hold rates in June 2026?",
                "event_id": "e-fed",
                "event_slug": "fed-2026",
                "event_title": "Fed 2026",
                "outcome_prices": ["0.50", "0.50"],
                "clob_token_ids": ["tok-fed-b"],
            },
            "midpoint": 0.50,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
        },
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)
    structural_rows = [row for row in hypotheses if row["family"] == "structural_complementary_action_monitor"]

    assert len(structural_rows) == 2
    assert all(row["monitor_only"] is True for row in structural_rows)
    assert all(row["trade_side"] == "" for row in structural_rows)
    assert {row["market_id"] for row in structural_rows} == {"m-fed-a", "m-fed-b"}



def test_scanner_propagates_structural_gap_bps_for_dislocated_relations() -> None:
    bundles = [
        {
            "market": {
                "id": "m-fed-cut",
                "question": "Will the Fed cut rates in June 2026?",
                "event_id": "e-fed-overlap",
                "event_slug": "fed-overlap-2026",
                "event_title": "Fed Overlap 2026",
                "outcome_prices": ["0.62", "0.38"],
                "clob_token_ids": ["tok-fed-cut"],
            },
            "midpoint": 0.62,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
        },
        {
            "market": {
                "id": "m-fed-hold",
                "question": "Will the Fed hold rates in June 2026?",
                "event_id": "e-fed-overlap",
                "event_slug": "fed-overlap-2026",
                "event_title": "Fed Overlap 2026",
                "outcome_prices": ["0.55", "0.45"],
                "clob_token_ids": ["tok-fed-hold"],
            },
            "midpoint": 0.55,
            "spread": 0.01,
            "oracle_lag_seconds": 180,
        },
    ]

    scanner = InefficiencyScanner(ingestor=DummyIngestor(bundles=bundles))
    hypotheses = scanner.scan(limit=10)
    row = next(row for row in hypotheses if row["id"] == "structural_complementary_action_monitor:m-fed-cut")

    assert row["structural_gap_bps"] == 1700.0
    assert row["structural_gap_peer_market_ids"] == ["m-fed-hold"]
