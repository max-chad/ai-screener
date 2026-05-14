from __future__ import annotations

import json
import math
import os
import tempfile
from collections import deque
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from src.models import Opportunity
from src.system.file_lock import advisory_file_lock

if TYPE_CHECKING:
    from src.validation.shadow_pnl import ShadowTradeObservation


_INVALID_IDENTITY_TEXTS = frozenset({"nan", "none", "null", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity"})


class JsonlStorageError(RuntimeError):
    """Fail-closed JSONL storage integrity error."""


def _jsonl_location(row: dict[str, object]) -> tuple[str, int]:
    path = str(row.get("__jsonl_path", "jsonl"))
    line_raw = row.get("__jsonl_line", 0)
    line = line_raw if isinstance(line_raw, int) else 0
    return path, line


def _jsonl_field_error(row: dict[str, object], reason: str, field_name: str) -> JsonlStorageError:
    path, line = _jsonl_location(row)
    return JsonlStorageError(f"{reason}:{path}:{line}:{field_name}")


def _jsonl_bool(row: dict[str, object], field_name: str, default: bool = False) -> bool:
    value = row.get(field_name, default)
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    raise _jsonl_field_error(row, "jsonl_invalid_bool", field_name)


def _jsonl_int(row: dict[str, object], field_name: str, default: int = 0) -> int:
    value = row.get(field_name, default)
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise _jsonl_field_error(row, "jsonl_invalid_int", field_name)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise _jsonl_field_error(row, "jsonl_invalid_int", field_name)
        return int(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return default
        try:
            return int(stripped)
        except ValueError as exc:
            raise _jsonl_field_error(row, "jsonl_invalid_int", field_name) from exc
    raise _jsonl_field_error(row, "jsonl_invalid_int", field_name)


def _jsonl_finite_float(row: dict[str, object], field_name: str, default: float = 0.0) -> float:
    value = row.get(field_name, default)
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        raise _jsonl_field_error(row, "jsonl_invalid_float", field_name)
    try:
        parsed = float(value)
    except (TypeError, ValueError) as exc:
        raise _jsonl_field_error(row, "jsonl_invalid_float", field_name) from exc
    if not math.isfinite(parsed):
        raise _jsonl_field_error(row, "jsonl_nonfinite_float", field_name)
    return parsed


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
    schema_version: int = 2
    case_id: str = ""
    run_id: str = ""
    event_type: str = "decision_logged"
    event_version: int = 1
    observation_version: int = 1
    market_title: str = ""
    question: str = ""
    rules: str = ""
    outcome: str = ""
    outcome_names: str = ""
    event_title: str = ""
    condition_id: str = ""
    market_url: str = ""
    market_category: str = ""
    market_category_source: str = "missing"
    market_tags: str = ""
    best_bid: float = 0.0
    best_ask: float = 0.0
    mid_price: float = 0.0
    spread_bps: float = 0.0
    bid_depth_notional: float = 0.0
    ask_depth_notional: float = 0.0
    book_depth_notional: float = 0.0
    book_ts: str = ""
    bid_book_levels: str = ""
    ask_book_levels: str = ""
    forecast_probability: float = 0.0
    model_probability: float = 0.0
    predicted_probability: float = 0.0
    hybrid_probability: float = 0.0
    market_prior: float = 0.0
    forecast_model_version: str = ""
    forecast_gate_reason: str = ""
    forecast_accepted: bool = False
    forecast_probability_available: bool = False
    forecast_probability_unavailable_reason: str = ""
    ev: float = 0.0
    edge_bps: float = 0.0
    fees_bps: float = 0.0
    slippage_bps: float = 0.0
    capacity_notional: float = 0.0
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


def _shadow_observation_identity(row: object) -> tuple[str, str, str, str, str, str]:
    case_id = str(getattr(row, "case_id", "") or "").strip()
    if case_id.lower() in _INVALID_IDENTITY_TEXTS:
        case_id = ""
    cycle_id = str(getattr(row, "cycle_id", "") or "").strip()
    candidate_key = str(getattr(row, "candidate_key", "") or "").strip()
    market_id = str(getattr(row, "market_id", "") or "").strip()
    token_id = str(getattr(row, "token_id", "") or "").strip()
    trade_side = str(getattr(row, "trade_side", "") or "").strip().lower()
    if case_id:
        return ("case_id", case_id, "", "", "", "")
    return (cycle_id, candidate_key, market_id, token_id, trade_side, "")


def _shadow_observation_sort_version(row: object) -> tuple[int, int]:
    def _safe_int(value: object) -> int:
        try:
            return int(value)
        except (TypeError, ValueError, OverflowError):
            return 0

    return (_safe_int(getattr(row, "observation_version", 0)), _safe_int(getattr(row, "event_version", 0)))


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

    def list_decision_journal(
        self,
        cycle_id: int | None = None,
        *,
        max_rows: int | None = None,
    ) -> list[DecisionJournalEntry]:
        if max_rows is not None and max_rows <= 0:
            raise ValueError(f"max_rows must be > 0, got {max_rows}")
        entries = (
            list(self._decision_journal)
            if cycle_id is None
            else [entry for entry in self._decision_journal if entry.cycle_id == cycle_id]
        )
        if max_rows is None:
            return entries
        return entries[-max_rows:]

    def save_shadow_trade_observations(self, entries: list[ShadowTradeObservation]) -> None:
        by_key = {_shadow_observation_identity(row): row for row in self._shadow_trade_observations}
        for entry in entries:
            key = _shadow_observation_identity(entry)
            existing = by_key.get(key)
            if existing is None or _shadow_observation_sort_version(entry) >= _shadow_observation_sort_version(existing):
                by_key[key] = entry
        self._shadow_trade_observations = list(by_key.values())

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

    def _fsync_directory(self, path: Path) -> None:
        try:
            directory_fd = os.open(str(path), os.O_RDONLY)
        except OSError:
            return
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

    def _append_jsonl(self, path: Path, rows: list[dict[str, object]]) -> None:
        if not rows:
            return
        try:
            encoded_rows = [json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows]
        except ValueError as exc:
            raise JsonlStorageError(f"jsonl_nonfinite_write:{path.name}") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a+", encoding="utf-8") as handle:
            with advisory_file_lock(handle, "exclusive"):
                handle.seek(0, os.SEEK_END)
                for encoded in encoded_rows:
                    handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
        self._fsync_directory(path.parent)

    def _iter_jsonl(self, path: Path) -> Iterator[dict[str, object]]:
        if not path.exists():
            return
        with path.open("r", encoding="utf-8") as handle:
            with advisory_file_lock(handle, "shared"):
                for line_number, raw in enumerate(handle, start=1):
                    line = raw.strip()
                    if not line:
                        continue
                    try:
                        parsed = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise JsonlStorageError(f"jsonl_malformed_line:{path.name}:{line_number}") from exc
                    if not isinstance(parsed, dict):
                        raise JsonlStorageError(f"jsonl_non_object_line:{path.name}:{line_number}")
                    parsed["__jsonl_path"] = path.name
                    parsed["__jsonl_line"] = line_number
                    yield parsed

    def _read_jsonl(self, path: Path) -> list[dict[str, object]]:
        return list(self._iter_jsonl(path))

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
                    score=_jsonl_finite_float(row, "score"),
                )
            )
        return out

    def save_decision_journal(self, entries: list[DecisionJournalEntry]) -> None:
        self._append_jsonl(self._decision_journal_path, [asdict(entry) for entry in entries])

    def list_decision_journal(
        self,
        cycle_id: int | None = None,
        *,
        max_rows: int | None = None,
    ) -> list[DecisionJournalEntry]:
        if max_rows is not None and max_rows <= 0:
            raise ValueError(f"max_rows must be > 0, got {max_rows}")
        out: list[DecisionJournalEntry] = []
        bounded_out: deque[DecisionJournalEntry] | None = deque(maxlen=max_rows) if max_rows is not None else None
        for row in self._iter_jsonl(self._decision_journal_path):
            entry = DecisionJournalEntry(
                cycle_id=_jsonl_int(row, "cycle_id", 0),
                hypothesis_id=str(row.get("hypothesis_id", "")),
                market_id=str(row.get("market_id", "")),
                decision=str(row.get("decision", "reject")),
                decision_reason=str(row.get("decision_reason", "")),
                validation_score=_jsonl_finite_float(row, "validation_score", 0.0),
                adjusted_score=_jsonl_finite_float(row, "adjusted_score", 0.0),
                regime_state=str(row.get("regime_state", "ok")),
                live_allowed=_jsonl_bool(row, "live_allowed", False),
                live_reason=str(row.get("live_reason", "")),
                schema_version=_jsonl_int(row, "schema_version", 1),
                case_id=str(row.get("case_id", "")),
                run_id=str(row.get("run_id", "")),
                event_type=str(row.get("event_type", "decision_logged")),
                event_version=_jsonl_int(row, "event_version", 1),
                observation_version=_jsonl_int(row, "observation_version", 1),
                market_title=str(row.get("market_title", "")),
                question=str(row.get("question", "")),
                rules=str(row.get("rules", row.get("rules_text", ""))),
                outcome=str(row.get("outcome", "")),
                outcome_names=str(row.get("outcome_names", "")),
                event_title=str(row.get("event_title", "")),
                condition_id=str(row.get("condition_id", "")),
                market_url=str(row.get("market_url", "")),
                market_category=str(row.get("market_category", "")),
                market_category_source=str(row.get("market_category_source", "missing")),
                market_tags=str(row.get("market_tags", "")),
                best_bid=_jsonl_finite_float(row, "best_bid", 0.0),
                best_ask=_jsonl_finite_float(row, "best_ask", 0.0),
                mid_price=_jsonl_finite_float(row, "mid_price", 0.0),
                spread_bps=_jsonl_finite_float(row, "spread_bps", 0.0),
                bid_depth_notional=_jsonl_finite_float(row, "bid_depth_notional", 0.0),
                ask_depth_notional=_jsonl_finite_float(row, "ask_depth_notional", 0.0),
                book_depth_notional=(
                    _jsonl_finite_float(row, "book_depth_notional")
                    if row.get("book_depth_notional") not in (None, "")
                    else _jsonl_finite_float(row, "book_depth")
                ),
                book_ts=str(row.get("book_ts", "")),
                bid_book_levels=str(row.get("bid_book_levels", "")),
                ask_book_levels=str(row.get("ask_book_levels", "")),
                forecast_probability=_jsonl_finite_float(row, "forecast_probability", 0.0),
                model_probability=_jsonl_finite_float(row, "model_probability", 0.0),
                predicted_probability=_jsonl_finite_float(row, "predicted_probability", 0.0),
                hybrid_probability=_jsonl_finite_float(row, "hybrid_probability", 0.0),
                market_prior=_jsonl_finite_float(row, "market_prior", 0.0),
                forecast_model_version=str(row.get("forecast_model_version", "")),
                forecast_gate_reason=str(row.get("forecast_gate_reason", "")),
                forecast_accepted=_jsonl_bool(row, "forecast_accepted", False),
                forecast_probability_available=_jsonl_bool(row, "forecast_probability_available", False),
                forecast_probability_unavailable_reason=str(row.get("forecast_probability_unavailable_reason", "")),
                ev=_jsonl_finite_float(row, "ev", 0.0),
                edge_bps=_jsonl_finite_float(row, "edge_bps", 0.0),
                fees_bps=_jsonl_finite_float(row, "fees_bps", 0.0),
                slippage_bps=_jsonl_finite_float(row, "slippage_bps", 0.0),
                capacity_notional=_jsonl_finite_float(row, "capacity_notional", 0.0),
                family=str(row.get("family", "")),
                token_id=str(row.get("token_id", "")),
                trade_side=str(row.get("trade_side", "")),
                reference_price=_jsonl_finite_float(row, "reference_price", 0.0),
                liquidity_score=_jsonl_finite_float(row, "liquidity_score", 0.0),
                volume=_jsonl_finite_float(row, "volume", 0.0),
                decision_ts=_jsonl_finite_float(row, "decision_ts", 0.0),
                rules_hash=str(row.get("rules_hash", "")),
                rules_snapshot_ts=str(row.get("rules_snapshot_ts", "")),
                source_type=str(row.get("source_type", "missing")),
                clarification_seen=_jsonl_bool(row, "clarification_seen", False),
                revised_data_sensitive=_jsonl_bool(row, "revised_data_sensitive", False),
                late_resolution_source_exposure=_jsonl_bool(row, "late_resolution_source_exposure", False),
                semantic_claim_id=str(row.get("semantic_claim_id", "")),
                semantic_claim_subject=str(row.get("semantic_claim_subject", "")),
                semantic_claim_comparator=str(row.get("semantic_claim_comparator", "unknown")),
                semantic_claim_threshold=str(row.get("semantic_claim_threshold", "")),
                semantic_claim_time_scope=str(row.get("semantic_claim_time_scope", "")),
                semantic_claim_resolution_authority=str(row.get("semantic_claim_resolution_authority", "")),
                semantic_claim_confidence=_jsonl_finite_float(row, "semantic_claim_confidence", 0.0),
                semantic_claim_provider=str(row.get("semantic_claim_provider", "")),
                semantic_ambiguity_score=_jsonl_finite_float(row, "semantic_ambiguity_score", 0.0),
                semantic_ambiguity_level=str(row.get("semantic_ambiguity_level", "low")),
                semantic_ambiguity_flags=str(row.get("semantic_ambiguity_flags", "")),
                semantic_ambiguity_blocked=_jsonl_bool(row, "semantic_ambiguity_blocked", False),
                semantic_ambiguity_provider=str(row.get("semantic_ambiguity_provider", "")),
                claim_cluster_id=str(row.get("claim_cluster_id", "")),
                claim_graph_peer_count=_jsonl_int(row, "claim_graph_peer_count", 0),
                claim_graph_peer_market_ids=str(row.get("claim_graph_peer_market_ids", "")),
                claim_graph_relation_types=str(row.get("claim_graph_relation_types", "")),
                monitor_only=_jsonl_bool(row, "monitor_only", False),
                claim_relation_type=str(row.get("claim_relation_type", "")),
                claim_relation_peer_count=_jsonl_int(row, "claim_relation_peer_count", 0),
                claim_relation_peer_market_ids=str(row.get("claim_relation_peer_market_ids", "")),
                semantic_risk_type=str(row.get("semantic_risk_type", "")),
                semantic_risk_score=_jsonl_finite_float(row, "semantic_risk_score", 0.0),
                semantic_risk_level=str(row.get("semantic_risk_level", "")),
                semantic_risk_flags=str(row.get("semantic_risk_flags", "")),
                structural_gap_bps=_jsonl_finite_float(row, "structural_gap_bps", 0.0),
                structural_gap_peer_market_ids=str(row.get("structural_gap_peer_market_ids", "")),
                structural_dislocation_case=str(row.get("structural_dislocation_case", "")),
                structural_dislocation_summary=str(row.get("structural_dislocation_summary", "")),
                structural_opportunity_score=_jsonl_finite_float(row, "structural_opportunity_score", 0.0),
                structural_opportunity_rank=_jsonl_int(row, "structural_opportunity_rank", 0),
                structural_trade_template=str(row.get("structural_trade_template", "")),
                structural_anchor_market_ids=str(row.get("structural_anchor_market_ids", "")),
                structural_net_edge_bps=_jsonl_finite_float(row, "structural_net_edge_bps", 0.0),
                structural_pair_id=str(row.get("structural_pair_id", "")),
                structural_leg_plan=str(row.get("structural_leg_plan", "")),
                structural_pair_notional_hint=_jsonl_finite_float(row, "structural_pair_notional_hint", 0.0),
                structural_pair_cost_floor_bps=_jsonl_finite_float(row, "structural_pair_cost_floor_bps", 0.0),
                structural_pair_displayed_edge_bps=_jsonl_finite_float(row, "structural_pair_displayed_edge_bps", 0.0),
                structural_pair_effective_spread_bps=_jsonl_finite_float(row, "structural_pair_effective_spread_bps", 0.0),
                structural_pair_slippage_reserve_bps=_jsonl_finite_float(row, "structural_pair_slippage_reserve_bps", 0.0),
                structural_pair_fee_floor_bps=_jsonl_finite_float(row, "structural_pair_fee_floor_bps", 0.0),
                structural_pair_target_notional=_jsonl_finite_float(row, "structural_pair_target_notional", 0.0),
                structural_pair_executable_notional=_jsonl_finite_float(row, "structural_pair_executable_notional", 0.0),
                structural_pair_unfilled_notional=_jsonl_finite_float(row, "structural_pair_unfilled_notional", 0.0),
                structural_pair_fill_ratio=_jsonl_finite_float(row, "structural_pair_fill_ratio", 0.0),
                structural_pair_partial_fill_status=str(row.get("structural_pair_partial_fill_status", "")),
                structural_pair_capacity_bottleneck_market_ids=str(row.get("structural_pair_capacity_bottleneck_market_ids", "")),
                structural_pair_depth_capacity_notional=_jsonl_finite_float(row, "structural_pair_depth_capacity_notional", 0.0),
                structural_pair_depth_utilization=_jsonl_finite_float(row, "structural_pair_depth_utilization", 0.0),
                structural_pair_executable_edge_bps=_jsonl_finite_float(row, "structural_pair_executable_edge_bps", 0.0),
                structural_pair_recommended_notional=_jsonl_finite_float(row, "structural_pair_recommended_notional", 0.0),
                structural_pair_recommended_edge_bps=_jsonl_finite_float(row, "structural_pair_recommended_edge_bps", 0.0),
                structural_pair_composition_mode=str(row.get("structural_pair_composition_mode", "")),
                structural_pair_composition_leg_count=_jsonl_int(row, "structural_pair_composition_leg_count", 0),
                structural_pair_composition_market_ids=str(row.get("structural_pair_composition_market_ids", "")),
                structural_pair_search_leg_count=_jsonl_int(row, "structural_pair_search_leg_count", 0),
                structural_pair_search_market_ids=str(row.get("structural_pair_search_market_ids", "")),
                structural_pair_excluded_market_ids=str(row.get("structural_pair_excluded_market_ids", "")),
                structural_pair_selection_reason=str(row.get("structural_pair_selection_reason", "")),
                structural_pair_admissible_combination_count=_jsonl_int(row, "structural_pair_admissible_combination_count", 0),
                structural_pair_comparison_mode=str(row.get("structural_pair_comparison_mode", "")),
                structural_pair_comparison_reference_market_ids=str(row.get("structural_pair_comparison_reference_market_ids", "")),
                structural_pair_comparison_reference_leg_count=_jsonl_int(row, "structural_pair_comparison_reference_leg_count", 0),
                structural_pair_comparison_reference_partial_fill_status=str(
                    row.get("structural_pair_comparison_reference_partial_fill_status", "")
                ),
                structural_pair_comparison_reference_viability_status=str(
                    row.get("structural_pair_comparison_reference_viability_status", "")
                ),
                structural_pair_comparison_reference_score=_jsonl_finite_float(row, "structural_pair_comparison_reference_score", 0.0),
                structural_pair_comparison_reference_recommended_notional=_jsonl_finite_float(row, "structural_pair_comparison_reference_recommended_notional", 0.0),
                structural_pair_comparison_reference_recommended_edge_bps=_jsonl_finite_float(row, "structural_pair_comparison_reference_recommended_edge_bps", 0.0),
                structural_pair_comparison_score_delta=_jsonl_finite_float(row, "structural_pair_comparison_score_delta", 0.0),
                structural_pair_comparison_recommended_notional_delta=_jsonl_finite_float(row, "structural_pair_comparison_recommended_notional_delta", 0.0),
                structural_pair_comparison_recommended_edge_bps_delta=_jsonl_finite_float(row, "structural_pair_comparison_recommended_edge_bps_delta", 0.0),
                structural_pair_comparison_degraded_market_ids=str(row.get("structural_pair_comparison_degraded_market_ids", "")),
                structural_pair_comparison_reasons=str(row.get("structural_pair_comparison_reasons", "")),
                structural_pair_comparison_reference_stress_leg_market_ids=str(
                    row.get("structural_pair_comparison_reference_stress_leg_market_ids", "")
                ),
                structural_pair_comparison_reference_stress_driver_reasons=str(
                    row.get("structural_pair_comparison_reference_stress_driver_reasons", "")
                ),
                structural_pair_depth_asymmetry_ratio=_jsonl_finite_float(row, "structural_pair_depth_asymmetry_ratio", 0.0),
                structural_pair_resize_driver=str(row.get("structural_pair_resize_driver", "")),
                structural_pair_resize_driver_market_ids=str(row.get("structural_pair_resize_driver_market_ids", "")),
                structural_pair_stress_leg_market_ids=str(row.get("structural_pair_stress_leg_market_ids", "")),
                structural_pair_stress_driver_reasons=str(row.get("structural_pair_stress_driver_reasons", "")),
                structural_pair_viability_status=str(row.get("structural_pair_viability_status", "")),
                structural_pair_viability_reasons=str(row.get("structural_pair_viability_reasons", "")),
                structural_leg_fill_assumptions=str(row.get("structural_leg_fill_assumptions", "")),
                structural_pair_fill_confidence=_jsonl_finite_float(row, "structural_pair_fill_confidence", 0.0),
                structural_pair_simulated_edge_bps=_jsonl_finite_float(row, "structural_pair_simulated_edge_bps", 0.0),
            )
            if cycle_id is not None and entry.cycle_id != cycle_id:
                continue
            if bounded_out is not None:
                bounded_out.append(entry)
            else:
                out.append(entry)
        return list(bounded_out) if bounded_out is not None else out

    def save_shadow_trade_observations(self, entries: list[ShadowTradeObservation]) -> None:
        from src.validation.shadow_pnl import shadow_trade_observation_from_dict, shadow_trade_observation_to_dict

        if not entries:
            return
        temp_path: Path | None = None
        lock_path = self._shadow_trade_observations_path.with_name(f".{self._shadow_trade_observations_path.name}.lock")
        try:
            with lock_path.open("a+", encoding="utf-8") as lock_handle:
                with advisory_file_lock(lock_handle, "exclusive"):
                    existing = [
                        shadow_trade_observation_from_dict(row) for row in self._read_jsonl(self._shadow_trade_observations_path)
                    ]
                    by_key = {_shadow_observation_identity(row): row for row in existing}
                    for entry in entries:
                        key = _shadow_observation_identity(entry)
                        current = by_key.get(key)
                        if current is None or _shadow_observation_sort_version(entry) >= _shadow_observation_sort_version(current):
                            by_key[key] = entry
                    rows = [shadow_trade_observation_to_dict(entry) for entry in by_key.values()]
                    try:
                        encoded_rows = [json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows]
                    except ValueError as exc:
                        raise JsonlStorageError(f"jsonl_nonfinite_write:{self._shadow_trade_observations_path.name}") from exc
                    with tempfile.NamedTemporaryFile(
                        "w",
                        encoding="utf-8",
                        dir=self._shadow_trade_observations_path.parent,
                        prefix=f".{self._shadow_trade_observations_path.name}.",
                        suffix=".tmp",
                        delete=False,
                    ) as handle:
                        temp_path = Path(handle.name)
                        for encoded in encoded_rows:
                            handle.write(encoded)
                        handle.flush()
                        os.fsync(handle.fileno())
                    temp_path.replace(self._shadow_trade_observations_path)
                    self._fsync_directory(self._shadow_trade_observations_path.parent)
        except Exception:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
            raise

    def list_shadow_trade_observations(self, cycle_id: int | None = None) -> list[ShadowTradeObservation]:
        from src.validation.shadow_pnl import shadow_trade_observation_from_dict

        out = [shadow_trade_observation_from_dict(row) for row in self._read_jsonl(self._shadow_trade_observations_path)]
        if cycle_id is None:
            return out
        return [entry for entry in out if entry.cycle_id == cycle_id]
