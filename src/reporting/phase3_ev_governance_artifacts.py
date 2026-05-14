from __future__ import annotations

import math
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence

SCHEMA_VERSION = "phase3_family_ev_governance_table_v1"
GATE_VERSION = "phase3_expected_value_governance_v1"
Z_SCORE = 1.96
_TIME_SPLIT_MODE_TOKENS = {
    "oos",
    "out_of_sample",
    "time_split",
    "timesplit",
    "walk_forward",
    "walk_forward_oos",
    "time_ordered_holdout",
    "holdout",
}
_SEMANTIC_RISK_LABEL_BLOCKLIST = {"blocked", "high", "critical", "harmful"}
_RESOLUTION_RISK_LABEL_BLOCKLIST = {"blocked", "high", "critical", "harmful"}
_RESOLUTION_AMBIGUITY_LEVEL_BLOCKLIST = {"high", "critical", "blocked"}

_BLOCKER_GROUPS = (
    "ev",
    "forecast_quality",
    "oos_leakage",
    "semantic_resolution",
    "phase3_readiness",
    "strategy_contract",
    "safety_flags",
    "other",
)
_BLOCKER_GROUP_BY_PREFIX = {
    "forecast_": "forecast_quality",
    "insufficient_forecast": "forecast_quality",
    "insufficient_calibration": "forecast_quality",
    "missing_forecast": "forecast_quality",
    "semantic_": "semantic_resolution",
    "resolution_": "semantic_resolution",
    "phase3_": "phase3_readiness",
    "monetization_": "safety_flags",
}
_BLOCKER_GROUP_BY_EXACT = {
    "missing_valid_ev_evidence": "ev",
    "missing_economic_input_evidence": "ev",
    "insufficient_total_ev_samples": "ev",
    "insufficient_holdout_ev_samples": "ev",
    "non_positive_mean_net_ev_bps": "ev",
    "non_positive_median_net_ev_bps": "ev",
    "non_positive_lower_confidence_bound_net_ev_bps": "ev",
    "non_positive_holdout_mean_net_ev_bps": "ev",
    "non_positive_holdout_lower_confidence_bound_net_ev_bps": "ev",
    "forecast_time_split_mode_missing_or_invalid": "oos_leakage",
    "forecast_leakage_check_missing": "oos_leakage",
    "forecast_leakage_check_failed": "oos_leakage",
    "forecast_metrics_not_advisory_only": "safety_flags",
    "forecast_metrics_not_for_runtime_policy": "safety_flags",
    "ev_diagnostics_not_advisory_only": "safety_flags",
    "ev_diagnostics_not_for_runtime_policy": "safety_flags",
    "missing_strategy_family_contract": "strategy_contract",
    "incomplete_strategy_family_contract": "strategy_contract",
    "strategy_family_contract_not_advisory_only": "safety_flags",
    "strategy_family_contract_not_for_runtime_policy": "safety_flags",
    "phase3_status_not_allowlist_for_candidate": "phase3_readiness",
    "missing_phase3_governance_status": "phase3_readiness",
}

_BLOCKER_GROUP_REPORT_PRIORITY = {
    "safety_flags": 0,
    "semantic_resolution": 1,
    "oos_leakage": 2,
    "forecast_quality": 3,
    "ev": 4,
    "phase3_readiness": 5,
    "strategy_contract": 6,
    "other": 7,
}
_EVIDENCE_CHECKLIST_KEYS = (
    "net_ev_after_costs_positive",
    "economic_inputs_complete",
    "aggregate_lcb_positive",
    "holdout_ev_positive",
    "holdout_lcb_positive",
    "forecast_metrics_complete",
    "forecast_oos_time_split",
    "forecast_leakage_clear",
    "semantic_resolution_risk_clear",
    "phase3_allowlist_ready",
    "strategy_family_contract_complete",
    "advisory_only_not_runtime_policy",
)
_STRATEGY_CONTRACT_REQUIRED_KEYS = (
    "family_id",
    "signal_definition",
    "data_requirements",
    "entry_rule",
    "exit_or_markout_rule",
    "cost_model",
    "capacity_model",
    "known_failure_modes",
    "oos_test",
    "promotion_gate",
)
_REVIEW_SCOPE = {
    "advisory_only": True,
    "not_for_runtime_policy": True,
    "human_review_required_before_policy_change": True,
    "promotion_authorized": False,
    "live_execution_authorized": False,
    "clob_submission_authorized": False,
    "clob_cancellation_authorized": False,
}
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


def _safe_int_optional(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _safe_bool(value: object) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"1", "true", "yes", "y", "on"}:
            return True
        if text in {"0", "false", "no", "n", "off"}:
            return False
    return None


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


def _coalesce_float(value: Mapping[str, object], *keys: str) -> float | None:
    for key in keys:
        normalized = _safe_float(value.get(key))
        if normalized is not None:
            return normalized
    return None


