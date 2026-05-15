from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

_DECISION_JOURNAL_FILE = "decision_journal.jsonl"
_SHADOW_OBSERVATIONS_FILE = "shadow_trade_observations.jsonl"
_HORIZONS = ("5m", "15m", "30m", "1h", "2h", "4h", "24h")
_SCHEMA_VERSION = 1
_ZERO_EV_TAXONOMY_PRECEDENCE = (
    "artifact_invalid",
    "market_data_missing",
    "schema_invalid",
    "settlement_not_exact",
    "side_polarity_unknown",
    "probability_unavailable",
    "fee_missing_or_fallback",
    "spread_missing_or_invalid",
    "adverse_selection_missing_or_invalid",
    "capacity_missing_or_nonpositive",
    "quote_stale_or_future",
    "fill_replay_unqualified",
    "closeout_pnl_unavailable",
    "after_cost_ev_nonpositive",
    "true_no_edge_after_complete_evidence",
)
_ZERO_EV_BLOCKER_REASON_MAP = {
    "missing_probability": "probability_unavailable",
    "forecast_probability_missing": "probability_unavailable",
    "missing_fee": "fee_missing_or_fallback",
    "missing_capacity": "capacity_missing_or_nonpositive",
    "stale_quote": "quote_stale_or_future",
    "future_quote": "quote_stale_or_future",
    "too_wide_spread": "spread_missing_or_invalid",
    "one_sided_book": "spread_missing_or_invalid",
    "spread_missing": "spread_missing_or_invalid",
    "negative_after_cost_edge": "after_cost_ev_nonpositive",
}


def _read_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"invalid JSONL row in {path}:{line_number}") from exc
            if isinstance(row, dict):
                yield row


def _require_file(storage_dir: Path, filename: str) -> Path:
    path = storage_dir / filename
    if not path.exists():
        raise FileNotFoundError(str(path))
    return path


def _counter_dict(counter: Counter[str]) -> dict[str, int]:
    return {key: int(value) for key, value in counter.most_common()}


def _finite_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _mean(values: list[float]) -> float | None:
    if not values:
        return None
    return round(sum(values) / len(values), 6)


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    return round(float(statistics.median(values)), 6)


def _has_trusted_probability(row: dict[str, Any]) -> bool:
    for key in ("forecast_probability", "model_probability", "predicted_probability", "hybrid_probability"):
        value = _finite_float(row.get(key))
        if value is not None and 0.0 < value < 1.0:
            return True
    return False


def _iter_row_reasons(row: dict[str, Any]) -> Iterable[str]:
    for key in ("blocker", "blocker_reason", "reason", "rejection_reason"):
        value = row.get(key)
        if isinstance(value, str):
            for reason in value.split(","):
                reason = reason.strip()
                if reason:
                    yield reason
    for key in ("blockers", "blocked_reasons", "validation_blockers", "readiness_blockers"):
        values = row.get(key)
        if isinstance(values, str):
            values = values.split(",")
        if isinstance(values, Iterable):
            for value in values:
                if isinstance(value, str) and value.strip():
                    yield value.strip()


def _decision_ev_blockers(row: dict[str, Any]) -> list[str]:
    explicit_reasons = set(_iter_row_reasons(row))
    blockers: list[str] = []

    def add(reason: str) -> None:
        if reason not in blockers:
            blockers.append(reason)

    if not _has_trusted_probability(row) or "missing_probability" in explicit_reasons:
        add("missing_probability")

    fee_source = str(row.get("fee_source") or row.get("fee_state") or row.get("fee_provenance") or "").strip()
    fee_value = _finite_float(row.get("fee_bps"))
    fees_value = _finite_float(row.get("fees_bps"))
    fee_rate = _finite_float(row.get("fee_rate"))
    taker_base_fee = _finite_float(row.get("taker_base_fee"))
    has_fee_value = any(value is not None and value >= 0.0 for value in (fee_value, fees_value, fee_rate, taker_base_fee))
    if (fee_source in {"", "missing_fee", "fallback_fee"} and not has_fee_value) or explicit_reasons.intersection(
        {"missing_fee", "fallback_fee"}
    ):
        add("missing_fee")

    capacity_values = (
        row.get("book_depth_notional"),
        row.get("executable_notional"),
        row.get("capacity_notional"),
        row.get("max_executable_notional"),
    )
    has_capacity = any((_finite_float(value) or 0.0) > 0.0 for value in capacity_values)
    if not has_capacity or "missing_capacity" in explicit_reasons or "insufficient_notional" in explicit_reasons:
        add("missing_capacity")

    quote_age_values = (
        row.get("quote_age_ms"),
        row.get("book_freshness_ms"),
        row.get("quote_freshness_ms"),
    )
    stale_quote = any((_finite_float(value) or 0.0) > 5_000.0 for value in quote_age_values)
    if stale_quote or "stale_quote" in explicit_reasons:
        add("stale_quote")

    spread = _finite_float(row.get("spread_bps"))
    if (spread is not None and spread > 500.0) or explicit_reasons.intersection({"too_wide_spread", "wide_spread"}):
        add("too_wide_spread")

    best_bid = _finite_float(row.get("best_bid"))
    best_ask = _finite_float(row.get("best_ask"))
    has_one_side_only = (best_bid is None) ^ (best_ask is None)
    if row.get("one_sided_book") is True or has_one_side_only or "one_sided_book" in explicit_reasons:
        add("one_sided_book")

    ev_values = (
        _finite_float(row.get("ev")),
        _finite_float(row.get("expected_value")),
        _finite_float(row.get("net_ev")),
        _finite_float(row.get("net_entry_edge_bps")),
        _finite_float(row.get("edge_bps")),
    )
    if any(value is not None and value < 0.0 for value in ev_values) or "negative_after_cost_edge" in explicit_reasons:
        add("negative_after_cost_edge")

    return blockers


def _ev_availability_summary(
    row_count: int,
    blocker_counts: Counter[str],
    family_blocker_counts: dict[str, Counter[str]],
    ev_complete_count: int,
    positive_after_cost_count: int,
    true_no_edge_count: int,
    blocked_row_count: int,
    zero_ev_primary_reason_counts: Counter[str],
) -> dict[str, Any]:
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "row_count": row_count,
        "ev_complete_count": ev_complete_count,
        "positive_after_cost_count": positive_after_cost_count,
        "true_no_edge_count": true_no_edge_count,
        "blocked_count": blocked_row_count,
        "blocker_occurrence_count": sum(blocker_counts.values()),
        "blocker_counts": _counter_dict(blocker_counts),
        "family_blocker_counts": {
            family: _counter_dict(counts)
            for family, counts in sorted(family_blocker_counts.items())
            if counts
        },
        "zero_ev_row_count": sum(zero_ev_primary_reason_counts.values()),
        "zero_ev_primary_reason_counts": _counter_dict(zero_ev_primary_reason_counts),
        "zero_ev_taxonomy_precedence": list(_ZERO_EV_TAXONOMY_PRECEDENCE),
    }


