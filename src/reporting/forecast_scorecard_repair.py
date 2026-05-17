from __future__ import annotations

import math
from typing import Any, Mapping

_REPAIR_LABEL = "run_market_baseline_calibration_shadow_experiment_offline"


def _safe_text(raw: object) -> str:
    return str(raw or "").strip()


def _safe_int(raw: object, default: int = 0) -> int:
    try:
        return int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _safe_float(raw: object) -> float | None:
    try:
        value = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return round(value, 6)


def _segment_key(family: str, horizon: int) -> str:
    return f"{family}@{horizon}"


def _scorecard_metric(scorecard: object, name: str) -> float | None:
    evaluation = getattr(scorecard, "evaluation", None)
    if evaluation is None:
        return None
    return _safe_float(getattr(evaluation, name, None))


def _gap(value: float | None) -> float | None:
    if value is None:
        return None
    return round(max(0.0, -value), 6)


def _net_pnl_delta(scorecard: object) -> float | None:
    baseline = _scorecard_metric(scorecard, "mean_baseline_net_pnl_bps")
    hybrid = _scorecard_metric(scorecard, "mean_hybrid_net_pnl_bps")
    if baseline is None or hybrid is None:
        return None
    return round(hybrid - baseline, 6)


def _primary_gap(gaps: Mapping[str, float | None]) -> str | None:
    positive = {key: value for key, value in gaps.items() if value is not None and value > 0.0}
    if not positive:
        return None
    return max(positive.items(), key=lambda item: (item[1], item[0]))[0]


def _shadow_gap_reductions(shadow: object) -> dict[str, float]:
    reductions: dict[str, float] = {}
    pairs = (
        ("brier_improvement_gap_reduction", "current_brier_improvement_gap", "shadow_brier_improvement_gap"),
        ("log_loss_improvement_gap_reduction", "current_log_loss_improvement_gap", "shadow_log_loss_improvement_gap"),
        ("net_pnl_delta_gap_bps_reduction", "current_net_pnl_delta_gap_bps", "shadow_net_pnl_delta_gap_bps"),
    )
    for output_key, current_key, shadow_key in pairs:
        current = _safe_float(getattr(shadow, current_key, None))
        candidate = _safe_float(getattr(shadow, shadow_key, None))
        if current is None or candidate is None:
            continue
        reductions[output_key] = round(max(0.0, current - candidate), 6)
    return reductions


def _shadow_remaining_gaps(shadow: object) -> dict[str, float]:
    remaining: dict[str, float] = {}
    pairs = (
        ("brier_improvement_gap", "shadow_brier_improvement_gap"),
        ("log_loss_improvement_gap", "shadow_log_loss_improvement_gap"),
        ("net_pnl_delta_gap_bps", "shadow_net_pnl_delta_gap_bps"),
    )
    for output_key, shadow_key in pairs:
        value = _safe_float(getattr(shadow, shadow_key, None))
        if value is not None and value > 0.0:
            remaining[output_key] = value
    return remaining


def _shadow_remaining_gap_score(remaining: Mapping[str, float]) -> float:
    return round(
        max(0.0, float(remaining.get("brier_improvement_gap", 0.0)))
        + max(0.0, float(remaining.get("log_loss_improvement_gap", 0.0)))
        + max(0.0, float(remaining.get("net_pnl_delta_gap_bps", 0.0))) / 10_000.0,
        6,
    )


def _shadow_primary_remaining_gap(remaining: Mapping[str, float]) -> str | None:
    weighted = {
        "brier_improvement_gap": float(remaining.get("brier_improvement_gap", 0.0)),
        "log_loss_improvement_gap": float(remaining.get("log_loss_improvement_gap", 0.0)),
        "net_pnl_delta_gap_bps": float(remaining.get("net_pnl_delta_gap_bps", 0.0)) / 10_000.0,
    }
    positive = {key: value for key, value in weighted.items() if value > 0.0}
    if not positive:
        return None
    return max(positive.items(), key=lambda item: (item[1], item[0]))[0]