def _coalesce_int(value: Mapping[str, object], *keys: str) -> int | None:
    for key in keys:
        normalized = _safe_int_optional(value.get(key))
        if normalized is not None:
            return normalized
    return None


def _is_oos_split_mode(value: object) -> bool:
    text = _string(value).lower().replace("-", "_").replace(" ", "_")
    if not text:
        return False
    return text in _TIME_SPLIT_MODE_TOKENS


def _ordered_cycle_split_ok(value: Mapping[str, object]) -> bool:
    train_window_end_cycle_id = _coalesce_int(value, "train_window_end_cycle_id")
    evaluation_cycle_id = _coalesce_int(value, "evaluation_cycle_id")
    return (
        train_window_end_cycle_id is not None
        and evaluation_cycle_id is not None
        and evaluation_cycle_id > train_window_end_cycle_id
    )


def _all_true(values: tuple[bool | None, ...]) -> bool | None:
    if any(value is None for value in values):
        return None
    if not values:
        return None
    return all(value is True for value in values)


def _coalesced_bool_check(values: tuple[bool | None, ...]) -> bool | None:
    present = tuple(value for value in values if value is not None)
    if not present:
        return None
    return all(value is True for value in present)


def _is_blocked_label(value: object, *, blocked: set[str]) -> bool:
    return _string(value).strip().lower() in blocked


def _worse_than_threshold(value: float | None, threshold: float) -> bool:
    return value is not None and value > threshold


def _coerce_ambiguity_level(*values: object) -> str:
    for value in values:
        level = _string(value).strip().lower()
        if level:
            return level
    return ""


def _worst_label(*values: object, blocked: set[str]) -> str:
    labels = tuple(_string(value).strip().lower() for value in values if _string(value).strip())
    for label in labels:
        if label in blocked:
            return label
    return labels[0] if labels else ""


def _blocker_group(blocker: str) -> str:
    if blocker in _BLOCKER_GROUP_BY_EXACT:
        return _BLOCKER_GROUP_BY_EXACT[blocker]
    for prefix, group in _BLOCKER_GROUP_BY_PREFIX.items():
        if blocker.startswith(prefix):
            return group
    return "other"


def _group_blockers(blockers: Sequence[object]) -> dict[str, list[str]]:
    grouped = {group: [] for group in _BLOCKER_GROUPS}
    for blocker in sorted({_string(value) for value in blockers if _string(value)}):
        grouped[_blocker_group(blocker)].append(blocker)
    return grouped


def _reviewer_status(label: str, blockers: Mapping[str, Sequence[str]]) -> str:
    if label == "candidate_ev_governance" and not any(blockers.values()):
        return "ready_for_phase3_ev_review"
    if blockers.get("safety_flags"):
        return "blocked_safety_flags"
    if label == "ev_negative_or_decaying":
        return "negative_or_decaying_do_not_promote"
    if blockers.get("semantic_resolution"):
        return "blocked_semantic_resolution_risk"
    if blockers.get("oos_leakage"):
        return "blocked_oos_or_leakage_evidence"
    if blockers.get("forecast_quality"):
        return "blocked_before_review"
    if blockers.get("ev"):
        return "blocked_ev_evidence"
    if blockers.get("phase3_readiness"):
        return "blocked_phase3_readiness"
    if label == "positive_ev_watch":
        return "watch_collect_more_evidence"
    if label == "ev_negative_or_decaying":
        return "negative_or_decaying_do_not_promote"
    return "blocked_before_review"


def _reviewer_next_action(status: str) -> str:
    return {
        "ready_for_phase3_ev_review": "review_candidate_ev_evidence_before_any_policy_change",
        "blocked_safety_flags": "restore_advisory_not_runtime_policy_flags_before_review",
        "blocked_semantic_resolution_risk": "resolve_semantic_resolution_risk_before_ev_review",
        "blocked_oos_or_leakage_evidence": "repair_oos_leakage_evidence_before_ev_review",
        "blocked_before_review": "repair_forecast_quality_evidence_before_ev_review",
        "blocked_ev_evidence": "collect_more_net_ev_after_costs_evidence",
        "blocked_phase3_readiness": "repair_phase3_governance_readiness_before_ev_review",
        "watch_collect_more_evidence": "collect_more_holdout_forecast_ev_evidence",
        "negative_or_decaying_do_not_promote": "keep_family_deprioritized_until_new_evidence",
    }.get(status, "repair_blockers_before_ev_review")