def _zero_ev_primary_reason(ev_blockers: Iterable[str]) -> str:
    mapped = {
        _ZERO_EV_BLOCKER_REASON_MAP.get(str(blocker), "schema_invalid")
        for blocker in ev_blockers
    }
    for reason in _ZERO_EV_TAXONOMY_PRECEDENCE:
        if reason in mapped:
            return reason
    return "true_no_edge_after_complete_evidence"


def _decision_summary(path: Path) -> dict[str, Any]:
    row_count = 0
    cycles: set[int] = set()
    markets: set[str] = set()
    family_markets: dict[str, set[str]] = defaultdict(set)
    independent_days: set[str] = set()
    family_counts: Counter[str] = Counter()
    decision_counts: Counter[str] = Counter()
    live_reason_counts: Counter[str] = Counter()
    high_score_blocked_count = 0
    missing_probability_count = 0
    forecast_probability_unavailable_reason_counts: Counter[str] = Counter()
    nonzero_ev_count = 0
    nonzero_edge_count = 0
    ev_blocker_counts: Counter[str] = Counter()
    family_ev_blocker_counts: dict[str, Counter[str]] = defaultdict(Counter)
    ev_complete_count = 0
    positive_after_cost_count = 0
    true_no_edge_count = 0
    zero_ev_primary_reason_counts: Counter[str] = Counter()
    ev_blocked_row_count = 0
    first_ts: float | None = None
    last_ts: float | None = None

    for row in _read_jsonl(path):
        row_count += 1
        cycle_id = row.get("cycle_id")
        if isinstance(cycle_id, int):
            cycles.add(cycle_id)
        market_id = str(row.get("market_id") or "").strip()
        family = str(row.get("family") or "unknown")
        if market_id:
            markets.add(market_id)
            family_markets[family].add(market_id)
        family_counts[family] += 1
        decision_counts[str(row.get("decision") or "unknown")] += 1
        if not row.get("live_allowed"):
            for reason in str(row.get("live_reason") or "").split(","):
                reason = reason.strip()
                if reason:
                    live_reason_counts[reason] += 1
        score = _finite_float(row.get("validation_score")) or 0.0
        if score >= 0.85 and not row.get("live_allowed"):
            high_score_blocked_count += 1
        has_probability = _has_trusted_probability(row)
        if not has_probability:
            missing_probability_count += 1
            unavailable_reason = str(row.get("forecast_probability_unavailable_reason") or row.get("forecast_gate_reason") or "").strip()
            if unavailable_reason:
                forecast_probability_unavailable_reason_counts[unavailable_reason] += 1
        if _finite_float(row.get("ev")) not in (None, 0.0):
            nonzero_ev_count += 1
        if _finite_float(row.get("edge_bps")) not in (None, 0.0):
            nonzero_edge_count += 1
        ev_blockers = _decision_ev_blockers(row)
        missing_evidence_blockers = [blocker for blocker in ev_blockers if blocker != "negative_after_cost_edge"]
        if not missing_evidence_blockers:
            ev_complete_count += 1
        if ev_blockers:
            ev_blocked_row_count += 1
            ev_blocker_counts.update(ev_blockers)
            family_ev_blocker_counts[family].update(ev_blockers)
            zero_ev_primary_reason_counts[_zero_ev_primary_reason(ev_blockers)] += 1
        else:
            ev_values = (
                _finite_float(row.get("ev")),
                _finite_float(row.get("expected_value")),
                _finite_float(row.get("net_ev")),
                _finite_float(row.get("net_entry_edge_bps")),
                _finite_float(row.get("edge_bps")),
            )
            if any(value is not None and value > 0.0 for value in ev_values):
                positive_after_cost_count += 1
            elif all((value is None or value == 0.0) for value in ev_values):
                true_no_edge_count += 1
                zero_ev_primary_reason_counts["true_no_edge_after_complete_evidence"] += 1
        ts = _finite_float(row.get("decision_ts"))
        if ts is not None:
            first_ts = ts if first_ts is None else min(first_ts, ts)
            last_ts = ts if last_ts is None else max(last_ts, ts)
            independent_days.add(datetime.fromtimestamp(ts, tz=UTC).date().isoformat())

    return {
        "row_count": row_count,
        "cycle_count": len(cycles),
        "independent_day_count": len(independent_days),
        "unique_market_count": len(markets),
        "family_unique_market_counts": {
            family: len(markets) for family, markets in sorted(family_markets.items())
        },
        "first_decision_ts": first_ts,
        "last_decision_ts": last_ts,
        "family_counts": _counter_dict(family_counts),
        "decision_counts": _counter_dict(decision_counts),
        "live_reason_counts": _counter_dict(live_reason_counts),
        "high_score_blocked_count": high_score_blocked_count,
        "missing_probability_count": missing_probability_count,
        "forecast_probability_unavailable_reason_counts": _counter_dict(forecast_probability_unavailable_reason_counts),
        "nonzero_ev_count": nonzero_ev_count,
        "nonzero_edge_count": nonzero_edge_count,
        "ev_availability_summary": _ev_availability_summary(
            row_count=row_count,
            blocker_counts=ev_blocker_counts,
            family_blocker_counts=family_ev_blocker_counts,
            ev_complete_count=ev_complete_count,
            positive_after_cost_count=positive_after_cost_count,
            true_no_edge_count=true_no_edge_count,
            blocked_row_count=ev_blocked_row_count,
            zero_ev_primary_reason_counts=zero_ev_primary_reason_counts,
        ),
    }


