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
