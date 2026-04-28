from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from src.reporting.cycle_artifacts import CycleArtifact, load_cycle_artifacts

_LABEL_PRIORITY = {
    "candidate_live_canary": 0,
    "positive_watch": 1,
    "negative_edge_kill": 2,
    "noisy_monitor": 3,
    "insufficient_evidence": 4,
}


@dataclass(slots=True, frozen=True)
class MonetizationSafetySummary:
    live_submit_attempts_in_cycle: int
    executions_submitted: int
    live_allowed: int
    live_readiness_blockers: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "live_submit_attempts_in_cycle": self.live_submit_attempts_in_cycle,
            "executions_submitted": self.executions_submitted,
            "live_allowed": self.live_allowed,
            "live_readiness_blockers": list(self.live_readiness_blockers),
        }


@dataclass(slots=True, frozen=True)
class MonetizationSegmentRollup:
    segment_id: str
    latest_label: str
    recommended_action: str
    observed_cycle_count: int
    first_cycle_id: int
    latest_cycle_id: int
    label_counts: Mapping[str, int]
    latest_sample_count: int
    latest_resolved_or_markout_sample_count: int
    latest_resolved_count: int
    latest_entry_edge_mean_bps: float | None
    latest_net_pnl_mean: float | None
    latest_net_pnl_median: float | None
    latest_markout_observed_count_by_horizon: Mapping[str, int]
    latest_markout_mean_bps_by_horizon: Mapping[str, float]
    latest_gate_failures: tuple[str, ...]
    trend_flags: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "segment_id": self.segment_id,
            "latest_label": self.latest_label,
            "recommended_action": self.recommended_action,
            "observed_cycle_count": self.observed_cycle_count,
            "first_cycle_id": self.first_cycle_id,
            "latest_cycle_id": self.latest_cycle_id,
            "label_counts": dict(self.label_counts),
            "latest_sample_count": self.latest_sample_count,
            "latest_resolved_or_markout_sample_count": self.latest_resolved_or_markout_sample_count,
            "latest_resolved_count": self.latest_resolved_count,
            "latest_entry_edge_mean_bps": self.latest_entry_edge_mean_bps,
            "latest_net_pnl_mean": self.latest_net_pnl_mean,
            "latest_net_pnl_median": self.latest_net_pnl_median,
            "latest_markout_observed_count_by_horizon": dict(self.latest_markout_observed_count_by_horizon),
            "latest_markout_mean_bps_by_horizon": dict(self.latest_markout_mean_bps_by_horizon),
            "latest_gate_failures": list(self.latest_gate_failures),
            "trend_flags": list(self.trend_flags),
        }


@dataclass(slots=True, frozen=True)
class MonetizationOperatorReport:
    version: int
    advisory_only: bool
    not_for_runtime_policy: bool
    cycle_ids: tuple[int, ...]
    safety: MonetizationSafetySummary
    segments: tuple[MonetizationSegmentRollup, ...]
    candidate_live_canary_segments: tuple[str, ...]
    positive_watch_segments: tuple[str, ...]
    negative_edge_segments: tuple[str, ...]
    noisy_monitor_segments: tuple[str, ...]
    insufficient_evidence_segments: tuple[str, ...]
    action_plan: Mapping[str, object]

    def to_dict(self) -> dict[str, object]:
        return {
            "version": self.version,
            "advisory_only": self.advisory_only,
            "not_for_runtime_policy": self.not_for_runtime_policy,
            "cycle_ids": list(self.cycle_ids),
            "cycle_count": len(self.cycle_ids),
            "safety": self.safety.to_dict(),
            "candidate_live_canary_segments": list(self.candidate_live_canary_segments),
            "positive_watch_segments": list(self.positive_watch_segments),
            "negative_edge_segments": list(self.negative_edge_segments),
            "noisy_monitor_segments": list(self.noisy_monitor_segments),
            "insufficient_evidence_segments": list(self.insufficient_evidence_segments),
            "segments": [row.to_dict() for row in self.segments],
            "action_plan": dict(self.action_plan),
        }


def _payload(cycle: CycleArtifact | Mapping[str, Any]) -> Mapping[str, Any]:
    if isinstance(cycle, CycleArtifact):
        return cycle.payload
    return cycle