def _shadow_summary(path: Path) -> dict[str, Any]:
    row_count = 0
    trade_candidate_count = 0
    blocked_count = 0
    status_counts: Counter[str] = Counter()
    blocked_reason_counts: Counter[str] = Counter()
    markouts: dict[str, list[float]] = {horizon: [] for horizon in _HORIZONS}
    family_accumulators: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "row_count": 0,
            "trade_candidate_count": 0,
            "blocked_count": 0,
            "requested_notional": 0.0,
            "executable_notional": 0.0,
            "net_entry_edge_bps": [],
            "spread_slippage_bps": [],
        }
    )

    for row in _read_jsonl(path):
        row_count += 1
        family = str(row.get("family") or "unknown")
        status = str(row.get("observation_status") or "unknown")
        status_counts[status] += 1
        family_stats = family_accumulators[family]
        family_stats["row_count"] += 1
        if status == "observed":
            trade_candidate_count += 1
            family_stats["trade_candidate_count"] += 1
        elif status == "blocked":
            blocked_count += 1
            family_stats["blocked_count"] += 1
        for reason in row.get("blocked_reasons") or ():
            blocked_reason_counts[str(reason)] += 1
        requested = _finite_float(row.get("requested_notional")) or 0.0
        executable = _finite_float(row.get("executable_notional")) or 0.0
        family_stats["requested_notional"] += requested
        family_stats["executable_notional"] += executable
        net_entry = _finite_float(row.get("net_entry_edge_bps"))
        if net_entry is not None:
            family_stats["net_entry_edge_bps"].append(net_entry)
        spread_slippage = _finite_float(row.get("spread_slippage_bps"))
        if spread_slippage is not None:
            family_stats["spread_slippage_bps"].append(spread_slippage)
        for horizon in _HORIZONS:
            value = _finite_float(row.get(f"markout_{horizon}_bps"))
            if value is not None:
                markouts[horizon].append(value)

    family_rollups = []
    for family, stats in family_accumulators.items():
        requested = float(stats["requested_notional"])
        executable = float(stats["executable_notional"])
        family_rollups.append(
            {
                "family": family,
                "row_count": int(stats["row_count"]),
                "trade_candidate_count": int(stats["trade_candidate_count"]),
                "blocked_count": int(stats["blocked_count"]),
                "fill_ratio": round(executable / requested, 6) if requested > 0 else 0.0,
                "mean_net_entry_edge_bps": _mean(stats["net_entry_edge_bps"]),
                "mean_spread_slippage_bps": _mean(stats["spread_slippage_bps"]),
            }
        )
    family_rollups.sort(key=lambda row: (-int(row["row_count"]), str(row["family"])))

    return {
        "row_count": row_count,
        "trade_candidate_count": trade_candidate_count,
        "blocked_count": blocked_count,
        "status_counts": _counter_dict(status_counts),
        "blocked_reason_counts": _counter_dict(blocked_reason_counts),
        "family_rollups": family_rollups,
        "markout_summary": {
            horizon: {
                "count": len(values),
                "mean_bps": _mean(values),
                "median_bps": _median(values),
                "positive_count": sum(1 for value in values if value > 0),
            }
            for horizon, values in markouts.items()
        },
    }


def _latest_cycle_artifact(artifacts_dir: Path) -> dict[str, Any]:
    if not artifacts_dir.exists():
        return {}
    paths = [path for path in artifacts_dir.glob("cycle-*.json") if not path.name.endswith(".complete.json")]
    if not paths:
        return {}
    latest_path = max(paths, key=lambda path: path.stat().st_mtime)
    with latest_path.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict):
        return {"artifact_path": str(latest_path)}
    return {"artifact_path": str(latest_path), **payload}


def _segment_key_from_scorecard(row: dict[str, Any]) -> str | None:
    family = str(row.get("family") or "").strip()
    horizon = str(row.get("horizon") or "").strip()
    if not family or not horizon:
        return None
    return f"{family}@{horizon}"


def _scorecard_metric_summary(row: dict[str, Any]) -> dict[str, Any]:
    metric_keys = (
        "rows",
        "accepted",
        "brier_improvement",
        "log_loss_improvement",
        "hybrid_net_pnl_bps",
        "baseline_net_pnl_bps",
        "mean_baseline_brier",
        "mean_hybrid_brier",
        "mean_baseline_log_loss",
        "mean_hybrid_log_loss",
        "mean_baseline_net_pnl_bps",
        "mean_hybrid_net_pnl_bps",
        "recent_support_count",
        "future_journal_support_count",
        "dominant_market_share",
    )
    summary: dict[str, Any] = {}
    for key in metric_keys:
        value = row.get(key)
        if key == "accepted" and isinstance(value, bool):
            summary[key] = value
        elif key == "rows" and isinstance(value, int):
            summary[key] = value
        else:
            number = _finite_float(value)
            if number is not None:
                summary[key] = round(number, 6)
    label = row.get("label") or row.get("scorecard_label")
    if isinstance(label, str) and label.strip():
        summary["label"] = label.strip()
    return summary


def _scorecard_metric_value(metrics: dict[str, Any], key: str) -> float | None:
    return _finite_float(metrics.get(key))


def _scorecard_metric_delta(metrics: dict[str, Any], baseline_key: str, hybrid_key: str) -> float | None:
    baseline = _scorecard_metric_value(metrics, baseline_key)
    hybrid = _scorecard_metric_value(metrics, hybrid_key)
    if baseline is None or hybrid is None:
        return None
    return round(baseline - hybrid, 6)


def _forecast_repair_label(reasons: list[str], metrics: dict[str, Any]) -> str:
    rows = int(_scorecard_metric_value(metrics, "rows") or 0)
    brier_delta = _scorecard_metric_delta(metrics, "mean_baseline_brier", "mean_hybrid_brier")
    log_loss_delta = _scorecard_metric_delta(metrics, "mean_baseline_log_loss", "mean_hybrid_log_loss")
    hybrid_net_pnl = _scorecard_metric_value(metrics, "mean_hybrid_net_pnl_bps")
    dominant_share = _scorecard_metric_value(metrics, "dominant_market_share")

    if rows > 0 and rows < 30:
        return "overfit_sparse_slice"
    if dominant_share is not None and dominant_share >= 0.25:
        return "support_concentration_watch"
    if hybrid_net_pnl is not None and hybrid_net_pnl < 0.0 and "non_positive_net_pnl_delta" in reasons:
        return "net_pnl_negative"
    if (brier_delta is not None and brier_delta < 0.0) or (log_loss_delta is not None and log_loss_delta < 0.0):
        return "baseline_dominates"
    if reasons:
        return "scorecard_gate_rejected"
    return "unknown_repair_needed"


