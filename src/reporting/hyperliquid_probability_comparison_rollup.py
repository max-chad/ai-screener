from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

SCHEMA = "hyperliquid_probability_comparison_rollup_v1"
_SOURCE_SCHEMA = "hyperliquid_probability_market_comparison_v1"
_ARTIFACT_RE = re.compile(r"^hyperliquid-probability-comparison-cycle-(\d+)\.json$")
_REQUIRED_GUARDRAILS = {
    "advisory_only": True,
    "compare_only": True,
    "not_for_runtime_policy": True,
    "generates_signals": False,
    "all_mids_executable_evidence": False,
}


@dataclass(slots=True, frozen=True)
class HyperliquidProbabilityComparisonRollup:
    cycle_ids: tuple[int, ...]
    artifact_count: int
    evidence_complete: bool
    invalid_artifacts_by_cycle: Mapping[int, tuple[str, ...]]
    skipped_artifact_files: tuple[str, ...]
    row_count: int
    available_count: int
    unavailable_count: int
    unavailable_reason_counts: Mapping[str, int]
    positive_buy_gap_count: int
    positive_sell_gap_count: int
    positive_after_cost_count: int
    max_forecast_minus_mid_bps: float | None
    max_buy_gap_bps: float | None
    max_sell_gap_bps: float | None
    max_after_cost_edge_bps: float | None
    top_edges: tuple[Mapping[str, object], ...]
    source_guardrail_violation_count: int
    evidence_issue_counts: Mapping[str, int]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": SCHEMA,
            "version": 1,
            "advisory_only": True,
            "compare_only": True,
            "not_for_runtime_policy": True,
            "generates_signals": False,
            "all_mids_executable_evidence": False,
            "cycle_ids": list(self.cycle_ids),
            "artifact_count": self.artifact_count,
            "evidence_complete": self.evidence_complete,
            "invalid_artifacts_by_cycle": {
                str(cycle_id): list(reasons) for cycle_id, reasons in sorted(self.invalid_artifacts_by_cycle.items())
            },
            "skipped_artifact_files": list(self.skipped_artifact_files),
            "row_count": self.row_count,
            "available_count": self.available_count,
            "unavailable_count": self.unavailable_count,
            "unavailable_reason_counts": dict(self.unavailable_reason_counts),
            "positive_buy_gap_count": self.positive_buy_gap_count,
            "positive_sell_gap_count": self.positive_sell_gap_count,
            "positive_after_cost_count": self.positive_after_cost_count,
            "max_forecast_minus_mid_bps": self.max_forecast_minus_mid_bps,
            "max_buy_gap_bps": self.max_buy_gap_bps,
            "max_sell_gap_bps": self.max_sell_gap_bps,
            "max_after_cost_edge_bps": self.max_after_cost_edge_bps,
            "top_edges": [dict(row) for row in self.top_edges],
            "source_guardrail_violation_count": self.source_guardrail_violation_count,
            "evidence_issue_counts": dict(self.evidence_issue_counts),
        }


def rollup_hyperliquid_probability_comparison_artifacts(
    artifacts_dir: str | Path,
    *,
    latest_n: int | None = None,
) -> HyperliquidProbabilityComparisonRollup:
    artifact_pairs, skipped_files = _load_artifact_payloads(Path(artifacts_dir), latest_n=latest_n)
    return build_hyperliquid_probability_comparison_rollup(artifact_pairs, skipped_artifact_files=skipped_files)