def _safe_int(value: object, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    if not math.isfinite(numeric):
        return default
    return int(numeric)


def _safe_float(value: object) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        numeric = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(numeric):
        return None
    return numeric


def _string_list(value: object) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple, set)):
        return ()
    cleaned = tuple(str(item).strip() for item in value if str(item).strip())
    return tuple(sorted(dict.fromkeys(cleaned)))


def _string_counter(value: object) -> Counter[str]:
    counter: Counter[str] = Counter()
    if isinstance(value, Mapping):
        for key, count in value.items():
            name = str(key).strip()
            if not name:
                continue
            counter[name] += max(0, _safe_int(count))
    return counter


def _numeric_map(value: object) -> dict[str, float]:
    result: dict[str, float] = {}
    if not isinstance(value, Mapping):
        return result
    for key, raw in value.items():
        numeric = _safe_float(raw)
        if numeric is not None:
            result[str(key)] = round(numeric, 6)
    return dict(sorted(result.items()))


def _int_map(value: object) -> dict[str, int]:
    result: dict[str, int] = {}
    if not isinstance(value, Mapping):
        return result
    for key, raw in value.items():
        result[str(key)] = max(0, _safe_int(raw))
    return dict(sorted(result.items()))


def _trend_flags(markout_means: Mapping[str, float]) -> tuple[str, ...]:
    flags: list[str] = []
    markout_30m = _safe_float(markout_means.get("30m"))
    markout_2h = _safe_float(markout_means.get("2h"))
    if markout_30m is None and markout_2h is None:
        flags.append("markout_missing")
    elif markout_30m is not None and markout_2h is not None:
        if markout_30m > 0 and markout_2h < 0:
            flags.append("decays_after_30m")
        elif markout_30m > 0 and markout_2h > 0:
            flags.append("positive_30m_and_2h")
        elif markout_30m < 0 and markout_2h < 0:
            flags.append("negative_30m_and_2h")
        elif markout_30m < 0 and markout_2h > 0:
            flags.append("late_reversal_positive")
    return tuple(flags)


def _cycle_id(payload: Mapping[str, Any], fallback: int) -> int:
    return _safe_int(payload.get("cycle_id"), fallback)


def _normalize_cycles(
    cycles: Iterable[CycleArtifact | Mapping[str, Any]], *, latest_n: int | None
) -> tuple[Mapping[str, Any], ...]:
    payloads = tuple(_payload(cycle) for cycle in cycles)
    ordered = tuple(sorted(enumerate(payloads), key=lambda item: (_cycle_id(item[1], item[0]), item[0])))
    normalized = tuple(payload for _, payload in ordered)
    if latest_n is not None:
        if isinstance(latest_n, bool) or latest_n <= 0:
            raise ValueError("latest_n must be a positive integer when provided")
        normalized = normalized[-latest_n:]
    return normalized