def _forecast_repair_priority(metrics: dict[str, Any], reasons: list[str]) -> float:
    rows = _scorecard_metric_value(metrics, "rows") or 0.0
    brier_delta = _scorecard_metric_delta(metrics, "mean_baseline_brier", "mean_hybrid_brier") or 0.0
    log_loss_delta = _scorecard_metric_delta(metrics, "mean_baseline_log_loss", "mean_hybrid_log_loss") or 0.0
    hybrid_net_pnl = _scorecard_metric_value(metrics, "mean_hybrid_net_pnl_bps")
    pnl_harm = abs(hybrid_net_pnl) / 10.0 if hybrid_net_pnl is not None and hybrid_net_pnl < 0.0 else 0.0
    metric_harm = max(0.0, -brier_delta * 100.0) + max(0.0, -log_loss_delta * 10.0) + pnl_harm
    reason_weight = len(reasons) * 0.1
    support_weight = min(rows, 500.0) / 500.0
    return round(metric_harm + reason_weight + support_weight, 6)


def _rounded_float(value: Any, digits: int = 6) -> float | None:
    number = _finite_float(value)
    if number is None:
        return None
    return round(number, digits)


def _probability_gap(left: Any, right: Any) -> float | None:
    left_number = _finite_float(left)
    right_number = _finite_float(right)
    if left_number is None or right_number is None:
        return None
    return round(left_number - right_number, 6)


def _worst_calibration_bucket(calibration: dict[str, Any]) -> dict[str, Any] | None:
    raw_buckets = calibration.get("calibration_buckets") or ()
    if not isinstance(raw_buckets, Iterable) or isinstance(raw_buckets, (str, bytes)):
        return None
    buckets = [bucket for bucket in raw_buckets if isinstance(bucket, dict)]
    if not buckets:
        return None
    worst = min(
        buckets,
        key=lambda bucket: (
            _finite_float(bucket.get("brier_improvement"))
            if _finite_float(bucket.get("brier_improvement")) is not None
            else 0.0
        ),
    )
    summary: dict[str, Any] = {}
    for key in ("bucket_index", "rows"):
        value = worst.get(key)
        if isinstance(value, int):
            summary[key] = value
    for key in ("mean_hybrid_probability", "mean_market_probability", "realized_rate", "brier_improvement"):
        value = _rounded_float(worst.get(key))
        if value is not None:
            summary[key] = value
    hybrid_minus_market = _probability_gap(worst.get("mean_hybrid_probability"), worst.get("mean_market_probability"))
    if hybrid_minus_market is not None:
        summary["hybrid_minus_market_probability"] = hybrid_minus_market
    market_minus_realized = _probability_gap(worst.get("mean_market_probability"), worst.get("realized_rate"))
    if market_minus_realized is not None:
        summary["market_minus_realized_rate"] = market_minus_realized
    return summary


def _calibration_root_cause_label(calibration: dict[str, Any], worst_bucket: dict[str, Any] | None) -> str:
    label = str(calibration.get("family_horizon_calibration_label") or calibration.get("full_history_calibration_label") or "")
    if worst_bucket:
        hybrid_market_gap = abs(_finite_float(worst_bucket.get("hybrid_minus_market_probability")) or 0.0)
        market_realized_gap = abs(_finite_float(worst_bucket.get("market_minus_realized_rate")) or 0.0)
        if hybrid_market_gap >= 0.05 and hybrid_market_gap >= max(0.01, market_realized_gap * 3.0):
            return "model_probability_bias_from_market_baseline"
        if market_realized_gap >= 0.05 and market_realized_gap > hybrid_market_gap:
            return "market_baseline_label_mismatch"
    net_pnl = _finite_float(calibration.get("accepted_mean_net_pnl_bps"))
    if net_pnl is not None and net_pnl < 0.0:
        return "negative_after_cost_forecast"
    if "harmful" in label:
        return "forecast_harmful_vs_baseline"
    return "calibration_diagnostics_available"


def _calibration_repair_actions(root_cause_label: str) -> list[str]:
    if root_cause_label == "model_probability_bias_from_market_baseline":
        return [
            "calibrate_hybrid_probability_against_market_baseline",
            "cap_model_probability_delta_until_oos_brier_beats_market",
        ]
    if root_cause_label == "market_baseline_label_mismatch":
        return ["audit_market_baseline_vs_realized_labels", "rebuild_scorecard_after_label_fix"]
    if root_cause_label == "negative_after_cost_forecast":
        return ["raise_after_cost_edge_threshold", "keep_segment_disabled_until_net_pnl_positive"]
    if root_cause_label == "forecast_harmful_vs_baseline":
        return ["keep_segment_rejected_until_baseline_beaten", "inspect_feature_family_horizon_split"]
    return ["inspect_forecast_calibration_and_scorecard_inputs"]


def _calibration_repair_experiment(root_cause_label: str) -> dict[str, Any]:
    base: dict[str, Any] = {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
    }
    if root_cause_label == "model_probability_bias_from_market_baseline":
        return {
            "experiment_id": "market_baseline_calibration_shadow_experiment",
            "objective": "reduce_hybrid_market_probability_gap_without_worsening_oos_brier",
            "required_evidence": [
                "out_of_sample_brier_improvement_vs_market",
                "out_of_sample_log_loss_improvement_vs_market",
                "after_cost_net_pnl_non_negative",
                "independent_market_support",
            ],
            "success_criteria": {
                "min_independent_days": 3,
                "min_independent_markets": 20,
                "min_oos_brier_improvement": 0.0,
                "min_oos_log_loss_improvement": 0.0,
                "min_net_pnl_bps": 0.0,
            },
            **base,
        }
    if root_cause_label == "market_baseline_label_mismatch":
        return {
            "experiment_id": "market_baseline_label_audit",
            "objective": "verify_market_baseline_and_realized_labels_before_model_changes",
            "required_evidence": ["label_source_audit", "recomputed_scorecard_after_label_fix"],
            "success_criteria": {"label_mismatch_count": 0},
            **base,
        }
    if root_cause_label == "negative_after_cost_forecast":
        return {
            "experiment_id": "after_cost_forecast_threshold_shadow_experiment",
            "objective": "keep_forecast_segments_disabled_until_after_cost_pnl_is_non_negative_oos",
            "required_evidence": ["after_cost_net_pnl_non_negative", "economics_evidence_complete"],
            "success_criteria": {"min_net_pnl_bps": 0.0},
            **base,
        }
    return {
        "experiment_id": "forecast_scorecard_input_audit",
        "objective": "inspect_scorecard_inputs_before_relaxing_forecast_gates",
        "required_evidence": ["scorecard_input_audit", "recomputed_forecast_scorecard"],
        "success_criteria": {"scorecard_recomputed": True},
        **base,
    }