def build_hyperliquid_probability_comparison_rollup(
    artifacts: Iterable[tuple[int, Mapping[str, object] | object]],
    *,
    skipped_artifact_files: Iterable[str] = (),
    top_n: int = 5,
) -> HyperliquidProbabilityComparisonRollup:
    normalized = tuple((int(cycle_id), payload) for cycle_id, payload in artifacts)
    cycle_ids = tuple(cycle_id for cycle_id, _payload in normalized)
    invalid: dict[int, tuple[str, ...]] = {}
    unavailable_reasons: Counter[str] = Counter()
    top_edges: list[dict[str, object]] = []
    row_count = 0
    available_count = 0
    unavailable_count = 0
    positive_buy_gap_count = 0
    positive_sell_gap_count = 0
    positive_after_cost_count = 0
    max_forecast_minus_mid_bps: float | None = None
    max_buy_gap_bps: float | None = None
    max_sell_gap_bps: float | None = None
    max_after_cost_edge_bps: float | None = None
    source_guardrail_violation_count = 0
    evidence_issue_counts: Counter[str] = Counter()

    for cycle_id, payload in normalized:
        reasons = _artifact_invalid_reasons(payload)
        if reasons:
            invalid[cycle_id] = tuple(reasons)
            evidence_issue_counts.update(reasons)
            if "source_guardrail_violation" in reasons:
                source_guardrail_violation_count += 1
        if not isinstance(payload, Mapping):
            continue

        unavailable_reasons.update(_count_mapping(payload.get("unavailable_reason_counts")))
        if reasons:
            continue
        if payload.get("schema") == _SOURCE_SCHEMA:
            row_count += _coerce_count(payload.get("row_count"))
            available_count += _coerce_count(payload.get("available_count"))
            unavailable_count += _coerce_count(payload.get("unavailable_count"))

        for row in _row_mappings(payload):
            forecast_minus_mid = _finite_float(row.get("forecast_minus_mid_bps"))
            buy_gap = _finite_float(row.get("buy_gap_bps"))
            sell_gap = _finite_float(row.get("sell_gap_bps"))
            after_cost_edge = _finite_float(row.get("after_cost_edge_bps"))
            max_forecast_minus_mid_bps = _max_optional(max_forecast_minus_mid_bps, forecast_minus_mid)
            max_buy_gap_bps = _max_optional(max_buy_gap_bps, buy_gap)
            max_sell_gap_bps = _max_optional(max_sell_gap_bps, sell_gap)
            max_after_cost_edge_bps = _max_optional(max_after_cost_edge_bps, after_cost_edge)
            if buy_gap is not None and buy_gap > 0:
                positive_buy_gap_count += 1
            if sell_gap is not None and sell_gap > 0:
                positive_sell_gap_count += 1
            if row.get("positive_after_cost") is True:
                positive_after_cost_count += 1
            if forecast_minus_mid is not None:
                top_edges.append(
                    {
                        "cycle_id": cycle_id,
                        "venue_market_id": str(row.get("venue_market_id", "") or ""),
                        "asset_id": str(row.get("asset_id", "") or ""),
                        "side": str(row.get("side", "") or ""),
                        "forecast_minus_mid_bps": round(forecast_minus_mid, 6),
                        "buy_gap_bps": round(buy_gap, 6) if buy_gap is not None else None,
                        "sell_gap_bps": round(sell_gap, 6) if sell_gap is not None else None,
                        "positive_after_cost": row.get("positive_after_cost") is True,
                        "positive_after_cost_side": str(row.get("positive_after_cost_side", "") or ""),
                        "after_cost_edge_bps": round(after_cost_edge, 6) if after_cost_edge is not None else None,
                        "advisory_only": True,
                        "compare_only": True,
                        "not_for_runtime_policy": True,
                    }
                )

    top_edges = sorted(top_edges, key=lambda row: (-abs(float(row["forecast_minus_mid_bps"])), int(row["cycle_id"]), str(row["asset_id"])))[:top_n]
    skipped = tuple(sorted(str(name) for name in skipped_artifact_files))
    if skipped:
        evidence_issue_counts["skipped_artifact_files"] += len(skipped)
    if not normalized:
        evidence_issue_counts["no_artifacts_selected"] += 1
    return HyperliquidProbabilityComparisonRollup(
        cycle_ids=cycle_ids,
        artifact_count=len(normalized),
        evidence_complete=not evidence_issue_counts,
        invalid_artifacts_by_cycle=invalid,
        skipped_artifact_files=skipped,
        row_count=row_count,
        available_count=available_count,
        unavailable_count=unavailable_count,
        unavailable_reason_counts=dict(sorted(unavailable_reasons.items())),
        positive_buy_gap_count=positive_buy_gap_count,
        positive_sell_gap_count=positive_sell_gap_count,
        positive_after_cost_count=positive_after_cost_count,
        max_forecast_minus_mid_bps=_round_optional(max_forecast_minus_mid_bps),
        max_buy_gap_bps=_round_optional(max_buy_gap_bps),
        max_sell_gap_bps=_round_optional(max_sell_gap_bps),
        max_after_cost_edge_bps=_round_optional(max_after_cost_edge_bps),
        top_edges=tuple(top_edges),
        source_guardrail_violation_count=source_guardrail_violation_count,
        evidence_issue_counts=dict(sorted(evidence_issue_counts.items())),
    )