def _after_cost_shadow_payload(shadow: object) -> dict[str, Any] | None:
    label = _safe_text(getattr(shadow, "after_cost_candidate_label", ""))
    current_gap = _safe_float(getattr(shadow, "after_cost_current_net_pnl_delta_gap_bps", None))
    shadow_gap = _safe_float(getattr(shadow, "after_cost_shadow_net_pnl_delta_gap_bps", None))
    reduction = _safe_float(getattr(shadow, "after_cost_net_pnl_delta_gap_reduction_bps", None))
    if not label or current_gap is None or shadow_gap is None or reduction is None or reduction <= 0.0:
        return None
    payload = {
        "candidate_label": label,
        "current_net_pnl_delta_gap_bps": current_gap,
        "shadow_net_pnl_delta_gap_bps": shadow_gap,
        "net_pnl_delta_gap_reduction_bps": reduction,
    }
    brier_gap = _safe_float(getattr(shadow, "after_cost_shadow_brier_improvement_gap", None))
    log_loss_gap = _safe_float(getattr(shadow, "after_cost_shadow_log_loss_improvement_gap", None))
    if brier_gap is not None:
        payload["shadow_brier_improvement_gap"] = brier_gap
    if log_loss_gap is not None:
        payload["shadow_log_loss_improvement_gap"] = log_loss_gap
    payload.update(
        {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    )
    return payload


def _shadow_calibration_payload(scorecard: object) -> dict[str, Any] | None:
    shadow = getattr(scorecard, "calibration_shadow_experiment", None)
    if shadow is None:
        return None
    label = _safe_text(getattr(shadow, "candidate_label", ""))
    reductions = _shadow_gap_reductions(shadow)
    if not label or not reductions:
        return None
    remaining = _shadow_remaining_gaps(shadow)
    primary_remaining_gap = _shadow_primary_remaining_gap(remaining)
    payload = {
        "candidate_label": label,
        "accepted": bool(getattr(shadow, "shadow_accepted", False)),
        "acceptance_basis": _safe_text(getattr(shadow, "shadow_acceptance_basis", "")) or "remaining_gap",
        **reductions,
    }
    if remaining:
        payload.update(
            {
                "shadow_remaining_gaps": remaining,
                "shadow_primary_remaining_gap": primary_remaining_gap,
                "shadow_remaining_gap_score": _shadow_remaining_gap_score(remaining),
            }
        )
    after_cost_shadow = _after_cost_shadow_payload(shadow)
    if after_cost_shadow is not None:
        payload["after_cost_shadow"] = after_cost_shadow
    payload.update(
        {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
        }
    )
    return payload


def _repair_classification(reasons: tuple[str, ...]) -> tuple[str, str]:
    probability_blocked = any(reason in {"non_positive_brier_improvement", "non_positive_log_loss_improvement"} for reason in reasons)
    economics_blocked = any(
        reason in {"non_positive_after_cost_net_pnl_delta", "non_positive_net_pnl_delta"} for reason in reasons
    )
    if probability_blocked and economics_blocked:
        return (
            "recalibrate_probability_then_after_cost_baseline_offline",
            "probability_calibration_and_after_cost_economics",
        )
    if probability_blocked:
        return ("recalibrate_probability_baseline_offline", "probability_calibration")
    if economics_blocked:
        return ("audit_after_cost_baseline_offline", "after_cost_economics")
    return ("inspect_forecast_segment_evidence_offline", "segment_evidence")


def _strict_fv_calibration_blockers(row: Mapping[str, Any]) -> list[str]:
    blockers = ["missing_accepted_scorecard"]
    reasons = tuple(str(reason) for reason in tuple(row.get("rejection_reasons", ()) or ()))
    if any(reason in {"insufficient_independent_days", "insufficient_distinct_markets"} for reason in reasons):
        blockers.append("insufficient_oos_evidence")
    if any(reason in {"non_positive_brier_improvement", "non_positive_log_loss_improvement"} for reason in reasons):
        blockers.append("missing_market_baseline_improvement")
    blockers.append("missing_fv_provenance")
    if any(reason in {"non_positive_after_cost_net_pnl_delta", "non_positive_net_pnl_delta"} for reason in reasons):
        blockers.append("net_pnl_gap")
    return blockers


def _strict_fv_calibration_review(repair_rows: list[dict[str, Any]]) -> dict[str, Any]:
    candidate_rows: list[dict[str, Any]] = []
    blocker_counts: dict[str, int] = {}
    shadow_candidate_count = 0
    shadow_accepted_count = 0
    shadow_acceptance_frontier_segments: list[str] = []
    shadow_acceptance_frontier_rows: list[dict[str, Any]] = []
    shadow_frontier_formalization_rows: list[dict[str, Any]] = []
    shadow_offline_fv_provenance_rows: list[dict[str, Any]] = []
    shadow_near_acceptance_frontier_rows: list[dict[str, Any]] = []
    shadow_threshold_repair_rows: list[dict[str, Any]] = []
    shadow_remaining_primary_gap_counts: dict[str, int] = {}
    for row in repair_rows:
        shadow_calibration = row.get("shadow_calibration")
        has_shadow_candidate = isinstance(shadow_calibration, Mapping)
        shadow_accepted = bool(shadow_calibration.get("accepted", False)) if has_shadow_candidate else False
        blockers = _strict_fv_calibration_blockers(row)
        shadow_remaining_blockers = ["missing_accepted_scorecard", "missing_fv_provenance"]
        shadow_primary_remaining_gap = (
            _safe_text(shadow_calibration.get("shadow_primary_remaining_gap")) if has_shadow_candidate else ""
        )
        if has_shadow_candidate and shadow_primary_remaining_gap and not shadow_accepted:
            shadow_remaining_primary_gap_counts[shadow_primary_remaining_gap] = (
                shadow_remaining_primary_gap_counts.get(shadow_primary_remaining_gap, 0) + 1
            )
            shadow_remaining_gap_score = _safe_float(shadow_calibration.get("shadow_remaining_gap_score"))
            if shadow_remaining_gap_score is not None and 0.0 < shadow_remaining_gap_score <= 0.001:
                near_row = {
                    "segment": row.get("segment"),
                    "family": row.get("family"),
                    "horizon": row.get("horizon"),
                    "rows": row.get("rows"),
                    "candidate_label": _safe_text(shadow_calibration.get("candidate_label")),
                    "shadow_remaining_gap_score": shadow_remaining_gap_score,
                    "shadow_primary_remaining_gap": shadow_primary_remaining_gap,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
                shadow_near_acceptance_frontier_rows.append(near_row)
                required_repair = (
                    "log_loss_calibration_threshold_audit"
                    if shadow_primary_remaining_gap == "log_loss_improvement_gap"
                    else "after_cost_threshold_audit"
                    if shadow_primary_remaining_gap == "net_pnl_delta_gap_bps"
                    else "probability_calibration_threshold_audit"
                )
                shadow_threshold_repair_rows.append(
                    {
                        **near_row,
                        "threshold_repair_status": "blocked_pending_offline_threshold_repair",
                        "required_repair": required_repair,
                        "strict_fv_ready": False,
                        "fair_value_available": False,
                    }
                )
        shadow_frontier_ready = bool(
            shadow_accepted and "insufficient_oos_evidence" not in blockers
        )
        if shadow_frontier_ready:
            segment = str(row.get("segment") or "")
            shadow_acceptance_frontier_segments.append(segment)
            shadow_acceptance_frontier_rows.append(
                {
                    "segment": segment,
                    "family": row.get("family"),
                    "horizon": row.get("horizon"),
                    "rows": row.get("rows"),
                    "candidate_label": _safe_text(shadow_calibration.get("candidate_label")) if has_shadow_candidate else None,
                    "shadow_remaining_blockers": shadow_remaining_blockers,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            )
            shadow_frontier_formalization_rows.append(
                {
                    "segment": segment,
                    "family": row.get("family"),
                    "horizon": row.get("horizon"),
                    "rows": row.get("rows"),
                    "candidate_label": _safe_text(shadow_calibration.get("candidate_label")) if has_shadow_candidate else None,
                    "formalization_status": "blocked_pending_offline_materialization",
                    "required_provenance": ["accepted_scorecard_materialization", "fv_provenance_manifest"],
                    "strict_fv_ready": False,
                    "fair_value_available": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            )
            shadow_offline_fv_provenance_rows.append(
                {
                    "segment": segment,
                    "family": row.get("family"),
                    "horizon": row.get("horizon"),
                    "rows": row.get("rows"),
                    "candidate_label": _safe_text(shadow_calibration.get("candidate_label")) if has_shadow_candidate else None,
                    "provenance_status": "offline_materialized_from_shadow_frontier",
                    "provenance_scope": "shadow_frontier_offline_only",
                    "required_downstream_validation": [
                        "strict_scorecard_acceptance_review",
                        "after_cost_ev_revalidation",
                    ],
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "strict_fv_ready": False,
                    "fair_value_available": True,
                    "runtime_policy_eligible": False,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            )
        for blocker in blockers:
            blocker_counts[blocker] = blocker_counts.get(blocker, 0) + 1
        if has_shadow_candidate:
            shadow_candidate_count += 1
        if shadow_accepted:
            shadow_accepted_count += 1
        candidate_rows.append(
            {
                "segment": row.get("segment"),
                "family": row.get("family"),
                "horizon": row.get("horizon"),
                "strict_fv_ready": False,
                "shadow_calibration_candidate": has_shadow_candidate,
                "shadow_calibration_shadow_accepted": shadow_accepted,
                "shadow_acceptance_frontier_ready": shadow_frontier_ready,
                "shadow_remaining_blockers": shadow_remaining_blockers if shadow_frontier_ready else blockers,
                "blockers": blockers,
                "paper_execution_authorized": False,
                "live_execution_authorized": False,
            }
        )
    return {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "candidate_count": len(candidate_rows),
        "strict_fv_ready_count": 0,
        "shadow_calibration_candidate_count": shadow_candidate_count,
        "shadow_calibration_shadow_accepted_count": shadow_accepted_count,
        "shadow_acceptance_frontier_count": len([segment for segment in shadow_acceptance_frontier_segments if segment]),
        "shadow_acceptance_frontier_segments": [
            segment for segment in shadow_acceptance_frontier_segments if segment
        ][:5],
        "shadow_acceptance_frontier_rows": shadow_acceptance_frontier_rows[:5],
        "shadow_frontier_formalization_package": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "formalization_ready_count": len(shadow_frontier_formalization_rows),
            "fair_value_available_count": 0,
            "strict_fv_ready_count": 0,
            "required_next_action": "materialize_shadow_accepted_scorecard_provenance_offline"
            if shadow_frontier_formalization_rows
            else "repair_shadow_calibration_thresholds_offline",
            "rows": shadow_frontier_formalization_rows[:5],
        },
        "shadow_offline_fv_provenance_package": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "offline_provenance_materialized_count": len(shadow_offline_fv_provenance_rows),
            "fair_value_available_count": len(shadow_offline_fv_provenance_rows),
            "strict_fv_ready_count": 0,
            "required_next_action": "verify_offline_fv_provenance_against_strict_gate"
            if shadow_offline_fv_provenance_rows
            else "repair_shadow_calibration_thresholds_offline",
            "rows": shadow_offline_fv_provenance_rows[:5],
        },
        "shadow_near_acceptance_frontier_count": len(shadow_near_acceptance_frontier_rows),
        "shadow_near_acceptance_frontier_rows": sorted(
            shadow_near_acceptance_frontier_rows,
            key=lambda row: (float(row.get("shadow_remaining_gap_score") or 0.0), str(row.get("segment") or "")),
        )[:5],
        "shadow_threshold_repair_package": {
            "advisory_only": True,
            "not_for_runtime_policy": True,
            "paper_execution_authorized": False,
            "live_execution_authorized": False,
            "threshold_repair_candidate_count": len(shadow_threshold_repair_rows),
            "log_loss_threshold_repair_count": sum(
                1 for row in shadow_threshold_repair_rows if row.get("required_repair") == "log_loss_calibration_threshold_audit"
            ),
            "net_pnl_threshold_repair_count": sum(
                1 for row in shadow_threshold_repair_rows if row.get("required_repair") == "after_cost_threshold_audit"
            ),
            "required_next_action": "repair_shadow_calibration_thresholds_offline",
            "rows": sorted(
                shadow_threshold_repair_rows,
                key=lambda row: (float(row.get("shadow_remaining_gap_score") or 0.0), str(row.get("segment") or "")),
            )[:5],
        },
        "next_shadow_frontier_action": "formalize_shadow_frontier_scorecard_provenance_offline"
        if shadow_acceptance_frontier_rows
        else "repair_shadow_calibration_thresholds_offline",
        "shadow_remaining_primary_gap_counts": {
            key: shadow_remaining_primary_gap_counts[key] for key in sorted(shadow_remaining_primary_gap_counts)
        },
        "blocker_counts": {key: blocker_counts[key] for key in sorted(blocker_counts)},
        "candidate_rows": candidate_rows,
    }


def _gap_score_components(row: Mapping[str, Any]) -> tuple[float, float, float, str, bool]:
    brier_gap = _safe_float(row.get("brier_improvement_gap")) or 0.0
    log_loss_gap = _safe_float(row.get("log_loss_improvement_gap")) or 0.0
    net_gap = (_safe_float(row.get("net_pnl_delta_gap_bps")) or 0.0) / 10_000.0
    total = round(max(0.0, brier_gap) + max(0.0, log_loss_gap) + max(0.0, net_gap), 6)
    shadow = row.get("shadow_calibration")
    reduction = 0.0
    label = ""
    shadow_accepted = False
    if isinstance(shadow, Mapping):
        label = _safe_text(shadow.get("candidate_label"))
        shadow_accepted = bool(shadow.get("accepted", False))
        reduction += max(0.0, _safe_float(shadow.get("brier_improvement_gap_reduction")) or 0.0)
        reduction += max(0.0, _safe_float(shadow.get("log_loss_improvement_gap_reduction")) or 0.0)
        reduction += max(0.0, (_safe_float(shadow.get("net_pnl_delta_gap_bps_reduction")) or 0.0) / 10_000.0)
    reduction = round(min(total, reduction), 6)
    return total, reduction, round(max(0.0, total - reduction), 6), label, shadow_accepted


def _repair_priority_row(row: Mapping[str, Any]) -> dict[str, Any]:
    total, reduction, residual, label, shadow_accepted = _gap_score_components(row)
    return {
        "segment": row.get("segment"),
        "family": row.get("family"),
        "horizon": row.get("horizon"),
        "rows": row.get("rows"),
        "repair_action": row.get("repair_action"),
        "repair_focus": row.get("repair_focus"),
        "primary_repair_gap": row.get("primary_repair_gap"),
        "total_repair_gap_score": total,
        "shadow_gap_reduction_score": reduction,
        "residual_repair_gap_score": residual,
        "shadow_calibration_candidate_label": label or None,
        "shadow_calibration_shadow_accepted": shadow_accepted,
        "rejection_reasons": list(row.get("rejection_reasons", []) or []),
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
    }


def _repair_priority_rows(repair_rows: list[dict[str, Any]], *, limit: int = 5) -> list[dict[str, Any]]:
    priority = [_repair_priority_row(row) for row in repair_rows]
    priority.sort(
        key=lambda row: (
            -float(row.get("shadow_gap_reduction_score") or 0.0),
            -float(row.get("total_repair_gap_score") or 0.0),
            str(row.get("segment") or ""),
        )
    )
    return priority[: max(0, int(limit))]


def _reason_counts(summary: object) -> dict[str, int]:
    raw = getattr(summary, "rejection_reason_counts", {}) or {}
    if not isinstance(raw, Mapping):
        return {}
    counts: dict[str, int] = {}
    for key, value in raw.items():
        reason = _safe_text(key)
        count = _safe_int(value)
        if reason and count > 0:
            counts[reason] = count
    return {key: counts[key] for key in sorted(counts)}


def _reasons_by_segment(summary: object) -> dict[str, tuple[str, ...]]:
    raw = getattr(summary, "rejection_reasons_by_segment", {}) or {}
    if not isinstance(raw, Mapping):
        return {}
    parsed: dict[str, tuple[str, ...]] = {}
    for key, values in raw.items():
        segment = _safe_text(key)
        if not segment:
            continue
        reasons = tuple(_safe_text(value) for value in tuple(values or ()) if _safe_text(value))
        if reasons:
            parsed[segment] = reasons
    return parsed


def build_forecast_scorecard_repair_artifact(*, cycle_id: int, forecast_scorecard_summary: object) -> dict[str, Any]:
    accepted_segments = tuple(
        _safe_text(segment) for segment in tuple(getattr(forecast_scorecard_summary, "accepted_segment_keys", ()) or ())
    )
    rejected_segments = tuple(
        _safe_text(segment) for segment in tuple(getattr(forecast_scorecard_summary, "rejected_segment_keys", ()) or ())
    )
    accepted_segment_set = {segment for segment in accepted_segments if segment}
    rejected_segment_set = {segment for segment in rejected_segments if segment}
    reasons_by_segment = _reasons_by_segment(forecast_scorecard_summary)

    repair_rows: list[dict[str, Any]] = []
    for scorecard in tuple(getattr(forecast_scorecard_summary, "scorecards", ()) or ()):
        family = _safe_text(getattr(scorecard, "family", ""))
        horizon = _safe_int(getattr(scorecard, "horizon", 0))
        if not family or horizon <= 0:
            continue
        segment = _segment_key(family, horizon)
        if segment in accepted_segment_set:
            continue
        reasons = reasons_by_segment.get(segment, ())
        if segment not in rejected_segment_set and not reasons:
            continue
        repair_action, repair_focus = _repair_classification(reasons)
        brier_improvement = _scorecard_metric(scorecard, "mean_brier_improvement")
        log_loss_improvement = _scorecard_metric(scorecard, "mean_log_loss_improvement")
        baseline_net_pnl_bps = _scorecard_metric(scorecard, "mean_baseline_net_pnl_bps")
        hybrid_net_pnl_bps = _scorecard_metric(scorecard, "mean_hybrid_net_pnl_bps")
        net_pnl_delta_bps = _net_pnl_delta(scorecard)
        gaps = {
            "brier_improvement_gap": _gap(brier_improvement),
            "log_loss_improvement_gap": _gap(log_loss_improvement),
            "net_pnl_delta_gap_bps": _gap(net_pnl_delta_bps),
        }
        primary_gap = _primary_gap(gaps)
        shadow_calibration = _shadow_calibration_payload(scorecard)
        repair_row = {
            "segment": segment,
            "family": family,
            "horizon": horizon,
            "rows": max(0, _safe_int(getattr(scorecard, "rows", 0))),
            "rejection_reasons": list(reasons),
            "repair_label": _REPAIR_LABEL,
            "repair_action": repair_action,
            "repair_focus": repair_focus,
            "mean_brier_improvement": brier_improvement,
            "mean_log_loss_improvement": log_loss_improvement,
            "mean_baseline_net_pnl_bps": baseline_net_pnl_bps,
            "mean_hybrid_net_pnl_bps": hybrid_net_pnl_bps,
            "net_pnl_delta_bps": net_pnl_delta_bps,
            "brier_improvement_gap": gaps["brier_improvement_gap"],
            "log_loss_improvement_gap": gaps["log_loss_improvement_gap"],
            "net_pnl_delta_gap_bps": gaps["net_pnl_delta_gap_bps"],
            "primary_repair_gap": primary_gap,
        }
        if shadow_calibration is not None:
            repair_row["shadow_calibration"] = shadow_calibration
        repair_rows.append(repair_row)

    repair_rows.sort(key=lambda row: (str(row["family"]), int(row["horizon"])))
    repair_label_counts = {_REPAIR_LABEL: len(repair_rows)} if repair_rows else {}
    repair_action_counts: dict[str, int] = {}
    repair_gap_totals: dict[str, float] = {}
    primary_repair_gap_counts: dict[str, int] = {}
    shadow_calibration_candidate_label_counts: dict[str, int] = {}
    shadow_calibration_gap_reduction_totals: dict[str, float] = {}
    shadow_calibration_remaining_gap_totals: dict[str, float] = {}
    shadow_calibration_primary_remaining_gap_counts: dict[str, int] = {}
    after_cost_shadow_candidate_label_counts: dict[str, int] = {}
    after_cost_shadow_net_gap_reduction_bps_total = 0.0
    after_cost_shadow_remaining_net_gap_bps_total = 0.0
    for row in repair_rows:
        action = _safe_text(row.get("repair_action"))
        if action:
            repair_action_counts[action] = repair_action_counts.get(action, 0) + 1
        primary_gap = _safe_text(row.get("primary_repair_gap"))
        if primary_gap:
            primary_repair_gap_counts[primary_gap] = primary_repair_gap_counts.get(primary_gap, 0) + 1
        for gap_name in ("brier_improvement_gap", "log_loss_improvement_gap", "net_pnl_delta_gap_bps"):
            gap_value = row.get(gap_name)
            if isinstance(gap_value, (float, int)) and gap_value > 0.0:
                repair_gap_totals[gap_name] = round(repair_gap_totals.get(gap_name, 0.0) + float(gap_value), 6)
        shadow_calibration = row.get("shadow_calibration")
        if isinstance(shadow_calibration, Mapping):
            label = _safe_text(shadow_calibration.get("candidate_label"))
            if label:
                shadow_calibration_candidate_label_counts[label] = shadow_calibration_candidate_label_counts.get(label, 0) + 1
            for reduction_name in (
                "brier_improvement_gap_reduction",
                "log_loss_improvement_gap_reduction",
                "net_pnl_delta_gap_bps_reduction",
            ):
                reduction_value = shadow_calibration.get(reduction_name)
                if isinstance(reduction_value, (float, int)) and reduction_value > 0.0:
                    shadow_calibration_gap_reduction_totals[reduction_name] = round(
                        shadow_calibration_gap_reduction_totals.get(reduction_name, 0.0) + float(reduction_value),
                        6,
                    )
            remaining_gaps = shadow_calibration.get("shadow_remaining_gaps")
            if isinstance(remaining_gaps, Mapping):
                for gap_name in ("brier_improvement_gap", "log_loss_improvement_gap", "net_pnl_delta_gap_bps"):
                    gap_value = remaining_gaps.get(gap_name)
                    if isinstance(gap_value, (float, int)) and gap_value > 0.0:
                        shadow_calibration_remaining_gap_totals[gap_name] = round(
                            shadow_calibration_remaining_gap_totals.get(gap_name, 0.0) + float(gap_value),
                            6,
                        )
            primary_remaining_gap = _safe_text(shadow_calibration.get("shadow_primary_remaining_gap"))
            if primary_remaining_gap and not bool(shadow_calibration.get("accepted", False)):
                shadow_calibration_primary_remaining_gap_counts[primary_remaining_gap] = (
                    shadow_calibration_primary_remaining_gap_counts.get(primary_remaining_gap, 0) + 1
                )
            after_cost_shadow = shadow_calibration.get("after_cost_shadow")
            if isinstance(after_cost_shadow, Mapping):
                after_cost_label = _safe_text(after_cost_shadow.get("candidate_label"))
                if after_cost_label:
                    after_cost_shadow_candidate_label_counts[after_cost_label] = (
                        after_cost_shadow_candidate_label_counts.get(after_cost_label, 0) + 1
                    )
                after_cost_reduction = after_cost_shadow.get("net_pnl_delta_gap_reduction_bps")
                if isinstance(after_cost_reduction, (float, int)) and after_cost_reduction > 0.0:
                    after_cost_shadow_net_gap_reduction_bps_total = round(
                        after_cost_shadow_net_gap_reduction_bps_total + float(after_cost_reduction),
                        6,
                    )
                after_cost_remaining = after_cost_shadow.get("shadow_net_pnl_delta_gap_bps")
                if isinstance(after_cost_remaining, (float, int)) and after_cost_remaining > 0.0:
                    after_cost_shadow_remaining_net_gap_bps_total = round(
                        after_cost_shadow_remaining_net_gap_bps_total + float(after_cost_remaining),
                        6,
                    )
    top_repair_segments = [
        str(row["segment"])
        for row in sorted(
            repair_rows,
            key=lambda row: (
                -len(tuple(row.get("rejection_reasons", ()) or ())),
                str(row.get("family", "")),
                int(row.get("horizon", 0) or 0),
            ),
        )[:5]
    ]
    return {
        "schema_version": 1,
        "cycle_id": int(cycle_id),
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "paper_execution_authorized": False,
        "live_execution_authorized": False,
        "accepted_segment_count": len(accepted_segment_set),
        "rejected_segment_count": len(rejected_segment_set),
        "rejection_reason_counts": _reason_counts(forecast_scorecard_summary),
        "repair_experiment_recommended": len(accepted_segment_set) == 0 and bool(repair_rows),
        "recommended_repair_label": _REPAIR_LABEL if len(accepted_segment_set) == 0 and repair_rows else None,
        "repair_label_counts": repair_label_counts,
        "repair_action_counts": {key: repair_action_counts[key] for key in sorted(repair_action_counts)},
        "repair_gap_totals": {key: repair_gap_totals[key] for key in sorted(repair_gap_totals)},
        "primary_repair_gap_counts": {key: primary_repair_gap_counts[key] for key in sorted(primary_repair_gap_counts)},
        "shadow_calibration_candidate_count": sum(shadow_calibration_candidate_label_counts.values()),
        "shadow_calibration_candidate_label_counts": {
            key: shadow_calibration_candidate_label_counts[key] for key in sorted(shadow_calibration_candidate_label_counts)
        },
        "shadow_calibration_gap_reduction_totals": {
            key: shadow_calibration_gap_reduction_totals[key] for key in sorted(shadow_calibration_gap_reduction_totals)
        },
        "shadow_calibration_remaining_gap_totals": {
            key: shadow_calibration_remaining_gap_totals[key] for key in sorted(shadow_calibration_remaining_gap_totals)
        },
        "shadow_calibration_primary_remaining_gap_counts": {
            key: shadow_calibration_primary_remaining_gap_counts[key]
            for key in sorted(shadow_calibration_primary_remaining_gap_counts)
        },
        "after_cost_shadow_candidate_count": sum(after_cost_shadow_candidate_label_counts.values()),
        "after_cost_shadow_candidate_label_counts": {
            key: after_cost_shadow_candidate_label_counts[key] for key in sorted(after_cost_shadow_candidate_label_counts)
        },
        "after_cost_shadow_net_gap_reduction_bps_total": round(after_cost_shadow_net_gap_reduction_bps_total, 6),
        "after_cost_shadow_remaining_net_gap_bps_total": round(after_cost_shadow_remaining_net_gap_bps_total, 6),
        "repair_priority_rows": _repair_priority_rows(repair_rows),
        "strict_fv_calibration_review": _strict_fv_calibration_review(repair_rows),
        "top_repair_segments": top_repair_segments,
        "repair_rows": repair_rows,
    }