def _bounded_probability(value: float) -> float:
    return max(0.0, min(1.0, value))


def _bucket_brier(probability: float, realized_rate: float) -> float:
    return (probability - realized_rate) ** 2


def _bucket_log_loss(probability: float, realized_rate: float) -> float:
    clipped = max(1e-6, min(1.0 - 1e-6, probability))
    return -(realized_rate * math.log(clipped) + (1.0 - realized_rate) * math.log(1.0 - clipped))


def _bucket_after_cost_net_pnl_bps(
    *,
    candidate_probability: float,
    market_probability: float,
    realized_rate: float,
    cost_bps: float,
) -> float:
    edge = candidate_probability - market_probability
    if abs(edge) <= 1e-12:
        return 0.0
    cost_probability = max(0.0, cost_bps) / 10_000.0
    if edge > 0.0:
        return (realized_rate - market_probability - cost_probability) * 10_000.0
    return (market_probability - realized_rate - cost_probability) * 10_000.0


def _bucket_weighted_mean(values: list[tuple[float, int]]) -> float | None:
    total_rows = sum(rows for _, rows in values if rows > 0)
    if total_rows <= 0:
        return None
    return sum(value * rows for value, rows in values if rows > 0) / total_rows


def _calibration_shadow_trial(
    *,
    trial_id: str,
    buckets: list[dict[str, Any]],
    max_hybrid_market_delta: float | None,
) -> dict[str, Any] | None:
    candidate_brier_values: list[tuple[float, int]] = []
    candidate_log_loss_values: list[tuple[float, int]] = []
    candidate_net_pnl_values: list[tuple[float, int]] = []
    hybrid_brier_values: list[tuple[float, int]] = []
    hybrid_log_loss_values: list[tuple[float, int]] = []
    market_brier_values: list[tuple[float, int]] = []
    market_log_loss_values: list[tuple[float, int]] = []
    market_net_pnl_values: list[tuple[float, int]] = []
    max_adjustment_abs = 0.0
    after_cost_evidence_complete = True
    for bucket in buckets:
        rows = int(_finite_float(bucket.get("rows")) or 0)
        hybrid = _finite_float(bucket.get("mean_hybrid_probability"))
        market = _finite_float(bucket.get("mean_market_probability"))
        realized = _finite_float(bucket.get("realized_rate"))
        if rows <= 0 or hybrid is None or market is None or realized is None:
            continue
        if not (0.0 <= hybrid <= 1.0 and 0.0 <= market <= 1.0 and 0.0 <= realized <= 1.0):
            continue
        if max_hybrid_market_delta is None:
            candidate = _bounded_probability(market)
        else:
            delta = max(-max_hybrid_market_delta, min(max_hybrid_market_delta, hybrid - market))
            candidate = _bounded_probability(market + delta)
        cost_bps = _finite_float(bucket.get("cost_bps"))
        if cost_bps is None:
            cost_bps = _finite_float(bucket.get("mean_cost_bps"))
        if cost_bps is None:
            after_cost_evidence_complete = False
        candidate_brier_values.append((_bucket_brier(candidate, realized), rows))
        candidate_log_loss_values.append((_bucket_log_loss(candidate, realized), rows))
        if cost_bps is not None:
            candidate_net_pnl_values.append(
                (
                    _bucket_after_cost_net_pnl_bps(
                        candidate_probability=candidate,
                        market_probability=market,
                        realized_rate=realized,
                        cost_bps=cost_bps,
                    ),
                    rows,
                )
            )
        hybrid_brier_values.append((_bucket_brier(hybrid, realized), rows))
        hybrid_log_loss_values.append((_bucket_log_loss(hybrid, realized), rows))
        market_brier_values.append((_bucket_brier(market, realized), rows))
        market_log_loss_values.append((_bucket_log_loss(market, realized), rows))
        market_net_pnl_values.append((0.0, rows))
        max_adjustment_abs = max(max_adjustment_abs, abs(candidate - hybrid))
    candidate_brier = _bucket_weighted_mean(candidate_brier_values)
    candidate_log_loss = _bucket_weighted_mean(candidate_log_loss_values)
    candidate_net_pnl_bps = _bucket_weighted_mean(candidate_net_pnl_values)
    hybrid_brier = _bucket_weighted_mean(hybrid_brier_values)
    hybrid_log_loss = _bucket_weighted_mean(hybrid_log_loss_values)
    market_brier = _bucket_weighted_mean(market_brier_values)
    market_log_loss = _bucket_weighted_mean(market_log_loss_values)
    market_net_pnl_bps = _bucket_weighted_mean(market_net_pnl_values)
    if (
        candidate_brier is None
        or candidate_log_loss is None
        or hybrid_brier is None
        or hybrid_log_loss is None
        or market_brier is None
        or market_log_loss is None
        or market_net_pnl_bps is None
    ):
        return None
    brier_delta_vs_market = candidate_brier - market_brier
    log_loss_delta_vs_market = candidate_log_loss - market_log_loss
    net_pnl_delta_vs_market_bps = (
        candidate_net_pnl_bps - market_net_pnl_bps
        if after_cost_evidence_complete and candidate_net_pnl_bps is not None and market_net_pnl_bps is not None
        else None
    )
    return {
        "trial_id": trial_id,
        "candidate_brier": round(candidate_brier, 6),
        "brier_improvement_vs_hybrid": round(hybrid_brier - candidate_brier, 6),
        "brier_delta_vs_market": round(brier_delta_vs_market, 6),
        "candidate_log_loss": round(candidate_log_loss, 6),
        "log_loss_improvement_vs_hybrid": round(hybrid_log_loss - candidate_log_loss, 6),
        "log_loss_delta_vs_market": round(log_loss_delta_vs_market, 6),
        "candidate_net_pnl_bps": round(candidate_net_pnl_bps, 6) if candidate_net_pnl_bps is not None else None,
        "net_pnl_delta_vs_market_bps": round(net_pnl_delta_vs_market_bps, 6)
        if net_pnl_delta_vs_market_bps is not None
        else None,
        "after_cost_evidence_complete": after_cost_evidence_complete,
        "max_probability_adjustment_abs": round(max_adjustment_abs, 6),
        "beats_market_baseline": bool(
            brier_delta_vs_market < 0.0
            and log_loss_delta_vs_market < 0.0
            and net_pnl_delta_vs_market_bps is not None
            and net_pnl_delta_vs_market_bps > 0.0
        ),
    }


