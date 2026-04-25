from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import math
import statistics

from src.validation.shadow_pnl import SHADOW_MARKOUT_HORIZONS_SECONDS, ShadowTradeObservation

SCORECARD_SCHEMA_VERSION = "family_profitability_scorecard_v1"
FORECAST_POLICY_COUNTERFACTUAL_SCHEMA_VERSION = "forecast_policy_shadow_pnl_counterfactual_v1"
GATE_VERSION = "phase3_profitability_gates_v1"
CONFIDENCE_METHOD = "normal_lcb_v1"
DEFAULT_CONFIDENCE_LEVEL = 0.95
_DEFAULT_Z_BY_CONFIDENCE_LEVEL = {0.95: 1.96}
_LABEL_RANK = {
    "candidate_live_canary": 0,
    "negative_edge_kill": 1,
    "positive_watch": 2,
    "noisy_monitor": 3,
    "insufficient_evidence": 4,
}
_ACTION_BY_LABEL = {
    "candidate_live_canary": "advisory_candidate_live_canary_review",
    "negative_edge_kill": "advisory_review_negative_edge",
    "noisy_monitor": "advisory_monitor_noisy_family",
    "positive_watch": "advisory_positive_watch",
    "insufficient_evidence": "advisory_collect_more_evidence",
}
_FORECAST_POLICY_FIELDS = (
    ("current_policy", "current_policy_shadow_pnl"),
    ("no_forecast_gate", "no_forecast_gate_shadow_pnl"),
    ("family_only_forecast_gate", "family_only_forecast_gate_shadow_pnl"),
    ("market_prior_only", "market_prior_only_shadow_pnl"),
    ("hybrid_forecast", "hybrid_forecast_shadow_pnl"),
)
_FORECAST_POLICY_ALIASES = {
    **{policy: policy for policy, _field in _FORECAST_POLICY_FIELDS},
    **{field: policy for policy, field in _FORECAST_POLICY_FIELDS},
}


@dataclass(frozen=True, slots=True)
class ProfitabilityScorecardConfig:
    min_shadow_trade_candidates: int = 100
    min_resolved_or_markout_samples: int = 50
    intended_live_order_size: float = 1.0
    max_drawdown_risk_cap: float = 0.0
    confidence_level: float = DEFAULT_CONFIDENCE_LEVEL
    live_readiness_blockers: tuple[str, ...] = ("live_readiness_not_evaluated",)


@dataclass(frozen=True, slots=True)
class FamilyProfitabilityScorecard:
    family: str
    sample_count: int
    resolved_count: int
    resolved_or_markout_sample_count: int
    entry_edge_mean_bps: float
    markout_mean_bps_by_horizon: dict[str, float]
    markout_observed_count_by_horizon: dict[str, int]
    net_pnl_mean: float
    net_pnl_median: float
    win_rate: float
    loss_rate: float
    max_drawdown_proxy: float
    capacity_mean_notional: float
    capacity_p10_notional: float
    lower_confidence_bound_net_pnl: float | None
    confidence_method: str
    confidence_level: float
    evidence_quality_label: str
    profitability_label: str
    recommended_action: str
    gate_results: dict[str, bool]
    gate_failures: tuple[str, ...]
    advisory_only: bool = True
    not_for_runtime_policy: bool = True

    def to_dict(self) -> dict[str, object]:
        return {
            "family": self.family,
            "sample_count": self.sample_count,
            "resolved_count": self.resolved_count,
            "resolved_or_markout_sample_count": self.resolved_or_markout_sample_count,
            "entry_edge_mean_bps": self.entry_edge_mean_bps,
            "markout_mean_bps_by_horizon": dict(self.markout_mean_bps_by_horizon),
            "markout_observed_count_by_horizon": dict(self.markout_observed_count_by_horizon),
            "net_pnl_mean": self.net_pnl_mean,
            "net_pnl_median": self.net_pnl_median,
            "win_rate": self.win_rate,
            "loss_rate": self.loss_rate,
            "max_drawdown_proxy": self.max_drawdown_proxy,
            "capacity_mean_notional": self.capacity_mean_notional,
            "capacity_p10_notional": self.capacity_p10_notional,
            "lower_confidence_bound_net_pnl": self.lower_confidence_bound_net_pnl,
            "confidence_method": self.confidence_method,
            "confidence_level": self.confidence_level,
            "evidence_quality_label": self.evidence_quality_label,
            "profitability_label": self.profitability_label,
            "recommended_action": self.recommended_action,
            "gate_results": dict(self.gate_results),
            "gate_failures": list(self.gate_failures),
            "advisory_only": self.advisory_only,
            "not_for_runtime_policy": self.not_for_runtime_policy,
        }


