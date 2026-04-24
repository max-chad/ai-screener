from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from src.models import Opportunity

if TYPE_CHECKING:
    from src.validation.shadow_pnl import ShadowTradeObservation


@dataclass(slots=True, frozen=True)
class DecisionJournalEntry:
    cycle_id: int
    hypothesis_id: str
    market_id: str
    decision: str
    decision_reason: str
    validation_score: float
    adjusted_score: float
    regime_state: str
    live_allowed: bool
    live_reason: str = ""
    family: str = ""
    token_id: str = ""
    trade_side: str = ""
    reference_price: float = 0.0
    liquidity_score: float = 0.0
    volume: float = 0.0
    decision_ts: float = 0.0
    rules_hash: str = ""
    rules_snapshot_ts: str = ""
    source_type: str = "missing"
    clarification_seen: bool = False
    revised_data_sensitive: bool = False
    late_resolution_source_exposure: bool = False
    semantic_claim_id: str = ""
    semantic_claim_subject: str = ""
    semantic_claim_comparator: str = "unknown"
    semantic_claim_threshold: str = ""
    semantic_claim_time_scope: str = ""
    semantic_claim_resolution_authority: str = ""
    semantic_claim_confidence: float = 0.0
    semantic_claim_provider: str = ""
    semantic_ambiguity_score: float = 0.0
    semantic_ambiguity_level: str = "low"
    semantic_ambiguity_flags: str = ""
    semantic_ambiguity_blocked: bool = False
    semantic_ambiguity_provider: str = ""
    claim_cluster_id: str = ""
    claim_graph_peer_count: int = 0
    claim_graph_peer_market_ids: str = ""
    claim_graph_relation_types: str = ""
    monitor_only: bool = False
    claim_relation_type: str = ""
    claim_relation_peer_count: int = 0
    claim_relation_peer_market_ids: str = ""
    semantic_risk_type: str = ""
    semantic_risk_score: float = 0.0
    semantic_risk_level: str = ""
    semantic_risk_flags: str = ""
    structural_gap_bps: float = 0.0
    structural_gap_peer_market_ids: str = ""
    structural_dislocation_case: str = ""
    structural_dislocation_summary: str = ""
    structural_opportunity_score: float = 0.0
    structural_opportunity_rank: int = 0
    structural_trade_template: str = ""
    structural_anchor_market_ids: str = ""
    structural_net_edge_bps: float = 0.0
    structural_pair_id: str = ""
    structural_leg_plan: str = ""
    structural_pair_notional_hint: float = 0.0
    structural_pair_cost_floor_bps: float = 0.0
    structural_pair_displayed_edge_bps: float = 0.0
    structural_pair_effective_spread_bps: float = 0.0
    structural_pair_slippage_reserve_bps: float = 0.0
    structural_pair_fee_floor_bps: float = 0.0
    structural_pair_target_notional: float = 0.0
    structural_pair_executable_notional: float = 0.0
    structural_pair_unfilled_notional: float = 0.0
    structural_pair_fill_ratio: float = 0.0
    structural_pair_partial_fill_status: str = ""
    structural_pair_capacity_bottleneck_market_ids: str = ""
    structural_pair_depth_capacity_notional: float = 0.0
    structural_pair_depth_utilization: float = 0.0
    structural_pair_executable_edge_bps: float = 0.0
    structural_pair_recommended_notional: float = 0.0
    structural_pair_recommended_edge_bps: float = 0.0
    structural_pair_composition_mode: str = ""
    structural_pair_composition_leg_count: int = 0
    structural_pair_composition_market_ids: str = ""
    structural_pair_search_leg_count: int = 0
    structural_pair_search_market_ids: str = ""
    structural_pair_excluded_market_ids: str = ""
    structural_pair_selection_reason: str = ""
    structural_pair_admissible_combination_count: int = 0
    structural_pair_comparison_mode: str = ""
    structural_pair_comparison_reference_market_ids: str = ""
    structural_pair_comparison_reference_leg_count: int = 0
    structural_pair_comparison_reference_partial_fill_status: str = ""
    structural_pair_comparison_reference_viability_status: str = ""
    structural_pair_comparison_reference_score: float = 0.0
    structural_pair_comparison_reference_recommended_notional: float = 0.0
    structural_pair_comparison_reference_recommended_edge_bps: float = 0.0
    structural_pair_comparison_score_delta: float = 0.0
    structural_pair_comparison_recommended_notional_delta: float = 0.0
    structural_pair_comparison_recommended_edge_bps_delta: float = 0.0
    structural_pair_comparison_degraded_market_ids: str = ""
    structural_pair_comparison_reasons: str = ""
    structural_pair_comparison_reference_stress_leg_market_ids: str = ""
    structural_pair_comparison_reference_stress_driver_reasons: str = ""
    structural_pair_depth_asymmetry_ratio: float = 0.0
    structural_pair_resize_driver: str = ""
    structural_pair_resize_driver_market_ids: str = ""
    structural_pair_stress_leg_market_ids: str = ""
    structural_pair_stress_driver_reasons: str = ""
    structural_pair_viability_status: str = ""
    structural_pair_viability_reasons: str = ""
    structural_leg_fill_assumptions: str = ""
    structural_pair_fill_confidence: float = 0.0
    structural_pair_simulated_edge_bps: float = 0.0