def _repair_shadow_experiment_evidence(scorecard: dict[str, Any], calibration: dict[str, Any], root_cause_label: str) -> dict[str, Any] | None:
    if root_cause_label != "model_probability_bias_from_market_baseline":
        return None
    raw_buckets = calibration.get("calibration_buckets") or ()
    if not isinstance(raw_buckets, Iterable) or isinstance(raw_buckets, (str, bytes)):
        return None
    buckets = [bucket for bucket in raw_buckets if isinstance(bucket, dict)]
    trials = [
        trial
        for trial in (
            _calibration_shadow_trial(
                trial_id="market_baseline_passthrough_control",
                buckets=buckets,
                max_hybrid_market_delta=None,
            ),
            _calibration_shadow_trial(
                trial_id="cap_hybrid_delta_0_02",
                buckets=buckets,
                max_hybrid_market_delta=0.02,
            ),
        )
        if trial is not None
    ]
    if not trials:
        return None
    recommended = min(
        trials,
        key=lambda trial: (
            bool(trial.get("beats_market_baseline")) is False,
            float(trial["candidate_brier"]),
            float(trial["candidate_log_loss"]),
            -(_finite_float(trial.get("candidate_net_pnl_bps")) if _finite_float(trial.get("candidate_net_pnl_bps")) is not None else float("-inf")),
            str(trial["trial_id"]),
        ),
    )
    market_counts = scorecard.get("market_counts") or {}
    independent_market_count = len(market_counts) if isinstance(market_counts, dict) else 0
    calibration_rows = int(
        _finite_float(calibration.get("rows"))
        or sum(int(_finite_float(bucket.get("rows")) or 0) for bucket in buckets)
    )
    blockers: list[str] = []
    min_markets = 20
    if independent_market_count < min_markets:
        blockers.append("insufficient_independent_market_support")
    baseline_outperformed = bool(recommended.get("beats_market_baseline"))
    if not baseline_outperformed:
        blockers.append("threshold_relaxation_requires_oos_baseline_outperformance")
        brier_delta = _finite_float(recommended.get("brier_delta_vs_market"))
        log_loss_delta = _finite_float(recommended.get("log_loss_delta_vs_market"))
        net_pnl_delta = _finite_float(recommended.get("net_pnl_delta_vs_market_bps"))
        if brier_delta is None or brier_delta >= 0.0:
            blockers.append("candidate_does_not_beat_market_baseline_brier")
        if log_loss_delta is None or log_loss_delta >= 0.0:
            blockers.append("candidate_does_not_beat_market_baseline_log_loss")
        if net_pnl_delta is None:
            blockers.append("after_cost_evidence_missing")
            blockers.append("candidate_does_not_beat_market_baseline_net_pnl")
        elif net_pnl_delta <= 0.0:
            blockers.append("candidate_does_not_beat_market_baseline_net_pnl")
    blockers = sorted(set(blockers))
    threshold_relaxation_authorized = baseline_outperformed and not blockers
    readiness_label = "candidate_oos_calibration_repair" if threshold_relaxation_authorized else "blocked_baseline_not_beaten"
    next_action = (
        "keep_market_baseline_as_control_until_calibrated_trial_beats_it"
        if recommended["trial_id"] == "market_baseline_passthrough_control"
        else "evaluate_capped_hybrid_delta_on_oos_shadow_split"
    )
    evaluated_bucket_count = sum(
        1
        for bucket in buckets
        if int(_finite_float(bucket.get("rows")) or 0) > 0
        and _finite_float(bucket.get("mean_hybrid_probability")) is not None
        and _finite_float(bucket.get("mean_market_probability")) is not None
        and _finite_float(bucket.get("realized_rate")) is not None
    )
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "support": {
            "calibration_rows": calibration_rows,
            "calibration_bucket_count": len(buckets),
            "evaluated_bucket_count": evaluated_bucket_count,
            "independent_market_count": independent_market_count,
        },
        "metric_scope": "calibration_bucket_weighted_offline_shadow_proxy",
        "shadow_trials": trials,
        "recommended_trial_id": str(recommended["trial_id"]),
        "threshold_relaxation_authorized": threshold_relaxation_authorized,
        "readiness_label": readiness_label,
        "readiness_blockers": blockers,
        "next_action": next_action,
    }


def _forecast_repair_diagnostics(scorecard: dict[str, Any]) -> dict[str, Any]:
    raw_calibration = scorecard.get("forecast_calibration") or {}
    if not isinstance(raw_calibration, dict) or not raw_calibration:
        return {}
    worst_bucket = _worst_calibration_bucket(raw_calibration)
    root_cause_label = _calibration_root_cause_label(raw_calibration, worst_bucket)
    diagnostics: dict[str, Any] = {
        "calibration_label": str(
            raw_calibration.get("family_horizon_calibration_label")
            or raw_calibration.get("full_history_calibration_label")
            or "unknown"
        ),
        "calibration_root_cause_label": root_cause_label,
        "suggested_repair_actions": _calibration_repair_actions(root_cause_label),
        "suggested_repair_experiment": _calibration_repair_experiment(root_cause_label),
    }
    shadow_evidence = _repair_shadow_experiment_evidence(scorecard, raw_calibration, root_cause_label)
    if shadow_evidence:
        diagnostics["repair_shadow_experiment_evidence"] = shadow_evidence
    brier_harm = _probability_gap(raw_calibration.get("hybrid_model_brier"), raw_calibration.get("market_baseline_brier"))
    if brier_harm is None:
        brier_harm = _rounded_float(-(_finite_float(raw_calibration.get("brier_improvement")) or 0.0), 6)
    if brier_harm is not None:
        diagnostics["brier_harm"] = round(brier_harm, 6)
    log_loss_harm = _probability_gap(
        raw_calibration.get("hybrid_model_log_loss"), raw_calibration.get("market_baseline_log_loss")
    )
    if log_loss_harm is None:
        log_loss_harm = _rounded_float(-(_finite_float(raw_calibration.get("log_loss_improvement")) or 0.0), 6)
    if log_loss_harm is not None:
        diagnostics["log_loss_harm"] = round(log_loss_harm, 6)
    net_pnl = _rounded_float(raw_calibration.get("accepted_mean_net_pnl_bps"))
    if net_pnl is not None:
        diagnostics["net_pnl_bps"] = net_pnl
    if worst_bucket:
        diagnostics["worst_bucket"] = worst_bucket
    return diagnostics


