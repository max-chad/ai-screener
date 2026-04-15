from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any

from src.signals.features import MarketFeature


@dataclass(slots=True, frozen=True)
class ScenarioSnapshot:
    market_id: str
    oracle_lag_seconds: float
    spread_bps: float
    dislocation_bps: float
    cross_market_gap_bps: float
    catalyst_lag_seconds: float
    catalyst_price_move_bps: float
    orderbook_imbalance_ratio: float
    liquidity_score: float
    trade_pressure_ratio: float
    short_term_momentum_bps: float
    outcome_parity_gap_bps: float


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _level_notional(level: Any) -> float:
    if isinstance(level, (list, tuple)) and len(level) >= 2:
        price, size = level[0], level[1]
        return abs(_to_float(price) * _to_float(size))
    if isinstance(level, dict):
        price = level.get("price", level.get("px", 0.0))
        size = level.get("size", level.get("sz", level.get("quantity", 0.0)))
        return abs(_to_float(price) * _to_float(size))
    return 0.0


def _sum_depth(levels: Any, depth: int = 5) -> float:
    if not isinstance(levels, list):
        return 0.0
    return sum(_level_notional(level) for level in levels[:depth])


def _extract_trade_side(trade: dict[str, Any]) -> str:
    raw = str(
        trade.get("side")
        or trade.get("takerSide")
        or trade.get("direction")
        or ""
    ).lower()
    if raw in {"buy", "bid", "long"}:
        return "buy"
    if raw in {"sell", "ask", "short"}:
        return "sell"
    return ""


def _extract_trade_price(trade: dict[str, Any]) -> float:
    return _to_float(trade.get("price", trade.get("px", trade.get("rate", 0.0))), 0.0)


def _extract_trade_size(trade: dict[str, Any]) -> float:
    return abs(_to_float(trade.get("size", trade.get("sz", trade.get("quantity", 0.0))), 0.0))


def _spread_to_bps(spread: float, reference_price: float) -> float:
    if reference_price <= 0:
        return 0.0
    return max(0.0, spread) / reference_price * 10_000


def _parse_timestamp(value: Any) -> dt.datetime | None:
    if isinstance(value, (int, float)):
        try:
            return dt.datetime.fromtimestamp(float(value), tz=dt.timezone.utc)
        except (OverflowError, ValueError):
            return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _extract_oracle_lag_seconds(bundle: dict[str, Any], market: dict[str, Any]) -> float:
    explicit = _to_float(
        bundle.get("oracle_lag_seconds", market.get("oracle_lag_seconds", 0.0)),
        0.0,
    )
    if explicit > 0:
        return explicit

    oracle_ts = _parse_timestamp(
        bundle.get("oracle_timestamp")
        or bundle.get("oracle_ts")
        or market.get("oracle_timestamp")
        or market.get("oracle_updated_at")
    )
    market_ts = _parse_timestamp(
        bundle.get("market_timestamp")
        or bundle.get("timestamp")
        or market.get("updated_at")
        or market.get("timestamp")
    )
    if oracle_ts and market_ts:
        return abs((market_ts - oracle_ts).total_seconds())
    return 0.0


def _extract_cross_market_gap_bps(bundle: dict[str, Any], midpoint: float) -> float:
    explicit = _to_float(bundle.get("cross_market_gap_bps"), 0.0)
    if explicit != 0:
        return explicit

    reference_midpoint = _to_float(
        bundle.get("reference_midpoint", bundle.get("peer_midpoint", bundle.get("related_midpoint", 0.0))),
        0.0,
    )
    if midpoint > 0 and reference_midpoint > 0:
        return (midpoint - reference_midpoint) / reference_midpoint * 10_000
    return 0.0


def _extract_catalyst_metrics(
    bundle: dict[str, Any], market: dict[str, Any], midpoint: float
) -> tuple[float, float]:
    catalyst = bundle.get("catalyst", {}) if isinstance(bundle.get("catalyst"), dict) else {}

    lag_seconds = _to_float(
        catalyst.get(
            "lag_seconds",
            bundle.get("catalyst_lag_seconds", market.get("catalyst_lag_seconds", 0.0)),
        ),
        0.0,
    )
    if lag_seconds <= 0:
        catalyst_ts = _parse_timestamp(
            catalyst.get("timestamp")
            or bundle.get("catalyst_timestamp")
            or market.get("catalyst_timestamp")
        )
        market_ts = _parse_timestamp(
            bundle.get("market_timestamp")
            or bundle.get("timestamp")
            or market.get("updated_at")
            or market.get("timestamp")
        )
        if catalyst_ts and market_ts:
            lag_seconds = abs((market_ts - catalyst_ts).total_seconds())

    move_bps = _to_float(
        catalyst.get(
            "price_move_bps",
            bundle.get("catalyst_price_move_bps", market.get("catalyst_price_move_bps", 0.0)),
        ),
        0.0,
    )
    if move_bps == 0:
        baseline = _to_float(
            catalyst.get(
                "baseline_price",
                bundle.get(
                    "catalyst_baseline_price",
                    bundle.get("price_before_catalyst", market.get("price_before_catalyst", 0.0)),
                ),
            ),
            0.0,
        )
        if baseline > 0 and midpoint > 0:
            move_bps = (midpoint - baseline) / baseline * 10_000

    return lag_seconds, move_bps


