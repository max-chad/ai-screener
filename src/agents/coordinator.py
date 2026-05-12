from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Mapping, Protocol

from src.agents.discovery_agent import DiscoveryAgentProtocol, Hypothesis
from src.agents.governance import (
    GovernanceDecision,
    GovernanceInputs,
    GovernancePolicy,
    apply_governance,
)
from src.agents.validation_agent import ValidationAgentProtocol, ValidationDecision, ValidationResult
from src.live.safe_adapter import LiveOrderDecision, LiveOrderRequest, LiveSafetyConfig, evaluate_live_order
from src.storage import DecisionJournalEntry
from src.validation.calibration import CalibrationConfig, CalibrationReport, calibrate_validation_policy
from src.validation.drift_detector import DriftDecision, DriftInputs, evaluate_online_drift
from src.validation.regime_guardrails import RegimeDecision, RegimeInputs, evaluate_regime_state


@dataclass(slots=True)
class DecisionTrace:
    hypothesis_id: str
    market_id: str
    base_validation_score: float
    validation_score: float
    adjusted_validation_score: float
    semantic_penalty: float
    forecast_penalty: float
    validation_overlay_reasons: tuple[str, ...]
    promotion_block_reasons: tuple[str, ...]
    shadow_evidence_required: bool
    shadow_promotion_eligible: bool
    forecast_shadow_tier: str
    validation_decision: ValidationDecision
    validation_reason: str
    governance_decision: ValidationDecision
    governance_reasons: tuple[str, ...]
    regime_state: str
    drift_score: float
    confidence_multiplier: float
    drift_reasons: tuple[str, ...]
    live_allowed: bool
    live_reasons: tuple[str, ...]


@dataclass(slots=True)
class CycleRecord:
    cycle_id: int
    proposed: tuple[Hypothesis, ...]
    decisions: tuple[ValidationResult, ...]
    promoted: tuple[Hypothesis, ...]
    monitored: tuple[Hypothesis, ...]
    rejected: tuple[Hypothesis, ...]
    regime_decision: RegimeDecision | None = None
    governance_decisions: tuple[GovernanceDecision, ...] = ()
    live_decisions: tuple[LiveOrderDecision, ...] = ()
    decision_traces: tuple[DecisionTrace, ...] = ()
    calibration_report: CalibrationReport | None = None


def _to_float(value: object, default: float = 0.0) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(parsed):
        return default
    return parsed


def _to_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off", ""}:
            return False
    return default


def _clamp_unit(value: object) -> float:
    return max(0.0, min(1.0, _to_float(value, 0.0)))


def _open_unit_probability_present(value: object) -> bool:
    parsed = _to_float(value, math.nan)
    return math.isfinite(parsed) and 0.0 < parsed < 1.0


def _forecast_probability_available(metadata: Mapping[str, object]) -> bool:
    for probability_field in ("forecast_probability", "model_probability", "predicted_probability", "hybrid_probability"):
        if _open_unit_probability_present(metadata.get(probability_field)):
            return True
    return False