def _round6(value: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return round(value, 6)


def _finite_optional(value: object) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _non_negative(value: object) -> float:
    number = _finite_optional(value)
    if number is None or number < 0.0:
        return 0.0
    return number


def _mean(values: Sequence[float]) -> float:
    finite = [value for value in values if math.isfinite(value)]
    if not finite:
        return 0.0
    return _round6(sum(finite) / len(finite))


def _median(values: Sequence[float]) -> float:
    finite = [value for value in values if math.isfinite(value)]
    if not finite:
        return 0.0
    return _round6(float(statistics.median(finite)))


def _status_by_horizon(row: ShadowTradeObservation) -> dict[str, str]:
    value = row.markout_status_by_horizon
    if isinstance(value, Mapping):
        return {str(key): str(status) for key, status in value.items() if str(key) and str(status)}
    out: dict[str, str] = {}
    for item in value:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            horizon = str(item[0]).strip()
            status = str(item[1]).strip()
            if horizon and status:
                out[horizon] = status
    return out


def _markout_field_name(horizon: str) -> str:
    return f"markout_{horizon}_bps"


def _observed_markout_values(rows: Sequence[ShadowTradeObservation], horizon: str) -> list[float]:
    values: list[float] = []
    for row in rows:
        if row.observation_status != "observed":
            continue
        if _status_by_horizon(row).get(horizon) != "observed":
            continue
        value = _finite_optional(getattr(row, _markout_field_name(horizon), None))
        if value is not None:
            values.append(value)
    return values


def _resolved_rows(rows: Sequence[ShadowTradeObservation]) -> list[ShadowTradeObservation]:
    resolved: list[ShadowTradeObservation] = []
    for row in rows:
        if row.observation_status != "observed":
            continue
        if str(row.resolution_status).strip().lower() != "resolved":
            continue
        if _finite_optional(row.net_resolution_pnl) is None:
            continue
        resolved.append(row)
    return resolved


def _observed_rows(rows: Sequence[ShadowTradeObservation]) -> list[ShadowTradeObservation]:
    return [row for row in rows if row.observation_status == "observed"]


def _resolved_or_markout_sample_count(rows: Sequence[ShadowTradeObservation]) -> int:
    count = 0
    for row in _observed_rows(rows):
        has_resolved = str(row.resolution_status).strip().lower() == "resolved" and _finite_optional(row.net_resolution_pnl) is not None
        statuses = _status_by_horizon(row)
        has_markout = any(
            statuses.get(horizon) == "observed" and _finite_optional(getattr(row, _markout_field_name(horizon), None)) is not None
            for horizon in SHADOW_MARKOUT_HORIZONS_SECONDS
        )
        if has_resolved or has_markout:
            count += 1
    return count


def _normalized_min_samples(value: int) -> int:
    try:
        samples = int(value)
    except (TypeError, ValueError):
        return 1
    return max(1, samples)


def _normalized_policy_name(value: object) -> str | None:
    text = str(value).strip().lower()
    if not text:
        return None
    return _FORECAST_POLICY_ALIASES.get(text)


def _policy_name_values(value: object) -> tuple[object, ...]:
    if value is None:
        return ()
    if isinstance(value, Mapping):
        return tuple(key for key, enabled in value.items() if bool(enabled))
    if isinstance(value, (str, bytes, bytearray)):
        return (value,)
    if isinstance(value, Iterable):
        return tuple(value)
    return (value,)


def _normalize_policy_memberships(policy_memberships: Mapping[str, object] | None) -> dict[str, frozenset[str]]:
    if policy_memberships is None:
        return {}
    normalized: dict[str, frozenset[str]] = {}
    for raw_key, raw_policies in policy_memberships.items():
        key = str(raw_key).strip()
        if not key:
            continue
        policies = {
            policy_name
            for value in _policy_name_values(raw_policies)
            for policy_name in [_normalized_policy_name(value)]
            if policy_name is not None
        }
        normalized[key] = frozenset(policies)
    return normalized


def _family_counts(rows: Sequence[ShadowTradeObservation]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        family = str(row.family).strip() or "unknown"
        counts[family] = counts.get(family, 0) + 1
    return {family: counts[family] for family in sorted(counts)}


def _forecast_policy_shadow_pnl_metrics(
    rows: Sequence[ShadowTradeObservation],
    *,
    status: str,
    missing_policy_metadata_count: int,
) -> dict[str, object]:
    selected = sorted(rows, key=lambda row: (row.cycle_id, row.candidate_key, row.market_id, row.token_id))
    observed = sorted(_observed_rows(selected), key=lambda row: (row.cycle_id, row.candidate_key, row.market_id, row.token_id))
    resolved = sorted(_resolved_rows(selected), key=lambda row: (row.cycle_id, row.candidate_key, row.market_id, row.token_id))
    pnls = [float(row.net_resolution_pnl) for row in resolved if row.net_resolution_pnl is not None]
    has_resolved_pnl = bool(pnls)
    metrics: dict[str, object] = {
        "status": status,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "selected_count": len(selected),
        "observed_count": len(observed),
        "resolved_count": len(resolved),
        "resolved_pnl_sample_count": len(pnls),
        "resolved_or_markout_sample_count": _resolved_or_markout_sample_count(selected),
        "missing_policy_metadata_count": missing_policy_metadata_count,
        "total_net_resolution_pnl": _round6(sum(pnls)) if has_resolved_pnl else None,
        "mean_net_resolution_pnl": _mean(pnls) if has_resolved_pnl else None,
        "median_net_resolution_pnl": _median(pnls) if has_resolved_pnl else None,
        "mean_entry_edge_bps": _mean([row.net_entry_edge_bps for row in observed]),
    }
    for horizon in SHADOW_MARKOUT_HORIZONS_SECONDS:
        markout_values = _observed_markout_values(observed, horizon)
        metrics[f"mean_markout_{horizon}_bps"] = _mean(markout_values)
        metrics[f"markout_{horizon}_observed_count"] = len(markout_values)
    metrics["family_counts"] = _family_counts(observed)
    return metrics


def build_forecast_policy_shadow_pnl_counterfactual(
    observations: Sequence[ShadowTradeObservation],
    *,
    policy_memberships: Mapping[str, object] | None = None,
    min_resolved_or_markout_samples: int = 1,
) -> dict[str, object]:
    rows = list(observations)
    normalized_memberships = _normalize_policy_memberships(policy_memberships)
    metadata_missing_count = (
        len(rows)
        if policy_memberships is None
        else sum(1 for row in rows if str(row.candidate_key).strip() not in normalized_memberships)
    )
    min_samples = _normalized_min_samples(min_resolved_or_markout_samples)
    payload: dict[str, object] = {
        "forecast_policy_pnl_counterfactual_schema_version": FORECAST_POLICY_COUNTERFACTUAL_SCHEMA_VERSION,
        "forecast_policy_pnl_counterfactual_advisory_only": True,
        "forecast_policy_pnl_counterfactual_not_for_runtime_policy": True,
    }

    for policy, field_name in _FORECAST_POLICY_FIELDS:
        use_current_policy_fallback = policy == "current_policy" and policy_memberships is None
        if use_current_policy_fallback:
            selected = rows
        elif policy_memberships is None:
            selected = []
        else:
            selected = [
                row
                for row in rows
                if policy in normalized_memberships.get(str(row.candidate_key).strip(), frozenset())
            ]

        evidence_count = _resolved_or_markout_sample_count(selected)
        resolved_pnl_count = len(_resolved_rows(selected))
        if (policy_memberships is None or metadata_missing_count > 0) and not use_current_policy_fallback:
            status = "not_computed"
        elif not selected:
            status = "no_selection"
        elif evidence_count < min_samples:
            status = "insufficient_evidence"
        elif resolved_pnl_count <= 0:
            status = "pending_outcomes"
        elif resolved_pnl_count < min_samples:
            status = "insufficient_outcome_evidence"
        else:
            status = "available"
        payload[field_name] = _forecast_policy_shadow_pnl_metrics(
            selected,
            status=status,
            missing_policy_metadata_count=metadata_missing_count,
        )

    return payload


def _max_drawdown_proxy(pnls: Sequence[float]) -> float:
    cumulative = 0.0
    peak = 0.0
    max_drawdown = 0.0
    for pnl in pnls:
        cumulative += pnl
        peak = max(peak, cumulative)
        max_drawdown = max(max_drawdown, peak - cumulative)
    return _round6(max_drawdown)


def _p10(values: Sequence[float]) -> float:
    finite = sorted(value for value in values if math.isfinite(value) and value >= 0.0)
    if not finite:
        return 0.0
    index = math.floor((len(finite) - 1) * 0.10)
    return _round6(finite[index])


def _normal_lcb(values: Sequence[float], *, confidence_level: float) -> float | None:
    finite = [value for value in values if math.isfinite(value)]
    if len(finite) < 2:
        return None
    z_score = _DEFAULT_Z_BY_CONFIDENCE_LEVEL.get(confidence_level, 1.96)
    mean = sum(finite) / len(finite)
    sample_stdev = statistics.stdev(finite)
    lcb = mean - z_score * sample_stdev / math.sqrt(len(finite))
    return _round6(lcb)


def _normalize_config(config: ProfitabilityScorecardConfig | None) -> ProfitabilityScorecardConfig:
    return config if config is not None else ProfitabilityScorecardConfig()


def _gate_failures(gate_results: Mapping[str, bool]) -> tuple[str, ...]:
    return tuple(key for key in gate_results if not gate_results[key])


def _label_for(*, evidence_ok: bool, mean_pnl: float, median_pnl: float, gate_results: Mapping[str, bool]) -> str:
    if not evidence_ok:
        return "insufficient_evidence"
    if mean_pnl < 0.0 or median_pnl < 0.0:
        return "negative_edge_kill"
    if mean_pnl > 0.0:
        canary_gates = all(gate_results.values())
        if canary_gates:
            return "candidate_live_canary"
        if not gate_results.get("lower_confidence_bound_net_pnl", False) or not gate_results.get("max_drawdown_within_risk_cap", False):
            return "noisy_monitor"
        return "positive_watch"
    return "noisy_monitor"


def _build_scorecard(
    family: str,
    rows: Sequence[ShadowTradeObservation],
    *,
    config: ProfitabilityScorecardConfig,
) -> FamilyProfitabilityScorecard:
    observed = sorted(_observed_rows(rows), key=lambda row: (row.cycle_id, row.candidate_key, row.market_id, row.token_id))
    resolved = sorted(_resolved_rows(rows), key=lambda row: (row.cycle_id, row.candidate_key, row.market_id, row.token_id))
    pnls = [float(row.net_resolution_pnl) for row in resolved if row.net_resolution_pnl is not None]
    capacities = [_non_negative(row.executable_notional) for row in observed]
    sample_count = len(observed)
    resolved_count = len(resolved)
    resolved_or_markout_sample_count = _resolved_or_markout_sample_count(observed)
    net_pnl_mean = _mean(pnls)
    net_pnl_median = _median(pnls)
    lower_bound = _normal_lcb(pnls, confidence_level=config.confidence_level)
    win_count = sum(1 for row in resolved if str(row.resolved_win_loss).strip().lower() == "win")
    loss_count = sum(1 for row in resolved if str(row.resolved_win_loss).strip().lower() == "loss")
    markout_values_by_horizon = {horizon: _observed_markout_values(observed, horizon) for horizon in SHADOW_MARKOUT_HORIZONS_SECONDS}
    capacity_mean = _mean(capacities)
    capacity_p10 = _p10(capacities)
    max_drawdown = _max_drawdown_proxy(pnls)
    intended_live_order_size = _non_negative(config.intended_live_order_size)
    max_drawdown_risk_cap = _non_negative(config.max_drawdown_risk_cap)
    live_readiness_clear = len(tuple(blocker for blocker in config.live_readiness_blockers if str(blocker).strip())) == 0
    gate_results = {
        "min_shadow_trade_candidates": sample_count >= max(1, int(config.min_shadow_trade_candidates)),
        "min_resolved_or_markout_samples": resolved_or_markout_sample_count >= max(1, int(config.min_resolved_or_markout_samples)),
        "mean_net_shadow_pnl_positive": resolved_count > 0 and net_pnl_mean > 0.0,
        "median_net_shadow_pnl_nonnegative": resolved_count > 0 and net_pnl_median >= 0.0,
        "lower_confidence_bound_net_pnl": lower_bound is not None and lower_bound >= 0.0,
        "max_drawdown_within_risk_cap": max_drawdown <= max_drawdown_risk_cap,
        "capacity_p10_notional": intended_live_order_size > 0.0 and capacity_p10 >= intended_live_order_size,
        "live_readiness_clear": live_readiness_clear,
    }
    evidence_ok = gate_results["min_shadow_trade_candidates"] and gate_results["min_resolved_or_markout_samples"]
    label = _label_for(evidence_ok=evidence_ok, mean_pnl=net_pnl_mean, median_pnl=net_pnl_median, gate_results=gate_results)
    return FamilyProfitabilityScorecard(
        family=family,
        sample_count=sample_count,
        resolved_count=resolved_count,
        resolved_or_markout_sample_count=resolved_or_markout_sample_count,
        entry_edge_mean_bps=_mean([row.net_entry_edge_bps for row in observed]),
        markout_mean_bps_by_horizon={horizon: _mean(values) for horizon, values in markout_values_by_horizon.items()},
        markout_observed_count_by_horizon={horizon: len(values) for horizon, values in markout_values_by_horizon.items()},
        net_pnl_mean=net_pnl_mean,
        net_pnl_median=net_pnl_median,
        win_rate=_round6(win_count / resolved_count) if resolved_count else 0.0,
        loss_rate=_round6(loss_count / resolved_count) if resolved_count else 0.0,
        max_drawdown_proxy=max_drawdown,
        capacity_mean_notional=capacity_mean,
        capacity_p10_notional=capacity_p10,
        lower_confidence_bound_net_pnl=lower_bound,
        confidence_method=CONFIDENCE_METHOD,
        confidence_level=config.confidence_level,
        evidence_quality_label="sufficient_evidence" if evidence_ok else "insufficient_evidence",
        profitability_label=label,
        recommended_action=_ACTION_BY_LABEL[label],
        gate_results=dict(gate_results),
        gate_failures=_gate_failures(gate_results),
    )


def build_family_profitability_scorecards(
    observations: Sequence[ShadowTradeObservation],
    *,
    config: ProfitabilityScorecardConfig | None = None,
) -> list[FamilyProfitabilityScorecard]:
    normalized_config = _normalize_config(config)
    grouped: dict[str, list[ShadowTradeObservation]] = {}
    family_order: dict[str, int] = {}
    for row in observations:
        family = str(row.family).strip() or "unknown"
        if family not in family_order:
            family_order[family] = len(family_order)
        grouped.setdefault(family, []).append(row)
    scorecards = [_build_scorecard(family, grouped[family], config=normalized_config) for family in grouped]
    return sorted(
        scorecards,
        key=lambda row: (
            _LABEL_RANK.get(row.profitability_label, 99),
            -row.sample_count,
            -row.resolved_or_markout_sample_count,
            -row.net_pnl_mean,
            family_order[row.family],
            row.family,
        ),
    )


def profitability_scorecard_artifact_fields(scorecards: Sequence[FamilyProfitabilityScorecard]) -> dict[str, object]:
    rows = list(scorecards)
    return {
        "profitability_scorecard_schema_version": SCORECARD_SCHEMA_VERSION,
        "profitability_gate_version": GATE_VERSION,
        "profitability_confidence_method": CONFIDENCE_METHOD,
        "profitability_advisory_only": True,
        "profitability_not_for_runtime_policy": True,
        "family_profitability_scorecards": [row.to_dict() for row in rows],
        "candidate_live_canary_families": [row.family for row in rows if row.profitability_label == "candidate_live_canary"],
        "negative_edge_kill_families": [row.family for row in rows if row.profitability_label == "negative_edge_kill"],
        "insufficient_evidence_families": [row.family for row in rows if row.profitability_label == "insufficient_evidence"],
        "positive_watch_families": [row.family for row in rows if row.profitability_label == "positive_watch"],
        "noisy_monitor_families": [row.family for row in rows if row.profitability_label == "noisy_monitor"],
    }
