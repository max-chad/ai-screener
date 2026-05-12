from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

_DECISION_JOURNAL_FILE = "decision_journal.jsonl"
_SHADOW_OBSERVATIONS_FILE = "shadow_trade_observations.jsonl"
_HORIZONS = ("5m", "15m", "30m", "1h", "2h", "4h", "24h")
_SCHEMA_VERSION = 1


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


def _decision_summary(path: Path) -> dict[str, Any]:
    row_count = 0
    cycles: set[int] = set()
    markets: set[str] = set()
    family_counts: Counter[str] = Counter()
    decision_counts: Counter[str] = Counter()
    live_reason_counts: Counter[str] = Counter()
    high_score_blocked_count = 0
    missing_probability_count = 0
    nonzero_ev_count = 0
    nonzero_edge_count = 0
    first_ts: float | None = None
    last_ts: float | None = None

    for row in _read_jsonl(path):
        row_count += 1
        cycle_id = row.get("cycle_id")
        if isinstance(cycle_id, int):
            cycles.add(cycle_id)
        market_id = str(row.get("market_id") or "").strip()
        if market_id:
            markets.add(market_id)
        family_counts[str(row.get("family") or "unknown")] += 1
        decision_counts[str(row.get("decision") or "unknown")] += 1
        if not row.get("live_allowed"):
            for reason in str(row.get("live_reason") or "").split(","):
                reason = reason.strip()
                if reason:
                    live_reason_counts[reason] += 1
        score = _finite_float(row.get("validation_score")) or 0.0
        if score >= 0.85 and not row.get("live_allowed"):
            high_score_blocked_count += 1
        probability_values = (
            row.get("forecast_probability"),
            row.get("model_probability"),
            row.get("predicted_probability"),
            row.get("hybrid_probability"),
        )
        if not any(_finite_float(value) for value in probability_values):
            missing_probability_count += 1
        if _finite_float(row.get("ev")) not in (None, 0.0):
            nonzero_ev_count += 1
        if _finite_float(row.get("edge_bps")) not in (None, 0.0):
            nonzero_edge_count += 1
        ts = _finite_float(row.get("decision_ts"))
        if ts is not None:
            first_ts = ts if first_ts is None else min(first_ts, ts)
            last_ts = ts if last_ts is None else max(last_ts, ts)

    return {
        "row_count": row_count,
        "cycle_count": len(cycles),
        "unique_market_count": len(markets),
        "first_decision_ts": first_ts,
        "last_decision_ts": last_ts,
        "family_counts": _counter_dict(family_counts),
        "decision_counts": _counter_dict(decision_counts),
        "live_reason_counts": _counter_dict(live_reason_counts),
        "high_score_blocked_count": high_score_blocked_count,
        "missing_probability_count": missing_probability_count,
        "nonzero_ev_count": nonzero_ev_count,
        "nonzero_edge_count": nonzero_edge_count,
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