def _build_segment_rollups(cycles: Sequence[Mapping[str, Any]]) -> tuple[MonetizationSegmentRollup, ...]:
    grouped: dict[str, list[tuple[int, Mapping[str, Any]]]] = {}
    for index, payload in enumerate(cycles):
        cycle_id = _cycle_id(payload, index)
        raw_segments = payload.get("monetization_candidate_segments", [])
        if not isinstance(raw_segments, Sequence) or isinstance(raw_segments, (str, bytes)):
            continue
        for raw_segment in raw_segments:
            if not isinstance(raw_segment, Mapping):
                continue
            segment_id = str(raw_segment.get("segment_id", "")).strip()
            if not segment_id:
                continue
            grouped.setdefault(segment_id, []).append((cycle_id, raw_segment))

    rollups: list[MonetizationSegmentRollup] = []
    for segment_id, rows in grouped.items():
        ordered_rows = sorted(rows, key=lambda item: item[0])
        latest_cycle_id, latest = ordered_rows[-1]
        latest_label = str(latest.get("profitability_label", "unknown")).strip() or "unknown"
        label_counts: Counter[str] = Counter(
            str(row.get("profitability_label", "unknown")).strip() or "unknown" for _, row in ordered_rows
        )
        markout_means = _numeric_map(latest.get("markout_mean_bps_by_horizon"))
        rollups.append(
            MonetizationSegmentRollup(
                segment_id=segment_id,
                latest_label=latest_label,
                recommended_action=str(latest.get("recommended_action", "")).strip(),
                observed_cycle_count=len(ordered_rows),
                first_cycle_id=ordered_rows[0][0],
                latest_cycle_id=latest_cycle_id,
                label_counts=dict(sorted(label_counts.items())),
                latest_sample_count=_safe_int(latest.get("sample_count")),
                latest_resolved_or_markout_sample_count=_safe_int(
                    latest.get("resolved_or_markout_sample_count")
                ),
                latest_resolved_count=_safe_int(latest.get("resolved_count")),
                latest_entry_edge_mean_bps=_safe_float(latest.get("entry_edge_mean_bps")),
                latest_net_pnl_mean=_safe_float(latest.get("net_pnl_mean")),
                latest_net_pnl_median=_safe_float(latest.get("net_pnl_median")),
                latest_markout_observed_count_by_horizon=_int_map(
                    latest.get("markout_observed_count_by_horizon")
                ),
                latest_markout_mean_bps_by_horizon=markout_means,
                latest_gate_failures=_string_list(latest.get("gate_failures")),
                trend_flags=_trend_flags(markout_means),
            )
        )

    return tuple(
        sorted(
            rollups,
            key=lambda row: (
                _LABEL_PRIORITY.get(row.latest_label, 99),
                -row.latest_resolved_or_markout_sample_count,
                -row.latest_sample_count,
                row.segment_id,
            ),
        )
    )


def _segments_with_label(segments: Iterable[MonetizationSegmentRollup], label: str) -> tuple[str, ...]:
    return tuple(row.segment_id for row in segments if row.latest_label == label)


def _build_safety(cycles: Sequence[Mapping[str, Any]]) -> MonetizationSafetySummary:
    blocker_counts: Counter[str] = Counter()
    for payload in cycles:
        raw_blockers = payload.get("monetization_live_readiness_blockers")
        if isinstance(raw_blockers, Mapping):
            blocker_counts.update(_string_counter(raw_blockers))
        else:
            for blocker in _string_list(raw_blockers):
                blocker_counts[blocker] += 1
    blockers = tuple(sorted(blocker_counts))
    return MonetizationSafetySummary(
        live_submit_attempts_in_cycle=sum(_safe_int(row.get("live_submit_attempts_in_cycle")) for row in cycles),
        executions_submitted=sum(_safe_int(row.get("executions_submitted")) for row in cycles),
        live_allowed=sum(_safe_int(row.get("live_allowed")) for row in cycles),
        live_readiness_blockers=blockers,
    )


def _build_action_plan(
    *,
    candidate_live_canary_segments: Sequence[str],
    positive_watch_segments: Sequence[str],
    negative_edge_segments: Sequence[str],
    safety: MonetizationSafetySummary,
) -> dict[str, object]:
    blockers = ["do_not_enable_live_from_report"]
    if safety.live_submit_attempts_in_cycle:
        blockers.append("unexpected_live_submit_attempts_detected")
    if safety.executions_submitted:
        blockers.append("unexpected_executions_submitted_detected")
    if safety.live_allowed:
        blockers.append("unexpected_live_allowed_detected")
    blockers.extend(safety.live_readiness_blockers)

    if candidate_live_canary_segments:
        next_action = "manual_review_required_before_tiny_canary"
    elif positive_watch_segments:
        next_action = "collect_more_markout_then_recheck_positive_watch"
    elif negative_edge_segments:
        next_action = "prioritize_kill_list_and_search_new_segments"
    else:
        next_action = "continue_observe_only_evidence_collection"

    return {
        "live_canary_allowed": False,
        "blockers": sorted(dict.fromkeys(blockers)),
        "next_action": next_action,
    }