def _reviewer_decision_row(row: Mapping[str, object]) -> dict[str, object]:
    label = _string(row.get("ev_governance_label"), default="insufficient_ev_evidence")
    raw_blockers = list(row.get("ev_governance_blockers", ()))
    if (
        label == "insufficient_ev_evidence"
        and not _string(row.get("phase3_status"))
        and _safe_bool(row.get("forecast_metrics_complete")) is True
    ):
        raw_blockers.append("missing_phase3_governance_status")
    if _safe_bool(row.get("semantic_resolution_risk_clear")) is False:
        raw_blockers.append("semantic_resolution_risk_not_clear")
    if _safe_bool(row.get("forecast_metrics_advisory_only")) is not True:
        raw_blockers.append("forecast_metrics_not_advisory_only")
    if _safe_bool(row.get("forecast_metrics_not_for_runtime_policy")) is not True:
        raw_blockers.append("forecast_metrics_not_for_runtime_policy")
    if _safe_bool(row.get("forecast_time_split_ok")) is not True:
        raw_blockers.append("forecast_time_split_mode_missing_or_invalid")
    leakage_clear = _safe_bool(row.get("forecast_leakage_passed"))
    if leakage_clear is None:
        raw_blockers.append("forecast_leakage_check_missing")
    elif leakage_clear is False:
        raw_blockers.append("forecast_leakage_check_failed")
    blocker_groups = _group_blockers(raw_blockers)
    status = _reviewer_status(label, blocker_groups)
    semantic_clear = _safe_bool(row.get("semantic_resolution_risk_clear")) is True
    contract_required = _string(row.get("phase3_status")) == "advisory_allowlist_review"
    contract_complete = (not contract_required) or _safe_bool(row.get("strategy_family_contract_complete")) is True
    return {
        "family": _string(row.get("family"), default="unknown"),
        "ev_governance_label": label,
        "strategy_family_contract_required": contract_required,
        "strategy_family_contract_complete": contract_complete,
        "strategy_family_contract": dict(_mapping(row.get("strategy_family_contract"))),
        "reviewer_status": status,
        "reviewer_next_action": _reviewer_next_action(status),
        "blocker_groups": blocker_groups,
        "evidence_checklist": {
            "net_ev_after_costs_positive": _safe_float(row.get("mean_net_ev_bps")) is not None
            and _safe_float(row.get("mean_net_ev_bps")) > 0,
            "economic_inputs_complete": "missing_economic_input_evidence" not in blocker_groups["ev"],
            "aggregate_lcb_positive": _safe_float(row.get("lower_confidence_bound_net_ev_bps")) is not None
            and _safe_float(row.get("lower_confidence_bound_net_ev_bps")) > 0,
            "holdout_ev_positive": _safe_float(row.get("holdout_mean_net_ev_bps")) is not None
            and _safe_float(row.get("holdout_mean_net_ev_bps")) > 0,
            "holdout_lcb_positive": _safe_float(row.get("holdout_lower_confidence_bound_net_ev_bps")) is not None
            and _safe_float(row.get("holdout_lower_confidence_bound_net_ev_bps")) > 0,
            "forecast_metrics_complete": _safe_bool(row.get("forecast_metrics_complete")) is True,
            "forecast_oos_time_split": _safe_bool(row.get("forecast_time_split_ok")) is True,
            "forecast_leakage_clear": _safe_bool(row.get("forecast_leakage_passed")) is True,
            "semantic_resolution_risk_clear": semantic_clear,
            "phase3_allowlist_ready": _string(row.get("phase3_status")) == "advisory_allowlist_review",
            "strategy_family_contract_complete": contract_complete,
            "advisory_only_not_runtime_policy": not blocker_groups["safety_flags"],
        },
    }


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


def _contract_field_present(value: object) -> bool:
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, Mapping):
        return bool(value)
    if isinstance(value, Sequence) and not isinstance(value, (bytes, bytearray)):
        return bool(value)
    return value is not None and not isinstance(value, bool)


def _strategy_family_contracts(
    phase3_governance_summary: Mapping[str, object] | None,
) -> dict[str, dict[str, object]]:
    if not isinstance(phase3_governance_summary, Mapping):
        return {}

    rows: list[Mapping[str, object]] = list(
        _as_mapping_rows(phase3_governance_summary.get("phase3_strategy_family_contract_rows"))
    )
    rows.extend(_as_mapping_rows(phase3_governance_summary.get("strategy_family_contract_rows")))
    contracts_mapping = phase3_governance_summary.get("phase3_strategy_family_contracts")
    if isinstance(contracts_mapping, Mapping):
        for family, raw_contract in contracts_mapping.items():
            contract = dict(_mapping(raw_contract))
            contract.setdefault("family", family)
            rows.append(contract)

    contracts_by_family: dict[str, dict[str, object]] = {}
    for row in rows:
        family = _normalize_family(row.get("family") or row.get("family_id"))
        if family and family != "unknown":
            contracts_by_family[family] = dict(row)
    return contracts_by_family