def _load_artifact_payloads(
    artifacts_dir: Path,
    *,
    latest_n: int | None,
) -> tuple[tuple[tuple[int, Mapping[str, object] | object], ...], tuple[str, ...]]:
    pairs: list[tuple[int, Mapping[str, object] | object]] = []
    skipped: list[str] = []
    for path in sorted(artifacts_dir.glob("hyperliquid-probability-comparison-cycle-*.json")):
        match = _ARTIFACT_RE.match(path.name)
        if not match:
            skipped.append(path.name)
            continue
        cycle_id = int(match.group(1))
        try:
            payload: object = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            payload = None
        pairs.append((cycle_id, payload))
    pairs.sort(key=lambda item: item[0])
    if latest_n is not None:
        if latest_n <= 0:
            pairs = []
        else:
            pairs = pairs[-latest_n:]
    return tuple(pairs), tuple(sorted(skipped))


def _artifact_invalid_reasons(payload: object) -> list[str]:
    if not isinstance(payload, Mapping):
        return ["payload_not_object"]
    reasons: list[str] = []
    if payload.get("schema") != _SOURCE_SCHEMA:
        reasons.append("invalid_schema")
    elif any(payload.get(key) is not expected for key, expected in _REQUIRED_GUARDRAILS.items()):
        reasons.append("source_guardrail_violation")
    return reasons


def _row_mappings(payload: Mapping[str, object]) -> list[Mapping[str, object]]:
    rows = payload.get("rows", [])
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, Mapping)]


def _count_mapping(value: object) -> dict[str, int]:
    if not isinstance(value, Mapping):
        return {}
    result: dict[str, int] = {}
    for key, raw_count in value.items():
        count = _coerce_count(raw_count)
        if count > 0:
            result[str(key)] = count
    return result


def _coerce_count(value: object) -> int:
    if isinstance(value, bool):
        return 0
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return number if number > 0 else 0