def _forecast_repair_queue(
    rejected_segments: list[Any],
    reasons_by_segment: dict[str, list[str]],
    scorecard_metrics: dict[str, dict[str, Any]],
    scorecard_details: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    queue: list[dict[str, Any]] = []
    for raw_segment in rejected_segments:
        segment = str(raw_segment)
        reasons = reasons_by_segment.get(segment, ["rejected_unknown_reason"])
        metrics = scorecard_metrics.get(segment, {})
        item = {
            "segment": segment,
            "repair_label": _forecast_repair_label(reasons, metrics),
            "priority_score": _forecast_repair_priority(metrics, reasons),
            "rejection_reasons": reasons,
            "metric_summary": metrics,
        }
        diagnostics = _forecast_repair_diagnostics(scorecard_details.get(segment, {}))
        if diagnostics:
            item["repair_diagnostics"] = diagnostics
        queue.append(item)
    queue.sort(key=lambda row: (-float(row["priority_score"]), str(row["segment"])))
    return queue[:10]


def _forecast_repair_experiment_summary(forecast_repair_queue: list[dict[str, Any]]) -> dict[str, Any]:
    experiment_counts: Counter[str] = Counter()
    root_cause_counts: Counter[str] = Counter()
    readiness_blocker_counts: Counter[str] = Counter()
    segments_by_experiment: dict[str, list[str]] = defaultdict(list)
    for item in forecast_repair_queue:
        diagnostics = item.get("repair_diagnostics") or {}
        if not isinstance(diagnostics, dict):
            continue
        root_cause = str(diagnostics.get("calibration_root_cause_label") or "")
        if root_cause:
            root_cause_counts[root_cause] += 1
        experiment = diagnostics.get("suggested_repair_experiment") or {}
        if not isinstance(experiment, dict):
            continue
        experiment_id = str(experiment.get("experiment_id") or "")
        if not experiment_id:
            continue
        experiment_counts[experiment_id] += 1
        segments_by_experiment[experiment_id].append(str(item.get("segment") or ""))
        evidence = diagnostics.get("repair_shadow_experiment_evidence") or {}
        if isinstance(evidence, dict):
            blockers = evidence.get("readiness_blockers") or ()
            if isinstance(blockers, Iterable) and not isinstance(blockers, (str, bytes)):
                readiness_blocker_counts.update(str(blocker) for blocker in blockers if str(blocker))

    top_experiment_id = None
    if experiment_counts:
        top_experiment_id = sorted(experiment_counts.items(), key=lambda row: (-row[1], row[0]))[0][0]
    top_segments = [segment for segment in segments_by_experiment.get(str(top_experiment_id), []) if segment]
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
        "experiment_counts": _counter_dict(experiment_counts),
        "root_cause_counts": _counter_dict(root_cause_counts),
        "readiness_blocker_counts": _counter_dict(readiness_blocker_counts),
        "top_experiment_id": top_experiment_id,
        "top_segments": top_segments[:5],
        "next_action": "run_market_baseline_calibration_shadow_experiment_offline"
        if top_experiment_id == "market_baseline_calibration_shadow_experiment"
        else "inspect_forecast_repair_queue",
    }


def _forecast_oos_calibration_report(latest_cycle: dict[str, Any]) -> dict[str, Any]:
    raw_report = latest_cycle.get("forecast_oos_calibration_report") or {}
    report: dict[str, Any] = {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "live_authorized": False,
        "canary_authorized": False,
    }
    if not isinstance(raw_report, dict) or not raw_report:
        report.update(
            {
                "candidate_segment_count": 0,
                "blocked_segment_count": 0,
                "label_counts": {},
                "blocker_counts": {},
                "top_candidate_segments": [],
                "availability_blocker": "forecast_oos_calibration_report_missing",
                "next_action": "wait_for_forecast_oos_calibration_evidence",
            }
        )
        return report

    candidate_count = int(_finite_float(raw_report.get("candidate_segment_count")) or 0)
    blocked_count = int(_finite_float(raw_report.get("blocked_segment_count")) or 0)
    raw_label_counts = raw_report.get("label_counts") or {}
    raw_blocker_counts = raw_report.get("blocker_counts") or {}
    top_candidates = raw_report.get("top_candidate_segments") or ()
    report.update(
        {
            "candidate_segment_count": candidate_count,
            "blocked_segment_count": blocked_count,
            "label_counts": {
                str(label): int(count)
                for label, count in sorted(raw_label_counts.items(), key=lambda item: str(item[0]))
                if isinstance(raw_label_counts, dict) and isinstance(count, int)
            }
            if isinstance(raw_label_counts, dict)
            else {},
            "blocker_counts": {
                str(blocker): int(count)
                for blocker, count in sorted(raw_blocker_counts.items(), key=lambda item: str(item[0]))
                if isinstance(raw_blocker_counts, dict) and isinstance(count, int)
            }
            if isinstance(raw_blocker_counts, dict)
            else {},
            "top_candidate_segments": [str(segment) for segment in top_candidates if str(segment)]
            if isinstance(top_candidates, Iterable) and not isinstance(top_candidates, (str, bytes))
            else [],
        }
    )
    if candidate_count <= 0:
        report["availability_blocker"] = (
            "no_oos_calibration_candidate_segments" if blocked_count > 0 else "no_forecast_oos_calibration_segments"
        )
        report["next_action"] = "repair_blocked_oos_calibration_evidence_before_probability_gate_changes"
    else:
        report["availability_blocker"] = None
        report["next_action"] = "review_oos_calibration_candidates_before_any_gate_change"
    return report



