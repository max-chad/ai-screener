from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.validation.shadow_pnl import ShadowTradeObservation, shadow_trade_observation_from_dict

_SHADOW_OBSERVATIONS_FILE = "shadow_trade_observations.jsonl"


@dataclass(frozen=True, slots=True)
class ShadowPnlRollup:
    selected_cycle_ids: tuple[int, ...]
    shadow_observation_count: int
    trade_candidate_count: int
    blocked_count: int
    blocked_reason_counts: dict[str, int]
    family_rollups: list[dict[str, object]]
    market_rollups: list[dict[str, object]]
    entry_edge_distribution: dict[str, float | int]
    capacity_summary: dict[str, float]
    thin_evidence_families: list[str]

    def to_dict(self) -> dict[str, object]:
        return {
            "selected_cycle_ids": list(self.selected_cycle_ids),
            "shadow_observation_count": self.shadow_observation_count,
            "trade_candidate_count": self.trade_candidate_count,
            "blocked_count": self.blocked_count,
            "blocked_reason_counts": dict(self.blocked_reason_counts),
            "family_rollups": list(self.family_rollups),
            "market_rollups": list(self.market_rollups),
            "entry_edge_distribution": dict(self.entry_edge_distribution),
            "capacity_summary": dict(self.capacity_summary),
            "thin_evidence_families": list(self.thin_evidence_families),
        }


def _jsonl_path(path: str | Path) -> Path:
    candidate = Path(path)
    if candidate.is_dir():
        return candidate / _SHADOW_OBSERVATIONS_FILE
    return candidate


def _read_shadow_jsonl(path: Path) -> list[ShadowTradeObservation]:
    if not path.exists():
        return []
    rows: list[ShadowTradeObservation] = []
    with path.open("r", encoding="utf-8") as handle:
        for raw in handle:
            line = raw.strip()
            if not line:
                continue
            parsed = json.loads(line)
            if isinstance(parsed, dict):
                rows.append(shadow_trade_observation_from_dict(parsed))
    rows.sort(key=lambda row: (row.cycle_id, row.family, row.market_id, row.candidate_key))
    return rows


def load_shadow_trade_observations(path: str | Path, *, latest_n: int | None = None) -> list[ShadowTradeObservation]:
    observations = _read_shadow_jsonl(_jsonl_path(path))
    if latest_n is None:
        return observations
    if latest_n <= 0:
        return []
    selected_cycle_ids = set(sorted({row.cycle_id for row in observations})[-latest_n:])
    return [row for row in observations if row.cycle_id in selected_cycle_ids]


def _round6(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(value, 6)


def _mean(values: list[float]) -> float:
    if not values:
        return 0.0
    return _round6(sum(values) / len(values))


def _edge_distribution(values: list[float]) -> dict[str, float | int]:
    if not values:
        return {"count": 0, "min": 0.0, "p25": 0.0, "median": 0.0, "p75": 0.0, "max": 0.0, "mean": 0.0}
    ordered = sorted(value for value in values if math.isfinite(value))
    if not ordered:
        return {"count": 0, "min": 0.0, "p25": 0.0, "median": 0.0, "p75": 0.0, "max": 0.0, "mean": 0.0}
    last_index = len(ordered) - 1
    p25_index = math.floor(last_index * 0.25)
    p75_index = math.ceil(last_index * 0.75)
    return {
        "count": len(ordered),
        "min": _round6(ordered[0]),
        "p25": _round6(ordered[p25_index]),
        "median": _round6(float(statistics.median(ordered))),
        "p75": _round6(ordered[p75_index]),
        "max": _round6(ordered[-1]),
        "mean": _mean(ordered),
    }


def _blocked_reason_counts(rows: Sequence[ShadowTradeObservation]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        if row.observation_status == "observed":
            continue
        for reason in row.blocked_reasons:
            normalized = str(reason).strip()
            if normalized:
                counts[normalized] = counts.get(normalized, 0) + 1
    return {key: counts[key] for key in sorted(counts)}


def _rollups_by_key(rows: Sequence[ShadowTradeObservation], *, key_name: str) -> list[dict[str, object]]:
    grouped: dict[str, list[ShadowTradeObservation]] = {}
    for row in rows:
        key = str(getattr(row, key_name)).strip() or "unknown"
        grouped.setdefault(key, []).append(row)

    label = "family" if key_name == "family" else "market_id"
    rollups: list[dict[str, object]] = []
    for key in sorted(grouped):
        group = grouped[key]
        observed = [row for row in group if row.observation_status == "observed"]
        blocked = [row for row in group if row.observation_status != "observed"]
        rollups.append(
            {
                label: key,
                "observation_count": len(group),
                "trade_candidate_count": len(observed),
                "blocked_count": len(blocked),
                "requested_notional": _round6(sum(row.requested_notional for row in group)),
                "executable_notional": _round6(sum(row.executable_notional for row in group)),
                "mean_net_entry_edge_bps": _mean([row.net_entry_edge_bps for row in observed]),
            }
        )
    return rollups


def build_shadow_pnl_rollup(
    observations: Sequence[ShadowTradeObservation],
    *,
    min_family_observations: int = 3,
) -> ShadowPnlRollup:
    rows = sorted(observations, key=lambda row: (row.cycle_id, row.family, row.market_id, row.candidate_key))
    observed = [row for row in rows if row.observation_status == "observed"]
    blocked = [row for row in rows if row.observation_status != "observed"]
    selected_cycle_ids = tuple(sorted({row.cycle_id for row in rows}))
    requested_notional = _round6(sum(row.requested_notional for row in rows))
    executable_notional = _round6(sum(row.executable_notional for row in rows))
    executable_share = _round6(executable_notional / requested_notional) if requested_notional > 0.0 else 0.0
    family_rollups = _rollups_by_key(rows, key_name="family")
    market_rollups = _rollups_by_key(rows, key_name="market_id")
    thin_floor = max(1, int(min_family_observations))
    thin_evidence_families = [
        str(row["family"])
        for row in family_rollups
        if int(row["observation_count"]) < thin_floor
    ]
    return ShadowPnlRollup(
        selected_cycle_ids=selected_cycle_ids,
        shadow_observation_count=len(rows),
        trade_candidate_count=len(observed),
        blocked_count=len(blocked),
        blocked_reason_counts=_blocked_reason_counts(rows),
        family_rollups=family_rollups,
        market_rollups=market_rollups,
        entry_edge_distribution=_edge_distribution([row.net_entry_edge_bps for row in observed]),
        capacity_summary={
            "requested_notional": requested_notional,
            "executable_notional": executable_notional,
            "executable_notional_share": executable_share,
        },
        thin_evidence_families=thin_evidence_families,
    )


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Roll up shadow trade entry-edge observations from JSONL storage.")
    parser.add_argument("path", type=Path, help="Storage directory or shadow_trade_observations.jsonl path.")
    parser.add_argument("--latest-n", type=int, default=None, dest="latest_n")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation level for stdout output.")
    parser.add_argument("--min-family-observations", type=int, default=3)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    observations = load_shadow_trade_observations(args.path, latest_n=args.latest_n)
    rollup = build_shadow_pnl_rollup(observations, min_family_observations=args.min_family_observations)
    print(json.dumps(rollup.to_dict(), indent=args.indent, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