def _finite_float(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _max_optional(current: float | None, value: float | None) -> float | None:
    if value is None:
        return current
    if current is None:
        return value
    return max(current, value)


def _round_optional(value: float | None) -> float | None:
    return round(value, 6) if value is not None else None


def format_hyperliquid_probability_comparison_rollup_markdown(
    rollup: HyperliquidProbabilityComparisonRollup,
) -> str:
    payload = rollup.to_dict()
    cycle_ids = ", ".join(str(cycle_id) for cycle_id in payload["cycle_ids"]) or "none"
    lines = [
        "# Hyperliquid probability comparison rollup",
        "",
        f"- schema: `{payload['schema']}`",
        f"- advisory_only: `{_json_bool(payload['advisory_only'])}`",
        f"- compare_only: `{_json_bool(payload['compare_only'])}`",
        f"- not_for_runtime_policy: `{_json_bool(payload['not_for_runtime_policy'])}`",
        f"- generates_signals: `{_json_bool(payload['generates_signals'])}`",
        f"- all_mids_executable_evidence: `{_json_bool(payload['all_mids_executable_evidence'])}`",
        f"- cycle_ids: `{cycle_ids}`",
        f"- artifact_count: `{payload['artifact_count']}`",
        f"- evidence_complete: `{_json_bool(payload['evidence_complete'])}`",
        f"- row_count: `{payload['row_count']}`",
        f"- available_count: `{payload['available_count']}`",
        f"- unavailable_count: `{payload['unavailable_count']}`",
        f"- positive_buy_gap_count: `{payload['positive_buy_gap_count']}`",
        f"- positive_sell_gap_count: `{payload['positive_sell_gap_count']}`",
        f"- positive_after_cost_count: `{payload['positive_after_cost_count']}`",
        f"- max_forecast_minus_mid_bps: `{payload['max_forecast_minus_mid_bps']}`",
        f"- max_buy_gap_bps: `{payload['max_buy_gap_bps']}`",
        f"- max_sell_gap_bps: `{payload['max_sell_gap_bps']}`",
        f"- max_after_cost_edge_bps: `{payload['max_after_cost_edge_bps']}`",
        "",
        "## Unavailable reasons",
    ]
    reason_counts = payload["unavailable_reason_counts"]
    if isinstance(reason_counts, Mapping) and reason_counts:
        lines.extend(f"- {reason}: `{count}`" for reason, count in sorted(reason_counts.items()))
    else:
        lines.append("- none: `0`")
    lines.extend(["", "## Top edges"])
    top_edges = payload["top_edges"]
    if isinstance(top_edges, list) and top_edges:
        for row in top_edges:
            if not isinstance(row, Mapping):
                continue
            lines.append(
                "- "
                f"cycle_id=`{row.get('cycle_id')}` "
                f"venue_market_id=`{row.get('venue_market_id')}` "
                f"asset_id=`{row.get('asset_id')}` "
                f"side=`{row.get('side')}` "
                f"forecast_minus_mid_bps=`{row.get('forecast_minus_mid_bps')}` "
                f"buy_gap_bps=`{row.get('buy_gap_bps')}` "
                f"sell_gap_bps=`{row.get('sell_gap_bps')}` "
                f"positive_after_cost=`{_json_bool(row.get('positive_after_cost'))}` "
                f"after_cost_edge_bps=`{row.get('after_cost_edge_bps')}`"
            )
    else:
        lines.append("- none")
    invalid = payload["invalid_artifacts_by_cycle"]
    skipped = payload["skipped_artifact_files"]
    issue_counts = payload["evidence_issue_counts"]
    if invalid or skipped or issue_counts:
        lines.extend(["", "## Evidence issues"])
        if isinstance(issue_counts, Mapping):
            for issue, count in sorted(issue_counts.items()):
                lines.append(f"- issue_count `{issue}`: `{count}`")
        if isinstance(invalid, Mapping):
            for cycle_id, reasons in sorted(invalid.items()):
                reason_text = ", ".join(str(reason) for reason in reasons) if isinstance(reasons, list) else str(reasons)
                lines.append(f"- cycle `{cycle_id}`: `{reason_text}`")
        if isinstance(skipped, list):
            for name in skipped:
                lines.append(f"- skipped_file: `{name}`")
    return "\n".join(lines) + "\n"


def _json_bool(value: object) -> str:
    return "true" if value is True else "false" if value is False else str(value)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Roll up existing Hyperliquid probability comparison artifacts.")
    parser.add_argument("artifacts_dir", type=Path)
    parser.add_argument("--latest-n", type=int, default=None, dest="latest_n")
    parser.add_argument("--indent", type=int, default=2, help="JSON indentation level for stdout output.")
    parser.add_argument("--format", choices=("json", "markdown"), default="json", dest="output_format")
    parser.add_argument(
        "--strict-evidence",
        action="store_true",
        help="Return a non-zero exit code when selected artifact evidence is incomplete.",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    rollup = rollup_hyperliquid_probability_comparison_artifacts(args.artifacts_dir, latest_n=args.latest_n)
    if args.output_format == "markdown":
        print(format_hyperliquid_probability_comparison_rollup_markdown(rollup), end="")
    else:
        print(json.dumps(rollup.to_dict(), indent=args.indent, sort_keys=True))
    if args.strict_evidence and not rollup.evidence_complete:
        print("incomplete hyperliquid probability comparison evidence", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