def _forecast_scorecard_summary(latest_cycle: dict[str, Any]) -> dict[str, Any]:
    accepted_segments = list(latest_cycle.get("forecast_scorecard_accepted_segments") or ())
    rejected_segments = list(latest_cycle.get("forecast_scorecard_rejected_segments") or ())
    alpha_positive_segments = list(latest_cycle.get("forecast_scorecard_alpha_positive_segments") or ())
    harmful_segments = list(latest_cycle.get("forecast_scorecard_harmful_segments") or ())
    probability_available_count = int(_finite_float(latest_cycle.get("advisory_forecast_probability_available_count")) or 0)
    dataset_rows = int(_finite_float(latest_cycle.get("forecast_dataset_rows")) or 0)
    post_cycle_dataset_rows = int(_finite_float(latest_cycle.get("forecast_dataset_after_cycle_rows")) or 0)
    scorecard_metrics: dict[str, dict[str, Any]] = {}
    scorecard_details: dict[str, dict[str, Any]] = {}
    raw_scorecards = latest_cycle.get("forecast_scorecards") or ()
    if isinstance(raw_scorecards, Iterable) and not isinstance(raw_scorecards, (str, bytes)):
        for raw_scorecard in raw_scorecards:
            if not isinstance(raw_scorecard, dict):
                continue
            segment_key = _segment_key_from_scorecard(raw_scorecard)
            if segment_key:
                scorecard_metrics[segment_key] = _scorecard_metric_summary(raw_scorecard)
                scorecard_details[segment_key] = raw_scorecard
    raw_dataset_input_summary = latest_cycle.get("forecast_dataset_input_summary") or {}
    dataset_input_summary = dict(raw_dataset_input_summary) if isinstance(raw_dataset_input_summary, dict) else {}
    raw_post_cycle_dataset_input_summary = latest_cycle.get("forecast_dataset_after_cycle_input_summary") or {}
    post_cycle_dataset_input_summary = (
        dict(raw_post_cycle_dataset_input_summary) if isinstance(raw_post_cycle_dataset_input_summary, dict) else {}
    )
    raw_warning_codes = latest_cycle.get("forecast_coverage_warning_codes") or ()
    coverage_warning_codes = [str(code) for code in raw_warning_codes if str(code)] if isinstance(raw_warning_codes, Iterable) and not isinstance(raw_warning_codes, (str, bytes)) else []

    raw_reason_counts = latest_cycle.get("forecast_scorecard_rejection_reason_counts") or {}
    reason_counts = Counter({str(reason): int(count) for reason, count in raw_reason_counts.items() if isinstance(count, int)}) if isinstance(raw_reason_counts, dict) else Counter()
    raw_by_segment = latest_cycle.get("forecast_scorecard_rejection_reasons_by_segment") or {}
    reasons_by_segment: dict[str, list[str]] = {}
    if isinstance(raw_by_segment, dict):
        for segment, reasons in raw_by_segment.items():
            segment_key = str(segment)
            if isinstance(reasons, str):
                reason_list = [reason.strip() for reason in reasons.split(",") if reason.strip()]
            elif isinstance(reasons, Iterable):
                reason_list = [str(reason) for reason in reasons if str(reason)]
            else:
                reason_list = []
            if reason_list:
                reasons_by_segment[segment_key] = reason_list
                if not reason_counts:
                    reason_counts.update(reason_list)

    top_rejected_segments = [
        {
            "segment": segment,
            "rejection_reasons": reasons_by_segment.get(str(segment), ["rejected_unknown_reason"]),
            "metric_summary": scorecard_metrics.get(str(segment), {}),
        }
        for segment in rejected_segments[:10]
    ]
    forecast_repair_queue = _forecast_repair_queue(
        rejected_segments, reasons_by_segment, scorecard_metrics, scorecard_details
    )
    forecast_repair_experiment_summary = _forecast_repair_experiment_summary(forecast_repair_queue)
    forecast_oos_calibration_report = _forecast_oos_calibration_report(latest_cycle)
    availability_blocker = None
    if probability_available_count <= 0:
        if not accepted_segments and rejected_segments:
            availability_blocker = "no_accepted_forecast_scorecard_segments"
        elif not rejected_segments:
            post_cycle_journal_count = int(_finite_float(post_cycle_dataset_input_summary.get("journal_entry_count")) or 0)
            post_cycle_warning_codes = {
                str(code)
                for code in (post_cycle_dataset_input_summary.get("warning_codes") or ())
                if str(code)
            }
            if dataset_rows <= 0 and post_cycle_journal_count > 0 and "no_future_horizon_labels" in post_cycle_warning_codes:
                availability_blocker = "awaiting_future_cycle_labels"
            elif dataset_rows <= 0 and post_cycle_journal_count > 0:
                availability_blocker = "post_cycle_dataset_not_scorecard_ready"
            else:
                availability_blocker = "no_forecast_scorecard_segments"
        else:
            availability_blocker = "no_advisory_forecast_probability_rows"

    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "accepted_segment_count": len(accepted_segments),
        "rejected_segment_count": len(rejected_segments),
        "alpha_positive_segment_count": len(alpha_positive_segments),
        "harmful_segment_count": len(harmful_segments),
        "probability_available_count": probability_available_count,
        "rejection_reason_counts": _counter_dict(reason_counts),
        "dataset_rows": dataset_rows,
        "dataset_input_summary": dataset_input_summary,
        "post_cycle_dataset_rows": post_cycle_dataset_rows,
        "post_cycle_dataset_input_summary": post_cycle_dataset_input_summary,
        "coverage_warning_codes": coverage_warning_codes,
        "forecast_oos_calibration_report": forecast_oos_calibration_report,
        "top_rejected_segments": top_rejected_segments,
        "forecast_repair_queue": forecast_repair_queue,
        "forecast_repair_experiment_summary": forecast_repair_experiment_summary,
        "availability_blocker": availability_blocker,
    }


def build_observe_analytics_report(storage_dir: str | Path) -> dict[str, Any]:
    storage_path = Path(storage_dir)
    decision_path = _require_file(storage_path, _DECISION_JOURNAL_FILE)
    shadow_path = _require_file(storage_path, _SHADOW_OBSERVATIONS_FILE)
    latest_cycle = _latest_cycle_artifact(storage_path / "artifacts")
    safety_summary = {
        "execution_mode": latest_cycle.get("execution_mode"),
        "executor_dry_run": latest_cycle.get("executor_dry_run"),
        "live_allowed": latest_cycle.get("live_allowed"),
        "live_submit_attempts_in_cycle": latest_cycle.get("live_submit_attempts_in_cycle"),
        "executions_submitted": latest_cycle.get("executions_submitted"),
        "live_readiness_blockers": list(latest_cycle.get("monetization_live_readiness_blockers") or ()),
    }
    return {
        "schema_version": _SCHEMA_VERSION,
        "storage_dir": str(storage_path),
        "decision_summary": _decision_summary(decision_path),
        "shadow_summary": _shadow_summary(shadow_path),
        "latest_cycle": latest_cycle,
        "forecast_scorecard_summary": _forecast_scorecard_summary(latest_cycle),
        "safety_summary": safety_summary,
    }


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build a bounded observe analytics report from JSONL storage.")
    parser.add_argument("storage_dir", type=Path, help="Observe storage directory containing JSONL files.")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation level for stdout output.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    report = build_observe_analytics_report(args.storage_dir)
    print(json.dumps(report, indent=args.indent, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
