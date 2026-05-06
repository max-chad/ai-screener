from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence

SCHEMA_VERSION = "phase3_family_ev_governance_table_v1"
GATE_VERSION = "phase3_expected_value_governance_v1"
Z_SCORE = 1.96

_LABEL_PRIORITY = {
    "candidate_ev_governance": 0,
    "positive_ev_watch": 1,
    "ev_negative_or_decaying": 2,
    "insufficient_ev_evidence": 3,
}


def _mapping(value: object) -> Mapping[str, object]:
    if isinstance(value, Mapping):
        return value
    return {}


def _as_sequence(value: object) -> tuple[object, ...]:
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray)):
        return tuple(value)
    return ()


def _safe_int(value: object, *, default: int = 0) -> int:
    if isinstance(value, bool) or value is None:
        return default
    try:
        numeric = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return numeric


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


def _string(value: object, *, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text or default


def _normalize_family(value: object) -> str:
    text = _string(value, default="unknown").strip()
    while text.startswith("family:"):
        text = text[len("family:") :]
    return text or "unknown"


def _payload(cycle: object) -> Mapping[str, object]:
    if isinstance(cycle, Mapping):
        return cycle
    payload = getattr(cycle, "payload", None)
    if isinstance(payload, Mapping):
        return payload
    return {}


def _as_mapping_rows(value: object) -> tuple[Mapping[str, object], ...]:
    rows: list[Mapping[str, object]] = []
    for raw_row in _as_sequence(value):
        row = _mapping(raw_row)
        if row:
            rows.append(row)
    return tuple(rows)


def _cycle_id(payload: Mapping[str, object], fallback: int) -> int:
    return _safe_int(payload.get("cycle_id"), default=fallback)


def _normalize_cycles(cycles: Sequence[object]) -> tuple[Mapping[str, object], ...]:
    payloads = tuple(_payload(cycle) for cycle in cycles)
    normalized = tuple(
        payload
        for _, payload in sorted(enumerate(payloads), key=lambda item: (_cycle_id(item[1], item[0]), item[0]))
    )
    return normalized


def _phase3_family_status(
    phase3_governance_summary: Mapping[str, object] | None,
) -> dict[str, str]:
    status_by_family: dict[str, str] = {}
    if not isinstance(phase3_governance_summary, Mapping):
        return status_by_family

    for row in _as_mapping_rows(phase3_governance_summary.get("phase3_family_governance_rows")):
        family = _normalize_family(row.get("family"))
        status = _string(row.get("governance_label"))
        if status:
            status_by_family[family] = status

    allowlist_families = {
        _normalize_family(value): "advisory_allowlist_review"
        for value in phase3_governance_summary.get("phase3_advisory_allowlist_review_families", ())
        if _string(value)
    }
    watch_families = {
        _normalize_family(value): "advisory_positive_watch"
        for value in phase3_governance_summary.get("phase3_advisory_watch_families", ())
        if _string(value)
    }
    status_by_family.update(allowlist_families)
    status_by_family.update(watch_families)
    return status_by_family


def _forecast_quality_label(
    row: Mapping[str, object],
    ev_diagnostics: Mapping[str, object],
) -> str:
    candidates = (
        ev_diagnostics.get("forecast_quality_label"),
        ev_diagnostics.get("family_horizon_calibration_label"),
        ev_diagnostics.get("calibration_label"),
        row.get("forecast_quality_label"),
        row.get("family_horizon_calibration_label"),
        row.get("calibration_label"),
    )
    for candidate in candidates:
        label = _string(candidate)
        if label:
            return label
    return "missing_forecast_quality"


def _is_harmful_forecast(label: str) -> bool:
    normalized = label.strip().lower()
    return (
        normalized == "forecast_harmful"
        or normalized == "forecast_quality_harmful"
        or normalized == "family_horizon_calibration_harmful"
        or normalized == "calibration_harmful"
        or normalized == "harmful"
    )


def _normal_lcb(values: Sequence[float]) -> float | None:
    sample_count = len(values)
    if sample_count < 2:
        return None
    mean = statistics.mean(values)
    if sample_count <= 1:
        return mean
    stdev = statistics.stdev(values)
    if not math.isfinite(stdev) or stdev < 0.0:
        return mean
    stderr = stdev / math.sqrt(sample_count)
    return mean - Z_SCORE * stderr


def _train_holdout_cycle_ids(cycle_ids: Sequence[int]) -> tuple[set[int], set[int]]:
    unique_cycle_ids = tuple(dict.fromkeys(cycle_ids))
    if len(unique_cycle_ids) <= 1:
        return set(), set()
    split = len(unique_cycle_ids) // 2
    if split <= 0:
        return set(), set(unique_cycle_ids)
    train_cycle_ids = set(unique_cycle_ids[:split])
    holdout_cycle_ids = set(unique_cycle_ids[split:])
    return train_cycle_ids, holdout_cycle_ids


def build_phase3_ev_governance_artifacts(
    cycles: Sequence[object],
    phase3_governance_summary: Mapping[str, object] | None = None,
    *,
    min_total_samples: int = 5,
    min_holdout_samples: int = 2,
) -> dict[str, object]:
    normalized_cycles = _normalize_cycles(cycles)
    cycle_ids = [_cycle_id(payload, index) for index, payload in enumerate(normalized_cycles)]
    train_cycle_ids, holdout_cycle_ids = _train_holdout_cycle_ids(cycle_ids)

    family_status = _phase3_family_status(phase3_governance_summary)
    rows_by_family: dict[str, list[dict[str, object]]] = {}
    families_seen: set[str] = set(family_status)
    skipped_by_reason: dict[str, int] = {}
    seen_rows = 0
    accepted_rows = 0

    for cycle_index, payload in enumerate(normalized_cycles):
        cycle_id = _cycle_id(payload, cycle_index)
        for row in _as_mapping_rows(payload.get("candidate_evidence")):
            seen_rows += 1
            family = _normalize_family(row.get("family"))
            if not family:
                skipped_by_reason["missing_family"] = skipped_by_reason.get("missing_family", 0) + 1
                continue
            families_seen.add(family)

            ev_diagnostics = _mapping(row.get("expected_value_diagnostics"))
            if not ev_diagnostics:
                skipped_by_reason["missing_expected_value_diagnostics"] = (
                    skipped_by_reason.get("missing_expected_value_diagnostics", 0) + 1
                )
                continue

            if ev_diagnostics.get("advisory_only") is not True:
                skipped_by_reason["ev_diagnostics_not_advisory_only"] = (
                    skipped_by_reason.get("ev_diagnostics_not_advisory_only", 0) + 1
                )
                continue
            if ev_diagnostics.get("compare_only") is not True:
                skipped_by_reason["ev_diagnostics_not_compare_only"] = (
                    skipped_by_reason.get("ev_diagnostics_not_compare_only", 0) + 1
                )
                continue
            if ev_diagnostics.get("not_for_runtime_policy") is not True:
                skipped_by_reason["ev_diagnostics_not_for_runtime_policy"] = (
                    skipped_by_reason.get("ev_diagnostics_not_for_runtime_policy", 0) + 1
                )
                continue
            if ev_diagnostics.get("probability_ev_available") is not True:
                skipped_by_reason["probability_ev_unavailable"] = (
                    skipped_by_reason.get("probability_ev_unavailable", 0) + 1
                )
                continue

            net_ev_bps = _safe_float(ev_diagnostics.get("net_ev_bps"))
            if net_ev_bps is None:
                skipped_by_reason["missing_or_invalid_net_ev_bps"] = (
                    skipped_by_reason.get("missing_or_invalid_net_ev_bps", 0) + 1
                )
                continue

            positive_after_cost = ev_diagnostics.get("positive_after_cost")
            rows_by_family.setdefault(family, []).append(
                {
                    "cycle_id": cycle_id,
                    "net_ev_bps": net_ev_bps,
                    "positive_after_cost": positive_after_cost,
                    "forecast_quality_label": _forecast_quality_label(row, ev_diagnostics),
                }
            )
            accepted_rows += 1

    family_rows: list[dict[str, object]] = []
    for family in sorted(families_seen | set(rows_by_family)):
        values = rows_by_family.get(family, [])
        ev_values = [float(item["net_ev_bps"]) for item in values]
        forecast_labels = [str(item["forecast_quality_label"]) for item in values if str(item["forecast_quality_label"])]
        forecast_quality_label = (
            "forecast_harmful"
            if any(_is_harmful_forecast(label) for label in forecast_labels)
            else (forecast_labels[0] if forecast_labels else "missing_forecast_quality")
        )
        forecast_harmful = _is_harmful_forecast(forecast_quality_label)
        train_values = [float(item["net_ev_bps"]) for item in values if item["cycle_id"] in train_cycle_ids]
        holdout_values = [float(item["net_ev_bps"]) for item in values if item["cycle_id"] in holdout_cycle_ids]

        ev_sample_count = len(ev_values)
        train_sample_count = len(train_values)
        holdout_sample_count = len(holdout_values)

        mean_net_ev_bps = statistics.mean(ev_values) if ev_values else None
        median_net_ev_bps = statistics.median(ev_values) if ev_values else None
        holdout_mean_net_ev_bps = statistics.mean(holdout_values) if holdout_values else None
        lower_confidence_bound_net_ev_bps = _normal_lcb(ev_values)
        holdout_lower_confidence_bound_net_ev_bps = _normal_lcb(holdout_values)

        positive_after_cost_count = sum(
            1 for row in values if row.get("positive_after_cost") is True
        )
        negative_after_cost_count = sum(
            1 for row in values if row.get("positive_after_cost") is False
        )

        blockers: list[str] = []
        if ev_sample_count == 0:
            blockers.append("missing_valid_ev_evidence")
        if ev_sample_count < min_total_samples:
            blockers.append("insufficient_total_ev_samples")
        if holdout_sample_count < min_holdout_samples:
            blockers.append("insufficient_holdout_ev_samples")
        if mean_net_ev_bps is not None and mean_net_ev_bps <= 0:
            blockers.append("non_positive_mean_net_ev_bps")
        if median_net_ev_bps is not None and median_net_ev_bps <= 0:
            blockers.append("non_positive_median_net_ev_bps")
        if lower_confidence_bound_net_ev_bps is not None and lower_confidence_bound_net_ev_bps <= 0:
            blockers.append("non_positive_lower_confidence_bound_net_ev_bps")
        if holdout_mean_net_ev_bps is not None and holdout_mean_net_ev_bps <= 0:
            blockers.append("non_positive_holdout_mean_net_ev_bps")
        if holdout_lower_confidence_bound_net_ev_bps is not None and holdout_lower_confidence_bound_net_ev_bps <= 0:
            blockers.append("non_positive_holdout_lower_confidence_bound_net_ev_bps")
        if forecast_harmful:
            blockers.append("forecast_quality_harmful")

        phase3_status = family_status.get(family)
        metrics_positive = (
            mean_net_ev_bps is not None
            and median_net_ev_bps is not None
            and holdout_mean_net_ev_bps is not None
            and lower_confidence_bound_net_ev_bps is not None
            and holdout_lower_confidence_bound_net_ev_bps is not None
            and mean_net_ev_bps > 0
            and median_net_ev_bps > 0
            and holdout_mean_net_ev_bps > 0
            and lower_confidence_bound_net_ev_bps > 0
            and holdout_lower_confidence_bound_net_ev_bps > 0
            and not forecast_harmful
        )

        if (
            phase3_status == "advisory_allowlist_review"
            and metrics_positive
            and ev_sample_count >= min_total_samples
            and holdout_sample_count >= min_holdout_samples
        ):
            ev_governance_label = "candidate_ev_governance"
        elif (
            phase3_status == "advisory_positive_watch"
            and mean_net_ev_bps is not None
            and median_net_ev_bps is not None
            and mean_net_ev_bps > 0
            and median_net_ev_bps > 0
            and not forecast_harmful
        ):
            ev_governance_label = "positive_ev_watch"
            if ev_sample_count < min_total_samples:
                blockers.append("insufficient_total_ev_samples")
            if holdout_sample_count < min_holdout_samples:
                blockers.append("insufficient_holdout_ev_samples")
        elif (
            (mean_net_ev_bps is not None and mean_net_ev_bps <= 0)
            or (median_net_ev_bps is not None and median_net_ev_bps <= 0)
            or (holdout_mean_net_ev_bps is not None and holdout_mean_net_ev_bps <= 0)
            or (lower_confidence_bound_net_ev_bps is not None and lower_confidence_bound_net_ev_bps <= 0)
            or (holdout_lower_confidence_bound_net_ev_bps is not None and holdout_lower_confidence_bound_net_ev_bps <= 0)
            or forecast_harmful
        ):
            ev_governance_label = "ev_negative_or_decaying"
        elif phase3_status == "advisory_allowlist_review" and ev_sample_count >= min_total_samples and holdout_sample_count >= min_holdout_samples:
            # Positive but missing stronger LCB/sign thresholds after allowlist review.
            ev_governance_label = "insufficient_ev_evidence"
        else:
            ev_governance_label = "insufficient_ev_evidence"
            if phase3_status and phase3_status != "advisory_allowlist_review":
                blockers.append("phase3_status_not_allowlist_for_candidate")

        family_rows.append(
            {
                "family": family,
                "ev_sample_count": ev_sample_count,
                "train_sample_count": train_sample_count,
                "holdout_sample_count": holdout_sample_count,
                "mean_net_ev_bps": mean_net_ev_bps,
                "median_net_ev_bps": median_net_ev_bps,
                "holdout_mean_net_ev_bps": holdout_mean_net_ev_bps,
                "lower_confidence_bound_net_ev_bps": lower_confidence_bound_net_ev_bps,
                "holdout_lower_confidence_bound_net_ev_bps": holdout_lower_confidence_bound_net_ev_bps,
                "positive_after_cost_count": positive_after_cost_count,
                "negative_after_cost_count": negative_after_cost_count,
                "forecast_quality_label": forecast_quality_label,
                "ev_governance_label": ev_governance_label,
                "ev_governance_blockers": tuple(sorted(set(blockers))),
            }
        )

    sorted_rows = sorted(
        family_rows,
        key=lambda row: (
            _LABEL_PRIORITY.get(_string(row.get("ev_governance_label")), 99),
            str(row.get("family")),
        ),
    )

    ev_label_counts: dict[str, int] = {
        "candidate_ev_governance": 0,
        "positive_ev_watch": 0,
        "ev_negative_or_decaying": 0,
        "insufficient_ev_evidence": 0,
    }
    for row in sorted_rows:
        label = _string(row.get("ev_governance_label"), default="insufficient_ev_evidence")
        if label in ev_label_counts:
            ev_label_counts[label] += 1

    def _bucket(target: str) -> tuple[str, ...]:
        return tuple(row["family"] for row in sorted_rows if row["ev_governance_label"] == target)

    skipped_rows = seen_rows - accepted_rows
    return {
        "phase3_ev_governance_schema_version": SCHEMA_VERSION,
        "phase3_ev_governance_gate_version": GATE_VERSION,
        "phase3_ev_governance_advisory_only": True,
        "phase3_ev_governance_not_for_runtime_policy": True,
        "phase3_ev_family_governance_rows": sorted_rows,
        "phase3_ev_candidate_ev_governance_families": _bucket("candidate_ev_governance"),
        "phase3_ev_positive_ev_watch_families": _bucket("positive_ev_watch"),
        "phase3_ev_ev_negative_or_decaying_families": _bucket("ev_negative_or_decaying"),
        "phase3_ev_insufficient_ev_evidence_families": _bucket("insufficient_ev_evidence"),
        "phase3_ev_governance_label_counts": ev_label_counts,
        "phase3_ev_rows_examined": seen_rows,
        "phase3_ev_rows_valid": accepted_rows,
        "phase3_ev_rows_skipped": skipped_rows,
        "phase3_ev_rows_skipped_by_reason": dict(sorted(skipped_by_reason.items())),
        "phase3_ev_governance_thresholds": {
            "min_total_samples": min_total_samples,
            "min_holdout_samples": min_holdout_samples,
        },
    }


__all__ = ["build_phase3_ev_governance_artifacts"]
