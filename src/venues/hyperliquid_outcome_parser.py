from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
import math

_REQUIRED_DESCRIPTION_FIELDS = ("class", "underlying", "expiry", "targetPrice", "period")


@dataclass(slots=True, frozen=True)
class HyperliquidOutcomeSpec:
    contract_class: str
    underlying: str
    expiry_ts_utc: int
    target_price: float
    period: str


def parse_hyperliquid_outcome_description(description: str) -> HyperliquidOutcomeSpec:
    """Parse the machine-readable HIP-4 outcome description.

    Hyperliquid outcome descriptions are expected to be pipe-separated key/value
    fields such as:
    ``class:priceBinary|underlying:HYPE|expiry:20260310-1100|targetPrice:34.5|period:3m``.

    The parser is intentionally strict: missing or ambiguous core fields raise
    ``ValueError`` so callers do not silently promote semantically incomplete
    cross-venue matches.
    """

    fields: dict[str, str] = {}
    for raw_part in description.split("|"):
        part = raw_part.strip()
        if not part:
            continue
        if ":" not in part:
            raise ValueError(f"invalid Hyperliquid outcome field: {part}")
        key, value = part.split(":", 1)
        key = key.strip()
        value = value.strip()
        if not key or not value:
            raise ValueError(f"invalid Hyperliquid outcome field: {part}")
        if key in fields:
            raise ValueError(f"duplicate Hyperliquid outcome field: {key}")
        fields[key] = value

    missing = [key for key in _REQUIRED_DESCRIPTION_FIELDS if key not in fields]
    if missing:
        raise ValueError(f"missing required Hyperliquid outcome fields: {', '.join(missing)}")

    try:
        expiry = datetime.strptime(fields["expiry"], "%Y%m%d-%H%M").replace(tzinfo=UTC)
    except ValueError as exc:
        raise ValueError(f"invalid Hyperliquid outcome expiry: {fields['expiry']}") from exc

    try:
        target_price = float(fields["targetPrice"])
    except ValueError as exc:
        raise ValueError(
            f"invalid Hyperliquid outcome targetPrice: {fields['targetPrice']}"
        ) from exc
    if not math.isfinite(target_price) or target_price <= 0.0:
        raise ValueError(f"invalid Hyperliquid outcome targetPrice: {fields['targetPrice']}")

    return HyperliquidOutcomeSpec(
        contract_class=fields["class"],
        underlying=fields["underlying"],
        expiry_ts_utc=int(expiry.timestamp()),
        target_price=target_price,
        period=fields["period"],
    )
