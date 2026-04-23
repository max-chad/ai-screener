from __future__ import annotations

from dataclasses import dataclass
import math
from types import MappingProxyType
from typing import Mapping

from src.storage import DecisionJournalEntry


@dataclass(slots=True, frozen=True)
class FeedbackStats:
    samples: int
    mean_markout_bps: float
    win_rate: float
    score: float


@dataclass(slots=True, frozen=True)
class FeedbackSummary:
    family: Mapping[str, FeedbackStats]
    market: Mapping[str, FeedbackStats]


@dataclass(slots=True, frozen=True)
class FeedbackFeatureSnapshot:
    family_score: float = 0.5
    family_mean_markout_bps: float = 0.0
    family_samples: int = 0
    market_score: float = 0.5
    market_mean_markout_bps: float = 0.0
    market_samples: int = 0


def _clamp01(value: float) -> float:
    return min(1.0, max(0.0, value))


def _markout_bps(entry_price: float, current_price: float, trade_side: str, fee_bps: float) -> float:
    if not math.isfinite(entry_price) or not math.isfinite(current_price):
        return 0.0
    if entry_price <= 0 or current_price <= 0:
        return 0.0
    if trade_side == "buy":
        gross = (current_price - entry_price) / entry_price * 10_000
    elif trade_side == "sell":
        gross = (entry_price - current_price) / entry_price * 10_000
    else:
        return 0.0
    return gross - fee_bps


def _build_current_price_map(current_scan_rows: list[dict[str, object]]) -> dict[tuple[str, str], float]:
    prices: dict[tuple[str, str], float] = {}
    for row in current_scan_rows:
        market_id = str(row.get("market_id", "")).strip()
        token_id = str(row.get("token_id", "")).strip()
        reference_price = row.get("reference_price", 0.0)
        try:
            price = float(reference_price)
        except (TypeError, ValueError):
            continue
        if market_id and math.isfinite(price) and price > 0:
            prices[(market_id, token_id)] = price
    return prices


def _summarize_group(markouts: list[float], *, min_samples: int) -> FeedbackStats:
    if not markouts:
        return FeedbackStats(samples=0, mean_markout_bps=0.0, win_rate=0.0, score=0.5)
    samples = len(markouts)
    mean_markout_bps = sum(markouts) / samples
    win_rate = sum(1 for value in markouts if value > 0) / samples
    evidence_weight = min(1.0, samples / max(1, min_samples * 3))
    markout_component = _clamp01(0.5 + mean_markout_bps / 100.0)
    score = (1.0 - evidence_weight) * 0.5 + evidence_weight * (0.6 * markout_component + 0.4 * win_rate)
    return FeedbackStats(
        samples=samples,
        mean_markout_bps=mean_markout_bps,
        win_rate=win_rate,
        score=_clamp01(score),
    )


def summarize_feedback(
    entries: list[DecisionJournalEntry],
    current_scan_rows: list[dict[str, object]],
    *,
    min_samples: int = 3,
    fee_bps: float = 4.0,
) -> FeedbackSummary:
    effective_fee_bps = fee_bps if math.isfinite(fee_bps) and fee_bps >= 0 else 4.0
    current_prices = _build_current_price_map(current_scan_rows)
    family_markouts: dict[str, list[float]] = {}
    market_markouts: dict[str, list[float]] = {}
    for entry in entries:
        if entry.trade_side not in {"buy", "sell"}:
            continue
        if not math.isfinite(entry.reference_price) or entry.reference_price <= 0:
            continue
        key = (entry.market_id, entry.token_id)
        current_price = current_prices.get(key)
        if current_price is None and entry.market_id:
            fallback_key = next((row_key for row_key in current_prices if row_key[0] == entry.market_id), None)
            current_price = current_prices.get(fallback_key) if fallback_key is not None else None
        if current_price is None or not math.isfinite(current_price) or current_price <= 0:
            continue
        markout = _markout_bps(entry.reference_price, current_price, entry.trade_side, effective_fee_bps)
        if entry.family:
            family_markouts.setdefault(entry.family, []).append(markout)
        if entry.market_id:
            market_markouts.setdefault(entry.market_id, []).append(markout)

    family_summary = {name: _summarize_group(markouts, min_samples=min_samples) for name, markouts in family_markouts.items()}
    market_summary = {name: _summarize_group(markouts, min_samples=min_samples) for name, markouts in market_markouts.items()}
    return FeedbackSummary(
        family=MappingProxyType(dict(family_summary)),
        market=MappingProxyType(dict(market_summary)),
    )


def build_feedback_feature_snapshot(
    *,
    family: str,
    market_id: str,
    summary: FeedbackSummary | None,
) -> FeedbackFeatureSnapshot:
    if summary is None:
        return FeedbackFeatureSnapshot()
    family_stats = summary.family.get(family, FeedbackStats(samples=0, mean_markout_bps=0.0, win_rate=0.0, score=0.5))
    market_stats = summary.market.get(market_id, FeedbackStats(samples=0, mean_markout_bps=0.0, win_rate=0.0, score=0.5))
    return FeedbackFeatureSnapshot(
        family_score=family_stats.score,
        family_mean_markout_bps=family_stats.mean_markout_bps,
        family_samples=family_stats.samples,
        market_score=market_stats.score,
        market_mean_markout_bps=market_stats.mean_markout_bps,
        market_samples=market_stats.samples,
    )


def score_hypothesis(
    *,
    prior_confidence: float,
    signal_strength: float,
    family: str,
    market_id: str,
    summary: FeedbackSummary,
) -> float:
    prior = _clamp01(prior_confidence)
    strength = _clamp01(signal_strength)
    snapshot = build_feedback_feature_snapshot(family=family, market_id=market_id, summary=summary)
    family_weight = min(0.3, 0.1 * snapshot.family_samples)
    market_weight = min(0.35, 0.12 * snapshot.market_samples)
    signal_weight = 0.2
    prior_weight = max(0.15, 1.0 - family_weight - market_weight - signal_weight)
    score = (
        prior * prior_weight
        + strength * signal_weight
        + snapshot.family_score * family_weight
        + snapshot.market_score * market_weight
    )
    return _clamp01(score)


def select_dynamic_allowlist(
    summary: FeedbackSummary,
    *,
    limit: int,
    min_score: float = 0.55,
    min_samples: int = 3,
) -> tuple[str, ...]:
    if limit <= 0:
        return ()
    eligible = [
        (market_id, stats)
        for market_id, stats in summary.market.items()
        if stats.samples >= min_samples and stats.score >= min_score
    ]
    eligible.sort(key=lambda item: (-item[1].score, -item[1].mean_markout_bps, item[0]))
    return tuple(market_id for market_id, _ in eligible[:limit])
