from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from src.venues.hyperliquid_outcome_parser import HyperliquidOutcomeSpec

SCHEMA = "hyperliquid_binary_price_probability_v1"
MODEL = "lognormal_binary_baseline_v1"
SECONDS_PER_YEAR = 365.0 * 24.0 * 60.0 * 60.0
_VALID_SIDES = {"above", "below"}


def build_hyperliquid_binary_price_probability(
    spec: HyperliquidOutcomeSpec | Mapping[str, Any],
    *,
    spot_price: object,
    annualized_volatility: object,
    now_ts_utc: object,
    side: str = "above",
    drift: object = 0.0,
    spot_price_source: object = "explicit_input",
    annualized_volatility_source: object = "explicit_input",
    now_ts_utc_source: object = "explicit_input",
    drift_source: object = "default_zero_drift",
) -> dict[str, object]:
    """Build an advisory-only lognormal probability diagnostic for HIP-4 price binaries.

    This is a research/reporting baseline only. It converts explicit market data
    inputs (spot, annualized volatility, expiry, target) into a lognormal
    exceedance probability; it does not read candidate confidence/score fields,
    generate signals, or participate in runtime policy.
    """

    contract_class = _text(_get(spec, "contract_class"))
    target_price = _positive_float(_get(spec, "target_price"))
    expiry_ts = _finite_float(_get(spec, "expiry_ts_utc"))
    spot = _positive_float(spot_price)
    volatility = _positive_float(annualized_volatility)
    now_ts = _finite_float(now_ts_utc)
    drift_value = _finite_float(drift)
    normalized_side = str(side or "").strip().lower()
    provenance = {
        "spot_price_source": _text(spot_price_source),
        "annualized_volatility_source": _text(annualized_volatility_source),
        "now_ts_utc_source": _text(now_ts_utc_source),
        "drift_source": _text(drift_source),
    }

    unavailable_reasons: list[str] = []
    if contract_class != "priceBinary" or normalized_side not in _VALID_SIDES or target_price is None:
        unavailable_reasons.append("invalid_contract_class_or_side")
    if spot is None:
        unavailable_reasons.append("invalid_spot_price")
    elif not provenance["spot_price_source"]:
        unavailable_reasons.append("missing_spot_price_source")
    if volatility is None:
        unavailable_reasons.append("invalid_annualized_volatility")
    elif not provenance["annualized_volatility_source"]:
        unavailable_reasons.append("missing_annualized_volatility_source")
    if drift_value is None:
        unavailable_reasons.append("invalid_drift")
    elif not provenance["drift_source"]:
        unavailable_reasons.append("missing_drift_source")

    time_to_expiry_seconds: int | None = None
    time_to_expiry_years: float | None = None
    if expiry_ts is None or now_ts is None:
        unavailable_reasons.append("invalid_time_inputs")
    elif not provenance["now_ts_utc_source"]:
        unavailable_reasons.append("missing_now_ts_utc_source")
    else:
        seconds = expiry_ts - now_ts
        if seconds <= 0:
            unavailable_reasons.append("expired_or_zero_time_to_expiry")
        else:
            time_to_expiry_seconds = int(round(seconds))
            time_to_expiry_years = seconds / SECONDS_PER_YEAR

    forecast_probability: float | None = None
    if not unavailable_reasons:
        assert spot is not None
        assert target_price is not None
        assert volatility is not None
        assert drift_value is not None
        assert time_to_expiry_years is not None
        above_probability = _lognormal_above_probability(
            spot=spot,
            target=target_price,
            annualized_volatility=volatility,
            time_years=time_to_expiry_years,
            drift=drift_value,
        )
        forecast_probability = above_probability if normalized_side == "above" else 1.0 - above_probability
        forecast_probability = _round_probability(forecast_probability)

    available = forecast_probability is not None
    return {
        "schema": SCHEMA,
        "version": 1,
        "model": MODEL,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "status": "available" if available else "unavailable",
        "probability_available": available,
        "probability_provenance_ready": available,
        "probability_source": "lognormal_binary_baseline" if available else "missing",
        "forecast_probability": forecast_probability,
        "forecast_probability_not_for_runtime_policy": True,
        "probability": forecast_probability,
        "unavailable_reasons": unavailable_reasons,
        "input_provenance": provenance,
        "side": normalized_side,
        "contract_class": contract_class,
        "underlying": _text(_get(spec, "underlying")),
        "time_to_expiry_seconds": time_to_expiry_seconds,
        "price_model_inputs": {
            "spot_price": _round_price(spot),
            "target_price": _round_price(target_price),
            "annualized_volatility": _round_float(volatility),
            "drift": _round_float(drift_value),
            "time_to_expiry_years": time_to_expiry_years,
        },
    }


def _lognormal_above_probability(
    *,
    spot: float,
    target: float,
    annualized_volatility: float,
    time_years: float,
    drift: float,
) -> float:
    sigma_sqrt_t = annualized_volatility * math.sqrt(time_years)
    d2 = (math.log(spot / target) + (drift - 0.5 * annualized_volatility**2) * time_years) / sigma_sqrt_t
    return _normal_cdf(d2)


def _normal_cdf(value: float) -> float:
    return 0.5 * (1.0 + math.erf(value / math.sqrt(2.0)))


def _get(spec: HyperliquidOutcomeSpec | Mapping[str, Any], name: str) -> Any:
    if isinstance(spec, Mapping):
        return spec.get(name)
    return getattr(spec, name, None)


def _text(value: object) -> str:
    return str(value or "").strip()


def _finite_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _positive_float(value: object) -> float | None:
    number = _finite_float(value)
    if number is None or number <= 0.0:
        return None
    return number


def _round_probability(value: float) -> float:
    return round(min(1.0, max(0.0, value)), 8)


def _round_price(value: float | None) -> float | None:
    return round(value, 8) if value is not None else None


def _round_float(value: float | None) -> float | None:
    return round(value, 8) if value is not None else None
