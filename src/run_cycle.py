from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import statistics
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from src.agents.coordinator import Coordinator, _build_drift_decision, _build_regime_inputs
from src.agents.discovery_agent import DiscoveryAgent, Hypothesis
from src.agents.governance import GovernancePolicy
from src.agents.validation_agent import ValidationAgent, ValidationPolicy
from src.clients.polymarket_client import PolymarketClient
from src.ingest.polymarket_ingestor import PolymarketIngestor
from src.live.execution_guard import (
    ExecutionGuardControl,
    apply_guard_control,
    load_guard_state,
    save_guard_state,
)
from src.live.polymarket_executor import (
    ExecutionRequest,
    ExecutionResult,
    PolymarketExecutionConfig,
    execute_live_order,
)
from src.live.safe_adapter import LiveOrderRequest, LiveSafetyConfig, evaluate_live_order
from src.reporting.daily_report import build_daily_operator_report
from src.reporting.metrics import HypothesisMetric
from src.signals.scanner import InefficiencyScanner
from src.sim.allocator import AllocationConfig, allocate_notional_by_risk
from src.storage import JsonlStorage
from src.validation.calibration import CalibrationConfig
from src.validation.feedback import FeedbackStats, FeedbackSummary, score_hypothesis, select_dynamic_allowlist, summarize_feedback
from src.validation.regime_guardrails import evaluate_regime_state


@dataclass(slots=True, frozen=True)
class CycleRunnerConfig:
    storage_dir: Path
    artifacts_dir: Path
    market_limit: int = 50
    cycle_id: int | None = None
    enable_live: bool = False
    kill_switch: bool = True
    max_order_notional: float = 2.0
    allowed_markets: tuple[str, ...] = ()
    auto_allowlist_size: int = 0
    auto_allowlist_window_cycles: int = 24
    auto_allowlist_min_block_count: int = 2
    auto_allowlist_tie_extension_limit: int = 2
    auto_allowlist_near_cutoff_delta: int = 0
    auto_allowlist_near_cutoff_limit: int = 0
    auto_allowlist_family_priority: tuple[str, ...] = ()
    dynamic_allowlist_size: int = 0
    dynamic_allowlist_min_score: float = 0.55
    feedback_min_samples: int = 3
    feedback_fee_bps: float = 4.0
    allocation_bankroll: float = 10.0
    allocation_max_notional_per_market: float = 2.0
    allocation_max_notional_per_family: float = 4.0
    allocation_correlation_penalty: float = 0.8
    allocation_confidence_aware: bool = True
    auto_calibration_every_n_cycles: int = 0
    auto_calibration_window_cycles: int = 30
    calibration_target_promote_rate: float = 0.08
    calibration_tolerance: float = 0.02
    calibration_threshold_step: float = 0.02
    calibration_min_samples: int = 50
    promote_threshold: float = 0.8
    monitor_threshold: float = 0.5
    max_daily_drawdown_bps: float = 200.0
    execution_mode: str = "paper"
    executor_dry_run: bool = True
    executor_error_burst_limit: int = 3
    executor_error_cooldown_seconds: float = 60.0
    executor_force_block: bool = False
    executor_manual_reset: bool = False
    executor_max_live_submits_per_cycle: int = 3
    executor_max_live_notional_per_cycle: float = 5.0
    submit_max_attempts: int = 3
    reconcile_max_attempts: int = 3
    submit_backoff_seconds: float = 0.1
    reconcile_backoff_seconds: float = 0.1
    execution_min_adjusted_score: float = 0.82
    polymarket_api_key: str = ""
    polymarket_private_key: str = ""
    polymarket_passphrase: str = ""
    polymarket_address: str = ""
    polymarket_funder_address: str = ""
    polymarket_l1_private_key: str = ""
    polymarket_chain_id: int = 137
    polymarket_signature_type: int = 0


_FAMILY_CONFIDENCE = {
    "oracle_lag_update_lag": 0.86,
    "spread_dislocation_mean_reversion": 0.84,
    "cross_market_coupling_divergence": 0.83,
    "catalyst_to_price_lag_window": 0.82,
    "orderbook_imbalance_reversion": 0.78,
    "liquidity_vacuum_dislocation": 0.77,
    "momentum_exhaustion_reversal": 0.76,
    "outcome_parity_mispricing": 0.75,
    "structural_complementary_action_monitor": 0.72,
    "structural_timeframe_ladder_monitor": 0.7,
    "structural_threshold_ladder_monitor": 0.69,
    "structural_comparator_split_monitor": 0.68,
}
_MONITOR_ONLY_CONFIDENCE_CAP = 0.79

# Raw spread_bps is computed relative to token reference price. For deep ITM/OTM
# contracts (very low reference price), this ratio can explode and force
# perpetual regime halts. For runtime regime telemetry only, compress those
# low-reference spreads by converting back to absolute spread and re-scaling with
# a bounded reference floor.
_RUNTIME_SPREAD_REFERENCE_CUTOFF = 0.2
_RUNTIME_SPREAD_REFERENCE_FLOOR = 0.8
_RUNTIME_FEEDBACK_MIN_SCORE = 0.5