def _case_id_text(value: object) -> str:
    text = str(value or "").strip()
    if text.lower() in {"nan", "none", "null", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"}:
        return ""
    return text


def _build_regime_inputs(regime_metrics: Mapping[str, float] | None) -> RegimeInputs:
    payload = regime_metrics or {}
    return RegimeInputs(
        volatility=_to_float(payload.get("volatility", 0.3)),
        spread_bps=_to_float(payload.get("spread_bps", 30.0)),
        depth_score=_to_float(payload.get("depth_score", 0.7)),
        fill_rate=_to_float(payload.get("fill_rate", 0.75)),
        edge_decay_bps=_to_float(payload.get("edge_decay_bps", 15.0)),
    )


def _build_drift_decision(drift_metrics: Mapping[str, float] | None) -> DriftDecision:
    payload = drift_metrics or {}

    def _metric(key: str, default: float) -> float:
        raw = payload.get(key, default)
        parsed = _to_float(raw, default)
        try:
            if not math.isfinite(float(raw)):
                return math.nan
        except (TypeError, ValueError):
            return parsed
        return parsed

    return evaluate_online_drift(
        DriftInputs(
            baseline_edge_bps=_metric("baseline_edge_bps", 20.0),
            realized_edge_bps=_metric("realized_edge_bps", 20.0),
            baseline_fill_rate=_metric("baseline_fill_rate", 0.8),
            realized_fill_rate=_metric("realized_fill_rate", 0.8),
            baseline_volatility=_metric("baseline_volatility", 0.3),
            realized_volatility=_metric("realized_volatility", 0.3),
        )
    )


def _decision_for_score(
    score: float,
    validation_agent: ValidationAgentProtocol,
    hypothesis: Hypothesis | None = None,
    promotion_block_reasons: tuple[str, ...] = (),
) -> ValidationDecision:
    policy = getattr(validation_agent, "policy", None)
    promote_threshold = _to_float(getattr(policy, "promote_threshold", 0.8), 0.8)
    monitor_threshold = _to_float(getattr(policy, "monitor_threshold", 0.5), 0.5)
    monitor_only = _to_bool(getattr(hypothesis, "metadata", {}).get("monitor_only", False), default=False)
    if monitor_only or promotion_block_reasons:
        if score >= monitor_threshold:
            return "monitor"
        return "reject"
    if score >= promote_threshold:
        return "promote"
    if score >= monitor_threshold:
        return "monitor"
    return "reject"


class DecisionJournalStorageProtocol(Protocol):
    def save_decision_journal(self, entries: list[DecisionJournalEntry]) -> None:
        ...

    def list_decision_journal(
        self,
        cycle_id: int | None = None,
        *,
        max_rows: int | None = None,
    ) -> list[DecisionJournalEntry]:
        ...


@dataclass(slots=True)
class Coordinator:
    discovery_agent: DiscoveryAgentProtocol
    validation_agent: ValidationAgentProtocol
    governance_policy: GovernancePolicy | None = None
    live_safety_config: LiveSafetyConfig | None = None
    storage: DecisionJournalStorageProtocol | None = None
    auto_calibration_config: CalibrationConfig | None = None
    auto_calibration_every_n_cycles: int = 0
    auto_calibration_window_cycles: int = 30
    decision_journal_metadata_by_hypothesis_id: Mapping[str, Mapping[str, object]] = field(default_factory=dict)
    _history: list[CycleRecord] = field(default_factory=list, init=False, repr=False)

    @property
    def history(self) -> tuple[CycleRecord, ...]:
        return tuple(self._history)

    def _maybe_apply_auto_calibration(self, cycle_id: int) -> CalibrationReport | None:
        if self.auto_calibration_config is None:
            return None
        if self.auto_calibration_every_n_cycles <= 0:
            return None
        if cycle_id % self.auto_calibration_every_n_cycles != 0:
            return None
        if self.storage is None:
            return None

        policy = getattr(self.validation_agent, "policy", None)
        if policy is None:
            return None

        entries = self.storage.list_decision_journal()
        min_cycle = max(1, cycle_id - self.auto_calibration_window_cycles)
        window_entries = [row for row in entries if row.cycle_id >= min_cycle and row.cycle_id < cycle_id]

        prior_reports = [
            row.calibration_report
            for row in self._history
            if row.calibration_report is not None and row.cycle_id >= min_cycle
        ]

        tuned_policy, report = calibrate_validation_policy(
            entries=window_entries,
            current_policy=policy,
            config=self.auto_calibration_config,
            previous_reports=prior_reports,
        )
        self.validation_agent.policy = tuned_policy  # type: ignore[attr-defined]
        return report

    def run_cycle(
        self,
        cycle_id: int,
        regime_metrics: Mapping[str, float] | None = None,
        drift_metrics: Mapping[str, float] | None = None,
        daily_drawdown_bps: float = 0.0,
    ) -> CycleRecord:
        if cycle_id <= 0:
            raise ValueError("cycle_id must be positive")
        if any(record.cycle_id == cycle_id for record in self._history):
            raise ValueError(f"cycle_id {cycle_id} already exists")

        calibration_report = self._maybe_apply_auto_calibration(cycle_id)

        proposed = tuple(self.discovery_agent.propose(cycle_id=cycle_id))
        proposed_by_id = {row.hypothesis_id: row for row in proposed}
        raw_decisions = tuple(self.validation_agent.evaluate(list(proposed)))

        raw_validation_by_id: dict[str, ValidationResult] = {}
        for row in raw_decisions:
            hypothesis_id = row.hypothesis.hypothesis_id
            if hypothesis_id not in proposed_by_id:
                continue
            raw_validation_by_id[hypothesis_id] = ValidationResult(
                hypothesis=row.hypothesis,
                score=_clamp_unit(row.score),
                decision=row.decision,
                reason=row.reason,
                base_score=_clamp_unit(row.base_score),
                semantic_penalty=max(0.0, _to_float(row.semantic_penalty, 0.0)),
                forecast_penalty=max(0.0, _to_float(row.forecast_penalty, 0.0)),
                overlay_reasons=tuple(str(reason) for reason in row.overlay_reasons if str(reason)),
                promotion_block_reasons=tuple(str(reason) for reason in row.promotion_block_reasons if str(reason)),
            )

        for hypothesis in proposed:
            if hypothesis.hypothesis_id not in raw_validation_by_id:
                raw_validation_by_id[hypothesis.hypothesis_id] = ValidationResult(
                    hypothesis=hypothesis,
                    score=0.0,
                    decision="reject",
                    reason="validation_missing",
                    base_score=_clamp_unit(hypothesis.confidence),
                )

        ordered_raw_decisions = tuple(raw_validation_by_id[hypothesis.hypothesis_id] for hypothesis in proposed)

        drift_decision = _build_drift_decision(drift_metrics)
        decisions = tuple(
            ValidationResult(
                hypothesis=row.hypothesis,
                score=_clamp_unit(row.score * drift_decision.confidence_multiplier),
                decision=_decision_for_score(
                    _clamp_unit(row.score * drift_decision.confidence_multiplier),
                    self.validation_agent,
                    row.hypothesis,
                    row.promotion_block_reasons,
                ),
                reason=row.reason
                if drift_decision.confidence_multiplier == 1.0
                else f"{row.reason}; drift_throttle={drift_decision.confidence_multiplier:.2f}",
                base_score=row.base_score,
                semantic_penalty=row.semantic_penalty,
                forecast_penalty=row.forecast_penalty,
                overlay_reasons=row.overlay_reasons,
                promotion_block_reasons=row.promotion_block_reasons,
            )
            for row in ordered_raw_decisions
        )

        regime_decision = evaluate_regime_state(_build_regime_inputs(regime_metrics))

        governance_decisions: list[GovernanceDecision] = []
        promoted: list[Hypothesis] = []
        monitored: list[Hypothesis] = []
        rejected: list[Hypothesis] = []
        validation_by_id = {row.hypothesis.hypothesis_id: row for row in decisions}
        governance_by_id: dict[str, GovernanceDecision] = {}

        for validation_result in decisions:
            requested = validation_result.decision
            if self.governance_policy is None:
                governance = GovernanceDecision(decision=requested, reasons=())
            else:
                governance = apply_governance(
                    requested_decision=requested,
                    inputs=GovernanceInputs(
                        confidence=validation_result.score,
                        robustness_accepted=regime_decision.state != "halt",
                        regime_state=regime_decision.state,
                        daily_drawdown_bps=daily_drawdown_bps,
                    ),
                    policy=self.governance_policy,
                )
            governance_decisions.append(governance)
            governance_by_id[validation_result.hypothesis.hypothesis_id] = governance

            if governance.decision == "promote":
                promoted.append(validation_result.hypothesis)
            elif governance.decision == "monitor":
                monitored.append(validation_result.hypothesis)
            else:
                rejected.append(validation_result.hypothesis)

        live_decisions: list[LiveOrderDecision] = []
        live_by_id: dict[str, LiveOrderDecision] = {}
        if self.live_safety_config is not None:
            for hypothesis in promoted:
                market_id = str(hypothesis.metadata.get("market_id", hypothesis.hypothesis_id))
                notional = _to_float(hypothesis.metadata.get("order_notional", math.nan), math.nan)
                trade_side = str(hypothesis.metadata.get("trade_side", "")).strip().lower()
                if trade_side not in {"buy", "sell"}:
                    live_decision = LiveOrderDecision(allowed=False, reasons=("direction_uninferred",))
                else:
                    live_decision = evaluate_live_order(
                        request=LiveOrderRequest(
                            market_id=market_id,
                            side=trade_side,
                            notional=notional,
                            family=str(hypothesis.metadata.get("family", "") or "").strip(),
                        ),
                        config=self.live_safety_config,
                    )
                live_decisions.append(live_decision)
                live_by_id[hypothesis.hypothesis_id] = live_decision

        decision_traces: list[DecisionTrace] = []
        for hypothesis in proposed:
            hypothesis_id = hypothesis.hypothesis_id
            validation_result = validation_by_id[hypothesis_id]
            governance_result = governance_by_id[hypothesis_id]
            live_result = live_by_id.get(hypothesis_id)

            if live_result is None:
                live_allowed = False
                if governance_result.decision != "promote":
                    live_reasons = ("not_promoted_for_live",)
                else:
                    live_reasons = ("live_safety_not_configured",)
            else:
                live_allowed = live_result.allowed
                live_reasons = live_result.reasons

            raw_validation = raw_validation_by_id[hypothesis_id]
            decision_traces.append(
                DecisionTrace(
                    hypothesis_id=hypothesis_id,
                    market_id=str(hypothesis.metadata.get("market_id", hypothesis_id)),
                    base_validation_score=raw_validation.base_score,
                    validation_score=raw_validation.score,
                    adjusted_validation_score=validation_result.score,
                    semantic_penalty=raw_validation.semantic_penalty,
                    forecast_penalty=raw_validation.forecast_penalty,
                    validation_overlay_reasons=raw_validation.overlay_reasons,
                    promotion_block_reasons=raw_validation.promotion_block_reasons,
                    shadow_evidence_required=_to_bool(hypothesis.metadata.get("runtime_shadow_evidence_required", False), default=False),
                    shadow_promotion_eligible=_to_bool(hypothesis.metadata.get("runtime_forecast_promotion_eligible", True), default=True),
                    forecast_shadow_tier=str(hypothesis.metadata.get("runtime_forecast_tier", "")).strip() or "missing",
                    validation_decision=validation_result.decision,
                    validation_reason=validation_result.reason,
                    governance_decision=governance_result.decision,
                    governance_reasons=governance_result.reasons,
                    regime_state=regime_decision.state,
                    drift_score=drift_decision.drift_score,
                    confidence_multiplier=drift_decision.confidence_multiplier,
                    drift_reasons=drift_decision.reasons,
                    live_allowed=live_allowed,
                    live_reasons=live_reasons,
                )
            )

        record = CycleRecord(
            cycle_id=cycle_id,
            proposed=proposed,
            decisions=decisions,
            promoted=tuple(promoted),
            monitored=tuple(monitored),
            rejected=tuple(rejected),
            regime_decision=regime_decision,
            governance_decisions=tuple(governance_decisions),
            live_decisions=tuple(live_decisions),
            decision_traces=tuple(decision_traces),
            calibration_report=calibration_report,
        )

        if self.storage is not None:
            journal_entries: list[DecisionJournalEntry] = []
            for trace in decision_traces:
                source_hypothesis = proposed_by_id[trace.hypothesis_id]
                metadata = source_hypothesis.metadata
                journal_metadata = {
                    **metadata,
                    **dict(self.decision_journal_metadata_by_hypothesis_id.get(trace.hypothesis_id, {})),
                }
                forecast_probability_available = _forecast_probability_available(journal_metadata)
                forecast_probability_unavailable_reason = str(
                    journal_metadata.get("forecast_probability_unavailable_reason", "")
                    or journal_metadata.get("advisory_forecast_probability_unavailable_reason", "")
                    or ""
                )
                if not forecast_probability_available and not forecast_probability_unavailable_reason:
                    forecast_probability_unavailable_reason = "no_advisory_forecast_probability_metadata"
                forecast_gate_reason = str(journal_metadata.get("forecast_gate_reason", ""))
                if not forecast_gate_reason and not forecast_probability_available:
                    forecast_gate_reason = forecast_probability_unavailable_reason
                journal_entries.append(
                    DecisionJournalEntry(
                        cycle_id=cycle_id,
                        hypothesis_id=trace.hypothesis_id,
                        market_id=trace.market_id,
                        decision=trace.governance_decision,
                        decision_reason=",".join(trace.governance_reasons) if trace.governance_reasons else trace.validation_reason,
                        validation_score=trace.validation_score,
                        adjusted_score=trace.adjusted_validation_score,
                        regime_state=trace.regime_state,
                        live_allowed=trace.live_allowed,
                        live_reason=",".join(trace.live_reasons),
                        schema_version=2,
                        case_id=_case_id_text(journal_metadata.get("case_id", ""))
                        or f"case-v1|cycle_id={cycle_id}|hypothesis_id={trace.hypothesis_id}|market_id={trace.market_id}",
                        run_id=str(journal_metadata.get("run_id", cycle_id)),
                        event_type="decision_logged",
                        event_version=1,
                        observation_version=1,
                        market_title=str(journal_metadata.get("market_title", "")),
                        question=str(journal_metadata.get("question", "")),
                        rules=str(journal_metadata.get("rules", journal_metadata.get("rules_text", ""))),
                        outcome=str(journal_metadata.get("outcome", "")),
                        outcome_names=str(journal_metadata.get("outcome_names", "")),
                        event_title=str(journal_metadata.get("event_title", "")),
                        condition_id=str(journal_metadata.get("condition_id", "")),
                        market_url=str(journal_metadata.get("market_url", "")),
                        market_category=str(journal_metadata.get("market_category", "")),
                        market_category_source=str(journal_metadata.get("market_category_source", "missing")),
                        market_tags=str(journal_metadata.get("market_tags", "")),
                        best_bid=_to_float(journal_metadata.get("best_bid", 0.0), 0.0),
                        best_ask=_to_float(journal_metadata.get("best_ask", 0.0), 0.0),
                        mid_price=_to_float(journal_metadata.get("mid_price", journal_metadata.get("reference_price", 0.0)), 0.0),
                        spread_bps=_to_float(journal_metadata.get("spread_bps", 0.0), 0.0),
                        bid_depth_notional=_to_float(journal_metadata.get("bid_depth_notional", 0.0), 0.0),
                        ask_depth_notional=_to_float(journal_metadata.get("ask_depth_notional", 0.0), 0.0),
                        book_depth_notional=_to_float(journal_metadata.get("book_depth_notional", journal_metadata.get("book_depth", 0.0)), 0.0),
                        book_ts=str(journal_metadata.get("book_ts", journal_metadata.get("market_snapshot_ts", ""))),
                        bid_book_levels=str(journal_metadata.get("bid_book_levels", "")),
                        ask_book_levels=str(journal_metadata.get("ask_book_levels", "")),
                        forecast_probability=_to_float(journal_metadata.get("forecast_probability", 0.0), 0.0),
                        model_probability=_to_float(journal_metadata.get("model_probability", 0.0), 0.0),
                        predicted_probability=_to_float(journal_metadata.get("predicted_probability", 0.0), 0.0),
                        hybrid_probability=_to_float(journal_metadata.get("hybrid_probability", 0.0), 0.0),
                        market_prior=_to_float(journal_metadata.get("market_prior", 0.0), 0.0),
                        forecast_model_version=str(journal_metadata.get("forecast_model_version", "")),
                        forecast_gate_reason=forecast_gate_reason,
                        forecast_accepted=_to_bool(journal_metadata.get("forecast_accepted", False), default=False),
                        forecast_probability_available=forecast_probability_available,
                        forecast_probability_unavailable_reason=forecast_probability_unavailable_reason,
                        ev=_to_float(journal_metadata.get("ev", journal_metadata.get("expected_value", 0.0)), 0.0),
                        edge_bps=_to_float(journal_metadata.get("edge_bps", journal_metadata.get("structural_pair_executable_edge_bps", 0.0)), 0.0),
                        fees_bps=_to_float(journal_metadata.get("fees_bps", journal_metadata.get("taker_base_fee", 0.0)), 0.0),
                        slippage_bps=_to_float(journal_metadata.get("slippage_bps", journal_metadata.get("structural_pair_slippage_reserve_bps", 0.0)), 0.0),
                        capacity_notional=_to_float(journal_metadata.get("capacity_notional", journal_metadata.get("structural_pair_depth_capacity_notional", 0.0)), 0.0),
                        family=str(journal_metadata.get("family", "")),
                        token_id=str(journal_metadata.get("token_id", "")),
                        trade_side=str(journal_metadata.get("trade_side", "")),
                        reference_price=_to_float(journal_metadata.get("reference_price", 0.0), 0.0),
                        liquidity_score=_to_float(journal_metadata.get("liquidity_score", 0.0), 0.0),
                        volume=_to_float(journal_metadata.get("volume", 0.0), 0.0),
                        decision_ts=_to_float(journal_metadata.get("decision_ts", 0.0), 0.0),
                        rules_hash=str(journal_metadata.get("rules_hash", "")),
                        rules_snapshot_ts=str(journal_metadata.get("rules_snapshot_ts", "")),
                        source_type=str(journal_metadata.get("source_type", "missing")),
                        clarification_seen=_to_bool(journal_metadata.get("clarification_seen", False), default=False),
                        revised_data_sensitive=_to_bool(journal_metadata.get("revised_data_sensitive", False), default=False),
                        late_resolution_source_exposure=_to_bool(journal_metadata.get("late_resolution_source_exposure", False), default=False),
                        semantic_claim_id=str(journal_metadata.get("semantic_claim_id", "")),
                        semantic_claim_subject=str(journal_metadata.get("semantic_claim_subject", "")),
                        semantic_claim_comparator=str(journal_metadata.get("semantic_claim_comparator", "unknown")),
                        semantic_claim_threshold=str(journal_metadata.get("semantic_claim_threshold", "")),
                        semantic_claim_time_scope=str(journal_metadata.get("semantic_claim_time_scope", "")),
                        semantic_claim_resolution_authority=str(journal_metadata.get("semantic_claim_resolution_authority", "")),
                        semantic_claim_confidence=_to_float(journal_metadata.get("semantic_claim_confidence", 0.0), 0.0),
                        semantic_claim_provider=str(journal_metadata.get("semantic_claim_provider", "")),
                        semantic_ambiguity_score=_to_float(journal_metadata.get("semantic_ambiguity_score", 0.0), 0.0),
                        semantic_ambiguity_level=str(journal_metadata.get("semantic_ambiguity_level", "low")),
                        semantic_ambiguity_flags=str(journal_metadata.get("semantic_ambiguity_flags", "")),
                        semantic_ambiguity_blocked=_to_bool(journal_metadata.get("semantic_ambiguity_blocked", False), default=False),
                        semantic_ambiguity_provider=str(journal_metadata.get("semantic_ambiguity_provider", "")),
                        claim_cluster_id=str(journal_metadata.get("claim_cluster_id", "")),
                        claim_graph_peer_count=int(_to_float(journal_metadata.get("claim_graph_peer_count", 0.0), 0.0)),
                        claim_graph_peer_market_ids=str(journal_metadata.get("claim_graph_peer_market_ids", "")),
                        claim_graph_relation_types=str(journal_metadata.get("claim_graph_relation_types", "")),
                        monitor_only=_to_bool(journal_metadata.get("monitor_only", False), default=False),
                        claim_relation_type=str(journal_metadata.get("claim_relation_type", "")),
                        claim_relation_peer_count=int(_to_float(journal_metadata.get("claim_relation_peer_count", 0.0), 0.0)),
                        claim_relation_peer_market_ids=str(journal_metadata.get("claim_relation_peer_market_ids", "")),
                        semantic_risk_type=str(journal_metadata.get("semantic_risk_type", "")),
                        semantic_risk_score=_to_float(journal_metadata.get("semantic_risk_score", 0.0), 0.0),
                        semantic_risk_level=str(journal_metadata.get("semantic_risk_level", "")),
                        semantic_risk_flags=str(journal_metadata.get("semantic_risk_flags", "")),
                        structural_gap_bps=_to_float(journal_metadata.get("structural_gap_bps", 0.0), 0.0),
                        structural_gap_peer_market_ids=str(journal_metadata.get("structural_gap_peer_market_ids", "")),
                        structural_dislocation_case=str(journal_metadata.get("structural_dislocation_case", "")),
                        structural_dislocation_summary=str(journal_metadata.get("structural_dislocation_summary", "")),
                        structural_opportunity_score=_to_float(journal_metadata.get("structural_opportunity_score", 0.0), 0.0),
                        structural_opportunity_rank=int(_to_float(journal_metadata.get("structural_opportunity_rank", 0.0), 0.0)),
                        structural_trade_template=str(journal_metadata.get("structural_trade_template", "")),
                        structural_anchor_market_ids=str(journal_metadata.get("structural_anchor_market_ids", "")),
                        structural_net_edge_bps=_to_float(journal_metadata.get("structural_net_edge_bps", 0.0), 0.0),
                        structural_pair_id=str(journal_metadata.get("structural_pair_id", "")),
                        structural_leg_plan=str(journal_metadata.get("structural_leg_plan", "")),
                        structural_pair_notional_hint=_to_float(journal_metadata.get("structural_pair_notional_hint", 0.0), 0.0),
                        structural_pair_cost_floor_bps=_to_float(journal_metadata.get("structural_pair_cost_floor_bps", 0.0), 0.0),
                        structural_pair_displayed_edge_bps=_to_float(journal_metadata.get("structural_pair_displayed_edge_bps", 0.0), 0.0),
                        structural_pair_effective_spread_bps=_to_float(journal_metadata.get("structural_pair_effective_spread_bps", 0.0), 0.0),
                        structural_pair_slippage_reserve_bps=_to_float(journal_metadata.get("structural_pair_slippage_reserve_bps", 0.0), 0.0),
                        structural_pair_fee_floor_bps=_to_float(journal_metadata.get("structural_pair_fee_floor_bps", 0.0), 0.0),
                        structural_pair_target_notional=_to_float(journal_metadata.get("structural_pair_target_notional", 0.0), 0.0),
                        structural_pair_executable_notional=_to_float(journal_metadata.get("structural_pair_executable_notional", 0.0), 0.0),
                        structural_pair_unfilled_notional=_to_float(journal_metadata.get("structural_pair_unfilled_notional", 0.0), 0.0),
                        structural_pair_fill_ratio=_to_float(journal_metadata.get("structural_pair_fill_ratio", 0.0), 0.0),
                        structural_pair_partial_fill_status=str(journal_metadata.get("structural_pair_partial_fill_status", "")),
                        structural_pair_capacity_bottleneck_market_ids=str(journal_metadata.get("structural_pair_capacity_bottleneck_market_ids", "")),
                        structural_pair_depth_capacity_notional=_to_float(journal_metadata.get("structural_pair_depth_capacity_notional", 0.0), 0.0),
                        structural_pair_depth_utilization=_to_float(journal_metadata.get("structural_pair_depth_utilization", 0.0), 0.0),
                        structural_pair_executable_edge_bps=_to_float(journal_metadata.get("structural_pair_executable_edge_bps", 0.0), 0.0),
                        structural_pair_recommended_notional=_to_float(journal_metadata.get("structural_pair_recommended_notional", 0.0), 0.0),
                        structural_pair_recommended_edge_bps=_to_float(journal_metadata.get("structural_pair_recommended_edge_bps", 0.0), 0.0),
                        structural_pair_composition_mode=str(journal_metadata.get("structural_pair_composition_mode", "")),
                        structural_pair_composition_leg_count=int(_to_float(journal_metadata.get("structural_pair_composition_leg_count", 0.0), 0.0)),
                        structural_pair_composition_market_ids=str(journal_metadata.get("structural_pair_composition_market_ids", "")),
                        structural_pair_search_leg_count=int(_to_float(journal_metadata.get("structural_pair_search_leg_count", 0.0), 0.0)),
                        structural_pair_search_market_ids=str(journal_metadata.get("structural_pair_search_market_ids", "")),
                        structural_pair_excluded_market_ids=str(journal_metadata.get("structural_pair_excluded_market_ids", "")),
                        structural_pair_selection_reason=str(journal_metadata.get("structural_pair_selection_reason", "")),
                        structural_pair_admissible_combination_count=int(
                            _to_float(journal_metadata.get("structural_pair_admissible_combination_count", 0.0), 0.0)
                        ),
                        structural_pair_comparison_mode=str(journal_metadata.get("structural_pair_comparison_mode", "")),
                        structural_pair_comparison_reference_market_ids=str(
                            journal_metadata.get("structural_pair_comparison_reference_market_ids", "")
                        ),
                        structural_pair_comparison_reference_leg_count=int(
                            _to_float(journal_metadata.get("structural_pair_comparison_reference_leg_count", 0.0), 0.0)
                        ),
                        structural_pair_comparison_reference_partial_fill_status=str(
                            journal_metadata.get("structural_pair_comparison_reference_partial_fill_status", "")
                        ),
                        structural_pair_comparison_reference_viability_status=str(
                            journal_metadata.get("structural_pair_comparison_reference_viability_status", "")
                        ),
                        structural_pair_comparison_reference_score=_to_float(
                            journal_metadata.get("structural_pair_comparison_reference_score", 0.0), 0.0
                        ),
                        structural_pair_comparison_reference_recommended_notional=_to_float(
                            journal_metadata.get("structural_pair_comparison_reference_recommended_notional", 0.0), 0.0
                        ),
                        structural_pair_comparison_reference_recommended_edge_bps=_to_float(
                            journal_metadata.get("structural_pair_comparison_reference_recommended_edge_bps", 0.0), 0.0
                        ),
                        structural_pair_comparison_score_delta=_to_float(
                            journal_metadata.get("structural_pair_comparison_score_delta", 0.0), 0.0
                        ),
                        structural_pair_comparison_recommended_notional_delta=_to_float(
                            journal_metadata.get("structural_pair_comparison_recommended_notional_delta", 0.0), 0.0
                        ),
                        structural_pair_comparison_recommended_edge_bps_delta=_to_float(
                            journal_metadata.get("structural_pair_comparison_recommended_edge_bps_delta", 0.0), 0.0
                        ),
                        structural_pair_comparison_degraded_market_ids=str(
                            journal_metadata.get("structural_pair_comparison_degraded_market_ids", "")
                        ),
                        structural_pair_comparison_reasons=str(journal_metadata.get("structural_pair_comparison_reasons", "")),
                        structural_pair_comparison_reference_stress_leg_market_ids=str(
                            journal_metadata.get("structural_pair_comparison_reference_stress_leg_market_ids", "")
                        ),
                        structural_pair_comparison_reference_stress_driver_reasons=str(
                            journal_metadata.get("structural_pair_comparison_reference_stress_driver_reasons", "")
                        ),
                        structural_pair_depth_asymmetry_ratio=_to_float(journal_metadata.get("structural_pair_depth_asymmetry_ratio", 0.0), 0.0),
                        structural_pair_resize_driver=str(journal_metadata.get("structural_pair_resize_driver", "")),
                        structural_pair_resize_driver_market_ids=str(journal_metadata.get("structural_pair_resize_driver_market_ids", "")),
                        structural_pair_stress_leg_market_ids=str(journal_metadata.get("structural_pair_stress_leg_market_ids", "")),
                        structural_pair_stress_driver_reasons=str(journal_metadata.get("structural_pair_stress_driver_reasons", "")),
                        structural_pair_viability_status=str(journal_metadata.get("structural_pair_viability_status", "")),
                        structural_pair_viability_reasons=str(journal_metadata.get("structural_pair_viability_reasons", "")),
                        structural_leg_fill_assumptions=str(journal_metadata.get("structural_leg_fill_assumptions", "")),
                        structural_pair_fill_confidence=_to_float(journal_metadata.get("structural_pair_fill_confidence", 0.0), 0.0),
                        structural_pair_simulated_edge_bps=_to_float(journal_metadata.get("structural_pair_simulated_edge_bps", 0.0), 0.0),
                    )
                )
            self.storage.save_decision_journal(journal_entries)

        self._history.append(record)
        return record

    def run(self, cycles: int) -> list[CycleRecord]:
        if cycles <= 0:
            raise ValueError("cycles must be positive")
        start_cycle_id = self._history[-1].cycle_id + 1 if self._history else 1
        return [self.run_cycle(cycle_id=index) for index in range(start_cycle_id, start_cycle_id + cycles)]