def parse_scenario_snapshot(bundle: dict[str, Any]) -> ScenarioSnapshot:
    market = bundle.get("market", {}) if isinstance(bundle.get("market"), dict) else {}
    market_id = str(market.get("id", ""))

    midpoint = _to_float(bundle.get("midpoint"), 0.0)
    spread = _to_float(bundle.get("spread"), 0.0)
    spread_bps = _spread_to_bps(spread=spread, reference_price=midpoint)
    oracle_lag_seconds = _extract_oracle_lag_seconds(bundle=bundle, market=market)
    cross_market_gap_bps = _extract_cross_market_gap_bps(bundle=bundle, midpoint=midpoint)
    catalyst_lag_seconds, catalyst_price_move_bps = _extract_catalyst_metrics(
        bundle=bundle,
        market=market,
        midpoint=midpoint,
    )

    outcome_prices = market.get("outcome_prices", [])
    first_outcome_price = _to_float(outcome_prices[0], 0.0) if isinstance(outcome_prices, list) and outcome_prices else 0.0
    dislocation_bps = ((midpoint - first_outcome_price) / first_outcome_price * 10_000) if first_outcome_price > 0 else 0.0

    parity_sum = sum(_to_float(p, 0.0) for p in outcome_prices) if isinstance(outcome_prices, list) else 0.0
    outcome_parity_gap_bps = (parity_sum - 1.0) * 10_000 if parity_sum > 0 else 0.0

    book = bundle.get("book", {}) if isinstance(bundle.get("book"), dict) else {}
    bids_depth = _sum_depth(book.get("bids", []), depth=5)
    asks_depth = _sum_depth(book.get("asks", []), depth=5)
    depth_total = bids_depth + asks_depth
    orderbook_imbalance_ratio = (bids_depth - asks_depth) / depth_total if depth_total > 0 else 0.0
    liquidity_score = min(1.0, depth_total / 1_000.0)

    trades = [x for x in bundle.get("trades", []) if isinstance(x, dict)]
    buy_notional = 0.0
    sell_notional = 0.0
    trade_prices: list[float] = []
    for t in trades:
        side = _extract_trade_side(t)
        price = _extract_trade_price(t)
        size = _extract_trade_size(t)
        notional = price * size
        if price > 0:
            trade_prices.append(price)
        if side == "buy":
            buy_notional += notional
        elif side == "sell":
            sell_notional += notional
    flow_total = buy_notional + sell_notional
    trade_pressure_ratio = (buy_notional - sell_notional) / flow_total if flow_total > 0 else 0.0
    if len(trade_prices) >= 2 and trade_prices[0] > 0:
        short_term_momentum_bps = (trade_prices[-1] - trade_prices[0]) / trade_prices[0] * 10_000
    else:
        short_term_momentum_bps = 0.0

    return ScenarioSnapshot(
        market_id=market_id,
        oracle_lag_seconds=oracle_lag_seconds,
        spread_bps=spread_bps,
        dislocation_bps=dislocation_bps,
        cross_market_gap_bps=cross_market_gap_bps,
        catalyst_lag_seconds=catalyst_lag_seconds,
        catalyst_price_move_bps=catalyst_price_move_bps,
        orderbook_imbalance_ratio=orderbook_imbalance_ratio,
        liquidity_score=liquidity_score,
        trade_pressure_ratio=trade_pressure_ratio,
        short_term_momentum_bps=short_term_momentum_bps,
        outcome_parity_gap_bps=outcome_parity_gap_bps,
    )


def parse_market_features(bundles: list[dict[str, Any]]) -> list[MarketFeature]:
    features: list[MarketFeature] = []
    for bundle in bundles:
        snap = parse_scenario_snapshot(bundle)
        if not snap.market_id:
            continue
        features.append(
            MarketFeature(
                market_id=snap.market_id,
                oracle_lag_seconds=snap.oracle_lag_seconds,
                spread_bps=snap.spread_bps,
                dislocation_bps=snap.dislocation_bps,
                cross_market_gap_bps=snap.cross_market_gap_bps,
                catalyst_lag_seconds=snap.catalyst_lag_seconds,
                catalyst_price_move_bps=snap.catalyst_price_move_bps,
                orderbook_imbalance_ratio=snap.orderbook_imbalance_ratio,
                liquidity_score=snap.liquidity_score,
                trade_pressure_ratio=snap.trade_pressure_ratio,
                short_term_momentum_bps=snap.short_term_momentum_bps,
                outcome_parity_gap_bps=snap.outcome_parity_gap_bps,
            )
        )
    return features