# Timestamp-style cycle ids from legacy runs are in Unix-second range. When
# auto-calibration is enabled we instead use contiguous cycle indices, so ignore
# legacy ids while deriving the next index.
_AUTO_CALIBRATION_TIMESTAMP_FLOOR = 1_000_000_000


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_markets(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(token.strip() for token in raw.split(",") if token.strip())


def _parse_family_priority(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(token.strip().lower() for token in raw.split(",") if token.strip())


def _split_reason_tokens(raw: Any) -> tuple[str, ...]:
    tokens: list[str] = []
    for token in str(raw or "").split(","):
        normalized = token.strip()
        if normalized:
            tokens.append(normalized)
    return tuple(tokens)


def _merge_allowlists(static_markets: tuple[str, ...], auto_markets: tuple[str, ...]) -> tuple[str, ...]:
    merged: list[str] = []
    seen: set[str] = set()
    for market_id in (*static_markets, *auto_markets):
        normalized = str(market_id).strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        merged.append(normalized)
    return tuple(merged)


def _rank_auto_allowlist_candidates(
    entries: list[Any],
    *,
    min_block_count: int,
    window_cycles: int,
    preferred_families: tuple[str, ...] = (),
    excluded_markets: tuple[str, ...] = (),
) -> list[tuple[str, int, int, int, int, int]]:
    min_hits = max(1, int(min_block_count))
    preferred_family_set = {
        family.strip().lower()
        for family in preferred_families
        if family and family.strip()
    }
    excluded_market_set = {
        str(market).strip()
        for market in excluded_markets
        if str(market).strip()
    }
    trailing_cycles = max(0, int(window_cycles))
    eligible_cycles: set[int] | None = None
    if trailing_cycles > 0:
        cycle_ids = sorted(
            {
                int(getattr(entry, "cycle_id", 0) or 0)
                for entry in entries
                if int(getattr(entry, "cycle_id", 0) or 0) > 0
            }
        )
        if not cycle_ids:
            return []
        eligible_cycles = set(cycle_ids[-trailing_cycles:])

    block_cycle_counts: Counter[str] = Counter()
    hypothesis_block_counts: Counter[str] = Counter()
    preferred_cycle_counts: Counter[str] = Counter()
    preferred_hypothesis_counts: Counter[str] = Counter()
    latest_cycle_by_market: dict[str, int] = {}
    seen_market_cycles: set[tuple[str, int]] = set()
    seen_preferred_market_cycles: set[tuple[str, int]] = set()
    for entry in entries:
        cycle_id = int(getattr(entry, "cycle_id", 0) or 0)
        if eligible_cycles is not None and cycle_id not in eligible_cycles:
            continue
        if str(getattr(entry, "decision", "")).strip().lower() != "promote":
            continue
        if bool(getattr(entry, "live_allowed", False)):
            continue
        reasons = set(_split_reason_tokens(getattr(entry, "live_reason", "")))
        if "market_not_allowlisted" not in reasons:
            continue
        market_id = str(getattr(entry, "market_id", "")).strip()
        if not market_id or market_id in excluded_market_set:
            continue

        entry_family = str(getattr(entry, "family", "")).strip().lower()
        is_preferred_family = bool(preferred_family_set) and entry_family in preferred_family_set

        hypothesis_block_counts[market_id] += 1
        if is_preferred_family:
            preferred_hypothesis_counts[market_id] += 1

        market_cycle_key = (market_id, cycle_id)
        if market_cycle_key not in seen_market_cycles:
            seen_market_cycles.add(market_cycle_key)
            block_cycle_counts[market_id] += 1

        if is_preferred_family and market_cycle_key not in seen_preferred_market_cycles:
            seen_preferred_market_cycles.add(market_cycle_key)
            preferred_cycle_counts[market_id] += 1

        latest_cycle_by_market[market_id] = max(latest_cycle_by_market.get(market_id, 0), cycle_id)

    ranked = [
        (
            market_id,
            cycle_count,
            latest_cycle_by_market.get(market_id, 0),
            hypothesis_block_counts.get(market_id, 0),
            preferred_cycle_counts.get(market_id, 0),
            preferred_hypothesis_counts.get(market_id, 0),
        )
        for market_id, cycle_count in block_cycle_counts.items()
        if cycle_count >= min_hits
    ]
    if preferred_family_set:
        ranked.sort(
            key=lambda item: (
                -item[1],
                -(1 if item[4] > 0 else 0),
                -item[4],
                -item[2],
                -item[5],
                -item[3],
                item[0],
            )
        )
    else:
        ranked.sort(key=lambda item: (-item[1], -item[2], -item[3], item[0]))
    return ranked



def _select_auto_allowlist_markets(
    entries: list[Any],
    *,
    limit: int,
    min_block_count: int,
    window_cycles: int,
    tie_extension_limit: int = 0,
    near_cutoff_delta: int = 0,
    near_cutoff_limit: int = 0,
    preferred_families: tuple[str, ...] = (),
    excluded_markets: tuple[str, ...] = (),
    current_promoted_markets: tuple[str, ...] = (),
) -> tuple[str, ...]:
    max_markets = max(0, int(limit))
    if max_markets <= 0:
        return ()

    tie_extension = max(0, int(tie_extension_limit))
    near_cutoff = max(0, int(near_cutoff_delta))
    near_cutoff_extension_limit = max(0, int(near_cutoff_limit))
    min_hits = max(1, int(min_block_count))
    current_promoted_market_set = {
        str(market).strip()
        for market in current_promoted_markets
        if str(market).strip()
    }
    ranked = _rank_auto_allowlist_candidates(
        entries,
        min_block_count=min_block_count,
        window_cycles=window_cycles,
        preferred_families=preferred_families,
        excluded_markets=excluded_markets,
    )
    if not ranked:
        return ()

    base_count = min(max_markets, len(ranked))
    cutoff_count = ranked[base_count - 1][1]
    selected_count = base_count
    extension_used = 0
    if tie_extension > 0 and base_count < len(ranked):
        while (
            selected_count < len(ranked)
            and ranked[selected_count][1] == cutoff_count
            and extension_used < tie_extension
        ):
            selected_count += 1
            extension_used += 1

    near_cutoff_budget = max(0, tie_extension - extension_used) + near_cutoff_extension_limit
    if near_cutoff > 0 and near_cutoff_budget > 0 and selected_count < len(ranked):
        near_cutoff_count = max(min_hits, cutoff_count - near_cutoff)
        while selected_count < len(ranked) and near_cutoff_budget > 0:
            if ranked[selected_count][1] < near_cutoff_count:
                break
            selected_count += 1
            near_cutoff_budget -= 1

    ranked_selection = ranked[:selected_count]
    if not current_promoted_market_set:
        return tuple(market_id for market_id, *_ in ranked_selection)

    selected_market_ids: set[str] = set()
    for market_id, *_ in ranked:
        if market_id not in current_promoted_market_set:
            continue
        selected_market_ids.add(market_id)
        if len(selected_market_ids) >= selected_count:
            break
    if len(selected_market_ids) < selected_count:
        for market_id, *_ in ranked_selection:
            selected_market_ids.add(market_id)
            if len(selected_market_ids) >= selected_count:
                break

    final_selected: list[str] = []
    for market_id, *_ in ranked:
        if market_id not in selected_market_ids:
            continue
        final_selected.append(market_id)
        if len(final_selected) >= selected_count:
            break
    return tuple(final_selected)


def _predict_current_promoted_markets(
    hypotheses: list[Hypothesis],
    *,
    promote_threshold: float,
    governance_policy: GovernancePolicy | None,
    regime_metrics: dict[str, float],
    drift_metrics: dict[str, float],
    daily_drawdown_bps: float = 0.0,
) -> tuple[str, ...]:
    if not hypotheses:
        return ()

    regime_decision = evaluate_regime_state(_build_regime_inputs(regime_metrics))
    if governance_policy is not None:
        if regime_decision.state != "ok":
            return ()
        if daily_drawdown_bps > governance_policy.max_daily_drawdown_bps:
            return ()

    drift_decision = _build_drift_decision(drift_metrics)
    promote_floor = max(0.0, min(1.0, promote_threshold))
    if governance_policy is not None:
        promote_floor = max(promote_floor, max(0.0, min(1.0, governance_policy.min_promote_confidence)))

    promoted_markets: list[str] = []
    seen_markets: set[str] = set()
    for hypothesis in hypotheses:
        trade_side = str(hypothesis.metadata.get("trade_side", "")).strip().lower()
        if trade_side not in {"buy", "sell"}:
            continue
        adjusted_score = _clamp_unit(hypothesis.confidence * drift_decision.confidence_multiplier, 0.0)
        if adjusted_score < promote_floor:
            continue
        market_id = str(hypothesis.metadata.get("market_id", hypothesis.hypothesis_id)).strip()
        if not market_id or market_id in seen_markets:
            continue
        seen_markets.add(market_id)
        promoted_markets.append(market_id)
    return tuple(promoted_markets)


def _normalize_token_id(raw: Any) -> str:
    token_id = str(raw).strip()
    if not token_id:
        return ""
    if token_id.lower() in {"none", "null", "nan"}:
        return ""
    return token_id


def _safe_bool(raw: Any, default: bool = False) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in {"true", "1", "yes", "y", "on"}:
            return True
        if normalized in {"false", "0", "no", "n", "off", ""}:
            return False
    return default


def _bool_string(raw: Any, default: bool = False) -> str:
    return "true" if _safe_bool(raw, default=default) else "false"


def _string_list(raw: Any) -> tuple[str, ...]:
    if isinstance(raw, str):
        values = [item.strip() for item in raw.split(",")]
    elif isinstance(raw, (list, tuple, set)):
        values = [str(item).strip() for item in raw]
    else:
        return ()
    return tuple(item for item in values if item)


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if not math.isfinite(value):
        return default
    return value


def _strict_positive_int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be > 0, got {value}")
    return value


def _strict_positive_float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive float, got {raw!r}") from exc
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"{name} must be a finite value > 0, got {raw!r}")
    return value


def load_config_from_env() -> CycleRunnerConfig:
    storage_dir = Path(os.getenv("AI_SCREENER_STORAGE_DIR", "/var/lib/ai-screener"))
    artifacts_dir = Path(os.getenv("AI_SCREENER_ARTIFACTS_DIR", str(storage_dir / "artifacts")))
    cycle_id_raw = os.getenv("AI_SCREENER_CYCLE_ID")
    cycle_id = int(cycle_id_raw) if cycle_id_raw and cycle_id_raw.isdigit() else None

    signer_address = str((os.getenv("POLY_ADDRESS") or os.getenv("POLYMARKET_ADDRESS") or "").strip())
    funder_address = str((os.getenv("POLY_FUNDER_ADDRESS") or os.getenv("POLYMARKET_FUNDER_ADDRESS") or "").strip())

    signature_type_raw = str(os.getenv("POLYMARKET_SIGNATURE_TYPE", "") or "").strip()
    if signature_type_raw:
        try:
            polymarket_signature_type = int(signature_type_raw)
        except ValueError as exc:
            raise ValueError(f"POLYMARKET_SIGNATURE_TYPE must be an integer, got {signature_type_raw!r}") from exc
    else:
        polymarket_signature_type = 2 if (signer_address and funder_address and signer_address.lower() != funder_address.lower()) else 0
    if polymarket_signature_type < 0:
        raise ValueError(f"POLYMARKET_SIGNATURE_TYPE must be >= 0, got {polymarket_signature_type}")

    polymarket_chain_id = _int_env("POLYMARKET_CHAIN_ID", 137)
    if polymarket_chain_id <= 0:
        raise ValueError(f"POLYMARKET_CHAIN_ID must be > 0, got {polymarket_chain_id}")

    return CycleRunnerConfig(
        storage_dir=storage_dir,
        artifacts_dir=artifacts_dir,
        market_limit=_int_env("AI_SCREENER_MARKET_LIMIT", 50),
        cycle_id=cycle_id,
        enable_live=_parse_bool(os.getenv("AI_SCREENER_LIVE_ENABLED"), False),
        kill_switch=_parse_bool(os.getenv("AI_SCREENER_KILL_SWITCH"), True),
        max_order_notional=_float_env("AI_SCREENER_MAX_ORDER_NOTIONAL", 2.0),
        allowed_markets=_parse_markets(os.getenv("AI_SCREENER_ALLOWED_MARKETS")),
        auto_allowlist_size=_int_env("AI_SCREENER_AUTO_ALLOWLIST_SIZE", 0),
        auto_allowlist_window_cycles=_int_env("AI_SCREENER_AUTO_ALLOWLIST_WINDOW_CYCLES", 24),
        auto_allowlist_min_block_count=_int_env("AI_SCREENER_AUTO_ALLOWLIST_MIN_BLOCK_COUNT", 2),
        auto_allowlist_tie_extension_limit=_int_env("AI_SCREENER_AUTO_ALLOWLIST_TIE_EXTENSION_LIMIT", 2),
        auto_allowlist_near_cutoff_delta=_int_env("AI_SCREENER_AUTO_ALLOWLIST_NEAR_CUTOFF_DELTA", 0),
        auto_allowlist_near_cutoff_limit=_int_env("AI_SCREENER_AUTO_ALLOWLIST_NEAR_CUTOFF_LIMIT", 0),
        auto_allowlist_family_priority=_parse_family_priority(os.getenv("AI_SCREENER_AUTO_ALLOWLIST_FAMILY_PRIORITY")),
        dynamic_allowlist_size=_int_env("AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE", 0),
        dynamic_allowlist_min_score=_float_env("AI_SCREENER_DYNAMIC_ALLOWLIST_MIN_SCORE", 0.55),
        feedback_min_samples=_int_env("AI_SCREENER_FEEDBACK_MIN_SAMPLES", 3),
        feedback_fee_bps=_float_env("AI_SCREENER_FEEDBACK_FEE_BPS", 4.0),
        allocation_bankroll=_float_env("AI_SCREENER_ALLOCATION_BANKROLL", 10.0),
        allocation_max_notional_per_market=_float_env("AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_MARKET", 2.0),
        allocation_max_notional_per_family=_float_env("AI_SCREENER_ALLOCATION_MAX_NOTIONAL_PER_FAMILY", 4.0),
        allocation_correlation_penalty=_float_env("AI_SCREENER_ALLOCATION_CORRELATION_PENALTY", 0.8),
        allocation_confidence_aware=_parse_bool(os.getenv("AI_SCREENER_ALLOCATION_CONFIDENCE_AWARE"), True),
        auto_calibration_every_n_cycles=_int_env("AI_SCREENER_AUTO_CALIBRATION_EVERY_N_CYCLES", 0),
        auto_calibration_window_cycles=_int_env("AI_SCREENER_AUTO_CALIBRATION_WINDOW_CYCLES", 30),
        calibration_target_promote_rate=_float_env("AI_SCREENER_CALIBRATION_TARGET_PROMOTE_RATE", 0.08),
        calibration_tolerance=_float_env("AI_SCREENER_CALIBRATION_TOLERANCE", 0.02),
        calibration_threshold_step=_float_env("AI_SCREENER_CALIBRATION_THRESHOLD_STEP", 0.02),
        calibration_min_samples=_int_env("AI_SCREENER_CALIBRATION_MIN_SAMPLES", 50),
        promote_threshold=_float_env("AI_SCREENER_PROMOTE_THRESHOLD", 0.8),
        monitor_threshold=_float_env("AI_SCREENER_MONITOR_THRESHOLD", 0.5),
        max_daily_drawdown_bps=_float_env("AI_SCREENER_MAX_DAILY_DRAWDOWN_BPS", 200.0),
        execution_mode=str(os.getenv("AI_SCREENER_EXECUTION_MODE", "paper") or "paper").strip(),
        executor_dry_run=_parse_bool(os.getenv("AI_SCREENER_EXECUTOR_DRY_RUN"), True),
        executor_error_burst_limit=_int_env("AI_SCREENER_EXECUTOR_ERROR_BURST_LIMIT", 3),
        executor_error_cooldown_seconds=_float_env("AI_SCREENER_EXECUTOR_ERROR_COOLDOWN_SECONDS", 60.0),
        executor_force_block=_parse_bool(os.getenv("AI_SCREENER_EXECUTOR_FORCE_BLOCK"), False),
        executor_manual_reset=_parse_bool(os.getenv("AI_SCREENER_EXECUTOR_MANUAL_RESET"), False),
        executor_max_live_submits_per_cycle=_strict_positive_int_env("AI_SCREENER_EXECUTOR_MAX_LIVE_SUBMITS_PER_CYCLE", 3),
        executor_max_live_notional_per_cycle=_strict_positive_float_env("AI_SCREENER_EXECUTOR_MAX_LIVE_NOTIONAL_PER_CYCLE", 5.0),
        submit_max_attempts=_int_env("AI_SCREENER_SUBMIT_MAX_ATTEMPTS", 3),
        reconcile_max_attempts=_int_env("AI_SCREENER_RECONCILE_MAX_ATTEMPTS", 3),
        submit_backoff_seconds=_float_env("AI_SCREENER_SUBMIT_BACKOFF_SECONDS", 0.1),
        reconcile_backoff_seconds=_float_env("AI_SCREENER_RECONCILE_BACKOFF_SECONDS", 0.1),
        execution_min_adjusted_score=_float_env("AI_SCREENER_EXECUTION_MIN_ADJUSTED_SCORE", 0.82),
        polymarket_api_key=str(os.getenv("POLYMARKET_API_KEY", "") or ""),
        polymarket_private_key=str(os.getenv("POLYMARKET_PRIVATE_KEY", "") or ""),
        polymarket_passphrase=str(os.getenv("POLYMARKET_PASSPHRASE", "") or ""),
        polymarket_address=signer_address,
        polymarket_funder_address=funder_address,
        polymarket_l1_private_key=str((os.getenv("POLYMARKET_L1_PRIVATE_KEY") or os.getenv("POLYMARKET_TRADER_PRIVATE_KEY") or "").strip()),
        polymarket_chain_id=polymarket_chain_id,
        polymarket_signature_type=polymarket_signature_type,
    )


def _safe_float(raw: Any, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return value


def _clamp_unit(raw: Any, default: float) -> float:
    return max(0.0, min(1.0, _safe_float(raw, default)))


def _positive_or_default(raw: Any, default: float) -> float:
    value = _safe_float(raw, default)
    if value <= 0.0:
        return default
    return value


def _open_unit_interval_or_default(raw: Any, default: float) -> float:
    value = _safe_float(raw, default)
    if 0.0 < value <= 1.0:
        return value
    return default


@dataclass(slots=True, frozen=True)
class ManagedInventoryPosition:
    market_id: str
    token_id: str
    quantity: float
    avg_cost: float
    midpoint: float
    covered_sell_quantity: float = 0.0


def _normalize_position_quantity(raw: Any) -> float:
    text = str(raw).strip()
    value = max(0.0, _safe_float(raw, 0.0))
    if value <= 0.0:
        return 0.0
    if any(ch in text for ch in (".", "e", "E")):
        return value
    if value >= 100_000.0:
        return value / 1_000_000.0
    return value


def _normalize_live_order_status(raw_status: Any) -> str:
    status = str(raw_status or "").strip().upper()
    if status.startswith("ORDER_STATUS_"):
        status = status.removeprefix("ORDER_STATUS_")
    return status


def _build_live_account_client(config: CycleRunnerConfig) -> Any | None:
    if not (
        config.polymarket_api_key
        and config.polymarket_private_key
        and config.polymarket_passphrase
        and config.polymarket_l1_private_key
    ):
        return None
    try:
        from py_clob_client.client import ClobClient
        from py_clob_client.clob_types import ApiCreds
    except Exception:
        return None
    funder = config.polymarket_funder_address or config.polymarket_address
    return ClobClient(
        host="https://clob.polymarket.com",
        chain_id=max(1, int(config.polymarket_chain_id)),
        key=config.polymarket_l1_private_key,
        creds=ApiCreds(
            api_key=config.polymarket_api_key,
            api_secret=config.polymarket_private_key,
            api_passphrase=config.polymarket_passphrase,
        ),
        signature_type=max(0, int(config.polymarket_signature_type)),
        funder=funder,
    )


def _load_managed_inventory_positions(
    config: CycleRunnerConfig,
    storage: JsonlStorage,
) -> tuple[ManagedInventoryPosition, ...]:
    client = _build_live_account_client(config)
    if client is None or not config.polymarket_api_key:
        return ()
    try:
        orders = client.get_orders()
        trades = client.get_trades()
    except Exception:
        return ()

    token_to_market: dict[str, str] = {}
    for entry in storage.list_decision_journal():
        token_id = _normalize_token_id(getattr(entry, "token_id", ""))
        market_id = str(getattr(entry, "market_id", "")).strip()
        if token_id and market_id:
            token_to_market[token_id] = market_id

    lots: dict[str, list[list[float]]] = defaultdict(list)
    for trade in sorted(trades, key=lambda row: int(row.get("match_time") or 0)):
        owned_fills: list[tuple[str, str, float, float]] = []
        for maker_order in trade.get("maker_orders") or []:
            if str(maker_order.get("owner", "")).strip() != config.polymarket_api_key:
                continue
            owned_fills.append((
                _normalize_token_id(maker_order.get("asset_id", "")),
                str(maker_order.get("side", "")).strip().lower(),
                _normalize_position_quantity(maker_order.get("matched_amount")),
                _safe_float(maker_order.get("price"), 0.0),
            ))
        if not owned_fills and str(trade.get("owner", "")).strip() == config.polymarket_api_key:
            owned_fills.append((
                _normalize_token_id(trade.get("asset_id", "")),
                str(trade.get("side", "")).strip().lower(),
                _normalize_position_quantity(trade.get("size")),
                _safe_float(trade.get("price"), 0.0),
            ))
        for token_id, side, quantity, price in owned_fills:
            if not token_id or quantity <= 0.0 or not (0.0 < price < 1.0):
                continue
            if side == "buy":
                lots[token_id].append([quantity, price])
                continue
            if side != "sell":
                continue
            remaining = quantity
            while remaining > 1e-12 and lots[token_id]:
                head = lots[token_id][0]
                take = min(remaining, head[0])
                head[0] -= take
                remaining -= take
                if head[0] <= 1e-12:
                    lots[token_id].pop(0)

    covered_sell_quantity: dict[str, float] = defaultdict(float)
    for order in orders:
        if _normalize_live_order_status(order.get("status", "")) != "LIVE":
            continue
        if str(order.get("side", "")).strip().upper() != "SELL":
            continue
        token_id = _normalize_token_id(order.get("asset_id", ""))
        if not token_id:
            continue
        original_size = _normalize_position_quantity(order.get("original_size"))
        size_matched = _normalize_position_quantity(order.get("size_matched"))
        remaining_size = max(0.0, original_size - size_matched)
        if remaining_size > 0.0:
            covered_sell_quantity[token_id] += remaining_size

    positions: list[ManagedInventoryPosition] = []
    for token_id, token_lots in lots.items():
        quantity = sum(lot[0] for lot in token_lots)
        if quantity <= 1e-12:
            continue
        cost_basis = sum(lot[0] * lot[1] for lot in token_lots)
        avg_cost = cost_basis / quantity if quantity > 0 else 0.0
        market_id = token_to_market.get(token_id, "")
        try:
            midpoint_raw = client.get_midpoint(token_id)
        except Exception:
            midpoint = 0.0
        else:
            midpoint = _open_unit_interval_or_default(
                midpoint_raw.get("mid") if isinstance(midpoint_raw, dict) else midpoint_raw,
                0.0,
            )
        positions.append(
            ManagedInventoryPosition(
                market_id=market_id,
                token_id=token_id,
                quantity=quantity,
                avg_cost=avg_cost,
                midpoint=midpoint,
                covered_sell_quantity=min(quantity, covered_sell_quantity.get(token_id, 0.0)),
            )
        )
    positions.sort(key=lambda row: (-(row.quantity * row.avg_cost), row.market_id, row.token_id))
    return tuple(positions)


def _build_managed_exit_requests(
    positions: tuple[ManagedInventoryPosition, ...],
    *,
    cycle_id: int,
    max_order_notional: float,
) -> tuple[ExecutionRequest, ...]:
    requests: list[ExecutionRequest] = []
    per_order_notional = max(0.0, _safe_float(max_order_notional, 0.0))
    if per_order_notional <= 0.0:
        return ()
    for idx, position in enumerate(positions):
        uncovered_quantity = max(0.0, position.quantity - position.covered_sell_quantity)
        if uncovered_quantity <= 1e-12:
            continue
        if not position.market_id or not position.token_id:
            continue
        if not (0.0 < position.avg_cost < 1.0):
            continue
        request_notional = min(per_order_notional, uncovered_quantity * position.avg_cost)
        if request_notional <= 0.0:
            continue
        requests.append(
            ExecutionRequest(
                market_id=position.market_id,
                token_id=position.token_id,
                side="sell",
                notional=request_notional,
                client_order_id=f"{cycle_id}:managed-exit:{position.token_id}:{idx}",
                limit_price=position.avg_cost,
            )
        )
    return tuple(requests)


def _next_auto_calibration_cycle_id(entries: list[Any], artifacts_dir: Path) -> int:
    index_cycles = {
        cycle_id
        for row in entries
        if 0
        < (cycle_id := int(getattr(row, "cycle_id", 0)))
        < _AUTO_CALIBRATION_TIMESTAMP_FLOOR
    }
    for artifact in artifacts_dir.glob("cycle-*.json"):
        stem = artifact.stem
        if not stem.startswith("cycle-"):
            continue
        cycle_raw = stem.removeprefix("cycle-")
        if not cycle_raw.isdigit():
            continue
        cycle_id = int(cycle_raw)
        if 0 < cycle_id < _AUTO_CALIBRATION_TIMESTAMP_FLOOR:
            index_cycles.add(cycle_id)
    if not index_cycles:
        return 1
    return max(index_cycles) + 1


def _resolve_cycle_id(config: CycleRunnerConfig, storage: JsonlStorage) -> int:
    if config.cycle_id is not None:
        return config.cycle_id
    auto_calibration_every_n_cycles = max(0, int(_safe_float(config.auto_calibration_every_n_cycles, 0.0)))
    if auto_calibration_every_n_cycles > 0:
        return _next_auto_calibration_cycle_id(storage.list_decision_journal(), config.artifacts_dir)
    return int(dt.datetime.now(tz=dt.timezone.utc).timestamp())


def _build_calibration_config(config: CycleRunnerConfig) -> CalibrationConfig | None:
    if config.auto_calibration_every_n_cycles <= 0:
        return None
    return CalibrationConfig(
        target_promote_rate=_clamp_unit(config.calibration_target_promote_rate, 0.08),
        tolerance=_clamp_unit(config.calibration_tolerance, 0.02),
        threshold_step=_open_unit_interval_or_default(config.calibration_threshold_step, 0.02),
        min_samples=max(1, int(_safe_float(config.calibration_min_samples, 50.0))),
    )


def _build_allocation_config(config: CycleRunnerConfig) -> AllocationConfig:
    return AllocationConfig(
        max_notional_per_market=_positive_or_default(config.allocation_max_notional_per_market, 2.0),
        max_notional_per_family=_positive_or_default(config.allocation_max_notional_per_family, 4.0),
        correlation_penalty=_open_unit_interval_or_default(config.allocation_correlation_penalty, 0.8),
    )


def _normalize_runtime_spread_bps(raw_spread_bps: Any, reference_price: Any) -> float:
    spread_bps = max(0.0, _safe_float(raw_spread_bps, 0.0))
    if spread_bps == 0.0:
        return 0.0

    ref = _safe_float(reference_price, 0.0)
    if ref <= 0.0:
        return spread_bps
    if ref >= _RUNTIME_SPREAD_REFERENCE_CUTOFF:
        return spread_bps

    absolute_spread = spread_bps * ref / 10_000.0
    normalized = absolute_spread / _RUNTIME_SPREAD_REFERENCE_FLOOR * 10_000.0
    return max(0.0, normalized)


def _build_hypotheses(
    scan_rows: list[dict[str, Any]],
    feedback_summary: FeedbackSummary | None = None,
) -> tuple[Hypothesis, ...]:
    seed: list[Hypothesis] = []
    summary = feedback_summary or FeedbackSummary(family={}, market={})
    decision_ts = dt.datetime.now(tz=dt.timezone.utc).timestamp()
    for idx, row in enumerate(scan_rows):
        market_id = str(row.get("market_id", "")).strip()
        token_id = _normalize_token_id(row.get("token_id", ""))
        family = str(row.get("family", "unknown")).strip() or "unknown"
        hypothesis_id = str(row.get("id", "")).strip() or f"detected-{idx}"
        prior_confidence = _FAMILY_CONFIDENCE.get(family, 0.7)
        signal_strength = _safe_float(row.get("signal_strength", prior_confidence), prior_confidence)
        confidence = score_hypothesis(
            prior_confidence=prior_confidence,
            signal_strength=signal_strength,
            family=family,
            market_id=market_id,
            summary=summary,
        )
        reference_price = _safe_float(row.get("reference_price", 0.0), 0.0)
        liquidity_score = _safe_float(row.get("liquidity_score", 0.0), 0.0)
        volume = _safe_float(row.get("volume", 0.0), 0.0)
        trade_side = str(row.get("trade_side", "")).strip().lower()
        order_notional = _positive_or_default(row.get("order_notional", 1.0), 1.0)
        monitor_only = _safe_bool(row.get("monitor_only", False), default=False)
        semantic_risk_score = _safe_float(row.get("semantic_risk_score", 0.0), 0.0)
        semantic_risk_level = str(row.get("semantic_risk_level", "low") or "low").strip().lower() or "low"
        semantic_risk_flags = _string_list(row.get("semantic_risk_flags", ()))
        semantic_risk_blocked = _safe_bool(row.get("semantic_risk_blocked", False), default=False)
        claim_cluster_id = str(row.get("claim_cluster_id", "") or "").strip()
        claim_graph_peer_count = max(0, int(_safe_float(row.get("claim_graph_peer_count", 0.0), 0.0)))
        claim_graph_peer_market_ids = _string_list(row.get("claim_graph_peer_market_ids", ()))
        claim_graph_flags = _string_list(row.get("claim_graph_flags", ()))
        claim_relation_peer_market_ids = _string_list(row.get("claim_relation_peer_market_ids", ()))
        claim_relation_count = max(
            len(claim_relation_peer_market_ids),
            max(0, int(_safe_float(row.get("claim_relation_count", 0.0), 0.0))),
        )
        claim_relation_types = _string_list(row.get("claim_relation_types", ()))
        structural_gap_bps = max(0.0, _safe_float(row.get("structural_gap_bps", 0.0), 0.0))
        structural_gap_peer_market_ids = _string_list(row.get("structural_gap_peer_market_ids", ()))
        structural_opportunity_score = max(0.0, min(1.0, _safe_float(row.get("structural_opportunity_score", 0.0), 0.0)))
        structural_opportunity_rank = max(0, int(_safe_float(row.get("structural_opportunity_rank", 0.0), 0.0)))
        structural_dislocation_case = str(row.get("structural_dislocation_case", "") or "").strip()
        structural_dislocation_summary = str(row.get("structural_dislocation_summary", "") or "").strip()
        structural_trade_template = str(row.get("structural_trade_template", "") or "").strip()
        structural_anchor_market_ids = _string_list(row.get("structural_anchor_market_ids", ()))
        structural_net_edge_bps = max(0.0, _safe_float(row.get("structural_net_edge_bps", 0.0), 0.0))
        if semantic_risk_blocked:
            confidence = 0.0
        elif semantic_risk_score > 0.0:
            confidence = max(0.0, confidence * (1.0 - min(0.35, semantic_risk_score * 0.35)))
        if monitor_only:
            confidence = min(confidence, _MONITOR_ONLY_CONFIDENCE_CAP)
        rationale = f"scanner family={family}"
        if semantic_risk_level != "low" or semantic_risk_flags:
            rationale = f"{rationale}; semantic_risk={semantic_risk_level}"
        if claim_graph_peer_count > 0:
            rationale = f"{rationale}; claim_cluster_peers={claim_graph_peer_count}"
        if claim_relation_count > 0 and claim_relation_types:
            rationale = f"{rationale}; structural_relations={','.join(claim_relation_types)}"
        if structural_gap_bps > 0.0:
            rationale = f"{rationale}; structural_gap_bps={structural_gap_bps:g}"
        if structural_opportunity_score > 0.0:
            rationale = f"{rationale}; structural_opportunity_score={structural_opportunity_score:g}"
        if structural_opportunity_rank > 0:
            rationale = f"{rationale}; structural_opportunity_rank={structural_opportunity_rank}"
        if structural_dislocation_case:
            rationale = f"{rationale}; structural_dislocation_case={structural_dislocation_case}"
        if structural_net_edge_bps > 0.0:
            rationale = f"{rationale}; structural_net_edge_bps={structural_net_edge_bps:g}"
        if monitor_only:
            rationale = f"{rationale}; monitor_only=true"
        seed.append(
            Hypothesis(
                hypothesis_id=hypothesis_id,
                title=f"{family} on {market_id or 'unknown-market'}",
                rationale=rationale,
                confidence=confidence,
                metadata={
                    "market_id": market_id,
                    "token_id": token_id,
                    "market_slug": str(row.get("slug", "") or "").strip(),
                    "question": str(row.get("question", "") or "").strip(),
                    "rules_text": str(row.get("rules_text", "") or "").strip(),
                    "resolution_source": str(row.get("resolution_source", "") or "").strip(),
                    "end_date": str(row.get("end_date", "") or "").strip(),
                    "event_id": str(row.get("event_id", "") or "").strip(),
                    "event_slug": str(row.get("event_slug", "") or "").strip(),
                    "event_title": str(row.get("event_title", "") or "").strip(),
                    "neg_risk": _bool_string(row.get("neg_risk", False)),
                    "neg_risk_augmented": _bool_string(row.get("neg_risk_augmented", False)),
                    "semantic_risk_score": f"{semantic_risk_score:g}",
                    "semantic_risk_level": semantic_risk_level,
                    "semantic_risk_flags": ",".join(semantic_risk_flags),
                    "semantic_risk_blocked": _bool_string(semantic_risk_blocked),
                    "claim_cluster_id": claim_cluster_id,
                    "claim_graph_peer_count": str(claim_graph_peer_count),
                    "claim_graph_peer_market_ids": ",".join(claim_graph_peer_market_ids),
                    "claim_graph_flags": ",".join(claim_graph_flags),
                    "claim_relation_count": str(claim_relation_count),
                    "claim_relation_peer_market_ids": ",".join(claim_relation_peer_market_ids),
                    "claim_relation_types": ",".join(claim_relation_types),
                    "structural_gap_bps": f"{structural_gap_bps:g}",
                    "structural_gap_peer_market_ids": ",".join(structural_gap_peer_market_ids),
                    "structural_opportunity_score": f"{structural_opportunity_score:g}",
                    "structural_opportunity_rank": str(structural_opportunity_rank),
                    "structural_dislocation_case": structural_dislocation_case,
                    "structural_dislocation_summary": structural_dislocation_summary,
                    "structural_trade_template": structural_trade_template,
                    "structural_anchor_market_ids": ",".join(structural_anchor_market_ids),
                    "structural_net_edge_bps": f"{structural_net_edge_bps:g}",
                    "monitor_only": _bool_string(monitor_only),
                    "family": family,
                    "trade_side": trade_side,
                    "reference_price": str(row.get("reference_price", reference_price)),
                    "spread_bps": str(row.get("spread_bps", 18.0)),
                    "signal_strength": str(row.get("signal_strength", signal_strength)),
                    "liquidity_score": str(row.get("liquidity_score", liquidity_score)),
                    "volume": str(row.get("volume", volume)),
                    "order_notional": f"{order_notional:g}",
                    "decision_ts": str(decision_ts),
                },
            )
        )
    return tuple(seed)


def _resolve_allowed_markets(
    config: CycleRunnerConfig,
    summary: FeedbackSummary,
    *,
    base_allowed_markets: tuple[str, ...] | None = None,
) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    dynamic_markets: tuple[str, ...] = ()
    resolved_base_allowlist = config.allowed_markets if base_allowed_markets is None else base_allowed_markets
    effective_markets = resolved_base_allowlist
    dynamic_fail_closed = False
    if config.dynamic_allowlist_size > 0:
        dynamic_markets = select_dynamic_allowlist(
            summary,
            limit=config.dynamic_allowlist_size,
            min_score=config.dynamic_allowlist_min_score,
            min_samples=config.feedback_min_samples,
        )
        if resolved_base_allowlist:
            allowlist_filter = set(resolved_base_allowlist)
            filtered = tuple(market_id for market_id in dynamic_markets if market_id in allowlist_filter)
            if filtered:
                effective_markets = filtered
            else:
                effective_markets = ()
                dynamic_fail_closed = True
        elif dynamic_markets:
            effective_markets = dynamic_markets
        else:
            dynamic_fail_closed = True
    return effective_markets, dynamic_markets, dynamic_fail_closed


def _build_allocation_metrics(
    record,
    summary: FeedbackSummary,
    *,
    min_adjusted_score: float = 0.0,
) -> list[HypothesisMetric]:
    traces_by_id = {trace.hypothesis_id: trace for trace in record.decision_traces}
    metrics: list[HypothesisMetric] = []
    for hypothesis in record.promoted:
        trace = traces_by_id.get(hypothesis.hypothesis_id)
        if trace is None or not trace.live_allowed:
            continue
        if trace.adjusted_validation_score < min_adjusted_score:
            continue
        metadata = dict(hypothesis.metadata)
        family = str(metadata.get("family", "")).strip()
        market_id = str(metadata.get("market_id", hypothesis.hypothesis_id)).strip()
        family_stats = summary.family.get(family)
        market_stats = summary.market.get(market_id)
        family_score = family_stats.score if family_stats is not None else 0.5
        market_score = market_stats.score if market_stats is not None else 0.5
        family_samples = family_stats.samples if family_stats is not None else 0
        market_samples = market_stats.samples if market_stats is not None else 0
        mean_edge_bps = max(
            market_stats.mean_markout_bps if market_stats is not None else 0.0,
            family_stats.mean_markout_bps if family_stats is not None else 0.0,
            trace.adjusted_validation_score * 10.0,
        )
        evidence_samples = max(family_samples, market_samples)
        uncertainty = 0.65 if evidence_samples == 0 else max(0.1, 1.0 - min(0.9, evidence_samples / 8.0))
        metrics.append(
            HypothesisMetric(
                hypothesis_id=hypothesis.hypothesis_id,
                robustness=(family_score + market_score) / 2.0,
                score=trace.adjusted_validation_score,
                decision=trace.governance_decision,
                edge=mean_edge_bps / 100.0,
                reason="feedback_adjusted_runtime_allocation",
                uncertainty=uncertainty,
                max_drawdown=0.0,
                market_id=market_id,
                family=family,
            )
        )
    return metrics


def _collect_runtime_market_stats(
    hypotheses: tuple[Hypothesis, ...],
    summary: FeedbackSummary,
) -> list[FeedbackStats]:
    seen_market_ids: set[str] = set()
    market_stats: list[FeedbackStats] = []
    for hypothesis in hypotheses:
        market_id = str(hypothesis.metadata.get("market_id", "")).strip()
        if not market_id or market_id in seen_market_ids:
            continue
        seen_market_ids.add(market_id)
        stats = summary.market.get(market_id)
        if stats is not None:
            market_stats.append(stats)
    return market_stats


def _select_runtime_edge_observations(
    hypotheses: tuple[Hypothesis, ...],
    summary: FeedbackSummary,
    *,
    min_feedback_samples: int,
    min_market_score: float,
) -> list[float]:
    min_samples = max(1, int(_safe_float(min_feedback_samples, 1.0)))
    score_floor = _clamp_unit(min_market_score, _RUNTIME_FEEDBACK_MIN_SCORE)
    unique_market_stats = _collect_runtime_market_stats(hypotheses, summary)
    if not unique_market_stats:
        return []

    qualified = [stats for stats in unique_market_stats if stats.samples >= min_samples and stats.score >= score_floor]
    if not qualified:
        qualified = [stats for stats in unique_market_stats if stats.samples >= min_samples]
    if not qualified:
        qualified = unique_market_stats

    return [_safe_float(stats.mean_markout_bps, 0.0) for stats in qualified]


def _runtime_actionable_hypotheses(hypotheses: tuple[Hypothesis, ...]) -> tuple[Hypothesis, ...]:
    return tuple(
        hypothesis
        for hypothesis in hypotheses
        if not _safe_bool(hypothesis.metadata.get("monitor_only", False), default=False)
    )



def _build_runtime_regime_metrics(
    hypotheses: tuple[Hypothesis, ...],
    summary: FeedbackSummary,
    *,
    min_feedback_samples: int = 1,
    min_market_score: float = _RUNTIME_FEEDBACK_MIN_SCORE,
) -> dict[str, float]:
    actionable_hypotheses = _runtime_actionable_hypotheses(hypotheses)
    if not actionable_hypotheses:
        return {"volatility": 0.3, "spread_bps": 30.0, "depth_score": 0.7, "fill_rate": 0.75, "edge_decay_bps": 15.0}
    spreads = []
    liquidities = []
    strengths = []
    market_observed = 0
    for hypothesis in actionable_hypotheses:
        metadata = dict(hypothesis.metadata)
        spreads.append(
            _normalize_runtime_spread_bps(
                raw_spread_bps=metadata.get("spread_bps", 18.0),
                reference_price=metadata.get("reference_price", 0.0),
            )
        )
        liquidities.append(_safe_float(metadata.get("liquidity_score", 0.7), 0.7))
        strengths.append(_safe_float(metadata.get("signal_strength", hypothesis.confidence), hypothesis.confidence))
        if str(metadata.get("market_id", "")).strip():
            market_observed += 1

    edge_observations = _select_runtime_edge_observations(
        actionable_hypotheses,
        summary,
        min_feedback_samples=min_feedback_samples,
        min_market_score=min_market_score,
    )
    median_edge_bps = statistics.median(edge_observations) if edge_observations else 0.0
    avg_strength = sum(strengths) / len(strengths)
    regime_spread = statistics.median(spreads) if spreads else 18.0
    fill_rate = market_observed / len(actionable_hypotheses)
    return {
        "volatility": min(1.0, max(0.0, avg_strength * 0.35 + regime_spread / 300.0)),
        "spread_bps": regime_spread,
        "depth_score": min(1.0, max(0.0, sum(liquidities) / len(liquidities))),
        "fill_rate": fill_rate,
        "edge_decay_bps": max(0.0, 20.0 - max(0.0, median_edge_bps)),
    }


def _build_runtime_drift_metrics(
    hypotheses: tuple[Hypothesis, ...],
    summary: FeedbackSummary,
    *,
    min_feedback_samples: int = 1,
    min_market_score: float = _RUNTIME_FEEDBACK_MIN_SCORE,
) -> dict[str, float]:
    actionable_hypotheses = _runtime_actionable_hypotheses(hypotheses)
    regime = _build_runtime_regime_metrics(
        actionable_hypotheses,
        summary,
        min_feedback_samples=min_feedback_samples,
        min_market_score=min_market_score,
    )
    edge_observations = _select_runtime_edge_observations(
        actionable_hypotheses,
        summary,
        min_feedback_samples=min_feedback_samples,
        min_market_score=min_market_score,
    )
    raw_realized_edge_bps = _safe_float(statistics.median(edge_observations), 20.0) if edge_observations else 20.0
    realized_edge_bps = max(0.0, min(20.0, raw_realized_edge_bps))
    return {
        "baseline_edge_bps": 20.0,
        "realized_edge_bps": realized_edge_bps,
        "baseline_fill_rate": 0.8,
        "realized_fill_rate": regime["fill_rate"],
        "baseline_volatility": 0.3,
        "realized_volatility": regime["volatility"],
    }


def run_single_cycle(config: CycleRunnerConfig) -> dict[str, Any]:
    config.storage_dir.mkdir(parents=True, exist_ok=True)
    config.artifacts_dir.mkdir(parents=True, exist_ok=True)

    storage = JsonlStorage(root_dir=config.storage_dir)
    scanner = InefficiencyScanner(ingestor=PolymarketIngestor(client=PolymarketClient()))
    scanned_raw = scanner.scan(limit=config.market_limit)
    default_hypothesis_notional = _positive_or_default(config.max_order_notional, 1.0)
    scanned: list[dict[str, Any]] = []
    for row in scanned_raw:
        if not isinstance(row, dict):
            continue
        normalized_row = dict(row)
        raw_order_notional = normalized_row.get("order_notional", default_hypothesis_notional)
        normalized_order_notional = _positive_or_default(raw_order_notional, default_hypothesis_notional)
        normalized_row["order_notional"] = min(normalized_order_notional, default_hypothesis_notional)
        scanned.append(normalized_row)
    historical_entries = storage.list_decision_journal()
    feedback_summary = summarize_feedback(
        historical_entries,
        scanned,
        min_samples=config.feedback_min_samples,
        fee_bps=config.feedback_fee_bps,
    )
    hypotheses = _build_hypotheses(scanned, feedback_summary)
    runtime_regime_metrics = _build_runtime_regime_metrics(
        hypotheses,
        feedback_summary,
        min_feedback_samples=config.feedback_min_samples,
        min_market_score=_RUNTIME_FEEDBACK_MIN_SCORE,
    )
    runtime_drift_metrics = _build_runtime_drift_metrics(
        hypotheses,
        feedback_summary,
        min_feedback_samples=config.feedback_min_samples,
        min_market_score=_RUNTIME_FEEDBACK_MIN_SCORE,
    )

    promote_threshold = max(0.0, min(1.0, config.promote_threshold))
    monitor_threshold = max(0.0, min(1.0, config.monitor_threshold))
    if monitor_threshold > promote_threshold:
        monitor_threshold = promote_threshold
    governance_policy = GovernancePolicy(max_daily_drawdown_bps=config.max_daily_drawdown_bps)
    current_promoted_markets = _predict_current_promoted_markets(
        hypotheses,
        promote_threshold=promote_threshold,
        governance_policy=governance_policy,
        regime_metrics=runtime_regime_metrics,
        drift_metrics=runtime_drift_metrics,
    )
    auto_allowlist_candidate_ranking = _rank_auto_allowlist_candidates(
        historical_entries,
        min_block_count=config.auto_allowlist_min_block_count,
        window_cycles=config.auto_allowlist_window_cycles,
        preferred_families=config.auto_allowlist_family_priority,
        excluded_markets=config.allowed_markets,
    )
    auto_allowlist_markets = _select_auto_allowlist_markets(
        historical_entries,
        limit=config.auto_allowlist_size,
        min_block_count=config.auto_allowlist_min_block_count,
        window_cycles=config.auto_allowlist_window_cycles,
        tie_extension_limit=config.auto_allowlist_tie_extension_limit,
        near_cutoff_delta=config.auto_allowlist_near_cutoff_delta,
        near_cutoff_limit=config.auto_allowlist_near_cutoff_limit,
        preferred_families=config.auto_allowlist_family_priority,
        excluded_markets=config.allowed_markets,
        current_promoted_markets=current_promoted_markets,
    )
    auto_allowlist_candidate_top_markets = [
        {
            "market_id": market_id,
            "cycle_hits": cycle_hits,
            "hypothesis_hits": hypothesis_hits,
        }
        for market_id, cycle_hits, _latest_cycle, hypothesis_hits, _preferred_cycle_hits, _preferred_hypothesis_hits in auto_allowlist_candidate_ranking[: len(auto_allowlist_markets)]
    ]
    auto_allowlist_market_set = set(auto_allowlist_markets)
    auto_allowlist_candidate_overlap_markets = [
        entry["market_id"]
        for entry in auto_allowlist_candidate_top_markets
        if entry["market_id"] in auto_allowlist_market_set
    ]
    base_allowed_markets = _merge_allowlists(config.allowed_markets, auto_allowlist_markets)
    auto_allowlist_fail_closed = (
        config.auto_allowlist_size > 0
        and config.dynamic_allowlist_size <= 0
        and not base_allowed_markets
    )
    effective_allowed_markets, dynamic_allowed_markets, dynamic_allowlist_fail_closed = _resolve_allowed_markets(
        config,
        feedback_summary,
        base_allowed_markets=base_allowed_markets,
    )
    live_safety_allowed_markets = effective_allowed_markets
    if config.enable_live and (dynamic_allowlist_fail_closed or auto_allowlist_fail_closed):
        live_safety_allowed_markets = ("__dynamic_allowlist_empty__",)
    cycle_id = _resolve_cycle_id(config, storage)

    calibration_config = _build_calibration_config(config)
    auto_calibration_every_n_cycles = max(0, int(_safe_float(config.auto_calibration_every_n_cycles, 0.0)))
    auto_calibration_window_cycles = max(1, int(_safe_float(config.auto_calibration_window_cycles, 30.0)))

    coordinator = Coordinator(
        discovery_agent=DiscoveryAgent(seed_hypotheses=hypotheses),
        validation_agent=ValidationAgent(
            policy=ValidationPolicy(
                promote_threshold=promote_threshold,
                monitor_threshold=monitor_threshold,
            )
        ),
        governance_policy=governance_policy,
        live_safety_config=LiveSafetyConfig(
            enabled=config.enable_live,
            kill_switch=config.kill_switch,
            allowed_markets=live_safety_allowed_markets,
            max_order_notional=config.max_order_notional,
        ),
        storage=storage,
        auto_calibration_config=calibration_config,
        auto_calibration_every_n_cycles=auto_calibration_every_n_cycles,
        auto_calibration_window_cycles=auto_calibration_window_cycles,
    )

    record = coordinator.run_cycle(cycle_id=cycle_id, regime_metrics=runtime_regime_metrics, drift_metrics=runtime_drift_metrics)

    execution_config = PolymarketExecutionConfig(
        enabled=config.enable_live,
        mode=config.execution_mode if config.execution_mode in {"paper", "live_canary"} else "paper",
        dry_run=config.executor_dry_run,
        api_key=config.polymarket_api_key,
        private_key=config.polymarket_private_key,
        passphrase=config.polymarket_passphrase,
        address=config.polymarket_address,
        funder_address=config.polymarket_funder_address,
        l1_private_key=config.polymarket_l1_private_key,
        chain_id=max(1, int(config.polymarket_chain_id)),
        signature_type=max(0, int(config.polymarket_signature_type)),
        error_burst_limit=max(1, int(config.executor_error_burst_limit)),
        error_cooldown_seconds=max(0.0, float(config.executor_error_cooldown_seconds)),
        submit_max_attempts=max(1, int(config.submit_max_attempts)),
        reconcile_max_attempts=max(1, int(config.reconcile_max_attempts)),
        submit_backoff_seconds=max(0.0, float(config.submit_backoff_seconds)),
        reconcile_backoff_seconds=max(0.0, float(config.reconcile_backoff_seconds)),
    )
    execution_results: list[ExecutionResult] = []
    execution_result_sides: list[str] = []
    execution_result_families: list[str] = []

    def _record_execution_result(
        result: ExecutionResult,
        trade_side: str,
        family: str | None = None,
        *,
        is_managed_exit: bool = False,
    ) -> None:
        normalized_side = trade_side if trade_side in {"buy", "sell"} else "unknown"
        normalized_family = str(family or "").strip()
        if not normalized_family:
            normalized_family = "managed_exit" if is_managed_exit else "unknown"
        execution_results.append(result)
        execution_result_sides.append(normalized_side)
        execution_result_families.append(normalized_family)

    guard_path = config.storage_dir / "execution_guard.json"
    loaded_guard = load_guard_state(guard_path)
    guard_control = ExecutionGuardControl(
        force_block=config.executor_force_block,
        manual_reset=config.executor_manual_reset,
    )
    guard_state = apply_guard_control(loaded_guard, guard_control)

    live_allowed_ids = {trace.hypothesis_id for trace in record.decision_traces if trace.live_allowed}
    min_adjusted_score = max(0.0, min(1.0, _safe_float(config.execution_min_adjusted_score, 0.82)))
    executions_score_blocked = 0
    executions_allocation_blocked = 0
    allocation_bankroll = max(0.0, _safe_float(config.allocation_bankroll, 10.0))
    allocation_metrics = _build_allocation_metrics(
        record,
        feedback_summary,
        min_adjusted_score=min_adjusted_score,
    )
    allocation_map = allocate_notional_by_risk(
        metrics=allocation_metrics,
        bankroll=allocation_bankroll,
        config=_build_allocation_config(config),
        confidence_aware_bankroll=config.allocation_confidence_aware,
    )

    real_submit_mode = execution_config.enabled and execution_config.mode == "live_canary" and not execution_config.dry_run
    max_live_submits_per_cycle = max(0, int(_safe_float(config.executor_max_live_submits_per_cycle, 3.0)))
    max_live_notional_per_cycle = max(0.0, _safe_float(config.executor_max_live_notional_per_cycle, 5.0))
    live_submit_attempts_in_cycle = 0
    live_submit_notional_attempted = 0.0
    executions_side_blocked = 0
    executions_cycle_cap_blocked = 0
    managed_positions = _load_managed_inventory_positions(config, storage) if real_submit_mode else ()
    managed_positions_by_token = {position.token_id: position for position in managed_positions}
    managed_exit_requests = (
        _build_managed_exit_requests(
            managed_positions,
            cycle_id=record.cycle_id,
            max_order_notional=config.max_order_notional,
        )
        if real_submit_mode
        else ()
    )
    managed_exit_candidates = len(managed_exit_requests)
    managed_exit_submitted = 0
    managed_exit_blocked = 0
    reserved_sell_quantity_by_token: dict[str, float] = defaultdict(float)

    def _execute_request(
        request: ExecutionRequest,
        *,
        trade_side: str,
        family: str | None = None,
        is_managed_exit: bool = False,
    ) -> ExecutionResult:
        nonlocal live_submit_attempts_in_cycle
        nonlocal live_submit_notional_attempted
        nonlocal executions_cycle_cap_blocked
        nonlocal managed_exit_submitted
        nonlocal managed_exit_blocked

        runtime_live_decision = evaluate_live_order(
            request=LiveOrderRequest(market_id=request.market_id, side=request.side, notional=request.notional),
            config=LiveSafetyConfig(
                enabled=execution_config.enabled,
                kill_switch=config.kill_switch,
                allowed_markets=live_safety_allowed_markets,
                max_order_notional=config.max_order_notional,
            ),
        )
        if not runtime_live_decision.allowed:
            result = ExecutionResult(
                submitted=False,
                status="blocked",
                reasons=runtime_live_decision.reasons,
            )
            _record_execution_result(result, trade_side, family, is_managed_exit=is_managed_exit)
            if is_managed_exit:
                managed_exit_blocked += 1
            return result

        if real_submit_mode:
            if max_live_submits_per_cycle <= 0 or live_submit_attempts_in_cycle >= max_live_submits_per_cycle:
                executions_cycle_cap_blocked += 1
                result = ExecutionResult(
                    submitted=False,
                    status="blocked",
                    reasons=("cycle_submit_cap_reached",),
                )
                _record_execution_result(result, trade_side, family, is_managed_exit=is_managed_exit)
                if is_managed_exit:
                    managed_exit_blocked += 1
                return result
            if max_live_notional_per_cycle <= 0.0 or (
                live_submit_notional_attempted + request.notional > max_live_notional_per_cycle
            ):
                executions_cycle_cap_blocked += 1
                result = ExecutionResult(
                    submitted=False,
                    status="blocked",
                    reasons=("cycle_notional_cap_reached",),
                )
                _record_execution_result(result, trade_side, family, is_managed_exit=is_managed_exit)
                if is_managed_exit:
                    managed_exit_blocked += 1
                return result

        result = execute_live_order(
            request,
            config=execution_config,
            guard_state=guard_state,
            force_block=config.executor_force_block,
        )
        _record_execution_result(result, trade_side, family, is_managed_exit=is_managed_exit)

        if is_managed_exit:
            if result.submitted:
                managed_exit_submitted += 1
            elif result.status == "blocked":
                managed_exit_blocked += 1

        if result.submitted and request.side == "sell":
            reference_price = request.limit_price
            if reference_price is None:
                position = managed_positions_by_token.get(request.token_id)
                reference_price = position.midpoint if position is not None else 0.0
            if reference_price is not None and reference_price > 0.0:
                reserved_sell_quantity_by_token[request.token_id] += request.notional / reference_price

        if real_submit_mode and (result.submitted or result.status == "error"):
            live_submit_attempts_in_cycle += 1
            live_submit_notional_attempted += request.notional
        return result

    for request in managed_exit_requests:
        _execute_request(request, trade_side=request.side, family="managed_exit", is_managed_exit=True)

    for idx, hypothesis in enumerate(record.promoted):
        metadata = dict(hypothesis.metadata)
        market_id = str(metadata.get("market_id", hypothesis.hypothesis_id))
        family = str(metadata.get("family", "") or "").strip()
        trade_side = str(metadata.get("trade_side", "")).strip().lower()
        if trade_side not in {"buy", "sell"}:
            executions_side_blocked += 1
            _record_execution_result(
                ExecutionResult(
                    submitted=False,
                    status="blocked",
                    reasons=("trade_side_invalid",),
                ),
                trade_side,
                family,
            )
            continue

        if hypothesis.hypothesis_id not in live_allowed_ids:
            continue

        token_id = _normalize_token_id(metadata.get("token_id", ""))
        if execution_config.mode == "live_canary" and not token_id:
            _record_execution_result(
                ExecutionResult(
                    submitted=False,
                    status="blocked",
                    reasons=("token_id_missing",),
                ),
                trade_side,
                family,
            )
            continue
        trace = next(trace for trace in record.decision_traces if trace.hypothesis_id == hypothesis.hypothesis_id)

        if trace.adjusted_validation_score < min_adjusted_score:
            executions_score_blocked += 1
            continue

        if allocation_metrics and hypothesis.hypothesis_id not in allocation_map:
            executions_allocation_blocked += 1
            continue

        side = trade_side
        notional_raw = allocation_map.get(hypothesis.hypothesis_id, metadata.get("order_notional", config.max_order_notional))
        notional = _safe_float(notional_raw, 0.0)

        if real_submit_mode and side == "sell":
            position = managed_positions_by_token.get(token_id)
            if position is None:
                _record_execution_result(
                    ExecutionResult(
                        submitted=False,
                        status="blocked",
                        reasons=("conditional_token_balance_insufficient",),
                    ),
                    side,
                    family,
                )
                continue
            reserved_quantity = reserved_sell_quantity_by_token.get(token_id, 0.0)
            available_quantity = max(0.0, position.quantity - position.covered_sell_quantity - reserved_quantity)
            if available_quantity <= 1e-12:
                _record_execution_result(
                    ExecutionResult(
                        submitted=False,
                        status="blocked",
                        reasons=("conditional_token_balance_insufficient",),
                    ),
                    side,
                    family,
                )
                continue
            if position.midpoint <= 0.0 or position.midpoint + 1e-12 < position.avg_cost:
                _record_execution_result(
                    ExecutionResult(
                        submitted=False,
                        status="blocked",
                        reasons=("sell_below_cost_basis",),
                    ),
                    side,
                    family,
                )
                continue
            notional = min(notional, available_quantity * position.midpoint)

        request = ExecutionRequest(
            market_id=market_id,
            token_id=token_id,
            side=side,
            notional=notional,
            client_order_id=f"{record.cycle_id}:{hypothesis.hypothesis_id}:{idx}",
        )
        _execute_request(request, trade_side=side, family=family)

    save_guard_state(guard_path, guard_state)

    report = build_daily_operator_report(
        metrics=[],
        decision_journal_entries=storage.list_decision_journal(),
        current_cycles=(record.cycle_id,),
        previous_cycles=(),
    )

    live_allowed = sum(1 for row in record.live_decisions if row.allowed)
    live_blocked = sum(1 for row in record.live_decisions if not row.allowed)
    live_block_reasons = sorted(
        {
            reason
            for row in record.live_decisions
            if not row.allowed
            for reason in row.reasons
        }
    )
    live_block_reason_counts = {
        reason: sum(1 for row in record.live_decisions if (not row.allowed and reason in row.reasons))
        for reason in live_block_reasons
    }
    live_allow_family_counts: Counter[str] = Counter()
    live_block_family_counts: Counter[str] = Counter()
    allowlist_block_family_counts: Counter[str] = Counter()
    for hypothesis, live_decision in zip(record.promoted, record.live_decisions):
        family = str(hypothesis.metadata.get("family", "") or "").strip()
        if not family:
            continue
        if live_decision.allowed:
            live_allow_family_counts[family] += 1
        else:
            live_block_family_counts[family] += 1
            if "market_not_allowlisted" in live_decision.reasons:
                allowlist_block_family_counts[family] += 1

    allowlist_block_markets = sorted(
        {
            trace.market_id
            for trace in record.decision_traces
            if trace.market_id and (not trace.live_allowed) and "market_not_allowlisted" in trace.live_reasons
        }
    )
    allowlist_block_market_counts = {
        market_id: sum(
            1
            for trace in record.decision_traces
            if trace.market_id == market_id and (not trace.live_allowed) and "market_not_allowlisted" in trace.live_reasons
        )
        for market_id in allowlist_block_markets
    }
    allowlist_block_top_markets = [
        {"market_id": market_id, "count": count}
        for market_id, count in sorted(allowlist_block_market_counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    promoted_live_allow_rate = round(live_allowed / len(record.promoted), 6) if record.promoted else 0.0
    execution_rows = list(zip(execution_results, execution_result_sides, execution_result_families, strict=True))
    execution_reasons = sorted({reason for row, _, _ in execution_rows for reason in row.reasons})
    semantic_risk_flag_counts: Counter[str] = Counter()
    semantic_risk_blocked_candidates = 0
    claim_graph_flag_counts: Counter[str] = Counter()
    claim_graph_peer_candidates = 0
    claim_graph_cluster_ids: set[str] = set()
    claim_relation_type_counts: Counter[str] = Counter()
    claim_relation_candidates = 0
    structural_monitor_family_counts: Counter[str] = Counter()
    structural_monitor_candidates = 0
    structural_dislocation_family_counts: Counter[str] = Counter()
    structural_dislocation_case_counts: Counter[str] = Counter()
    structural_dislocation_candidates = 0
    structural_dislocation_max_gap_bps = 0.0
    structural_opportunity_family_counts: Counter[str] = Counter()
    structural_opportunity_candidates = 0
    structural_opportunity_max_score = 0.0
    structural_net_edge_max_bps = 0.0
    structural_opportunity_rows: list[dict[str, Any]] = []
    summary_state_by_key: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(scanned):
        family = str(row.get("family", "") or "").strip()
        monitor_only = _safe_bool(row.get("monitor_only", False), default=False)
        if monitor_only:
            structural_monitor_candidates += 1
            if family:
                structural_monitor_family_counts[family] += 1
        structural_gap_bps = max(0.0, _safe_float(row.get("structural_gap_bps", 0.0), 0.0))
        structural_dislocation_case = str(row.get("structural_dislocation_case", "") or "").strip()
        if structural_gap_bps > 0.0:
            structural_dislocation_candidates += 1
            structural_dislocation_max_gap_bps = max(structural_dislocation_max_gap_bps, structural_gap_bps)
            if family:
                structural_dislocation_family_counts[family] += 1
            if structural_dislocation_case:
                structural_dislocation_case_counts[structural_dislocation_case] += 1
        structural_opportunity_score = max(0.0, min(1.0, _safe_float(row.get("structural_opportunity_score", 0.0), 0.0)))
        structural_opportunity_rank = max(0, int(_safe_float(row.get("structural_opportunity_rank", 0.0), 0.0)))
        structural_trade_template = str(row.get("structural_trade_template", "") or "").strip()
        structural_anchor_market_ids = list(_string_list(row.get("structural_anchor_market_ids", ())))
        structural_net_edge_bps = max(0.0, _safe_float(row.get("structural_net_edge_bps", 0.0), 0.0))
        if structural_opportunity_score > 0.0:
            structural_opportunity_candidates += 1
            structural_opportunity_max_score = max(structural_opportunity_max_score, structural_opportunity_score)
            structural_net_edge_max_bps = max(structural_net_edge_max_bps, structural_net_edge_bps)
            if family:
                structural_opportunity_family_counts[family] += 1
            structural_opportunity_rows.append(
                {
                    "row_id": str(row.get("id", "") or f"row:{index}"),
                    "market_id": str(row.get("market_id", "") or "").strip(),
                    "family": family,
                    "case": structural_dislocation_case,
                    "score": round(structural_opportunity_score, 6),
                    "gap_bps": round(structural_gap_bps, 6),
                    "net_edge_bps": round(structural_net_edge_bps, 6),
                    "rank": structural_opportunity_rank,
                    "peer_market_ids": list(_string_list(row.get("structural_gap_peer_market_ids", ()))),
                    "anchor_market_ids": structural_anchor_market_ids,
                    "template": structural_trade_template,
                }
            )
        summary_key = str(row.get("market_id", "") or "").strip() or f"row:{index}"
        state = summary_state_by_key.setdefault(
            summary_key,
            {
                "semantic_risk_flags": set(),
                "semantic_risk_blocked": False,
                "claim_graph_flags": set(),
                "claim_graph_peer_count": 0,
                "claim_relation_types": set(),
                "claim_relation_count": 0,
                "claim_cluster_id": "",
            },
        )
        state["semantic_risk_flags"].update(_string_list(row.get("semantic_risk_flags", ())))
        state["semantic_risk_blocked"] = state["semantic_risk_blocked"] or _safe_bool(
            row.get("semantic_risk_blocked", False),
            default=False,
        )
        state["claim_graph_flags"].update(_string_list(row.get("claim_graph_flags", ())))
        state["claim_graph_peer_count"] = max(
            int(state["claim_graph_peer_count"]),
            int(_safe_float(row.get("claim_graph_peer_count", 0.0), 0.0)),
        )
        state["claim_relation_types"].update(_string_list(row.get("claim_relation_types", ())))
        state["claim_relation_count"] = max(
            int(state["claim_relation_count"]),
            int(_safe_float(row.get("claim_relation_count", 0.0), 0.0)),
        )
        claim_cluster_id = str(row.get("claim_cluster_id", "") or "").strip()
        if claim_cluster_id and not state["claim_cluster_id"]:
            state["claim_cluster_id"] = claim_cluster_id
    for state in summary_state_by_key.values():
        semantic_risk_flag_counts.update(sorted(state["semantic_risk_flags"]))
        if bool(state["semantic_risk_blocked"]):
            semantic_risk_blocked_candidates += 1
        claim_graph_flag_counts.update(sorted(state["claim_graph_flags"]))
        if int(state["claim_graph_peer_count"]) > 0:
            claim_graph_peer_candidates += 1
        claim_relation_type_counts.update(sorted(state["claim_relation_types"]))
        if int(state["claim_relation_count"]) > 0:
            claim_relation_candidates += 1
        claim_cluster_id = str(state["claim_cluster_id"] or "").strip()
        if claim_cluster_id:
            claim_graph_cluster_ids.add(claim_cluster_id)
    structural_opportunity_rows.sort(
        key=lambda row: (
            row["rank"] <= 0,
            int(row["rank"]) if int(row["rank"]) > 0 else 10**9,
            -float(row["score"]),
            -float(row["gap_bps"]),
            str(row["family"]),
            str(row["market_id"]),
        )
    )

    summary = {
        "cycle_id": record.cycle_id,
        "scanned_hypotheses": len(scanned),
        "semantic_risk_blocked_candidates": semantic_risk_blocked_candidates,
        "semantic_risk_flag_counts": dict(sorted(semantic_risk_flag_counts.items())),
        "claim_graph_peer_candidates": claim_graph_peer_candidates,
        "claim_graph_cluster_count": len(claim_graph_cluster_ids),
        "claim_graph_flag_counts": dict(sorted(claim_graph_flag_counts.items())),
        "claim_relation_candidates": claim_relation_candidates,
        "claim_relation_type_counts": dict(sorted(claim_relation_type_counts.items())),
        "structural_monitor_candidates": structural_monitor_candidates,
        "structural_monitor_family_counts": dict(sorted(structural_monitor_family_counts.items())),
        "structural_dislocation_candidates": structural_dislocation_candidates,
        "structural_dislocation_family_counts": dict(sorted(structural_dislocation_family_counts.items())),
        "structural_dislocation_case_counts": dict(sorted(structural_dislocation_case_counts.items())),
        "structural_dislocation_max_gap_bps": structural_dislocation_max_gap_bps,
        "structural_opportunity_candidates": structural_opportunity_candidates,
        "structural_opportunity_family_counts": dict(sorted(structural_opportunity_family_counts.items())),
        "structural_opportunity_max_score": round(structural_opportunity_max_score, 6),
        "structural_net_edge_max_bps": round(structural_net_edge_max_bps, 6),
        "structural_opportunity_top_candidates": structural_opportunity_rows[:5],
        "proposed": len(record.proposed),
        "decisions": len(record.decisions),
        "promoted": len(record.promoted),
        "monitored": len(record.monitored),
        "rejected": len(record.rejected),
        "effective_allowed_markets": list(effective_allowed_markets),
        "configured_allowed_markets": list(config.allowed_markets),
        "auto_allowlist_markets": list(auto_allowlist_markets),
        "auto_allowlist_fail_closed": auto_allowlist_fail_closed,
        "auto_allowlist_tie_extension_limit": config.auto_allowlist_tie_extension_limit,
        "auto_allowlist_near_cutoff_delta": config.auto_allowlist_near_cutoff_delta,
        "auto_allowlist_near_cutoff_limit": config.auto_allowlist_near_cutoff_limit,
        "auto_allowlist_family_priority": list(config.auto_allowlist_family_priority),
        "auto_allowlist_candidate_top_markets": auto_allowlist_candidate_top_markets,
        "auto_allowlist_candidate_overlap_markets": auto_allowlist_candidate_overlap_markets,
        "auto_allowlist_candidate_overlap_count": len(auto_allowlist_candidate_overlap_markets),
        "dynamic_allowed_markets": list(dynamic_allowed_markets),
        "dynamic_allowlist_fail_closed": dynamic_allowlist_fail_closed,
        "allocator_candidates": len(allocation_metrics),
        "allocated_notional_total": round(sum(allocation_map.values()), 6),
        "runtime_regime_metrics": runtime_regime_metrics,
        "runtime_drift_metrics": runtime_drift_metrics,
        "calibration_report": asdict(record.calibration_report) if record.calibration_report is not None else None,
        "live_allowed": live_allowed,
        "live_blocked": live_blocked,
        "promoted_live_allow_rate": promoted_live_allow_rate,
        "live_block_reason_counts": live_block_reason_counts,
        "live_allow_family_counts": dict(sorted(live_allow_family_counts.items())),
        "live_block_family_counts": dict(sorted(live_block_family_counts.items())),
        "allowlist_block_family_counts": dict(sorted(allowlist_block_family_counts.items())),
        "allowlist_block_market_counts": allowlist_block_market_counts,
        "allowlist_block_top_markets": allowlist_block_top_markets,
        "execution_mode": execution_config.mode,
        "executor_dry_run": execution_config.dry_run,
        "executor_max_live_submits_per_cycle": max_live_submits_per_cycle,
        "executor_max_live_notional_per_cycle": max_live_notional_per_cycle,
        "live_submit_attempts_in_cycle": live_submit_attempts_in_cycle,
        "live_submit_notional_attempted": round(live_submit_notional_attempted, 6),
        "managed_inventory_positions": len(managed_positions),
        "managed_exit_candidates": managed_exit_candidates,
        "managed_exit_submitted": managed_exit_submitted,
        "managed_exit_blocked": managed_exit_blocked,
        "executions_submitted": sum(1 for row in execution_results if row.submitted),
        "executions_dry_run": sum(1 for row in execution_results if row.status == "dry_run"),
        "executions_blocked": sum(1 for row in execution_results if row.status == "blocked"),
        "executions_reconciled": sum(1 for row in execution_results if row.reconciliation_status),
        "executions_unreconciled": sum(1 for row in execution_results if row.submitted and not row.reconciliation_status),
        "executions_kill_switched": sum(
            1 for row in execution_results if "execution_kill_switch_burst" in row.reasons
        ),
        "executions_force_blocked": sum(
            1 for row in execution_results if "execution_kill_switch_forced" in row.reasons
        ),
        "executions_score_blocked": executions_score_blocked,
        "executions_allocation_blocked": executions_allocation_blocked,
        "executions_side_blocked": executions_side_blocked,
        "executions_cycle_cap_blocked": executions_cycle_cap_blocked,
        "guard_tripped": guard_state.tripped,
        "guard_error_streak": guard_state.error_streak,
        "guard_submit_error_streak": guard_state.submit_error_streak,
        "guard_reconcile_error_streak": guard_state.reconcile_error_streak,
        "guard_cooldown_until": guard_state.cooldown_until,
        "execution_status_counts": {
            status: sum(1 for row in execution_results if row.status == status)
            for status in sorted({row.status for row in execution_results})
        },
        "execution_reconciliation_status_counts": {
            status: sum(1 for row in execution_results if row.reconciliation_status == status)
            for status in sorted({row.reconciliation_status for row in execution_results if row.reconciliation_status})
        },
        "execution_reason_counts": {
            reason: sum(1 for row in execution_results if reason in row.reasons)
            for reason in execution_reasons
        },
        "execution_reason_side_counts": {
            reason: {
                side: sum(1 for row, row_side, _ in execution_rows if row_side == side and reason in row.reasons)
                for side in sorted({row_side for row, row_side, _ in execution_rows if reason in row.reasons})
            }
            for reason in execution_reasons
        },
        "execution_reason_family_counts": {
            reason: {
                family: sum(1 for row, _, row_family in execution_rows if row_family == family and reason in row.reasons)
                for family in sorted({row_family for row, _, row_family in execution_rows if reason in row.reasons})
            }
            for reason in execution_reasons
        },
        "regime_state": record.regime_decision.state if record.regime_decision else "unknown",
        "regime_reasons": list(record.regime_decision.reasons) if record.regime_decision else [],
        "regime_reason_counts": {
            reason: len(record.decisions)
            for reason in sorted(set(record.regime_decision.reasons))
        }
        if record.regime_decision and record.regime_decision.reasons
        else {},
        "drift_reason_counts": {
            reason: sum(1 for trace in record.decision_traces if reason in trace.drift_reasons)
            for reason in sorted({reason for trace in record.decision_traces for reason in trace.drift_reasons})
        },
        "decision_traces": len(record.decision_traces),
        "journal_entries": len(storage.list_decision_journal(cycle_id=record.cycle_id)),
        "degradation_triggers": list(report.degradation_triggers),
    }

    artifact_path = config.artifacts_dir / f"cycle-{record.cycle_id}.json"
    artifact_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one ai-screener cycle against live market data.")
    parser.add_argument("--storage-dir", type=Path, default=None)
    parser.add_argument("--artifacts-dir", type=Path, default=None)
    parser.add_argument("--market-limit", type=int, default=None)
    parser.add_argument("--cycle-id", type=int, default=None)
    parser.add_argument("--live-enabled", action="store_true")
    parser.add_argument("--disable-kill-switch", action="store_true")
    parser.add_argument("--max-order-notional", type=float, default=None)
    parser.add_argument("--allowed-markets", type=str, default=None)
    parser.add_argument("--execution-mode", choices=("paper", "live_canary"), default=None)
    parser.add_argument("--executor-no-dry-run", action="store_true")
    return parser.parse_args()


def apply_cli_overrides(base: CycleRunnerConfig, args: argparse.Namespace) -> CycleRunnerConfig:
    max_order_notional = base.max_order_notional
    if args.max_order_notional is not None:
        parsed_max_order_notional = _safe_float(args.max_order_notional, base.max_order_notional)
        if parsed_max_order_notional > 0:
            max_order_notional = parsed_max_order_notional

    return CycleRunnerConfig(
        storage_dir=args.storage_dir or base.storage_dir,
        artifacts_dir=args.artifacts_dir or base.artifacts_dir,
        market_limit=args.market_limit if args.market_limit is not None else base.market_limit,
        cycle_id=args.cycle_id if args.cycle_id is not None else base.cycle_id,
        enable_live=True if args.live_enabled else base.enable_live,
        kill_switch=False if args.disable_kill_switch else base.kill_switch,
        max_order_notional=max_order_notional,
        allowed_markets=_parse_markets(args.allowed_markets) if args.allowed_markets is not None else base.allowed_markets,
        auto_allowlist_size=base.auto_allowlist_size,
        auto_allowlist_window_cycles=base.auto_allowlist_window_cycles,
        auto_allowlist_min_block_count=base.auto_allowlist_min_block_count,
        auto_allowlist_tie_extension_limit=base.auto_allowlist_tie_extension_limit,
        auto_allowlist_near_cutoff_delta=base.auto_allowlist_near_cutoff_delta,
        auto_allowlist_near_cutoff_limit=base.auto_allowlist_near_cutoff_limit,
        auto_allowlist_family_priority=base.auto_allowlist_family_priority,
        dynamic_allowlist_size=base.dynamic_allowlist_size,
        dynamic_allowlist_min_score=base.dynamic_allowlist_min_score,
        feedback_min_samples=base.feedback_min_samples,
        feedback_fee_bps=base.feedback_fee_bps,
        allocation_bankroll=base.allocation_bankroll,
        allocation_max_notional_per_market=base.allocation_max_notional_per_market,
        allocation_max_notional_per_family=base.allocation_max_notional_per_family,
        allocation_correlation_penalty=base.allocation_correlation_penalty,
        allocation_confidence_aware=base.allocation_confidence_aware,
        auto_calibration_every_n_cycles=base.auto_calibration_every_n_cycles,
        auto_calibration_window_cycles=base.auto_calibration_window_cycles,
        calibration_target_promote_rate=base.calibration_target_promote_rate,
        calibration_tolerance=base.calibration_tolerance,
        calibration_threshold_step=base.calibration_threshold_step,
        calibration_min_samples=base.calibration_min_samples,
        promote_threshold=base.promote_threshold,
        monitor_threshold=base.monitor_threshold,
        max_daily_drawdown_bps=base.max_daily_drawdown_bps,
        execution_mode=args.execution_mode or base.execution_mode,
        executor_dry_run=False if args.executor_no_dry_run else base.executor_dry_run,
        executor_error_burst_limit=base.executor_error_burst_limit,
        executor_error_cooldown_seconds=base.executor_error_cooldown_seconds,
        executor_force_block=base.executor_force_block,
        executor_manual_reset=base.executor_manual_reset,
        executor_max_live_submits_per_cycle=base.executor_max_live_submits_per_cycle,
        executor_max_live_notional_per_cycle=base.executor_max_live_notional_per_cycle,
        submit_max_attempts=base.submit_max_attempts,
        reconcile_max_attempts=base.reconcile_max_attempts,
        submit_backoff_seconds=base.submit_backoff_seconds,
        reconcile_backoff_seconds=base.reconcile_backoff_seconds,
        execution_min_adjusted_score=base.execution_min_adjusted_score,
        polymarket_api_key=base.polymarket_api_key,
        polymarket_private_key=base.polymarket_private_key,
        polymarket_passphrase=base.polymarket_passphrase,
        polymarket_address=base.polymarket_address,
        polymarket_funder_address=base.polymarket_funder_address,
        polymarket_l1_private_key=base.polymarket_l1_private_key,
        polymarket_chain_id=base.polymarket_chain_id,
        polymarket_signature_type=base.polymarket_signature_type,
    )


def main() -> None:
    config = apply_cli_overrides(load_config_from_env(), parse_args())
    payload = run_single_cycle(config)
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