def _strategy_contract_diagnostics(contract: Mapping[str, object] | None) -> tuple[bool, tuple[str, ...], dict[str, object]]:
    if not contract:
        return False, ("missing_strategy_family_contract",), {}

    gaps: list[str] = []
    missing_fields = tuple(
        key for key in _STRATEGY_CONTRACT_REQUIRED_KEYS if not _contract_field_present(contract.get(key))
    )
    if missing_fields:
        gaps.append("incomplete_strategy_family_contract")
    if contract.get("advisory_only") is not True:
        gaps.append("strategy_family_contract_not_advisory_only")
    if contract.get("not_for_runtime_policy") is not True:
        gaps.append("strategy_family_contract_not_for_runtime_policy")

    compact_contract = {
        "family_id": _string(contract.get("family_id")),
        "required_fields_present": not missing_fields,
        "missing_fields": missing_fields,
        "advisory_only": contract.get("advisory_only") is True,
        "not_for_runtime_policy": contract.get("not_for_runtime_policy") is True,
        "promotion_gate": _string(contract.get("promotion_gate")),
    }
    return not gaps, tuple(gaps), compact_contract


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
    min_forecast_metric_samples: int = 5,
    min_calibration_buckets: int = 2,
    max_semantic_ambiguity_score: float = 0.35,
    max_semantic_risk_score: float = 0.35,
    max_resolution_risk_score: float = 0.35,
) -> dict[str, object]:
    normalized_cycles = _normalize_cycles(cycles)
    cycle_ids = [_cycle_id(payload, index) for index, payload in enumerate(normalized_cycles)]
    train_cycle_ids, holdout_cycle_ids = _train_holdout_cycle_ids(cycle_ids)

    family_status = _phase3_family_status(phase3_governance_summary)
    strategy_contracts = _strategy_family_contracts(phase3_governance_summary)
    rows_by_family: dict[str, list[dict[str, object]]] = {}
    families_seen: set[str] = set(family_status) | set(strategy_contracts)
    skipped_by_reason: dict[str, int] = {}
    skipped_by_family: dict[str, list[str]] = {}
    seen_rows = 0
    accepted_rows = 0

    def _record_family_skip(family: str, reason: str) -> None:
        skipped_by_reason[reason] = skipped_by_reason.get(reason, 0) + 1
        skipped_by_family.setdefault(family, []).append(reason)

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
                _record_family_skip(family, "missing_expected_value_diagnostics")
                continue

            if ev_diagnostics.get("advisory_only") is not True:
                _record_family_skip(family, "ev_diagnostics_not_advisory_only")
                continue
            if ev_diagnostics.get("compare_only") is not True:
                _record_family_skip(family, "ev_diagnostics_not_compare_only")
                continue
            if ev_diagnostics.get("not_for_runtime_policy") is not True:
                _record_family_skip(family, "ev_diagnostics_not_for_runtime_policy")
                continue
            if ev_diagnostics.get("probability_ev_available") is not True:
                _record_family_skip(family, "probability_ev_unavailable")
                continue
            if ev_diagnostics.get("economics_evidence_complete") is not True:
                _record_family_skip(family, "missing_economic_input_evidence")
                continue
            if ev_diagnostics.get("quote_freshness_ready") is not True:
                _record_family_skip(family, "missing_quote_freshness")
                continue

            net_ev_bps = _safe_float(ev_diagnostics.get("net_ev_bps"))
            if net_ev_bps is None:
                _record_family_skip(family, "missing_or_invalid_net_ev_bps")
                continue

            forecast_brier_score = _coalesce_float(
                ev_diagnostics,
                "forecast_brier_score",
                "brier_score",
            )
            forecast_baseline_brier_score = _coalesce_float(
                ev_diagnostics,
                "forecast_baseline_brier_score",
                "baseline_brier_score",
            )
            forecast_log_loss = _coalesce_float(
                ev_diagnostics,
                "forecast_log_loss",
                "log_loss",
            )
            forecast_baseline_log_loss = _coalesce_float(
                ev_diagnostics,
                "forecast_baseline_log_loss",
                "baseline_log_loss",
            )
            calibration_error = _coalesce_float(
                ev_diagnostics,
                "calibration_error",
                "forecast_calibration_error",
            )
            forecast_metric_sample_count = _coalesce_int(
                ev_diagnostics,
                "forecast_metric_sample_count",
                "forecast_sample_count",
            )
            calibration_bucket_count = _coalesce_int(
                ev_diagnostics,
                "calibration_bucket_count",
            )

            forecast_split_mode = ev_diagnostics.get("forecast_split_mode")
            forecast_evaluation_mode = ev_diagnostics.get("forecast_evaluation_mode")
            time_split_mode = ev_diagnostics.get("time_split_mode")
            forecast_time_split_ok = bool(
                _is_oos_split_mode(forecast_evaluation_mode)
                or _is_oos_split_mode(forecast_split_mode)
                or _is_oos_split_mode(time_split_mode)
                or _ordered_cycle_split_ok(ev_diagnostics)
            )

            leakage_check_values = (
                _safe_bool(ev_diagnostics.get("leakage_check_passed")),
                _safe_bool(ev_diagnostics.get("leak_check_passed")),
            )
            leakage_check_passed = _coalesced_bool_check(leakage_check_values)

            semantic_ambiguity_blocked = _safe_bool(ev_diagnostics.get("semantic_ambiguity_blocked")) is True

            positive_after_cost = ev_diagnostics.get("positive_after_cost")
            rows_by_family.setdefault(family, []).append(
                {
                    "cycle_id": cycle_id,
                    "net_ev_bps": net_ev_bps,
                    "positive_after_cost": positive_after_cost,
                    "forecast_quality_label": _forecast_quality_label(row, ev_diagnostics),
                    "forecast_brier_score": forecast_brier_score,
                    "forecast_baseline_brier_score": forecast_baseline_brier_score,
                    "forecast_brier_improvement": (
                        forecast_baseline_brier_score - forecast_brier_score
                        if forecast_brier_score is not None and forecast_baseline_brier_score is not None
                        else None
                    ),
                    "forecast_log_loss": forecast_log_loss,
                    "forecast_baseline_log_loss": forecast_baseline_log_loss,
                    "forecast_log_loss_improvement": (
                        forecast_baseline_log_loss - forecast_log_loss
                        if forecast_log_loss is not None and forecast_baseline_log_loss is not None
                        else None
                    ),
                    "forecast_metric_sample_count": forecast_metric_sample_count,
                    "forecast_calibration_error": calibration_error,
                    "forecast_calibration_bucket_count": calibration_bucket_count,
                    "forecast_metrics_advisory_only": _safe_bool(ev_diagnostics.get("forecast_metrics_advisory_only")),
                    "forecast_metrics_not_for_runtime_policy": _safe_bool(
                        ev_diagnostics.get("forecast_metrics_not_for_runtime_policy")
                    ),
                    "forecast_evaluation_mode": forecast_evaluation_mode,
                    "forecast_split_mode": forecast_split_mode,
                    "time_split_mode": time_split_mode,
                    "forecast_time_split_ok": forecast_time_split_ok,
                    "leakage_check_passed": leakage_check_passed,
                    "semantic_ambiguity_blocked": semantic_ambiguity_blocked,
                    "semantic_ambiguity_score": _safe_float(ev_diagnostics.get("semantic_ambiguity_score")),
                    "semantic_risk_score": _safe_float(ev_diagnostics.get("semantic_risk_score")),
                    "semantic_ambiguity_level": _coerce_ambiguity_level(
                        ev_diagnostics.get("semantic_ambiguity_level")
                    ),
                    "semantic_risk_level": _coerce_ambiguity_level(ev_diagnostics.get("semantic_risk_level")),
                    "resolution_risk_score": _safe_float(ev_diagnostics.get("resolution_risk_score")),
                    "resolution_ambiguity_level": _coerce_ambiguity_level(
                        ev_diagnostics.get("resolution_ambiguity_level")
                    ),
                    "resolution_risk_label": _coerce_ambiguity_level(ev_diagnostics.get("resolution_risk_label")),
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

        forecast_brier_improvements = [
            float(item["forecast_brier_improvement"]) for item in values if item.get("forecast_brier_improvement") is not None
        ]
        forecast_log_loss_improvements = [
            float(item["forecast_log_loss_improvement"])
            for item in values
            if item.get("forecast_log_loss_improvement") is not None
        ]
        forecast_calibration_errors = [
            float(item["forecast_calibration_error"])
            for item in values
            if item.get("forecast_calibration_error") is not None
        ]
        forecast_metric_sample_counts = [
            int(item["forecast_metric_sample_count"])
            for item in values
            if item.get("forecast_metric_sample_count") is not None
        ]
        forecast_calibration_bucket_counts = [
            int(item["forecast_calibration_bucket_count"])
            for item in values
            if item.get("forecast_calibration_bucket_count") is not None
        ]

        forecast_metrics_present = [
            item
            for item in values
            if item.get("forecast_brier_improvement") is not None
            and item.get("forecast_log_loss_improvement") is not None
        ]
        forecast_brier_improvement_mean = (
            statistics.mean(forecast_brier_improvements) if forecast_brier_improvements else None
        )
        forecast_log_loss_improvement_mean = (
            statistics.mean(forecast_log_loss_improvements) if forecast_log_loss_improvements else None
        )
        forecast_calibration_error_mean = (
            statistics.mean(forecast_calibration_errors) if forecast_calibration_errors else None
        )
        forecast_metric_sample_count = min(forecast_metric_sample_counts) if forecast_metric_sample_counts else None
        forecast_calibration_bucket_count = (
            min(forecast_calibration_bucket_counts)
            if forecast_calibration_bucket_counts
            else None
        )

        forecast_metrics_missing = bool(values) and len(forecast_metrics_present) != len(values)
        forecast_metrics_not_advisory = any(
            item.get("forecast_metrics_advisory_only") is not True for item in values
        )
        forecast_metrics_not_runtime = any(
            item.get("forecast_metrics_not_for_runtime_policy") is not True for item in values
        )
        forecast_metrics_non_positive_improvement = any(
            item.get("forecast_brier_improvement") is not None and item.get("forecast_brier_improvement") <= 0
            for item in values
        ) or any(
            item.get("forecast_log_loss_improvement") is not None and item.get("forecast_log_loss_improvement") <= 0
            for item in values
        )
        forecast_time_split_ok = all(item.get("forecast_time_split_ok") for item in values)
        leakage_passed = _all_true(
            tuple(item.get("leakage_check_passed") for item in values)
        )

        semantic_ambiguity_score = max(
            (
                float(item["semantic_ambiguity_score"])
                for item in values
                if item.get("semantic_ambiguity_score") is not None
            ),
            default=None,
        )
        semantic_risk_score = max(
            (float(item["semantic_risk_score"]) for item in values if item.get("semantic_risk_score") is not None),
            default=None,
        )
        resolution_risk_score = max(
            (
                float(item["resolution_risk_score"])
                for item in values
                if item.get("resolution_risk_score") is not None
            ),
            default=None,
        )
        semantic_ambiguity_blocked = any(item.get("semantic_ambiguity_blocked") for item in values)
        semantic_ambiguity_level = _worst_label(
            *(item.get("semantic_ambiguity_level") for item in values if item.get("semantic_ambiguity_level") is not None),
            blocked=_SEMANTIC_RISK_LABEL_BLOCKLIST,
        )
        semantic_risk_level = _worst_label(
            *(item.get("semantic_risk_level") for item in values if item.get("semantic_risk_level") is not None),
            blocked=_SEMANTIC_RISK_LABEL_BLOCKLIST,
        )
        resolution_risk_label = _worst_label(
            *(item.get("resolution_risk_label") for item in values if item.get("resolution_risk_label") is not None),
            blocked=_RESOLUTION_RISK_LABEL_BLOCKLIST,
        )
        resolution_ambiguity_level = _worst_label(
            *(item.get("resolution_ambiguity_level") for item in values if item.get("resolution_ambiguity_level") is not None),
            blocked=_RESOLUTION_AMBIGUITY_LEVEL_BLOCKLIST,
        )

        forecast_metrics_sample_count_sufficient = (
            forecast_metric_sample_count >= min_forecast_metric_samples
            if forecast_metric_sample_count is not None
            else False
        )
        forecast_metrics_bucket_sufficient = (
            forecast_calibration_bucket_count is not None
            and forecast_calibration_bucket_count >= min_calibration_buckets
        )
        forecast_metrics_ok = (
            not forecast_metrics_missing
            and not forecast_metrics_non_positive_improvement
            and not forecast_metrics_not_advisory
            and not forecast_metrics_not_runtime
            and forecast_metrics_sample_count_sufficient
            and forecast_metrics_bucket_sufficient
        )

        semantic_risk_issues = (
            semantic_ambiguity_blocked
            or _worse_than_threshold(semantic_ambiguity_score, max_semantic_ambiguity_score)
            or _worse_than_threshold(semantic_risk_score, max_semantic_risk_score)
            or _worse_than_threshold(resolution_risk_score, max_resolution_risk_score)
            or _is_blocked_label(semantic_ambiguity_level, blocked=_SEMANTIC_RISK_LABEL_BLOCKLIST)
            or _is_blocked_label(semantic_risk_level, blocked=_SEMANTIC_RISK_LABEL_BLOCKLIST)
            or _is_blocked_label(resolution_risk_label, blocked=_RESOLUTION_RISK_LABEL_BLOCKLIST)
            or _is_blocked_label(resolution_ambiguity_level, blocked=_RESOLUTION_AMBIGUITY_LEVEL_BLOCKLIST)
        )

        blockers: list[str] = []
        family_skipped_reasons = tuple(skipped_by_family.get(family, ()))
        if "ev_diagnostics_not_advisory_only" in family_skipped_reasons:
            blockers.append("ev_diagnostics_not_advisory_only")
        if "ev_diagnostics_not_compare_only" in family_skipped_reasons:
            blockers.append("ev_diagnostics_not_compare_only")
        if "ev_diagnostics_not_for_runtime_policy" in family_skipped_reasons:
            blockers.append("ev_diagnostics_not_for_runtime_policy")
        if "missing_economic_input_evidence" in family_skipped_reasons:
            blockers.append("missing_economic_input_evidence")
        if "missing_quote_freshness" in family_skipped_reasons:
            blockers.append("missing_quote_freshness")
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
        contract_complete, contract_gaps, strategy_contract = _strategy_contract_diagnostics(
            strategy_contracts.get(family)
        )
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

        if phase3_status == "advisory_allowlist_review" and contract_gaps:
            blockers.extend(contract_gaps)

        if (
            phase3_status == "advisory_allowlist_review"
            and metrics_positive
            and ev_sample_count >= min_total_samples
            and holdout_sample_count >= min_holdout_samples
            and forecast_metrics_ok
            and forecast_time_split_ok
            and leakage_passed is True
            and contract_complete
            and not semantic_risk_issues
            and not blockers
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

        if phase3_status == "advisory_allowlist_review" and ev_governance_label != "candidate_ev_governance":
            if forecast_metrics_missing:
                blockers.append("missing_forecast_metric_evidence")
            if forecast_metrics_not_advisory:
                blockers.append("forecast_metrics_not_advisory_only")
            if forecast_metrics_not_runtime:
                blockers.append("forecast_metrics_not_for_runtime_policy")
            if forecast_metrics_non_positive_improvement:
                blockers.append("forecast_metric_improvement_not_positive")
            if not forecast_metrics_sample_count_sufficient:
                blockers.append("insufficient_forecast_metric_samples")
            if not forecast_metrics_bucket_sufficient:
                blockers.append("insufficient_calibration_bucket_count")
            if not forecast_time_split_ok:
                blockers.append("forecast_time_split_mode_missing_or_invalid")
            if leakage_passed is None:
                blockers.append("forecast_leakage_check_missing")
            elif leakage_passed is False:
                blockers.append("forecast_leakage_check_failed")
            if semantic_ambiguity_blocked:
                blockers.append("semantic_ambiguity_blocked")
            if _worse_than_threshold(semantic_ambiguity_score, max_semantic_ambiguity_score):
                blockers.append("semantic_ambiguity_score_exceeds_threshold")
            if _worse_than_threshold(semantic_risk_score, max_semantic_risk_score):
                blockers.append("semantic_risk_score_exceeds_threshold")
            if _is_blocked_label(semantic_ambiguity_level, blocked=_SEMANTIC_RISK_LABEL_BLOCKLIST):
                blockers.append("semantic_ambiguity_level_blocked")
            if _is_blocked_label(semantic_risk_level, blocked=_SEMANTIC_RISK_LABEL_BLOCKLIST):
                blockers.append("semantic_risk_level_blocked")
            if _worse_than_threshold(resolution_risk_score, max_resolution_risk_score):
                blockers.append("resolution_risk_score_exceeds_threshold")
            if _is_blocked_label(
                resolution_risk_label, blocked=_RESOLUTION_RISK_LABEL_BLOCKLIST
            ):
                blockers.append("resolution_risk_label_blocked")
            if _is_blocked_label(
                resolution_ambiguity_level, blocked=_RESOLUTION_AMBIGUITY_LEVEL_BLOCKLIST
            ):
                blockers.append("resolution_ambiguity_level_blocked")

        family_rows.append(
            {
                "family": family,
                "phase3_status": phase3_status,
                "strategy_family_contract_complete": contract_complete,
                "strategy_family_contract": strategy_contract,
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
                "forecast_brier_improvement_mean": forecast_brier_improvement_mean,
                "forecast_log_loss_improvement_mean": forecast_log_loss_improvement_mean,
                "forecast_calibration_error": forecast_calibration_error_mean,
                "forecast_calibration_bucket_count": forecast_calibration_bucket_count,
                "forecast_metric_sample_count": forecast_metric_sample_count,
                "forecast_metrics_complete": forecast_metrics_ok,
                "forecast_metrics_advisory_only": not forecast_metrics_not_advisory,
                "forecast_metrics_not_for_runtime_policy": not forecast_metrics_not_runtime,
                "forecast_time_split_ok": forecast_time_split_ok,
                "forecast_leakage_passed": leakage_passed,
                "semantic_ambiguity_blocked": semantic_ambiguity_blocked,
                "semantic_resolution_risk_clear": not semantic_risk_issues,
                "semantic_ambiguity_score": semantic_ambiguity_score,
                "semantic_risk_score": semantic_risk_score,
                "semantic_ambiguity_level": semantic_ambiguity_level,
                "semantic_risk_level": semantic_risk_level,
                "resolution_risk_score": resolution_risk_score,
                "resolution_ambiguity_level": resolution_ambiguity_level,
                "resolution_risk_label": resolution_risk_label,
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

    strategy_contract_gap_counts: Counter[str] = Counter()
    strategy_contract_blockers = {
        "missing_strategy_family_contract",
        "incomplete_strategy_family_contract",
        "strategy_family_contract_not_advisory_only",
        "strategy_family_contract_not_for_runtime_policy",
    }
    for row in sorted_rows:
        for blocker in _as_sequence(row.get("ev_governance_blockers")):
            blocker_text = _string(blocker)
            if blocker_text in strategy_contract_blockers:
                strategy_contract_gap_counts[blocker_text] += 1

    reviewer_rows = tuple(_reviewer_decision_row(row) for row in sorted_rows)
    reviewer_status_counts = Counter(_string(row["reviewer_status"]) for row in reviewer_rows)
    reviewer_next_action_counts = Counter(_string(row["reviewer_next_action"]) for row in reviewer_rows)
    reviewer_blocker_group_counts: dict[str, int] = {group: 0 for group in _BLOCKER_GROUPS}
    reviewer_blocker_family_sets: dict[tuple[str, str], set[str]] = {}
    for row in reviewer_rows:
        family = _string(row.get("family"), default="unknown")
        blocker_groups = _mapping(row.get("blocker_groups"))
        for group in _BLOCKER_GROUPS:
            blockers = tuple(_string(value) for value in _as_sequence(blocker_groups.get(group)) if _string(value))
            if blockers:
                reviewer_blocker_group_counts[group] += 1
            for blocker in blockers:
                reviewer_blocker_family_sets.setdefault((group, blocker), set()).add(family)
    reviewer_top_blockers = tuple(
        {
            "blocker": blocker,
            "group": group,
            "family_count": len(families),
        }
        for (group, blocker), families in sorted(
            reviewer_blocker_family_sets.items(),
            key=lambda item: (
                -len(item[1]),
                _BLOCKER_GROUP_REPORT_PRIORITY.get(item[0][0], 99),
                item[0][1],
            ),
        )
    )
    reviewer_evidence_gap_counts: dict[str, int] = {key: 0 for key in _EVIDENCE_CHECKLIST_KEYS}
    reviewer_evidence_gap_matrix: list[dict[str, object]] = []
    for row in reviewer_rows:
        checklist = _mapping(row.get("evidence_checklist"))
        family = _string(row.get("family"), default="unknown")
        if not rows_by_family.get(family):
            missing_evidence = _EVIDENCE_CHECKLIST_KEYS
        else:
            family_skipped_reasons = set(skipped_by_family.get(family, ()))
            missing = {
                key for key in _EVIDENCE_CHECKLIST_KEYS if _safe_bool(checklist.get(key)) is not True
            }
            if family_skipped_reasons & {
                "ev_diagnostics_not_advisory_only",
                "ev_diagnostics_not_for_runtime_policy",
            }:
                missing.add("advisory_only_not_runtime_policy")
            if "missing_economic_input_evidence" in family_skipped_reasons:
                missing.add("economic_inputs_complete")
            missing_evidence = tuple(key for key in _EVIDENCE_CHECKLIST_KEYS if key in missing)
        for key in missing_evidence:
            reviewer_evidence_gap_counts[key] += 1
        if missing_evidence:
            reviewer_evidence_gap_matrix.append(
                {
                    "family": family,
                    "reviewer_status": _string(row.get("reviewer_status"), default="blocked_before_review"),
                    "missing_evidence": missing_evidence,
                }
            )
    reviewer_ready_family_count = reviewer_status_counts.get("ready_for_phase3_ev_review", 0)
    reviewer_blocked_family_count = sum(
        1 for row in reviewer_rows if str(row.get("reviewer_status", "")).startswith("blocked_")
    )
    skipped_rows = seen_rows - accepted_rows

    def _bucket(target: str) -> tuple[str, ...]:
        return tuple(row["family"] for row in sorted_rows if row["ev_governance_label"] == target)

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
        "phase3_ev_strategy_contract_gap_counts": dict(sorted(strategy_contract_gap_counts.items())),
        "phase3_ev_reviewer_decision_rows": reviewer_rows,
        "phase3_ev_reviewer_status_counts": dict(sorted(reviewer_status_counts.items())),
        "phase3_ev_reviewer_blocker_group_counts": dict(sorted(reviewer_blocker_group_counts.items())),
        "phase3_ev_reviewer_next_action_counts": dict(sorted(reviewer_next_action_counts.items())),
        "phase3_ev_reviewer_top_blockers": reviewer_top_blockers,
        "phase3_ev_review_scope": dict(_REVIEW_SCOPE),
        "phase3_ev_reviewer_evidence_gap_counts": reviewer_evidence_gap_counts,
        "phase3_ev_reviewer_ready_family_count": reviewer_ready_family_count,
        "phase3_ev_reviewer_blocked_family_count": reviewer_blocked_family_count,
        "phase3_ev_reviewer_human_review_required_family_count": reviewer_ready_family_count,
        "phase3_ev_reviewer_evidence_gap_matrix": tuple(reviewer_evidence_gap_matrix),
        "phase3_ev_rows_examined": seen_rows,
        "phase3_ev_rows_valid": accepted_rows,
        "phase3_ev_rows_skipped": skipped_rows,
        "phase3_ev_rows_skipped_by_reason": dict(sorted(skipped_by_reason.items())),
        "phase3_ev_governance_thresholds": {
            "min_total_samples": min_total_samples,
            "min_holdout_samples": min_holdout_samples,
            "min_forecast_metric_samples": min_forecast_metric_samples,
            "min_calibration_buckets": min_calibration_buckets,
            "max_semantic_ambiguity_score": max_semantic_ambiguity_score,
            "max_semantic_risk_score": max_semantic_risk_score,
            "max_resolution_risk_score": max_resolution_risk_score,
        },
    }


__all__ = ["build_phase3_ev_governance_artifacts"]
