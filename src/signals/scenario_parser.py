from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass
from typing import Any

from src.clients.polymarket_constraints import normalize_market_constraints
from src.semantics.rules_snapshot import build_rules_snapshot
from src.signals.features import MarketFeature


@dataclass(slots=True, frozen=True)
class ScenarioSnapshot:
    market_id: str
    token_id: str
    reference_price: float
    volume: float
    bid_depth_notional: float
    ask_depth_notional: float
    book_depth_notional: float
    bid_book_levels: tuple[tuple[float, float], ...]
    ask_book_levels: tuple[tuple[float, float], ...]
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
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed):
        return default
    return parsed


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _text_tuple(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, str):
        values = [raw]
    elif isinstance(raw, (list, tuple)):
        values = list(raw)
    else:
        return ()
    return tuple(str(value).strip() for value in values if str(value).strip())


def _float_tuple(raw: Any) -> tuple[float, ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    values: list[float] = []
    for item in raw:
        value = _to_float(item, math.nan)
        if math.isfinite(value):
            values.append(value)
    return tuple(values)


def _extract_token_entries(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    token_data = bundle.get("token_data")
    if not isinstance(token_data, dict):
        return []
    return [entry for entry in token_data.values() if isinstance(entry, dict)]


def _extract_midpoint(bundle: dict[str, Any]) -> float:
    midpoint = _to_float(bundle.get("midpoint"), 0.0)
    if midpoint > 0:
        return midpoint

    candidates: list[float] = []
    for entry in _extract_token_entries(bundle):
        entry_midpoint = _to_float(entry.get("midpoint"), 0.0)
        if entry_midpoint > 0:
            candidates.append(entry_midpoint)
            continue
        entry_price = _to_float(entry.get("price"), 0.0)
        if entry_price > 0:
            candidates.append(entry_price)

    if not candidates:
        return 0.0
    return sum(candidates) / len(candidates)


def _extract_spread(bundle: dict[str, Any]) -> float:
    spread = _to_float(bundle.get("spread"), 0.0)
    if spread > 0:
        return spread

    spreads = [_to_float(entry.get("spread"), 0.0) for entry in _extract_token_entries(bundle)]
    positive = [x for x in spreads if x > 0]
    if not positive:
        return 0.0
    return sum(positive) / len(positive)


def _extract_book(bundle: dict[str, Any]) -> dict[str, Any]:
    direct = bundle.get("book")
    if isinstance(direct, dict):
        bids = direct.get("bids", [])
        asks = direct.get("asks", [])
        bids_list = bids if isinstance(bids, list) else []
        asks_list = asks if isinstance(asks, list) else []
        if bids_list or asks_list:
            return {"bids": bids_list, "asks": asks_list}

    bids_agg: list[Any] = []
    asks_agg: list[Any] = []
    for entry in _extract_token_entries(bundle):
        book = entry.get("book")
        if not isinstance(book, dict):
            continue
        bids = book.get("bids")
        asks = book.get("asks")
        if isinstance(bids, list):
            bids_agg.extend(bids)
        if isinstance(asks, list):
            asks_agg.extend(asks)
    return {"bids": bids_agg, "asks": asks_agg}


def _extract_trades(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    direct = bundle.get("trades", [])
    if isinstance(direct, list) and any(isinstance(x, dict) for x in direct):
        return [x for x in direct if isinstance(x, dict)]

    trades: list[dict[str, Any]] = []
    for entry in _extract_token_entries(bundle):
        token_trades = entry.get("trades")
        if isinstance(token_trades, list):
            trades.extend(x for x in token_trades if isinstance(x, dict))
    return trades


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


def _normalize_book_levels(levels: Any, *, side: str, depth: int = 5) -> tuple[tuple[float, float], ...]:
    if not isinstance(levels, list):
        return ()
    normalized: list[tuple[float, float]] = []
    for level in levels:
        if isinstance(level, (list, tuple)) and len(level) >= 2:
            price = _to_float(level[0], 0.0)
            size = abs(_to_float(level[1], 0.0))
        elif isinstance(level, dict):
            price = _to_float(level.get("price", level.get("px", 0.0)), 0.0)
            size = abs(_to_float(level.get("size", level.get("sz", level.get("quantity", 0.0))), 0.0))
        else:
            continue
        if price <= 0.0 or size <= 0.0:
            continue
        normalized.append((price, size))
    reverse = side == "bid"
    normalized.sort(key=lambda item: item[0], reverse=reverse)
    return tuple(normalized[:depth])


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


def _extract_token_id(bundle: dict[str, Any], market: dict[str, Any]) -> str:
    def _normalize(raw: Any) -> str:
        token_id = str(raw).strip()
        if not token_id:
            return ""
        if token_id.lower() in {"none", "null", "nan"}:
            return ""
        return token_id

    def _unique_tokens(raw_values: list[Any]) -> list[str]:
        normalized = [_normalize(raw) for raw in raw_values]
        return [tok for tok in dict.fromkeys(normalized) if tok]

    explicit_token_id = _normalize(bundle.get("token_id", ""))

    raw_token_ids = market.get("clob_token_ids", market.get("clobTokenIds", []))
    clob_tokens = _unique_tokens(raw_token_ids) if isinstance(raw_token_ids, list) else []

    token_data = bundle.get("token_data")
    token_data_tokens = _unique_tokens(list(token_data.keys())) if isinstance(token_data, dict) else []

    source_tokens = clob_tokens if clob_tokens else token_data_tokens

    if explicit_token_id:
        if not source_tokens:
            return explicit_token_id
        if len(source_tokens) == 1:
            return explicit_token_id if explicit_token_id == source_tokens[0] else ""
        return explicit_token_id if explicit_token_id in source_tokens else ""

    if len(source_tokens) == 1:
        return source_tokens[0]

    return ""


def _extract_book_received_ts(bundle: dict[str, Any], token_id: str) -> str:
    for key in ("book_received_ts", "book_ts", "order_book_received_ts"):
        value = str(bundle.get(key, "") or "").strip()
        if value:
            return value

    token_data = bundle.get("token_data")
    if not isinstance(token_data, dict):
        return ""

    if token_id:
        entry = token_data.get(token_id)
        if isinstance(entry, dict):
            for key in ("book_received_ts", "book_ts", "order_book_received_ts"):
                value = str(entry.get(key, "") or "").strip()
                if value:
                    return value

    for entry in token_data.values():
        if not isinstance(entry, dict):
            continue
        for key in ("book_received_ts", "book_ts", "order_book_received_ts"):
            value = str(entry.get(key, "") or "").strip()
            if value:
                return value
    return ""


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
    token_id = _extract_token_id(bundle=bundle, market=market)

    midpoint = _extract_midpoint(bundle)
    volume = _to_float(market.get("volume", 0.0), 0.0)
    spread = _extract_spread(bundle)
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

    book = _extract_book(bundle)
    bid_book_levels = _normalize_book_levels(book.get("bids", []), side="bid", depth=5)
    ask_book_levels = _normalize_book_levels(book.get("asks", []), side="ask", depth=5)
    bids_depth = _sum_depth(list(bid_book_levels), depth=5)
    asks_depth = _sum_depth(list(ask_book_levels), depth=5)
    depth_total = bids_depth + asks_depth
    raw_imbalance = (bids_depth - asks_depth) / depth_total if depth_total > 0 else 0.0
    orderbook_imbalance_ratio = _clamp(raw_imbalance, -1.0, 1.0)
    liquidity_score = _clamp(depth_total / 1_000.0, 0.0, 1.0)

    trades = _extract_trades(bundle)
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
    raw_trade_pressure = (buy_notional - sell_notional) / flow_total if flow_total > 0 else 0.0
    trade_pressure_ratio = _clamp(raw_trade_pressure, -1.0, 1.0)
    if len(trade_prices) >= 2 and trade_prices[0] > 0:
        short_term_momentum_bps = (trade_prices[-1] - trade_prices[0]) / trade_prices[0] * 10_000
    else:
        short_term_momentum_bps = 0.0
    if not math.isfinite(short_term_momentum_bps):
        short_term_momentum_bps = 0.0

    return ScenarioSnapshot(
        market_id=market_id,
        token_id=token_id,
        reference_price=midpoint,
        volume=volume,
        bid_depth_notional=bids_depth,
        ask_depth_notional=asks_depth,
        book_depth_notional=depth_total,
        bid_book_levels=bid_book_levels,
        ask_book_levels=ask_book_levels,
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
        market = bundle.get("market") if isinstance(bundle.get("market"), dict) else {}
        question = str(market.get("question", "") or "").strip()
        rules_text = str(market.get("rules_text", "") or "").strip()
        resolution_source = str(market.get("resolution_source", "") or "").strip()
        end_date = str(market.get("end_date", "") or "").strip()
        market_info = bundle.get("market_info") if isinstance(bundle.get("market_info"), dict) else {}
        constraints = normalize_market_constraints(market_info, bundle.get("book", {}))
        market_snapshot_ts = str(bundle.get("snapshot_ts", "") or market.get("updated_at", "") or "").strip()
        book_received_ts = _extract_book_received_ts(bundle, snap.token_id)
        snapshot = build_rules_snapshot(
            question=question,
            rules_text=rules_text,
            resolution_source=resolution_source,
            end_date=end_date,
            snapshot_ts=market_snapshot_ts,
        )
        features.append(
            MarketFeature(
                market_id=snap.market_id,
                token_id=snap.token_id,
                market_slug=str(market.get("slug", "") or "").strip(),
                question=question,
                rules_text=rules_text,
                condition_id=str(market.get("condition_id", market.get("conditionId", "")) or "").strip(),
                outcomes=_text_tuple(market.get("outcomes", market.get("outcome_names", ()))),
                outcome_prices=_float_tuple(market.get("outcome_prices", market.get("outcomePrices", ()))),
                clob_token_ids=_text_tuple(market.get("clob_token_ids", market.get("clobTokenIds", ()))),
                resolution_source=resolution_source,
                end_date=end_date,
                event_id=str(market.get("event_id", "") or "").strip(),
                event_slug=str(market.get("event_slug", "") or "").strip(),
                event_title=str(market.get("event_title", "") or "").strip(),
                neg_risk=_to_bool(market.get("neg_risk", False)),
                neg_risk_augmented=_to_bool(market.get("neg_risk_augmented", False)),
                rules_hash=snapshot.rules_hash,
                market_snapshot_ts=market_snapshot_ts,
                book_received_ts=book_received_ts,
                book_ts=book_received_ts,
                rules_snapshot_ts=snapshot.rules_snapshot_ts,
                source_type=snapshot.source_type,
                clarification_seen=snapshot.clarification_seen,
                revised_data_sensitive=snapshot.revised_data_sensitive,
                late_resolution_source_exposure=snapshot.late_resolution_source_exposure,
                reference_price=snap.reference_price,
                volume=snap.volume,
                bid_depth_notional=snap.bid_depth_notional,
                ask_depth_notional=snap.ask_depth_notional,
                book_depth_notional=snap.book_depth_notional,
                bid_book_levels=snap.bid_book_levels,
                ask_book_levels=snap.ask_book_levels,
                minimum_tick_size=constraints["minimum_tick_size"],
                minimum_order_size=constraints["minimum_order_size"],
                seconds_delay=constraints["seconds_delay"],
                maker_base_fee=constraints["maker_base_fee"],
                taker_base_fee=constraints["taker_base_fee"],
                rewards_min_size=constraints["rewards_min_size"],
                rewards_max_spread=constraints["rewards_max_spread"],
                clear_book_on_start=constraints["clear_book_on_start"],
                market_tags=constraints["market_tags"],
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
