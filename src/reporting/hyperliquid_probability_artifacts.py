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
    spot_price_source: object = "explicit_input",
    annualized_volatility_source: object = "explicit_input",
    now_ts_utc_source: object = "explicit_input",
    drift_source: object = "default_zero_drift",
) -> dict[str, object]:
    """Build advisory-only Hyperliquid binary probability diagnostics.

    This consumes the already-collected observe report and explicit price-model
    inputs. It is intentionally reporting-only: no network, no scanner
    promotion, no runtime policy, no submit/cancel behavior.
    """

    rows = []
    unavailable_reason_counts: Counter[str] = Counter()
    available_count = 0
    provenance_ready_count = 0
    probability_input_source_counts: Counter[str] = Counter()

    for row in list(report.rows if report is not None else []):
        payload = _row_payload(
            row,
            spot_price=spot_price,
            annualized_volatility=annualized_volatility,
            now_ts_utc=now_ts_utc,
            drift=drift,
            spot_price_source=spot_price_source,
            annualized_volatility_source=annualized_volatility_source,
            now_ts_utc_source=now_ts_utc_source,
            drift_source=drift_source,
        )
        diagnostic = payload["probability_diagnostic"]
        if isinstance(diagnostic, Mapping) and diagnostic.get("status") == "available":
            available_count += 1
            if diagnostic.get("probability_provenance_ready") is True:
                provenance_ready_count += 1
            for field, source in _input_provenance(diagnostic).items():
                if source and field != "drift_source":
                    probability_input_source_counts[f"{field}:{source}"] += 1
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
        "probability_provenance_ready_count": provenance_ready_count,
        "probability_input_source_counts": dict(sorted(probability_input_source_counts.items())),
        "runtime_policy_probability_bridge_enabled": False,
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
    spot_price_source: object,
    annualized_volatility_source: object,
    now_ts_utc_source: object,
    drift_source: object,
) -> dict[str, object]:
    key = row.contract_key
    side = _probability_side(key.venue_token_id)
    underlying_lookup = str(key.underlying or "").strip().upper()
    diagnostic = build_hyperliquid_binary_price_probability(
        {
            "contract_class": key.contract_class,
            "underlying": key.underlying,
            "expiry_ts_utc": key.expiry_ts_utc,
            "target_price": key.target_price,
        },
        spot_price=_resolve_underlying_value(spot_price, underlying_lookup),
        annualized_volatility=_resolve_underlying_value(annualized_volatility, underlying_lookup),
        now_ts_utc=now_ts_utc,
        drift=drift,
        spot_price_source=_resolve_underlying_value(spot_price_source, underlying_lookup),
        annualized_volatility_source=_resolve_underlying_value(annualized_volatility_source, underlying_lookup),
        now_ts_utc_source=_resolve_underlying_value(now_ts_utc_source, underlying_lookup),
        drift_source=_resolve_underlying_value(drift_source, underlying_lookup),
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
        "settlement_source": key.settlement_source,
        "best_bid": row.book.best_bid if row.book else None,
        "best_ask": row.book.best_ask if row.book else None,
        "depth_notional": row.book.depth_notional_1pct if row.book else 0.0,
        "price_source": "best_bid_ask_depth" if row.book else "missing_book",
        "executable_evidence": bool(row.executable_evidence),
        "block_reason": row.block_reason,
        "probability_diagnostic": diagnostic,
        "probability_provenance_ready": diagnostic.get("probability_provenance_ready") is True,
        "probability_input_provenance": _input_provenance(diagnostic),
        "forecast_probability_not_for_runtime_policy": diagnostic.get("forecast_probability_not_for_runtime_policy") is True,
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def _input_provenance(diagnostic: Mapping[str, object]) -> dict[str, str]:
    raw = diagnostic.get("input_provenance")
    if not isinstance(raw, Mapping):
        return {
            "spot_price_source": "",
            "annualized_volatility_source": "",
            "now_ts_utc_source": "",
            "drift_source": "",
        }
    return {
        "spot_price_source": str(raw.get("spot_price_source") or "").strip(),
        "annualized_volatility_source": str(raw.get("annualized_volatility_source") or "").strip(),
        "now_ts_utc_source": str(raw.get("now_ts_utc_source") or "").strip(),
        "drift_source": str(raw.get("drift_source") or "").strip(),
    }


def _resolve_underlying_value(value: object, underlying: str) -> object:
    if not isinstance(value, Mapping):
        return value
    for key in (underlying, underlying.upper(), underlying.lower()):
        if key in value:
            return value[key]
    return None


def _probability_side(venue_token_id: str) -> str:
    token = str(venue_token_id or "").strip()
    if token.endswith("1"):
        return "below"
    return "above"
