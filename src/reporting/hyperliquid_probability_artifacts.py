from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from src.forecast.hyperliquid_binary_price_model import build_hyperliquid_binary_price_probability
from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestReport, HyperliquidOutcomeRow

SCHEMA = "hyperliquid_probability_artifact_v1"


def build_hyperliquid_probability_artifact(
    report: HyperliquidOutcomeIngestReport | None,
    *,
    spot_price: object = None,
    annualized_volatility: object = None,
    now_ts_utc: object = None,
    drift: object = 0.0,
) -> dict[str, object]:
    """Build advisory-only Hyperliquid binary probability diagnostics.

    This consumes the already-collected observe report and explicit price-model
    inputs. It is intentionally reporting-only: no network, no scanner
    promotion, no runtime policy, no submit/cancel behavior.
    """

    rows = []
    unavailable_reason_counts: Counter[str] = Counter()
    available_count = 0

    for row in list(report.rows if report is not None else []):
        payload = _row_payload(
            row,
            spot_price=spot_price,
            annualized_volatility=annualized_volatility,
            now_ts_utc=now_ts_utc,
            drift=drift,
        )
        diagnostic = payload["probability_diagnostic"]
        if isinstance(diagnostic, Mapping) and diagnostic.get("status") == "available":
            available_count += 1
        elif isinstance(diagnostic, Mapping):
            for reason in diagnostic.get("unavailable_reasons", []):
                unavailable_reason_counts[str(reason)] += 1
        rows.append(payload)

    unavailable_count = len(rows) - available_count
    return {
        "schema": SCHEMA,
        "version": 1,
        "venue": "hyperliquid",
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "row_count": len(rows),
        "available_count": available_count,
        "unavailable_count": unavailable_count,
        "unavailable_reason_counts": dict(sorted(unavailable_reason_counts.items())),
        "rows": rows,
    }


def _row_payload(
    row: HyperliquidOutcomeRow,
    *,
    spot_price: object,
    annualized_volatility: object,
    now_ts_utc: object,
    drift: object,
) -> dict[str, object]:
    key = row.contract_key
    side = _probability_side(key.venue_token_id)
    diagnostic = build_hyperliquid_binary_price_probability(
        {
            "contract_class": key.contract_class,
            "underlying": key.underlying,
            "expiry_ts_utc": key.expiry_ts_utc,
            "target_price": key.target_price,
        },
        spot_price=spot_price,
        annualized_volatility=annualized_volatility,
        now_ts_utc=now_ts_utc,
        drift=drift,
        side=side,
    )
    return {
        "venue": key.venue,
        "venue_market_id": key.venue_market_id,
        "venue_token_id": key.venue_token_id,
        "asset_id": str(key.asset_id or ""),
        "normalized_event_id": key.normalized_event_id,
        "side": side,
        "underlying": key.underlying,
        "expiry_ts_utc": key.expiry_ts_utc,
        "target_price": key.target_price,
        "contract_class": key.contract_class,
        "executable_evidence": bool(row.executable_evidence),
        "block_reason": row.block_reason,
        "probability_diagnostic": diagnostic,
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def _probability_side(venue_token_id: str) -> str:
    token = str(venue_token_id or "").strip()
    if token.endswith("1"):
        return "below"
    return "above"