@dataclass(slots=True)
class InMemoryStorage:
    _opportunities: list[Opportunity] = field(default_factory=list)
    _decision_journal: list[DecisionJournalEntry] = field(default_factory=list)
    _shadow_trade_observations: list[ShadowTradeObservation] = field(default_factory=list)

    def save_opportunity(self, opportunity: Opportunity) -> None:
        self._opportunities.append(opportunity)

    def list_opportunities(self) -> list[Opportunity]:
        return list(self._opportunities)

    def save_decision_journal(self, entries: list[DecisionJournalEntry]) -> None:
        self._decision_journal.extend(entries)

    def list_decision_journal(self, cycle_id: int | None = None) -> list[DecisionJournalEntry]:
        if cycle_id is None:
            return list(self._decision_journal)
        return [entry for entry in self._decision_journal if entry.cycle_id == cycle_id]

    def save_shadow_trade_observations(self, entries: list[ShadowTradeObservation]) -> None:
        self._shadow_trade_observations.extend(entries)

    def list_shadow_trade_observations(self, cycle_id: int | None = None) -> list[ShadowTradeObservation]:
        if cycle_id is None:
            return list(self._shadow_trade_observations)
        return [entry for entry in self._shadow_trade_observations if entry.cycle_id == cycle_id]


@dataclass(slots=True)
class JsonlStorage:
    root_dir: Path | str
    opportunities_file: str = "opportunities.jsonl"
    decision_journal_file: str = "decision_journal.jsonl"
    shadow_trade_observations_file: str = "shadow_trade_observations.jsonl"

    def __post_init__(self) -> None:
        root = Path(self.root_dir)
        root.mkdir(parents=True, exist_ok=True)
        self.root_dir = root

    @property
    def _opportunities_path(self) -> Path:
        return Path(self.root_dir) / self.opportunities_file

    @property
    def _decision_journal_path(self) -> Path:
        return Path(self.root_dir) / self.decision_journal_file

    @property
    def _shadow_trade_observations_path(self) -> Path:
        return Path(self.root_dir) / self.shadow_trade_observations_file

    def _append_jsonl(self, path: Path, rows: list[dict[str, object]]) -> None:
        if not rows:
            return
        with path.open("a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def _read_jsonl(self, path: Path) -> list[dict[str, object]]:
        if not path.exists():
            return []
        rows: list[dict[str, object]] = []
        with path.open("r", encoding="utf-8") as handle:
            for raw in handle:
                line = raw.strip()
                if not line:
                    continue
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    rows.append(parsed)
        return rows

    def save_opportunity(self, opportunity: Opportunity) -> None:
        self._append_jsonl(self._opportunities_path, [asdict(opportunity)])

    def list_opportunities(self) -> list[Opportunity]:
        rows = self._read_jsonl(self._opportunities_path)
        out: list[Opportunity] = []
        for row in rows:
            out.append(
                Opportunity(
                    opportunity_id=str(row.get("opportunity_id", "")),
                    market_id=str(row.get("market_id", "")),
                    score=float(row.get("score", 0.0) or 0.0),
                )
            )
        return out

    def save_decision_journal(self, entries: list[DecisionJournalEntry]) -> None:
        self._append_jsonl(self._decision_journal_path, [asdict(entry) for entry in entries])

    def list_decision_journal(self, cycle_id: int | None = None) -> list[DecisionJournalEntry]:
        rows = self._read_jsonl(self._decision_journal_path)
        out: list[DecisionJournalEntry] = []
        for row in rows:
            entry = DecisionJournalEntry(
                cycle_id=int(row.get("cycle_id", 0) or 0),
                hypothesis_id=str(row.get("hypothesis_id", "")),
                market_id=str(row.get("market_id", "")),
                decision=str(row.get("decision", "reject")),
                decision_reason=str(row.get("decision_reason", "")),
                validation_score=float(row.get("validation_score", 0.0) or 0.0),
                adjusted_score=float(row.get("adjusted_score", 0.0) or 0.0),
                regime_state=str(row.get("regime_state", "ok")),
                live_allowed=bool(row.get("live_allowed", False)),
                live_reason=str(row.get("live_reason", "")),
                family=str(row.get("family", "")),
                token_id=str(row.get("token_id", "")),
                trade_side=str(row.get("trade_side", "")),
                reference_price=float(row.get("reference_price", 0.0) or 0.0),
                liquidity_score=float(row.get("liquidity_score", 0.0) or 0.0),
                volume=float(row.get("volume", 0.0) or 0.0),
                decision_ts=float(row.get("decision_ts", 0.0) or 0.0),
                rules_hash=str(row.get("rules_hash", "")),
                rules_snapshot_ts=str(row.get("rules_snapshot_ts", "")),
                source_type=str(row.get("source_type", "missing")),
                clarification_seen=bool(row.get("clarification_seen", False)),
                revised_data_sensitive=bool(row.get("revised_data_sensitive", False)),
                late_resolution_source_exposure=bool(row.get("late_resolution_source_exposure", False)),
                semantic_claim_id=str(row.get("semantic_claim_id", "")),
                semantic_claim_subject=str(row.get("semantic_claim_subject", "")),
                semantic_claim_comparator=str(row.get("semantic_claim_comparator", "unknown")),
                semantic_claim_threshold=str(row.get("semantic_claim_threshold", "")),
                semantic_claim_time_scope=str(row.get("semantic_claim_time_scope", "")),
                semantic_claim_resolution_authority=str(row.get("semantic_claim_resolution_authority", "")),
                semantic_claim_confidence=float(row.get("semantic_claim_confidence", 0.0) or 0.0),
                semantic_claim_provider=str(row.get("semantic_claim_provider", "")),
                semantic_ambiguity_score=float(row.get("semantic_ambiguity_score", 0.0) or 0.0),
                semantic_ambiguity_level=str(row.get("semantic_ambiguity_level", "low")),
                semantic_ambiguity_flags=str(row.get("semantic_ambiguity_flags", "")),
                semantic_ambiguity_blocked=bool(row.get("semantic_ambiguity_blocked", False)),
                semantic_ambiguity_provider=str(row.get("semantic_ambiguity_provider", "")),
                claim_cluster_id=str(row.get("claim_cluster_id", "")),
                claim_graph_peer_count=int(row.get("claim_graph_peer_count", 0) or 0),
                claim_graph_peer_market_ids=str(row.get("claim_graph_peer_market_ids", "")),
                claim_graph_relation_types=str(row.get("claim_graph_relation_types", "")),
                monitor_only=bool(row.get("monitor_only", False)),
                claim_relation_type=str(row.get("claim_relation_type", "")),
                claim_relation_peer_count=int(row.get("claim_relation_peer_count", 0) or 0),
                claim_relation_peer_market_ids=str(row.get("claim_relation_peer_market_ids", "")),
                semantic_risk_type=str(row.get("semantic_risk_type", "")),
                semantic_risk_score=float(row.get("semantic_risk_score", 0.0) or 0.0),
                semantic_risk_level=str(row.get("semantic_risk_level", "")),
                semantic_risk_flags=str(row.get("semantic_risk_flags", "")),
                structural_gap_bps=float(row.get("structural_gap_bps", 0.0) or 0.0),
                structural_gap_peer_market_ids=str(row.get("structural_gap_peer_market_ids", "")),
                structural_dislocation_case=str(row.get("structural_dislocation_case", "")),
                structural_dislocation_summary=str(row.get("structural_dislocation_summary", "")),
                structural_opportunity_score=float(row.get("structural_opportunity_score", 0.0) or 0.0),
                structural_opportunity_rank=int(row.get("structural_opportunity_rank", 0) or 0),
                structural_trade_template=str(row.get("structural_trade_template", "")),
                structural_anchor_market_ids=str(row.get("structural_anchor_market_ids", "")),
                structural_net_edge_bps=float(row.get("structural_net_edge_bps", 0.0) or 0.0),
                structural_pair_id=str(row.get("structural_pair_id", "")),
                structural_leg_plan=str(row.get("structural_leg_plan", "")),
                structural_pair_notional_hint=float(row.get("structural_pair_notional_hint", 0.0) or 0.0),
                structural_pair_cost_floor_bps=float(row.get("structural_pair_cost_floor_bps", 0.0) or 0.0),
                structural_pair_displayed_edge_bps=float(row.get("structural_pair_displayed_edge_bps", 0.0) or 0.0),
                structural_pair_effective_spread_bps=float(row.get("structural_pair_effective_spread_bps", 0.0) or 0.0),
                structural_pair_slippage_reserve_bps=float(row.get("structural_pair_slippage_reserve_bps", 0.0) or 0.0),
                structural_pair_fee_floor_bps=float(row.get("structural_pair_fee_floor_bps", 0.0) or 0.0),
                structural_pair_target_notional=float(row.get("structural_pair_target_notional", 0.0) or 0.0),
                structural_pair_executable_notional=float(row.get("structural_pair_executable_notional", 0.0) or 0.0),
                structural_pair_unfilled_notional=float(row.get("structural_pair_unfilled_notional", 0.0) or 0.0),
                structural_pair_fill_ratio=float(row.get("structural_pair_fill_ratio", 0.0) or 0.0),
                structural_pair_partial_fill_status=str(row.get("structural_pair_partial_fill_status", "")),
                structural_pair_capacity_bottleneck_market_ids=str(row.get("structural_pair_capacity_bottleneck_market_ids", "")),
                structural_pair_depth_capacity_notional=float(row.get("structural_pair_depth_capacity_notional", 0.0) or 0.0),
                structural_pair_depth_utilization=float(row.get("structural_pair_depth_utilization", 0.0) or 0.0),
                structural_pair_executable_edge_bps=float(row.get("structural_pair_executable_edge_bps", 0.0) or 0.0),
                structural_pair_recommended_notional=float(row.get("structural_pair_recommended_notional", 0.0) or 0.0),
                structural_pair_recommended_edge_bps=float(row.get("structural_pair_recommended_edge_bps", 0.0) or 0.0),
                structural_pair_composition_mode=str(row.get("structural_pair_composition_mode", "")),
                structural_pair_composition_leg_count=int(row.get("structural_pair_composition_leg_count", 0) or 0),
                structural_pair_composition_market_ids=str(row.get("structural_pair_composition_market_ids", "")),
                structural_pair_search_leg_count=int(row.get("structural_pair_search_leg_count", 0) or 0),
                structural_pair_search_market_ids=str(row.get("structural_pair_search_market_ids", "")),
                structural_pair_excluded_market_ids=str(row.get("structural_pair_excluded_market_ids", "")),
                structural_pair_selection_reason=str(row.get("structural_pair_selection_reason", "")),
                structural_pair_admissible_combination_count=int(row.get("structural_pair_admissible_combination_count", 0) or 0),
                structural_pair_comparison_mode=str(row.get("structural_pair_comparison_mode", "")),
                structural_pair_comparison_reference_market_ids=str(row.get("structural_pair_comparison_reference_market_ids", "")),
                structural_pair_comparison_reference_leg_count=int(row.get("structural_pair_comparison_reference_leg_count", 0) or 0),
                structural_pair_comparison_reference_partial_fill_status=str(
                    row.get("structural_pair_comparison_reference_partial_fill_status", "")
                ),
                structural_pair_comparison_reference_viability_status=str(
                    row.get("structural_pair_comparison_reference_viability_status", "")
                ),
                structural_pair_comparison_reference_score=float(
                    row.get("structural_pair_comparison_reference_score", 0.0) or 0.0
                ),
                structural_pair_comparison_reference_recommended_notional=float(
                    row.get("structural_pair_comparison_reference_recommended_notional", 0.0) or 0.0
                ),
                structural_pair_comparison_reference_recommended_edge_bps=float(
                    row.get("structural_pair_comparison_reference_recommended_edge_bps", 0.0) or 0.0
                ),
                structural_pair_comparison_score_delta=float(row.get("structural_pair_comparison_score_delta", 0.0) or 0.0),
                structural_pair_comparison_recommended_notional_delta=float(
                    row.get("structural_pair_comparison_recommended_notional_delta", 0.0) or 0.0
                ),
                structural_pair_comparison_recommended_edge_bps_delta=float(
                    row.get("structural_pair_comparison_recommended_edge_bps_delta", 0.0) or 0.0
                ),
                structural_pair_comparison_degraded_market_ids=str(row.get("structural_pair_comparison_degraded_market_ids", "")),
                structural_pair_comparison_reasons=str(row.get("structural_pair_comparison_reasons", "")),
                structural_pair_comparison_reference_stress_leg_market_ids=str(
                    row.get("structural_pair_comparison_reference_stress_leg_market_ids", "")
                ),
                structural_pair_comparison_reference_stress_driver_reasons=str(
                    row.get("structural_pair_comparison_reference_stress_driver_reasons", "")
                ),
                structural_pair_depth_asymmetry_ratio=float(row.get("structural_pair_depth_asymmetry_ratio", 0.0) or 0.0),
                structural_pair_resize_driver=str(row.get("structural_pair_resize_driver", "")),
                structural_pair_resize_driver_market_ids=str(row.get("structural_pair_resize_driver_market_ids", "")),
                structural_pair_stress_leg_market_ids=str(row.get("structural_pair_stress_leg_market_ids", "")),
                structural_pair_stress_driver_reasons=str(row.get("structural_pair_stress_driver_reasons", "")),
                structural_pair_viability_status=str(row.get("structural_pair_viability_status", "")),
                structural_pair_viability_reasons=str(row.get("structural_pair_viability_reasons", "")),
                structural_leg_fill_assumptions=str(row.get("structural_leg_fill_assumptions", "")),
                structural_pair_fill_confidence=float(row.get("structural_pair_fill_confidence", 0.0) or 0.0),
                structural_pair_simulated_edge_bps=float(row.get("structural_pair_simulated_edge_bps", 0.0) or 0.0),
            )
            if cycle_id is not None and entry.cycle_id != cycle_id:
                continue
            out.append(entry)
        return out

    def save_shadow_trade_observations(self, entries: list[ShadowTradeObservation]) -> None:
        from src.validation.shadow_pnl import shadow_trade_observation_to_dict

        self._append_jsonl(self._shadow_trade_observations_path, [shadow_trade_observation_to_dict(entry) for entry in entries])

    def list_shadow_trade_observations(self, cycle_id: int | None = None) -> list[ShadowTradeObservation]:
        from src.validation.shadow_pnl import shadow_trade_observation_from_dict

        out = [shadow_trade_observation_from_dict(row) for row in self._read_jsonl(self._shadow_trade_observations_path)]
        if cycle_id is None:
            return out
        return [entry for entry in out if entry.cycle_id == cycle_id]