def build_monetization_operator_report(
    cycles: Iterable[CycleArtifact | Mapping[str, Any]], *, latest_n: int | None = None
) -> MonetizationOperatorReport:
    normalized_cycles = _normalize_cycles(cycles, latest_n=latest_n)
    cycle_ids = tuple(_cycle_id(payload, index) for index, payload in enumerate(normalized_cycles))
    safety = _build_safety(normalized_cycles)
    segments = _build_segment_rollups(normalized_cycles)
    candidate_live_canary_segments = _segments_with_label(segments, "candidate_live_canary")
    positive_watch_segments = _segments_with_label(segments, "positive_watch")
    negative_edge_segments = _segments_with_label(segments, "negative_edge_kill")
    noisy_monitor_segments = _segments_with_label(segments, "noisy_monitor")
    insufficient_evidence_segments = _segments_with_label(segments, "insufficient_evidence")

    return MonetizationOperatorReport(
        version=1,
        advisory_only=True,
        not_for_runtime_policy=True,
        cycle_ids=cycle_ids,
        safety=safety,
        segments=segments,
        candidate_live_canary_segments=candidate_live_canary_segments,
        positive_watch_segments=positive_watch_segments,
        negative_edge_segments=negative_edge_segments,
        noisy_monitor_segments=noisy_monitor_segments,
        insufficient_evidence_segments=insufficient_evidence_segments,
        action_plan=_build_action_plan(
            candidate_live_canary_segments=candidate_live_canary_segments,
            positive_watch_segments=positive_watch_segments,
            negative_edge_segments=negative_edge_segments,
            safety=safety,
        ),
    )


def _fmt_float(value: float | None, suffix: str = "") -> str:
    if value is None:
        return "n/a"
    return f"{value:.2f}{suffix}"


def render_monetization_operator_report_markdown(report: MonetizationOperatorReport, *, top_n: int = 8) -> str:
    payload = report.to_dict()
    lines = [
        "## Monetization operator report",
        f"cycles: {', '.join(str(cycle_id) for cycle_id in report.cycle_ids) or 'none'}",
        f"candidate_live_canary: {len(report.candidate_live_canary_segments)}",
        f"positive_watch: {len(report.positive_watch_segments)}",
        f"negative_edge: {len(report.negative_edge_segments)}",
        f"noisy_monitor: {len(report.noisy_monitor_segments)}",
        f"insufficient_evidence: {len(report.insufficient_evidence_segments)}",
        "",
        "Safety:",
        f"- live_submit_attempts_in_cycle: {report.safety.live_submit_attempts_in_cycle}",
        f"- executions_submitted: {report.safety.executions_submitted}",
        f"- live_allowed: {report.safety.live_allowed}",
        "",
        "Action plan:",
        f"- live_canary_allowed: {str(payload['action_plan']['live_canary_allowed']).lower()}",
        f"- next_action: {payload['action_plan']['next_action']}",
        f"- blockers: {', '.join(payload['action_plan']['blockers'])}",
        "",
        "Top segments:",
    ]
    if not report.segments:
        lines.append("- none")
        return "\n".join(lines)

    for row in report.segments[:top_n]:
        markout_30m = row.latest_markout_mean_bps_by_horizon.get("30m")
        markout_2h = row.latest_markout_mean_bps_by_horizon.get("2h")
        flags = ",".join(row.trend_flags) or "none"
        lines.append(
            "- "
            f"{row.segment_id}: {row.latest_label}; "
            f"samples={row.latest_sample_count}; "
            f"evidence={row.latest_resolved_or_markout_sample_count}; "
            f"30m={_fmt_float(markout_30m, 'bps')}; "
            f"2h={_fmt_float(markout_2h, 'bps')}; "
            f"flags={flags}; "
            f"action={row.recommended_action or 'n/a'}"
        )
    return "\n".join(lines)


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build an advisory monetization report from cycle artifacts.")
    parser.add_argument("artifacts_dir", type=Path)
    parser.add_argument("--latest-n", type=int, default=6, dest="latest_n")
    parser.add_argument("--format", choices=("json", "markdown"), default="markdown")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    artifacts = load_cycle_artifacts(args.artifacts_dir, latest_n=args.latest_n)
    report = build_monetization_operator_report(artifacts)
    if args.format == "json":
        print(json.dumps(report.to_dict(), ensure_ascii=False, sort_keys=True, indent=2))
    else:
        print(render_monetization_operator_report_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
