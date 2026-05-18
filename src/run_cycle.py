from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import statistics
import uuid
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote

from src.agents.coordinator import Coordinator
from src.agents.discovery_agent import DiscoveryAgent, Hypothesis
from src.agents.governance import GovernancePolicy
from src.agents.validation_agent import ValidationAgent, ValidationPolicy
from src.clients.hyperliquid_client import HyperliquidClient
from src.clients.polymarket_client import PolymarketClient
from src.clients.polymarket_constraints import validate_probability_book_level
from src.ingest.hyperliquid_outcome_ingestor import HyperliquidOutcomeIngestReport, HyperliquidOutcomeIngestor, HyperliquidOutcomeRow
from src.ingest.polymarket_ingestor import PolymarketIngestor
from src.live.execution_guard import (
    ExecutionGuardControl,
    apply_guard_control,
    load_guard_state,
    save_guard_state,
)
from src.live.heartbeat_watchdog import HeartbeatWatchdog
from src.live.polymarket_executor import (
    ExecutionRequest,
    ExecutionResult,
    PolymarketExecutionConfig,
    execute_live_order,
)
from src.live.runtime_control_plane import RuntimeControlPlane
from src.live.safe_adapter import (
    LiveOrderDecision,
    LiveOrderRequest,
    LiveSafetyConfig,
    evaluate_live_family_eligibility,
    evaluate_live_order,
)
from src.reporting.daily_report import build_daily_operator_report
from src.reporting.hyperliquid_probability_artifacts import build_hyperliquid_probability_artifact
from src.reporting.hyperliquid_probability_comparison_artifacts import build_hyperliquid_probability_comparison_artifact
from src.reporting.metrics import HypothesisMetric
from src.reporting.oos_window_stability import build_oos_window_stability_artifact
from src.reporting.broad_same_venue_reprobe import build_broad_same_venue_reprobe_artifact
from src.reporting.forecast_scorecard_repair import build_forecast_scorecard_repair_artifact
from src.reporting.prediction_market_alpha_map import build_prediction_market_alpha_map_artifact
from src.reporting.venue_artifacts import build_venue_evidence_artifact, normalize_venue_evidence_rows
from src.signals.constraint_graph import (
    build_polymarket_constraint_graph_artifact,
    materialize_polymarket_constraint_graph_source_rows,
)
from src.signals.cross_venue_matching import build_cross_venue_equivalence_artifact
from src.signals.cross_venue_outcome_arbitrage import build_cross_venue_outcome_arbitrage_artifact
from src.signals.hyperliquid_parity import build_hyperliquid_parity_artifact
from src.forecast.coverage import summarize_forecast_coverage
from src.forecast.dataset import build_forecast_training_samples, summarize_forecast_training_input_coverage
from src.forecast.features import build_forecast_feature_vector
from src.forecast.hybrid_model import ForecastTrainingSample, fit_hybrid_model
from src.forecast.scorecards import ForecastScorecardSummary, build_forecast_scorecards
from src.semantics.dspy_cache import JsonFileDSPyCache
from src.semantics.dspy_pipeline import DSPySemanticPipeline
from src.signals.scanner import InefficiencyScanner
from src.sim.allocator import AllocationConfig, allocate_notional_by_risk
from src.storage import DecisionJournalEntry, JsonlStorage
from src.validation.shadow_pnl import (
    ShadowPriceObservation,
    ShadowTradeObservation,
    apply_markouts_to_shadow_observation,
    build_shadow_trade_observation,
    build_shadow_trade_observations,
    shadow_trade_input_from_journal_entry,
)
from src.validation.shadow_execution_replay import (
    SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION,
    build_shadow_execution_replay,
    build_shadow_execution_replay_artifact,
    summarize_shadow_execution_replay,
)
from src.validation.calibration import CalibrationConfig
from src.validation.cross_venue_ev import build_cross_venue_ev_artifact
from src.validation.expected_value import (
    build_ev_counterfactual_summary,
    build_phase4_ev_promotion_diagnostics,
    build_expected_value_diagnostic,
    build_expected_value_input_diagnostic,
)
from src.validation.feedback import FeedbackSummary, score_hypothesis, select_dynamic_allowlist, summarize_feedback
from src.validation.forecast_eval import evaluate_forecast_model
from src.validation.profitability_scorecards import (
    ProfitabilityScorecardConfig,
    build_family_profitability_scorecards,
    build_forecast_policy_shadow_pnl_counterfactual,
)


_ARTIFACT_LINEAGE_SAMPLE_LIMIT = 50
_LOCK_STALE_SECONDS = 6 * 60 * 60
_MALFORMED_LOCK_STALE_SECONDS = 5


class _ObserveCycleLock:
    def __init__(self, artifacts_dir: Path, cycle_id: int | None) -> None:
        self.artifacts_dir = artifacts_dir
        self.cycle_id = cycle_id
        self.lock_path = artifacts_dir / ".observe-cycle.lock"
        self._fd: int | None = None

    def __enter__(self) -> "_ObserveCycleLock":
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "lock_schema": "observe_cycle_writer_lock_v1",
            "cycle_id": self.cycle_id,
            "pid": os.getpid(),
            "created_at": _utc_now().isoformat(),
            "process_start_ticks": _process_start_ticks(os.getpid()),
        }
        while True:
            try:
                self._fd = os.open(str(self.lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                break
            except FileExistsError as exc:
                if self._remove_stale_lock_if_safe():
                    continue
                raise RuntimeError("observe_cycle_writer_lock_active") from exc
        try:
            os.write(self._fd, json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8"))
            os.fsync(self._fd)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def _remove_stale_lock_if_safe(self) -> bool:
        try:
            payload = json.loads(self.lock_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return self._remove_lock_if_file_mtime_is_stale()
        except OSError:
            return False
        pid = payload.get("pid")
        expected_start_ticks = payload.get("process_start_ticks")
        if isinstance(pid, int) and pid > 0 and _pid_is_running(pid):
            actual_start_ticks = _process_start_ticks(pid)
            if (
                isinstance(expected_start_ticks, int)
                and actual_start_ticks is not None
                and actual_start_ticks != expected_start_ticks
            ):
                return self._unlink_lock_file()
            created_at = _parse_datetime_utc(payload.get("created_at"))
            if created_at is not None and (_utc_now() - created_at).total_seconds() >= _LOCK_STALE_SECONDS:
                return self._unlink_lock_file()
            return False
        return self._unlink_lock_file()

    def _remove_lock_if_file_mtime_is_stale(self) -> bool:
        try:
            mtime = self.lock_path.stat().st_mtime
        except OSError:
            return False
        if (_utc_now().timestamp() - mtime) < _MALFORMED_LOCK_STALE_SECONDS:
            return False
        return self._unlink_lock_file()

    def _unlink_lock_file(self) -> bool:
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            return True
        except OSError:
            return False
        return True

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass


def _acquire_observe_cycle_lock(artifacts_dir: Path, *, cycle_id: int | None) -> _ObserveCycleLock:
    return _ObserveCycleLock(artifacts_dir, cycle_id)


def _parse_datetime_utc(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _pid_is_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _process_start_ticks(pid: int) -> int | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    parts = stat.rsplit(")", 1)
    if len(parts) != 2:
        return None
    fields = parts[1].strip().split()
    if len(fields) <= 19:
        return None
    try:
        return int(fields[19])
    except ValueError:
        return None


def _write_json_artifact_atomic(path: Path, payload: Mapping[str, Any]) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
    with tmp_path.open("xb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp_path, path)
    try:
        directory_fd = os.open(str(path.parent), os.O_RDONLY)
    except OSError:
        directory_fd = None
    if directory_fd is not None:
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    return {
        "artifact_path": path.name,
        "artifact_bytes": len(content),
        "artifact_sha256": hashlib.sha256(content).hexdigest(),
        "artifact_write_method": "atomic_replace",
    }


def _build_artifact_lineage_summary(artifacts_dir: Path, *, cycle_id: int, since_ts: float | None = None) -> dict[str, Any]:
    suffix = f"cycle-{int(cycle_id)}.json"
    rows: list[dict[str, Any]] = []
    for path in sorted(artifacts_dir.glob("*.json"), key=lambda candidate: candidate.name):
        if path.name == suffix:
            continue
        if not path.name.endswith(f"-cycle-{int(cycle_id)}.json"):
            continue
        try:
            stat = path.stat()
            # Files written at the start of a fast cycle can have a filesystem
            # mtime rounded a few micro/milliseconds before the Python timestamp
            # captured at lock acquisition. Keep this tolerance tiny so genuinely
            # stale same-cycle files remain excluded.
            if since_ts is not None and stat.st_mtime + 0.01 < since_ts:
                continue
            content = path.read_bytes()
        except OSError:
            continue
        rows.append(
            {
                "artifact_path": path.name,
                "artifact_bytes": len(content),
                "artifact_sha256": hashlib.sha256(content).hexdigest(),
                "artifact_provenance": "observed_file_hash",
                "artifact_hash_current_cycle": True,
                "artifact_atomic_write_verified": False,
            }
        )
    truncated_count = max(0, len(rows) - _ARTIFACT_LINEAGE_SAMPLE_LIMIT)
    return {
        "artifact_lineage_schema": "artifact_lineage_v1",
        "artifact_lineage_ready": bool(rows),
        "artifact_lineage_row_count": len(rows),
        "artifact_lineage_rows": rows[:_ARTIFACT_LINEAGE_SAMPLE_LIMIT],
        "artifact_lineage_truncated_count": truncated_count,
        "artifact_lineage_writer_lock_enabled": True,
        "artifact_lineage_atomic_writer_available": True,
        "artifact_writer_manifest_verified": True,
        "artifact_lineage_is_provenance_only": True,
        "artifact_lineage_current_cycle_only": True,
        "artifact_lineage_current_summary_excluded": True,
    }


@dataclass(slots=True, frozen=True)
class CycleRunnerConfig:
    storage_dir: Path
    artifacts_dir: Path
    runtime_state_dir: Path = Path("runtime")
    market_limit: int = 50
    discovery_limit: int | None = None
    book_probe_limit: int | None = None
    book_probe_chunk_size: int | None = None
    book_probe_chunk_sleep_seconds: float | None = None
    cycle_id: int | None = None
    enable_live: bool = False
    kill_switch: bool = True
    max_order_notional: float = 2.0
    allowed_markets: tuple[str, ...] = ()
    dynamic_allowlist_size: int = 0
    dynamic_allowlist_min_score: float = 0.55
    feedback_min_samples: int = 3
    feedback_fee_bps: float = 4.0
    decision_journal_history_limit: int = 10_000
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
    resting_order_lifecycle_ready: bool = False
    polymarket_adapter_kind: str = "target"
    enable_target_adapter_runtime: bool = False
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
    pre_submit_intent_path: str = ""
    allow_pre_submit_intent_path_override: bool = False
    execution_min_adjusted_score: float = 0.82
    polymarket_api_key: str = ""
    polymarket_private_key: str = ""
    polymarket_passphrase: str = ""
    polymarket_address: str = ""
    polymarket_funder_address: str = ""
    polymarket_l1_private_key: str = ""
    polymarket_chain_id: int = 137
    polymarket_signature_type: int = 0
    semantic_shadow_enabled: bool = False
    relaxed_paper_discovery_enabled: bool = False
    relaxed_paper_discovery_score_threshold: float = 0.60
    relaxed_paper_discovery_max_observations: int = 500
    hyperliquid_observe_enabled: bool = False
    hyperliquid_probability_enabled: bool = False
    hyperliquid_probability_comparison_enabled: bool = False
    hyperliquid_probability_comparison_uncertainty_margin_bps: float = 0.0
    hyperliquid_probability_spot_price: object = None
    hyperliquid_probability_spot_price_source: object = "explicit_input"
    hyperliquid_probability_annualized_volatility: object = None
    hyperliquid_probability_annualized_volatility_source: object = "explicit_input"
    hyperliquid_probability_now_ts_utc: float | None = None
    hyperliquid_probability_now_ts_utc_source: object = "explicit_input"
    hyperliquid_probability_drift: float = 0.0
    hyperliquid_probability_drift_source: object = "default_zero_drift"
    cross_venue_taker_fee_bps: float | None = None
    cross_venue_fee_state: str = ""
    cross_venue_fee_source_url_or_artifact: str = ""
    cross_venue_fee_last_verified_at: str = ""
    broad_same_venue_reprobe_enabled: bool = False
    broad_same_venue_reprobe_limit: int = 3
    broad_same_venue_reprobe_max_quote_age_ms: int = 30_000


@dataclass(slots=True, frozen=True)
class RuntimeForecastShadowEvidence:
    evidence_required: bool
    supported: bool
    promotion_eligible: bool
    tier: str
    block_reason: str | None = None
    warning_signal_count: int = 0
    warning_reasons: tuple[str, ...] = ()
    accepted_horizon_share: float = 0.0
    mean_brier_improvement: float = 0.0
    mean_hybrid_net_pnl_bps: float = 0.0


_FAMILY_CONFIDENCE = {
    "oracle_lag_update_lag": 0.86,
    "spread_dislocation_mean_reversion": 0.84,
    "cross_market_coupling_divergence": 0.83,
    "catalyst_to_price_lag_window": 0.82,
    "orderbook_imbalance_reversion": 0.78,
    "liquidity_vacuum_dislocation": 0.77,
    "momentum_exhaustion_reversal": 0.76,
    "outcome_parity_mispricing": 0.75,
    "structural_exact_equivalent_monitor": 0.74,
    "structural_near_equivalent_monitor": 0.68,
    "structural_complementary_action_monitor": 0.74,
    "structural_timeframe_ladder_monitor": 0.71,
    "structural_threshold_ladder_monitor": 0.69,
    "structural_comparator_split_monitor": 0.67,
    "structural_subset_monitor": 0.72,
    "structural_superset_monitor": 0.64,
    "semantic_resolution_risk_monitor": 0.72,
    "semantic_title_rules_divergence_monitor": 0.72,
}

# Raw spread_bps is computed relative to token reference price. For deep ITM/OTM
# contracts (very low reference price), this ratio can explode and force
# perpetual regime halts. For runtime regime telemetry only, compress those
# low-reference spreads by converting back to absolute spread and re-scaling with
# a bounded reference floor.
_RUNTIME_SPREAD_REFERENCE_CUTOFF = 0.2
_RUNTIME_SPREAD_REFERENCE_FLOOR = 0.8
_REAL_SUBMIT_MAX_DATA_AGE_SECONDS = 300.0
_BATCH_LIVE_INELIGIBLE_FAMILIES = (
    "spread_dislocation_mean_reversion",
    "orderbook_imbalance_reversion",
    "liquidity_vacuum_dislocation",
    "momentum_exhaustion_reversal",
)

# Timestamp-style cycle ids from legacy runs are in Unix-second range. When
# auto-calibration is enabled we instead use contiguous cycle indices, so ignore
# legacy ids while deriving the next index.
_AUTO_CALIBRATION_TIMESTAMP_FLOOR = 1_000_000_000
_SHADOW_MARKOUT_FIELDS_BY_HORIZON = (
    ("5m", "markout_5m_bps"),
    ("15m", "markout_15m_bps"),
    ("30m", "markout_30m_bps"),
    ("1h", "markout_1h_bps"),
    ("2h", "markout_2h_bps"),
    ("4h", "markout_4h_bps"),
    ("24h", "markout_24h_bps"),
)
_MONETIZATION_CANDIDATE_DISTRIBUTION_MAX_ROWS = 5_000


def _parse_bool(raw: str | None, default: bool) -> bool:
    """Parse boolean env values without silently disabling safety gates.

    Unknown strings must fail closed.  The previous implementation treated any
    non-truthy token as ``False``; for safety knobs such as kill switches and
    live/dry-run flags that means a typo can turn into an unsafe runtime
    configuration.  Empty values preserve the caller's default so optional env
    variables can still be omitted deliberately.
    """

    if raw is None:
        return default
    normalized = raw.strip().lower()
    if not normalized:
        return default
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    raise ValueError(f"boolean env value must be true/false-like, got {raw!r}")


def _utc_now() -> dt.datetime:
    return dt.datetime.now(tz=dt.timezone.utc)


def _parse_markets(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    return tuple(token.strip() for token in raw.split(",") if token.strip())


def _normalize_token_id(raw: Any) -> str:
    token_id = str(raw).strip()
    if not token_id:
        return ""
    if token_id.lower() in {"none", "null", "nan"}:
        return ""
    return token_id


def _build_duplicate_order_key(*, market_id: str, token_id: str, side: str) -> str:
    normalized_market_id = str(market_id or "").strip()
    normalized_token_id = str(token_id or "").strip()
    normalized_side = str(side or "").strip().lower()
    if normalized_side not in {"buy", "sell"}:
        return ""
    identity = normalized_token_id or normalized_market_id
    if not identity:
        return ""
    return f"{identity}:{normalized_side}"


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"config_invalid_int:{name}: got {raw!r}") from exc


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"config_invalid_float:{name}: got {raw!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"config_invalid_float:{name}: non_finite {raw!r}")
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


def _optional_positive_int_env(name: str) -> int | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be > 0, got {value}")
    return value


def _optional_float_env(name: str) -> float | None:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"{name} must be a finite float, got {raw!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {raw!r}")
    return value


def _optional_float_or_map_env(name: str) -> object:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return None
    text = raw.strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{name} must be a finite float or JSON object, got {raw!r}") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"{name} JSON value must be an object, got {raw!r}")
        result: dict[str, float] = {}
        for key, value in parsed.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"{name} JSON keys must be non-empty strings")
            try:
                number = float(value)
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{name}[{key!r}] must be a finite float, got {value!r}") from exc
            if not math.isfinite(number):
                raise ValueError(f"{name}[{key!r}] must be finite, got {value!r}")
            result[key.strip().upper()] = number
        return result
    try:
        value = float(text)
    except ValueError as exc:
        raise ValueError(f"{name} must be a finite float or JSON object, got {raw!r}") from exc
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite, got {raw!r}")
    return value


def _optional_text_or_map_env(name: str, default: str) -> object:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    text = raw.strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{name} must be text or JSON object, got {raw!r}") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"{name} JSON value must be an object, got {raw!r}")
        return {str(key).strip().upper(): str(value or "").strip() for key, value in parsed.items() if str(key).strip()}
    return text

def _optional_positive_float_env(name: str) -> float | None:
    value = _optional_float_env(name)
    if value is None:
        return None
    if value <= 0.0:
        raise ValueError(f"{name} must be > 0, got {value}")
    return value


def _optional_positive_cli_int(raw: Any, name: str) -> int | None:
    if raw is None:
        return None
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a positive integer, got {raw!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be > 0, got {value}")
    return value


def _optional_positive_cli_float(raw: Any, name: str) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a positive float, got {raw!r}") from exc
    if not math.isfinite(value) or value <= 0.0:
        raise ValueError(f"{name} must be a finite value > 0, got {raw!r}")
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
    runtime_state_dir = Path(os.getenv("AI_SCREENER_RUNTIME_STATE_DIR", str(storage_dir / "runtime")))
    cycle_id_raw = os.getenv("AI_SCREENER_CYCLE_ID")
    if cycle_id_raw is None or not cycle_id_raw.strip():
        cycle_id = None
    else:
        try:
            cycle_id = int(cycle_id_raw)
        except ValueError as exc:
            raise ValueError(f"config_invalid_int:AI_SCREENER_CYCLE_ID: got {cycle_id_raw!r}") from exc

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
        runtime_state_dir=runtime_state_dir,
        market_limit=_int_env("AI_SCREENER_MARKET_LIMIT", 50),
        discovery_limit=_optional_positive_int_env("AI_SCREENER_DISCOVERY_LIMIT"),
        book_probe_limit=_optional_positive_int_env("AI_SCREENER_BOOK_PROBE_LIMIT"),
        book_probe_chunk_size=_optional_positive_int_env("AI_SCREENER_BOOK_PROBE_CHUNK_SIZE"),
        book_probe_chunk_sleep_seconds=_optional_positive_float_env("AI_SCREENER_BOOK_PROBE_CHUNK_SLEEP_SECONDS"),
        cycle_id=cycle_id,
        enable_live=_parse_bool(os.getenv("AI_SCREENER_LIVE_ENABLED"), False),
        kill_switch=_parse_bool(os.getenv("AI_SCREENER_KILL_SWITCH"), True),
        max_order_notional=_float_env("AI_SCREENER_MAX_ORDER_NOTIONAL", 2.0),
        allowed_markets=_parse_markets(os.getenv("AI_SCREENER_ALLOWED_MARKETS")),
        dynamic_allowlist_size=_int_env("AI_SCREENER_DYNAMIC_ALLOWLIST_SIZE", 0),
        dynamic_allowlist_min_score=_float_env("AI_SCREENER_DYNAMIC_ALLOWLIST_MIN_SCORE", 0.55),
        feedback_min_samples=_int_env("AI_SCREENER_FEEDBACK_MIN_SAMPLES", 3),
        feedback_fee_bps=_float_env("AI_SCREENER_FEEDBACK_FEE_BPS", 4.0),
        decision_journal_history_limit=_strict_positive_int_env(
            "AI_SCREENER_DECISION_JOURNAL_HISTORY_LIMIT",
            10_000,
        ),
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
        polymarket_adapter_kind=str(os.getenv("AI_SCREENER_POLYMARKET_ADAPTER_KIND", "target") or "target").strip().lower(),
        enable_target_adapter_runtime=_parse_bool(
            os.getenv("AI_SCREENER_POLYMARKET_ENABLE_TARGET_ADAPTER_RUNTIME"),
            False,
        ),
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
        pre_submit_intent_path=str(
            os.getenv("AI_SCREENER_PRE_SUBMIT_INTENT_PATH")
            or (runtime_state_dir / "pre_submit_intents.jsonl")
        ),
        allow_pre_submit_intent_path_override=_parse_bool(
            os.getenv("AI_SCREENER_ALLOW_PRE_SUBMIT_INTENT_PATH_OVERRIDE"),
            False,
        ),
        execution_min_adjusted_score=_float_env("AI_SCREENER_EXECUTION_MIN_ADJUSTED_SCORE", 0.82),
        polymarket_api_key=str(os.getenv("POLYMARKET_API_KEY", "") or ""),
        polymarket_private_key=str(os.getenv("POLYMARKET_PRIVATE_KEY", "") or ""),
        polymarket_passphrase=str(os.getenv("POLYMARKET_PASSPHRASE", "") or ""),
        polymarket_address=signer_address,
        polymarket_funder_address=funder_address,
        polymarket_l1_private_key=str((os.getenv("POLYMARKET_L1_PRIVATE_KEY") or os.getenv("POLYMARKET_TRADER_PRIVATE_KEY") or "").strip()),
        polymarket_chain_id=polymarket_chain_id,
        polymarket_signature_type=polymarket_signature_type,
        semantic_shadow_enabled=_parse_bool(os.getenv("AI_SCREENER_SEMANTIC_SHADOW_ENABLED"), False),
        relaxed_paper_discovery_enabled=_parse_bool(
            os.getenv("AI_SCREENER_RELAXED_PAPER_DISCOVERY_ENABLED"),
            False,
        ),
        relaxed_paper_discovery_score_threshold=_float_env(
            "AI_SCREENER_RELAXED_PAPER_DISCOVERY_SCORE_THRESHOLD",
            0.60,
        ),
        relaxed_paper_discovery_max_observations=_int_env(
            "AI_SCREENER_RELAXED_PAPER_DISCOVERY_MAX_OBSERVATIONS",
            500,
        ),
        hyperliquid_observe_enabled=_parse_bool(
            os.getenv("AI_SCREENER_HYPERLIQUID_OBSERVE_ENABLED"),
            False,
        ),
        hyperliquid_probability_enabled=_parse_bool(
            os.getenv("AI_SCREENER_HYPERLIQUID_PROBABILITY_ENABLED"),
            False,
        ),
        hyperliquid_probability_comparison_enabled=_parse_bool(
            os.getenv("AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_ENABLED"),
            False,
        ),
        hyperliquid_probability_comparison_uncertainty_margin_bps=max(
            0.0,
            _float_env("AI_SCREENER_HYPERLIQUID_PROBABILITY_COMPARISON_UNCERTAINTY_MARGIN_BPS", 0.0),
        ),
        hyperliquid_probability_spot_price=_optional_float_or_map_env("AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE"),
        hyperliquid_probability_spot_price_source=_optional_text_or_map_env(
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_SPOT_PRICE_SOURCE",
            "explicit_input",
        ),
        hyperliquid_probability_annualized_volatility=_optional_float_or_map_env(
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY"
        ),
        hyperliquid_probability_annualized_volatility_source=_optional_text_or_map_env(
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_ANNUALIZED_VOLATILITY_SOURCE",
            "explicit_input",
        ),
        hyperliquid_probability_now_ts_utc=_optional_float_env("AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC"),
        hyperliquid_probability_now_ts_utc_source=_optional_text_or_map_env(
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_NOW_TS_UTC_SOURCE",
            "explicit_input",
        ),
        hyperliquid_probability_drift=_float_env("AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT", 0.0),
        hyperliquid_probability_drift_source=_optional_text_or_map_env(
            "AI_SCREENER_HYPERLIQUID_PROBABILITY_DRIFT_SOURCE",
            "default_zero_drift",
        ),
        cross_venue_taker_fee_bps=_optional_float_env("AI_SCREENER_CROSS_VENUE_TAKER_FEE_BPS"),
        cross_venue_fee_state=str(os.getenv("AI_SCREENER_CROSS_VENUE_FEE_STATE", "") or "").strip(),
        cross_venue_fee_source_url_or_artifact=str(
            os.getenv("AI_SCREENER_CROSS_VENUE_FEE_SOURCE_URL_OR_ARTIFACT", "") or ""
        ).strip(),
        cross_venue_fee_last_verified_at=str(
            os.getenv("AI_SCREENER_CROSS_VENUE_FEE_LAST_VERIFIED_AT", "") or ""
        ).strip(),
        broad_same_venue_reprobe_enabled=_parse_bool(
            os.getenv("AI_SCREENER_BROAD_SAME_VENUE_REPROBE_ENABLED"),
            False,
        ),
        broad_same_venue_reprobe_limit=_strict_positive_int_env(
            "AI_SCREENER_BROAD_SAME_VENUE_REPROBE_LIMIT",
            3,
        ),
        broad_same_venue_reprobe_max_quote_age_ms=_strict_positive_int_env(
            "AI_SCREENER_BROAD_SAME_VENUE_REPROBE_MAX_QUOTE_AGE_MS",
            30_000,
        ),
    )


def _safe_float(raw: Any, default: float = 0.0) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(value):
        return default
    return value


def _safe_count(raw: Any, default: int = 0) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return max(0, value)


def _safe_bool(raw: Any, default: bool = False) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)):
        return bool(raw)
    if isinstance(raw, str):
        normalized = raw.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off", ""}:
            return False
    return default


def _compact_json_text(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    try:
        return json.dumps(raw, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    except TypeError:
        return str(raw)


def _book_level_price(raw: Any) -> float:
    result = validate_probability_book_level(raw)
    return result.level.price if result.level is not None else 0.0


def _book_side_has_invalid_level(raw: Any) -> bool:
    if not isinstance(raw, (list, tuple)):
        return False
    for level in raw:
        if validate_probability_book_level(level).block_reason is not None:
            return True
    return False


def _first_book_price(raw: Any) -> float:
    if isinstance(raw, (list, tuple)) and raw and not _book_side_has_invalid_level(raw):
        return _book_level_price(raw[0])
    return 0.0


def _best_book_price_from_row(raw_best: Any, raw_levels: Any) -> float:
    if _book_side_has_invalid_level(raw_levels):
        return 0.0
    return _safe_float(raw_best, 0.0) or _first_book_price(raw_levels)


def _outcome_names_text(row: Mapping[str, Any]) -> str:
    raw = row.get("outcome_names", row.get("outcomes", ""))
    if isinstance(raw, (list, tuple)):
        return ",".join(str(item).strip() for item in raw if str(item).strip())
    return str(raw or "")


def _outcome_text(row: Mapping[str, Any]) -> str:
    explicit = str(row.get("outcome", row.get("outcome_name", "")) or "").strip()
    if explicit:
        return explicit
    outcomes_raw = row.get("outcomes", row.get("outcome_names", ()))
    token_ids_raw = row.get("clob_token_ids", row.get("token_ids", ()))
    outcomes = [str(item).strip() for item in outcomes_raw if str(item).strip()] if isinstance(outcomes_raw, (list, tuple)) else []
    token_ids = [str(item).strip() for item in token_ids_raw if str(item).strip()] if isinstance(token_ids_raw, (list, tuple)) else []
    token_id = str(row.get("token_id", "") or "").strip()
    if token_id and token_ids and outcomes:
        try:
            index = token_ids.index(token_id)
        except ValueError:
            index = -1
        if 0 <= index < len(outcomes):
            return outcomes[index]
    if len(outcomes) == 1:
        return outcomes[0]
    return ""


def _market_url_from_row(row: Mapping[str, Any]) -> str:
    explicit = str(row.get("market_url", "") or "").strip()
    if explicit:
        return explicit
    slug = str(row.get("market_slug", row.get("slug", "")) or "").strip().strip("/")
    return f"https://polymarket.com/event/{slug}" if slug else ""


def _market_tags_from_row(row: Mapping[str, Any]) -> tuple[str, ...]:
    raw = row.get("market_tags", ())
    if isinstance(raw, str):
        tokens = raw.split(",")
    elif isinstance(raw, (list, tuple)):
        tokens = raw
    else:
        tokens = ()
    out: list[str] = []
    seen: set[str] = set()
    for token in tokens:
        text = str(token).strip()
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return tuple(out)


def _market_tags_text(row: Mapping[str, Any]) -> str:
    return ",".join(_market_tags_from_row(row))


def _market_category_from_row(row: Mapping[str, Any]) -> str:
    explicit = str(row.get("market_category", "") or "").strip()
    if explicit:
        return explicit
    tags = _market_tags_from_row(row)
    return tags[0] if tags else ""


def _market_category_source_from_row(row: Mapping[str, Any]) -> str:
    explicit_source = str(row.get("market_category_source", "") or "").strip()
    if explicit_source:
        return explicit_source
    if _market_category_from_row(row):
        return "polymarket_tags"
    return "missing"

def _count_scan_families(scanned: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in scanned:
        family = str(row.get("family", "")).strip()
        if family:
            counts[family] = counts.get(family, 0) + 1
    return {family: counts[family] for family in sorted(counts)}


def _coerce_count_mapping(raw: Any) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    counts: dict[str, int] = {}
    for key, value in raw.items():
        normalized_key = str(key).strip()
        if not normalized_key:
            continue
        normalized_value = _safe_count(value, 0)
        if normalized_value > 0:
            counts[normalized_key] = normalized_value
    return {key: counts[key] for key in sorted(counts)}


def _coerce_offset_list(raw: Any) -> list[int]:
    if not isinstance(raw, (list, tuple)):
        return []
    offsets: list[int] = []
    for item in raw:
        if isinstance(item, bool):
            continue
        try:
            offset = int(item)
        except (TypeError, ValueError):
            continue
        if offset >= 0:
            offsets.append(offset)
    return offsets


def _coerce_text_list(raw: Any) -> list[str]:
    if not isinstance(raw, (list, tuple)):
        return []
    values: list[str] = []
    for item in raw:
        value = str(item or "").strip()
        if value:
            values.append(value)
    return values


def _coerce_manifest_row_list(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, (list, tuple)):
        return []
    rows: list[dict[str, Any]] = []
    for row in raw:
        if isinstance(row, dict):
            rows.append(dict(row))
    return rows


def _manifest_status_counts(raw: Any, status_field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in _coerce_manifest_row_list(raw):
        status = str(row.get(status_field, "") or "").strip()
        if status:
            counts[status] = counts.get(status, 0) + 1
    return {key: counts[key] for key in sorted(counts)}


def _manifest_sample(raw: Any, *, limit: int = 50) -> list[dict[str, Any]]:
    return _coerce_manifest_row_list(raw)[: max(0, limit)]


def _manifest_truncated_count(raw: Any, *, limit: int = 50) -> int:
    return max(0, len(_coerce_manifest_row_list(raw)) - max(0, limit))



def _mean_rounded(values: list[float]) -> float:
    if not values:
        return 0.0
    return round(sum(values) / len(values), 6)


def _build_shadow_pnl_summary(observations: list[ShadowTradeObservation]) -> dict[str, Any]:
    observed_rows = [row for row in observations if row.observation_status == "observed"]
    blocked_rows = [row for row in observations if row.observation_status != "observed"]

    blocked_reason_counts: dict[str, int] = {}
    for row in blocked_rows:
        for reason in row.blocked_reasons:
            normalized = str(reason).strip()
            if normalized:
                blocked_reason_counts[normalized] = blocked_reason_counts.get(normalized, 0) + 1

    fill_adjustment_reason_counts: dict[str, int] = {}
    for row in observed_rows:
        for reason in row.blocked_reasons:
            normalized = str(reason).strip()
            if normalized:
                fill_adjustment_reason_counts[normalized] = fill_adjustment_reason_counts.get(normalized, 0) + 1

    by_family_rows: dict[str, list[ShadowTradeObservation]] = {}
    for row in observations:
        family = str(row.family).strip() or "unknown"
        by_family_rows.setdefault(family, []).append(row)

    by_family: dict[str, dict[str, object]] = {}
    for family in sorted(by_family_rows):
        rows = by_family_rows[family]
        family_observed = [row for row in rows if row.observation_status == "observed"]
        family_blocked = [row for row in rows if row.observation_status != "observed"]
        by_family[family] = {
            "observation_count": len(rows),
            "trade_candidate_count": len(family_observed),
            "blocked_count": len(family_blocked),
            "requested_notional": round(sum(row.requested_notional for row in rows), 6),
            "executable_notional": round(sum(row.executable_notional for row in rows), 6),
            "total_fee_notional": round(sum(row.fee_notional for row in rows), 6),
            "mean_spread_slippage_bps": _mean_rounded([row.spread_slippage_bps for row in family_observed]),
            "mean_net_entry_edge_bps": _mean_rounded([row.net_entry_edge_bps for row in family_observed]),
        }

    return {
        "shadow_pnl_observation_count": len(observations),
        "shadow_pnl_trade_candidate_count": len(observed_rows),
        "shadow_pnl_blocked_count": len(blocked_rows),
        "shadow_pnl_blocked_reason_counts": {key: blocked_reason_counts[key] for key in sorted(blocked_reason_counts)},
        "shadow_pnl_fill_adjustment_reason_counts": {
            key: fill_adjustment_reason_counts[key] for key in sorted(fill_adjustment_reason_counts)
        },
        "shadow_pnl_total_requested_notional": round(sum(row.requested_notional for row in observations), 6),
        "shadow_pnl_total_executable_notional": round(sum(row.executable_notional for row in observations), 6),
        "shadow_pnl_total_fee_notional": round(sum(row.fee_notional for row in observations), 6),
        "shadow_pnl_mean_spread_slippage_bps": _mean_rounded([row.spread_slippage_bps for row in observed_rows]),
        "shadow_pnl_mean_executable_edge_bps": _mean_rounded([row.executable_edge_bps for row in observed_rows]),
        "shadow_pnl_mean_net_entry_edge_bps": _mean_rounded([row.net_entry_edge_bps for row in observed_rows]),
        "shadow_pnl_by_family": by_family,
    }


def _build_shadow_execution_replay_summary(observations: list[ShadowTradeObservation]) -> dict[str, Any]:
    return summarize_shadow_execution_replay(build_shadow_execution_replay(observations))


def _build_observe_sample_quality_scorecard(
    *,
    cycle_id: int,
    scan_volume_summary: Mapping[str, Any],
    shadow_execution_replay_summary: Mapping[str, Any],
    hyperliquid_observe_summary: Mapping[str, Any],
    cross_venue_ev_summary: Mapping[str, Any],
) -> dict[str, Any]:
    usable_bundles = _safe_count(scan_volume_summary.get("discovery_usable_bundle_total", 0))
    book_probe_attempts = _safe_count(scan_volume_summary.get("discovery_book_probe_attempts", 0))
    book_probe_budget = _safe_count(scan_volume_summary.get("discovery_book_probe_budget", 0))
    endpoint_error_counts = _coerce_count_mapping(scan_volume_summary.get("endpoint_error_counts", {}))
    endpoint_error_total = sum(endpoint_error_counts.values())
    degradation_reasons = _coerce_text_list(scan_volume_summary.get("degradation_reasons", ()))
    shadow_replay_rows = _safe_count(shadow_execution_replay_summary.get("shadow_execution_replay_artifact_row_count", 0))
    hyperliquid_rows = _safe_count(
        hyperliquid_observe_summary.get(
            "hyperliquid_observe_rows",
            hyperliquid_observe_summary.get("hyperliquid_observe_row_count", 0),
        )
    )
    hyperliquid_degraded = _safe_bool(
        hyperliquid_observe_summary.get(
            "hyperliquid_degraded",
            hyperliquid_observe_summary.get("hyperliquid_observe_degraded", False),
        )
    )
    cross_venue_ev_rows = _safe_count(cross_venue_ev_summary.get("cross_venue_ev_row_count", 0))
    cross_venue_ev_available = _safe_count(cross_venue_ev_summary.get("cross_venue_ev_available_count", 0))
    cross_venue_coverage_reason_counts = _build_cross_venue_coverage_reason_counts(
        hyperliquid_rows=hyperliquid_rows,
        hyperliquid_degraded=hyperliquid_degraded,
        cross_venue_ev_rows=cross_venue_ev_rows,
        cross_venue_ev_available=cross_venue_ev_available,
        cross_venue_ev_summary=cross_venue_ev_summary,
    )
    quote_book_freshness_row_issue_counts = _coerce_count_mapping(
        scan_volume_summary.get("quote_book_freshness_row_issue_counts", {})
    )
    quote_book_freshness_bundle_issue_counts = _coerce_count_mapping(
        scan_volume_summary.get("quote_book_freshness_bundle_issue_counts", {})
    )
    quote_book_freshness_ready = _safe_bool(scan_volume_summary.get("quote_book_freshness_ready", False))

    blockers: dict[str, int] = {}
    if usable_bundles <= 0:
        blockers["polymarket_no_usable_bundles"] = 1
    if endpoint_error_total > 0:
        blockers["polymarket_endpoint_errors"] = 1
    if hyperliquid_rows <= 0 or hyperliquid_degraded:
        blockers["hyperliquid_degraded_or_missing"] = 1
    if cross_venue_ev_rows <= 0:
        blockers["cross_venue_ev_missing"] = 1
    elif cross_venue_ev_available <= 0:
        blockers["cross_venue_ev_unavailable"] = 1
    if shadow_replay_rows <= 0:
        blockers["shadow_replay_missing"] = 1
    if not quote_book_freshness_ready and (
        quote_book_freshness_row_issue_counts or quote_book_freshness_bundle_issue_counts
    ):
        blockers["quote_book_freshness_not_ready"] = 1
    for issue in quote_book_freshness_row_issue_counts:
        blockers[f"polymarket_quote_book_{issue}"] = 1
    for issue in quote_book_freshness_bundle_issue_counts:
        blockers[f"polymarket_quote_book_bundle_{issue}"] = 1

    calibration_blockers = dict(blockers)
    min_calibration_shadow_replay_rows = 100
    min_calibration_cross_venue_ev_rows = 2000
    min_calibration_usable_bundles = 500
    if usable_bundles < min_calibration_usable_bundles:
        calibration_blockers["insufficient_polymarket_usable_bundles"] = 1
    if shadow_replay_rows < min_calibration_shadow_replay_rows:
        calibration_blockers["insufficient_shadow_replay_rows"] = 1
    if cross_venue_ev_rows < min_calibration_cross_venue_ev_rows:
        calibration_blockers["insufficient_cross_venue_ev_rows"] = 1

    status = "observe_sample_quality_ready_for_analysis" if not blockers else "observe_sample_quality_blocked_or_insufficient"
    calibration_status = "calibration_sample_ready" if not calibration_blockers else "calibration_sample_blocked_or_insufficient"
    usable_rate = round(usable_bundles / book_probe_attempts, 6) if book_probe_attempts > 0 else 0.0
    budget_utilization = round(book_probe_attempts / book_probe_budget, 6) if book_probe_budget > 0 else 0.0
    return {
        "observe_sample_quality_version": 1,
        "observe_sample_quality_schema": "observe_sample_quality_scorecard_v1",
        "observe_sample_quality_cycle_id": int(cycle_id),
        "observe_sample_quality_advisory_only": True,
        "observe_sample_quality_not_for_runtime_policy": True,
        "observe_sample_quality_runtime_policy_changed": False,
        "observe_sample_quality_live_execution_authorized": False,
        "observe_sample_quality_clob_submission_authorized": False,
        "observe_sample_quality_status": status,
        "observe_sample_quality_blocker_counts": {key: blockers[key] for key in sorted(blockers)},
        "observe_sample_quality_polymarket_usable_bundles": usable_bundles,
        "observe_sample_quality_polymarket_book_probe_attempts": book_probe_attempts,
        "observe_sample_quality_polymarket_book_probe_budget": book_probe_budget,
        "observe_sample_quality_polymarket_usable_bundle_rate": usable_rate,
        "observe_sample_quality_polymarket_book_probe_budget_utilization": budget_utilization,
        "observe_sample_quality_endpoint_error_total": endpoint_error_total,
        "observe_sample_quality_endpoint_error_counts": endpoint_error_counts,
        "observe_sample_quality_degradation_reasons": degradation_reasons,
        "observe_sample_quality_hyperliquid_rows": hyperliquid_rows,
        "observe_sample_quality_hyperliquid_degraded": hyperliquid_degraded,
        "observe_sample_quality_cross_venue_ev_rows": cross_venue_ev_rows,
        "observe_sample_quality_cross_venue_ev_available": cross_venue_ev_available,
        "observe_sample_quality_cross_venue_coverage_reason_counts": cross_venue_coverage_reason_counts,
        "observe_sample_quality_shadow_replay_rows": shadow_replay_rows,
        "observe_sample_quality_quote_book_freshness_row_count": _safe_count(
            scan_volume_summary.get("quote_book_freshness_row_count", 0)
        ),
        "observe_sample_quality_quote_book_freshness_bundle_count": _safe_count(
            scan_volume_summary.get("quote_book_freshness_bundle_count", 0)
        ),
        "observe_sample_quality_quote_book_freshness_row_issue_counts": quote_book_freshness_row_issue_counts,
        "observe_sample_quality_quote_book_freshness_bundle_issue_counts": quote_book_freshness_bundle_issue_counts,
        "observe_sample_quality_quote_book_freshness_max_age_seconds": _safe_float(
            scan_volume_summary.get("quote_book_freshness_max_age_seconds", 0.0),
            0.0,
        ),
        "observe_sample_quality_quote_book_freshness_staleness_threshold_seconds": _safe_float(
            scan_volume_summary.get("quote_book_freshness_staleness_threshold_seconds", 0.0),
            0.0,
        ),
        "observe_sample_quality_quote_book_freshness_ready": quote_book_freshness_ready,
        "observe_profitability_calibration_version": 1,
        "observe_profitability_calibration_schema": "observe_profitability_calibration_sample_v1",
        "observe_profitability_calibration_advisory_only": True,
        "observe_profitability_calibration_not_for_runtime_policy": True,
        "observe_profitability_calibration_runtime_policy_changed": False,
        "observe_profitability_calibration_live_execution_authorized": False,
        "observe_profitability_calibration_clob_submission_authorized": False,
        "observe_profitability_calibration_status": calibration_status,
        "observe_profitability_calibration_blocker_counts": {
            key: calibration_blockers[key] for key in sorted(calibration_blockers)
        },
        "observe_profitability_calibration_min_polymarket_usable_bundles": min_calibration_usable_bundles,
        "observe_profitability_calibration_min_shadow_replay_rows": min_calibration_shadow_replay_rows,
        "observe_profitability_calibration_min_cross_venue_ev_rows": min_calibration_cross_venue_ev_rows,
        "observe_profitability_calibration_cross_venue_ev_available": cross_venue_ev_available,
        "observe_profitability_calibration_cross_venue_coverage_reason_counts": cross_venue_coverage_reason_counts,
    }


def _build_cross_venue_coverage_reason_counts(
    *,
    hyperliquid_rows: int,
    hyperliquid_degraded: bool,
    cross_venue_ev_rows: int,
    cross_venue_ev_available: int,
    cross_venue_ev_summary: Mapping[str, Any],
) -> dict[str, int]:
    explicit_counts = _coerce_count_mapping(cross_venue_ev_summary.get("coverage_reason_counts", {}))
    if explicit_counts:
        return explicit_counts
    if hyperliquid_rows <= 0 or hyperliquid_degraded:
        return {"no_hyperliquid_rows": 1}
    if cross_venue_ev_rows <= 0:
        source_pairs = _safe_count(cross_venue_ev_summary.get("source_pair_count", 0))
        source_exact_pairs = _safe_count(cross_venue_ev_summary.get("source_exact_pair_count", 0))
        if source_pairs <= 0:
            return {"no_cross_venue_pairs": 1}
        if source_exact_pairs <= 0:
            return {"no_exact_equivalence": 1}
        return {"no_cross_venue_ev_rows": 1}
    if cross_venue_ev_available <= 0:
        blocked_counts = _coerce_count_mapping(cross_venue_ev_summary.get("blocked_reason_counts", {}))
        if blocked_counts:
            return {key: blocked_counts[key] for key in sorted(blocked_counts)}
        return {"no_positive_after_cost_edge": 1}
    return {}


def _normalized_blockers(values: Iterable[str]) -> tuple[str, ...]:
    blockers: list[str] = []
    seen: set[str] = set()
    for value in values:
        normalized = str(value).strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        blockers.append(normalized)
    return tuple(blockers)


def _monetization_segment_id(family: str) -> str:
    return f"family:{family or 'unknown'}"


def _forecast_policy_observation_key(row: ShadowTradeObservation) -> str:
    candidate_key = _candidate_evidence_text(row.candidate_key)
    prefix = f"{_RELAXED_PAPER_DISCOVERY_PREFIX}|"
    if candidate_key.startswith(prefix):
        return candidate_key[len(prefix) :]
    return candidate_key


def _forecast_policy_non_forecast_blockers(evidence_row: Mapping[str, Any]) -> tuple[str, ...]:
    blockers = []
    for field in ("governance_reasons", "promotion_block_reasons", "validation_overlay_reasons"):
        for reason in _candidate_evidence_strings(evidence_row.get(field)):
            normalized = reason.strip()
            if normalized and not normalized.startswith("forecast_"):
                blockers.append(normalized)
    return tuple(dict.fromkeys(blockers))


def _forecast_policy_memberships(
    observations: list[ShadowTradeObservation],
    candidate_evidence: list[dict[str, Any]],
    *,
    promote_threshold: float,
) -> dict[str, tuple[str, ...]]:
    evidence_by_key = {_candidate_evidence_text(row.get("candidate_key")): row for row in candidate_evidence}
    memberships: dict[str, tuple[str, ...]] = {}
    score_threshold = max(0.0, min(1.0, _safe_float(promote_threshold, 0.8)))
    for observation in observations:
        raw_key = _candidate_evidence_text(observation.candidate_key)
        evidence_key = _forecast_policy_observation_key(observation)
        if not raw_key:
            continue
        evidence_row = evidence_by_key.get(evidence_key)
        if evidence_row is None:
            memberships[raw_key] = ("current_policy",)
            continue
        policies: list[str] = []
        source_type = _shadow_distribution_source_type(observation)
        if source_type == "shadow_trade_observation":
            policies.append("current_policy")
        non_forecast_blockers = _forecast_policy_non_forecast_blockers(evidence_row)
        score_without_forecast = max(
            0.0,
            min(
                1.0,
                _safe_float(evidence_row.get("base_validation_score"), 0.0)
                - max(0.0, _safe_float(evidence_row.get("semantic_penalty"), 0.0)),
            ),
        )
        forecast_only_candidate = not non_forecast_blockers and score_without_forecast >= score_threshold
        if forecast_only_candidate:
            policies.append("no_forecast_gate")
        tier = _candidate_evidence_text(evidence_row.get("forecast_shadow_tier", "")).lower()
        if forecast_only_candidate and tier == "robust" and _safe_bool(evidence_row.get("shadow_promotion_eligible", False), False):
            policies.append("family_only_forecast_gate")
            policies.append("hybrid_forecast")
        if forecast_only_candidate and _open_unit_probability(observation.market_prior) is not None:
            policies.append("market_prior_only")
        if policies:
            memberships[raw_key] = tuple(dict.fromkeys(policies))
    return memberships


def _build_forecast_policy_shadow_pnl_cycle_summary(
    observations: list[ShadowTradeObservation],
    candidate_evidence: list[dict[str, Any]],
    *,
    promote_threshold: float = 0.8,
    min_resolved_or_markout_samples: int = 50,
) -> dict[str, Any]:
    memberships = _forecast_policy_memberships(
        observations,
        candidate_evidence,
        promote_threshold=promote_threshold,
    )
    payload = build_forecast_policy_shadow_pnl_counterfactual(
        observations,
        policy_memberships=memberships,
        min_resolved_or_markout_samples=max(1, int(min_resolved_or_markout_samples)),
    )
    return {
        **payload,
        "forecast_policy_pnl_counterfactual_policy_metadata_count": len(memberships),
        "forecast_policy_pnl_counterfactual_missing_policy_metadata_count": max(0, len(observations) - len(memberships)),
    }


def _build_monetization_scorecard_summary(
    observations: list[ShadowTradeObservation],
    *,
    min_shadow_trade_candidates: int = 100,
    min_resolved_or_markout_samples: int = 50,
    intended_live_order_size: float = 1.0,
    max_drawdown_risk_cap: float = 0.0,
    live_readiness_blockers: Iterable[str] = ("live_readiness_not_evaluated",),
) -> dict[str, Any]:
    blockers = _normalized_blockers(live_readiness_blockers)
    scorecards = build_family_profitability_scorecards(
        observations,
        config=ProfitabilityScorecardConfig(
            min_shadow_trade_candidates=max(1, int(min_shadow_trade_candidates)),
            min_resolved_or_markout_samples=max(1, int(min_resolved_or_markout_samples)),
            intended_live_order_size=max(0.0, _safe_float(intended_live_order_size, 1.0)),
            max_drawdown_risk_cap=max(0.0, _safe_float(max_drawdown_risk_cap, 0.0)),
            live_readiness_blockers=blockers,
        ),
    )
    segments: list[dict[str, Any]] = []
    for scorecard in scorecards:
        row = dict(scorecard.to_dict())
        row["segment_id"] = _monetization_segment_id(scorecard.family)
        row["segment_kind"] = "family"
        row["live_readiness_blockers"] = list(blockers)
        segments.append(row)

    def _segments_for(label: str) -> list[str]:
        return [str(row["segment_id"]) for row in segments if row.get("profitability_label") == label]

    observed_rows = [row for row in observations if row.observation_status == "observed"]
    return {
        "monetization_scorecard_version": 1,
        "monetization_scorecard_schema_version": "monetization_family_segment_scorecard_v1",
        "monetization_advisory_only": True,
        "monetization_not_for_runtime_policy": True,
        "monetization_policy": "paper_shadow_scorecard_only",
        "monetization_live_readiness_blockers": list(blockers),
        "monetization_min_shadow_trade_candidates": max(1, int(min_shadow_trade_candidates)),
        "monetization_min_resolved_or_markout_samples": max(1, int(min_resolved_or_markout_samples)),
        "monetization_shadow_observation_count": len(observations),
        "monetization_trade_candidate_count": len(observed_rows),
        "monetization_segment_count": len(segments),
        "monetization_candidate_segments": segments,
        "monetization_candidate_live_canary_segments": _segments_for("candidate_live_canary"),
        "monetization_positive_watch_segments": _segments_for("positive_watch"),
        "monetization_negative_edge_segments": _segments_for("negative_edge_kill"),
        "monetization_noisy_monitor_segments": _segments_for("noisy_monitor"),
        "monetization_insufficient_evidence_segments": _segments_for("insufficient_evidence"),
    }


def _open_unit_probability(raw: Any) -> float | None:
    value = _safe_float(raw, math.nan)
    if math.isfinite(value) and 0.0 < value < 1.0:
        return value
    return None


def _shadow_distribution_probability(row: ShadowTradeObservation) -> tuple[float | None, str]:
    for field_name in ("hybrid_probability", "predicted_probability", "model_probability", "forecast_probability"):
        value = _open_unit_probability(getattr(row, field_name, None))
        if value is not None:
            return value, field_name
    return None, "missing"


def _shadow_distribution_reference_price(row: ShadowTradeObservation) -> float | None:
    for raw in (row.entry_price, row.simulated_fill_price, row.mid_price):
        value = _safe_float(raw, math.nan)
        if math.isfinite(value) and 0.0 < value < 1.0:
            return round(value, 6)
    return None


def _shadow_distribution_source_type(row: ShadowTradeObservation) -> str:
    event_type = _candidate_evidence_text(row.event_type).lower()
    candidate_key = _candidate_evidence_text(row.candidate_key)
    if event_type == "relaxed_paper_discovery_selected" or candidate_key.startswith(f"{_RELAXED_PAPER_DISCOVERY_PREFIX}|"):
        return "relaxed_paper_shadow_observation"
    return "shadow_trade_observation"


def _shadow_distribution_decision(row: ShadowTradeObservation) -> str:
    source_type = _shadow_distribution_source_type(row)
    if source_type == "relaxed_paper_shadow_observation":
        return "relaxed_paper_discovery"
    event_type = _candidate_evidence_text(row.event_type)
    return event_type or "shadow_observation"


def _shadow_distribution_markout_values(row: ShadowTradeObservation) -> dict[str, float]:
    values: dict[str, float] = {}
    for horizon, field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON:
        value = _safe_float(getattr(row, field_name), math.nan)
        if math.isfinite(value):
            values[horizon] = round(value, 6)
    return values


def _shadow_distribution_markout_statuses(row: ShadowTradeObservation) -> dict[str, str]:
    return dict(_shadow_markout_status_by_horizon(row))


def _shadow_outcome_ev_diagnostics(row: ShadowTradeObservation, *, entry_cost_bps: float) -> dict[str, Any]:
    markouts = _shadow_distribution_markout_values(row)
    if not markouts:
        return {
            "version": 1,
            "advisory_only": True,
            "compare_only": True,
            "not_for_runtime_policy": True,
            "status": "missing_observed_markout",
            "observed_horizons": [],
            "entry_cost_bps": round(max(0.0, entry_cost_bps), 6),
            "markout_bps_by_horizon": {},
            "net_markout_after_entry_cost_bps_by_horizon": {},
            "positive_after_entry_cost_by_horizon": {},
            "best_observed_horizon": None,
            "best_net_markout_after_entry_cost_bps": None,
            "best_positive_after_entry_cost": None,
        }

    cost_bps = round(max(0.0, entry_cost_bps), 6)
    net_by_horizon = {horizon: round(markout - cost_bps, 6) for horizon, markout in markouts.items()}
    positive_by_horizon = {horizon: net_value > 0.0 for horizon, net_value in net_by_horizon.items()}
    best_horizon = max(net_by_horizon, key=lambda horizon: net_by_horizon[horizon])
    return {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "status": "observed_markout_proxy_available",
        "observed_horizons": list(markouts),
        "entry_cost_bps": cost_bps,
        "markout_bps_by_horizon": markouts,
        "net_markout_after_entry_cost_bps_by_horizon": net_by_horizon,
        "positive_after_entry_cost_by_horizon": positive_by_horizon,
        "best_observed_horizon": best_horizon,
        "best_net_markout_after_entry_cost_bps": net_by_horizon[best_horizon],
        "best_positive_after_entry_cost": positive_by_horizon[best_horizon],
    }


def _optional_shadow_float(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _shadow_distribution_quote_age_seconds(row: ShadowTradeObservation) -> float | None:
    explicit = _optional_shadow_float(getattr(row, "quote_age_seconds", None))
    if explicit is not None:
        return explicit
    book_ts = _optional_shadow_float(getattr(row, "book_ts", None))
    entry_ts = _optional_shadow_float(getattr(row, "entry_ts", None))
    if book_ts is None or entry_ts is None:
        return None
    return round(entry_ts - book_ts, 6)


def _shadow_distribution_capacity_divergence_bps(capacity_p10: float | None, max_safe_order_size: float | None) -> float | None:
    if capacity_p10 is None or max_safe_order_size is None:
        return None
    if capacity_p10 < 0.0 or max_safe_order_size < 0.0:
        return None
    if max_safe_order_size == 0.0:
        return 0.0 if capacity_p10 == 0.0 else None
    return round(abs(capacity_p10 - max_safe_order_size) / max_safe_order_size * 10_000.0, 6)


def _shadow_distribution_expected_value_diagnostics(
    row: ShadowTradeObservation,
    *,
    trade_side: str,
    reference_price: float | None,
    probability: float | None,
    spread_cost_probability_bps: float | None,
    capacity_notional: float | None,
) -> dict[str, Any]:
    probability_available = probability is not None
    fee_bps = _optional_shadow_float(getattr(row, "fees_bps", None))
    if (fee_bps is None or fee_bps <= 0.0) and row.executable_notional > 0.0 and row.fee_notional > 0.0:
        fee_bps = (row.fee_notional / row.executable_notional) * 10_000.0
    adverse_selection_bps = _optional_shadow_float(getattr(row, "adverse_selection_bps", None))
    quote_age_seconds = _shadow_distribution_quote_age_seconds(row)
    max_quote_age_seconds = _optional_shadow_float(getattr(row, "max_quote_age_seconds", None)) or 300.0
    quote_freshness_ready = quote_age_seconds is not None and quote_age_seconds >= 0.0 and (
        max_quote_age_seconds is None or max_quote_age_seconds <= 0.0 or quote_age_seconds <= max_quote_age_seconds
    )
    quote_freshness_blocker = "missing_quote_freshness" if quote_age_seconds is None else "stale_quote_freshness"

    economic_input_blockers: list[str] = []
    if fee_bps is None or fee_bps < 0.0:
        economic_input_blockers.append("missing_fee_bps")
    if spread_cost_probability_bps is None or spread_cost_probability_bps < 0.0:
        economic_input_blockers.append("missing_spread_slippage_bps")
    if adverse_selection_bps is None or adverse_selection_bps < 0.0:
        economic_input_blockers.append("missing_adverse_selection_evidence")
    if capacity_notional is None or capacity_notional <= 0.0:
        economic_input_blockers.append("missing_capacity_notional")
    if not quote_freshness_ready:
        economic_input_blockers.append(quote_freshness_blocker)
    economics_evidence_complete = not economic_input_blockers

    fee_cost_bps = (
        round(max(0.0, reference_price) * max(0.0, fee_bps), 6)
        if reference_price is not None and fee_bps is not None
        else None
    )
    execution_cost_bps = (
        round(fee_cost_bps + spread_cost_probability_bps, 6)
        if fee_cost_bps is not None and spread_cost_probability_bps is not None
        else None
    )
    adverse_selection_cost_bps = (
        round(max(0.0, reference_price) * max(0.0, adverse_selection_bps), 6)
        if reference_price is not None and adverse_selection_bps is not None
        else None
    )
    total_probability_cost_bps = (
        round(execution_cost_bps + adverse_selection_cost_bps, 6)
        if execution_cost_bps is not None and adverse_selection_cost_bps is not None and economics_evidence_complete
        else None
    )

    gross_edge_bps: float | None = None
    break_even_probability: float | None = None
    probability_margin_bps: float | None = None
    net_ev_bps: float | None = None
    positive_after_cost: bool | None = None
    if probability_available and reference_price is not None and probability is not None and trade_side in {"buy", "sell"}:
        gross_edge = probability - reference_price if trade_side == "buy" else reference_price - probability
        gross_edge_bps = round(gross_edge * 10_000.0, 6)
        if economics_evidence_complete and total_probability_cost_bps is not None:
            total_cost_probability = total_probability_cost_bps / 10_000.0
            break_even_probability = round(
                reference_price + total_cost_probability
                if trade_side == "buy"
                else reference_price - total_cost_probability,
                8,
            )
            probability_margin = (
                probability - break_even_probability if trade_side == "buy" else break_even_probability - probability
            )
            probability_margin_bps = round(probability_margin * 10_000.0, 6)
            net_ev_bps = probability_margin_bps
            positive_after_cost = net_ev_bps > 0.0

    unavailable_reasons: list[str] = []
    if not probability_available:
        unavailable_reasons.append("missing_probability")
    if economic_input_blockers:
        unavailable_reasons.append("missing_economic_input_evidence")
    status = (
        "shadow_observation_distribution"
        if probability_available and economics_evidence_complete
        else "missing_probability"
        if not probability_available
        else "missing_economic_input_evidence"
    )

    return {
        "version": 1,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "status": status,
        "price": reference_price,
        "probability": round(probability, 8) if probability_available and probability is not None else None,
        "probability_ev_available": probability_available and economics_evidence_complete,
        "economics_evidence_complete": economics_evidence_complete,
        "economic_input_blockers": economic_input_blockers,
        "unavailable_reasons": unavailable_reasons,
        "fee_bps": round(fee_bps, 6) if fee_bps is not None else None,
        "fee_cost_bps": fee_cost_bps,
        "spread_cost_probability_bps": round(spread_cost_probability_bps, 6) if spread_cost_probability_bps is not None else None,
        "execution_cost_bps": execution_cost_bps,
        "adverse_selection_bps": round(adverse_selection_bps, 6) if adverse_selection_bps is not None else None,
        "adverse_selection_source": "explicit" if adverse_selection_bps is not None else "missing",
        "adverse_selection_cost_bps": adverse_selection_cost_bps,
        "capacity_notional": round(capacity_notional, 6) if capacity_notional is not None else None,
        "capacity_source": "shadow_observation_depth" if capacity_notional is not None and capacity_notional > 0.0 else "missing",
        "quote_freshness_ready": quote_freshness_ready,
        "quote_freshness_source": "quote_age_seconds" if quote_age_seconds is not None else "missing",
        "quote_age_seconds": round(quote_age_seconds, 6) if quote_age_seconds is not None else None,
        "max_quote_age_seconds": round(max_quote_age_seconds, 6) if max_quote_age_seconds is not None else None,
        "total_probability_cost_bps": total_probability_cost_bps,
        "break_even_probability": break_even_probability,
        "probability_margin_bps": probability_margin_bps,
        "gross_edge_bps": gross_edge_bps,
        "net_ev_bps": net_ev_bps,
        "positive_after_cost": positive_after_cost,
        "net_entry_edge_bps": round(_safe_float(row.net_entry_edge_bps, 0.0), 6),
    }


def _monetization_candidate_distribution_row(row: ShadowTradeObservation) -> dict[str, Any] | None:
    family = _candidate_evidence_text(row.family) or "unknown"
    candidate_key = _candidate_evidence_text(row.candidate_key)
    market_id = _candidate_evidence_text(row.market_id)
    token_id = _normalize_token_id(row.token_id)
    trade_side = _candidate_evidence_text(row.trade_side).lower()
    if row.observation_status != "observed" or not candidate_key or not family:
        return None
    if trade_side not in {"buy", "sell"}:
        return None

    reference_price = _shadow_distribution_reference_price(row)
    condition_id = _candidate_evidence_text(row.condition_id)
    probability, probability_source = _shadow_distribution_probability(row)
    probability_available = probability is not None
    source_type = _shadow_distribution_source_type(row)
    raw_spread_cost_bps = _optional_shadow_float(getattr(row, "spread_slippage_bps", None))
    spread_cost_bps = max(0.0, raw_spread_cost_bps) if raw_spread_cost_bps is not None else None
    requested_notional = max(0.0, _safe_float(row.requested_notional, 0.0))
    executable_notional = max(0.0, _safe_float(row.executable_notional, 0.0))
    capacity_notional = max(0.0, _safe_float(row.capacity_notional, 0.0))
    if capacity_notional <= 0.0:
        capacity_notional = max(0.0, _safe_float(row.ask_depth_notional if trade_side == "buy" else row.bid_depth_notional, 0.0))
    if capacity_notional <= 0.0:
        capacity_notional = max(0.0, _safe_float(row.book_depth_notional, 0.0))
    executable_fill_ratio = round(executable_notional / requested_notional, 6) if requested_notional > 0.0 else None
    depth_utilization = round(requested_notional / capacity_notional, 6) if capacity_notional > 0.0 else None
    expected_value_diagnostics = _shadow_distribution_expected_value_diagnostics(
        row,
        trade_side=trade_side,
        reference_price=reference_price,
        probability=probability,
        spread_cost_probability_bps=spread_cost_bps,
        capacity_notional=capacity_notional if capacity_notional > 0.0 else None,
    )
    quote_age_seconds = _shadow_distribution_quote_age_seconds(row)
    max_quote_age_seconds = _optional_shadow_float(getattr(row, "max_quote_age_seconds", None)) or 300.0
    max_safe_order_size = executable_notional if executable_notional >= 0.0 else None
    capacity_notional_p10 = max_safe_order_size
    capacity_divergence_bps = _shadow_distribution_capacity_divergence_bps(
        capacity_notional_p10,
        max_safe_order_size,
    )
    return {
        "candidate_key": candidate_key,
        "cycle_id": int(row.cycle_id),
        "family": family,
        "segment_id": _monetization_segment_id(family),
        "market_id": market_id,
        "token_id": token_id,
        "condition_id": condition_id,
        "trade_side": trade_side,
        "source_type": source_type,
        "candidate_distribution_source": source_type,
        "decision": _shadow_distribution_decision(row),
        "reference_price": reference_price,
        "entry_price": reference_price,
        "requested_notional": round(requested_notional, 6),
        "executable_notional": round(executable_notional, 6),
        "executable_fill_ratio": executable_fill_ratio,
        "capacity_notional": round(capacity_notional, 6),
        "depth_utilization": depth_utilization,
        "spread_bps": round(max(0.0, _safe_float(row.spread_bps, 0.0)), 6),
        "bid_depth_notional": round(max(0.0, _safe_float(row.bid_depth_notional, 0.0)), 6),
        "ask_depth_notional": round(max(0.0, _safe_float(row.ask_depth_notional, 0.0)), 6),
        "book_depth_notional": round(max(0.0, _safe_float(row.book_depth_notional, 0.0)), 6),
        "book_timestamp_utc": _candidate_evidence_text(getattr(row, "book_ts", "")),
        "quote_age_seconds": round(quote_age_seconds, 6) if quote_age_seconds is not None else None,
        "max_quote_age_seconds": round(max_quote_age_seconds, 6) if max_quote_age_seconds is not None else None,
        "max_safe_order_size": round(max_safe_order_size, 6) if max_safe_order_size is not None else None,
        "capacity_notional_p10": round(capacity_notional_p10, 6) if capacity_notional_p10 is not None else None,
        "capacity_divergence_bps": round(capacity_divergence_bps, 6) if capacity_divergence_bps is not None else None,
        "expected_limit_price": reference_price,
        "shadow_expected_fill_price": reference_price,
        "paper_simulated_fill_price": reference_price,
        "live_observed_fill_price": None,
        "spread_at_decision_bps": round(max(0.0, _safe_float(row.spread_bps, 0.0)), 6),
        "spread_at_submit_bps": round(max(0.0, _safe_float(row.spread_bps, 0.0)), 6),
        "slippage_delta_bps": 0.0,
        "adverse_selection_delta_bps": 0.0,
        "rejection_reason": None,
        "cancel_replace_status": "not_applicable_paper_only",
        "post_trade_markout_price": reference_price,
        "live_vs_shadow_mode": "paper_only_pre_live",
        "fill_capacity_advisory_only": True,
        "fill_capacity_not_for_runtime_policy": True,
        "expected_value_input_diagnostics": {
            "price_available": reference_price is not None,
            "probability_available": probability_available,
            "probability_source": probability_source,
        },
        "expected_value_diagnostics": expected_value_diagnostics,
        "shadow_outcome_ev_diagnostics": _shadow_outcome_ev_diagnostics(row, entry_cost_bps=spread_cost_bps or 0.0),
        "markout_mean_bps_by_horizon": _shadow_distribution_markout_values(row),
        "markout_status_by_horizon": _shadow_distribution_markout_statuses(row),
        "promotion_block_reasons": list(row.blocked_reasons),
        "validation_overlay_reasons": [],
        "monetization_granularity": "shadow_observation_distribution_only",
        "advisory_only": True,
        "not_for_runtime_policy": True,
    }


def _limit_monetization_distribution_rows(rows: list[dict[str, Any]], *, max_rows: int) -> list[dict[str, Any]]:
    if max_rows <= 0 or len(rows) <= max_rows:
        return rows
    by_family: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_family.setdefault(str(row.get("family", "unknown")), []).append(row)
    limited: list[dict[str, Any]] = []
    family_names = sorted(by_family)
    while len(limited) < max_rows and family_names:
        next_family_names: list[str] = []
        for family in family_names:
            bucket = by_family[family]
            if bucket and len(limited) < max_rows:
                limited.append(bucket.pop(0))
            if bucket:
                next_family_names.append(family)
        family_names = next_family_names
    return sorted(limited, key=_monetization_distribution_sort_key)


def _monetization_distribution_sort_key(row: Mapping[str, Any]) -> tuple[str, str, str, str, int]:
    return (
        str(row.get("family", "")),
        str(row.get("trade_side", "")),
        str(row.get("source_type", "")),
        str(row.get("candidate_key", "")),
        _safe_count(row.get("cycle_id"), 0),
    )


def _monetization_distribution_identifier_coverage(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    candidate_count = len(rows)
    token_available = sum(1 for row in rows if _normalize_token_id(row.get("token_id", "")))
    condition_available = sum(1 for row in rows if _candidate_evidence_text(row.get("condition_id", "")))
    token_missing = max(0, candidate_count - token_available)
    condition_missing = max(0, candidate_count - condition_available)
    if token_available <= 0 and condition_available <= 0:
        readiness_label = "missing_token_and_condition"
    elif token_available <= 0:
        readiness_label = "missing_token_id_asset_id"
    elif condition_available <= 0:
        readiness_label = "missing_condition_id"
    elif token_missing > 0 or condition_missing > 0:
        readiness_label = "partial_identifier_coverage"
    else:
        readiness_label = "token_and_condition_ready"
    return {
        "candidate_count": candidate_count,
        "token_id_available_count": token_available,
        "token_id_missing_count": token_missing,
        "condition_id_available_count": condition_available,
        "condition_id_missing_count": condition_missing,
        "readiness_label": readiness_label,
    }


def _build_monetization_candidate_distribution_summary(
    observations: list[ShadowTradeObservation],
    *,
    max_rows: int = _MONETIZATION_CANDIDATE_DISTRIBUTION_MAX_ROWS,
) -> dict[str, Any]:
    rows = [row for observation in observations if (row := _monetization_candidate_distribution_row(observation)) is not None]
    rows.sort(key=_monetization_distribution_sort_key)
    family_counts: dict[str, int] = {}
    for row in rows:
        family = str(row.get("family", "unknown")) or "unknown"
        family_counts[family] = family_counts.get(family, 0) + 1
    limited_rows = _limit_monetization_distribution_rows(rows, max_rows=max(0, int(max_rows)))
    return {
        "monetization_candidate_distribution_version": 1,
        "monetization_candidate_distribution_advisory_only": True,
        "monetization_candidate_distribution_not_for_runtime_policy": True,
        "monetization_candidate_distribution_granularity": "shadow_observation_distribution_only",
        "monetization_candidate_distribution_count": len(rows),
        "monetization_candidate_distribution_row_count": len(limited_rows),
        "monetization_candidate_distribution_truncated": len(limited_rows) < len(rows),
        "monetization_candidate_distribution_max_rows": max(0, int(max_rows)),
        "monetization_candidate_distribution_family_counts": _sorted_count_items(family_counts),
        "monetization_candidate_distribution_identifier_coverage": _monetization_distribution_identifier_coverage(rows),
        "monetization_candidate_distribution_limited_identifier_coverage": _monetization_distribution_identifier_coverage(
            limited_rows
        ),
        "monetization_candidate_distribution_rows": limited_rows,
    }


def _build_shadow_markout_enrichment_summary(
    *,
    prior_observations: list[ShadowTradeObservation],
    price_observations: list[ShadowPriceObservation],
    enriched_observations: list[ShadowTradeObservation],
) -> dict[str, Any]:
    observed_by_horizon: dict[str, int] = {}
    status_counts_by_horizon: dict[str, dict[str, int]] = {}
    observed_markout_count = 0

    for row in enriched_observations:
        statuses = _shadow_markout_status_by_horizon(row)
        for horizon, field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON:
            status = str(statuses.get(horizon, "")).strip()
            if status:
                horizon_counts = status_counts_by_horizon.setdefault(horizon, {})
                horizon_counts[status] = horizon_counts.get(status, 0) + 1
            value = getattr(row, field_name)
            if status == "observed" and value is not None and math.isfinite(value):
                observed_by_horizon[horizon] = observed_by_horizon.get(horizon, 0) + 1
                observed_markout_count += 1

    return {
        "shadow_markout_enrichment_version": 1,
        "shadow_markout_price_observation_count": len(price_observations),
        "shadow_markout_prior_observation_count": len(prior_observations),
        "shadow_markout_enriched_prior_observation_count": len(enriched_observations),
        "shadow_markout_enriched_prior_observed_markout_count": observed_markout_count,
        "shadow_markout_enriched_prior_observed_by_horizon": {
            horizon: observed_by_horizon[horizon]
            for horizon, _field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON
            if horizon in observed_by_horizon
        },
        "shadow_markout_enriched_prior_status_counts_by_horizon": {
            horizon: {status: counts[status] for status in sorted(counts)}
            for horizon, counts in status_counts_by_horizon.items()
        },
    }


def _build_shadow_price_observations(scan_rows: list[dict[str, Any]], *, observed_ts: float) -> list[ShadowPriceObservation]:
    observations: list[ShadowPriceObservation] = []
    for row in scan_rows:
        market_id = str(row.get("market_id", "")).strip()
        token_id = _normalize_token_id(row.get("token_id", ""))
        price = _safe_float(row.get("reference_price", math.nan), math.nan)
        if not market_id or not token_id or not math.isfinite(price):
            continue
        observations.append(
            ShadowPriceObservation(
                market_id=market_id,
                token_id=token_id,
                observed_ts=observed_ts,
                price=price,
                source="scan_reference_price",
            )
        )
    return observations


def _shadow_markout_status_by_horizon(row: ShadowTradeObservation) -> dict[str, str]:
    statuses = row.markout_status_by_horizon
    if isinstance(statuses, Mapping):
        return {str(horizon): str(status) for horizon, status in statuses.items() if str(horizon) and str(status)}
    out: dict[str, str] = {}
    for item in statuses:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            horizon = str(item[0]).strip()
            status = str(item[1]).strip()
            if horizon and status:
                out[horizon] = status
    return out


def _shadow_observation_identity(row: ShadowTradeObservation) -> tuple[object, ...]:
    candidate_key = str(row.candidate_key).strip()
    if candidate_key:
        return (row.cycle_id, candidate_key)
    return (row.cycle_id, row.family, row.market_id, row.token_id, row.trade_side)


def _shadow_execution_replay_observations_by_artifact_cycle(
    *,
    current_cycle_id: int,
    current_observations: list[ShadowTradeObservation],
    prior_observations: list[ShadowTradeObservation],
    enriched_prior_observations: list[ShadowTradeObservation],
) -> dict[int, list[ShadowTradeObservation]]:
    """Rows to persist into advisory replay artifacts, keyed by artifact cycle.

    Current-cycle promoted observations are written immediately. Delayed markout
    enrichments must be written back to their original cycle artifacts because the
    strict loader rejects rows whose row cycle_id does not match the artifact cycle_id.
    """
    by_cycle: dict[int, dict[tuple[object, ...], ShadowTradeObservation]] = {
        int(current_cycle_id): {
            _shadow_observation_identity(row): row
            for row in current_observations
        }
    }
    affected_prior_cycles = {int(row.cycle_id) for row in enriched_prior_observations}
    latest_enriched_by_identity = {_shadow_observation_identity(row): row for row in enriched_prior_observations}
    for row in prior_observations:
        cycle_id = int(row.cycle_id)
        if cycle_id not in affected_prior_cycles:
            continue
        identity = _shadow_observation_identity(row)
        by_cycle.setdefault(cycle_id, {})[identity] = latest_enriched_by_identity.get(identity, row)
    for row in enriched_prior_observations:
        by_cycle.setdefault(int(row.cycle_id), {})[_shadow_observation_identity(row)] = row
    return {
        cycle_id: sorted(
            rows.values(),
            key=lambda row: (
                int(row.cycle_id),
                str(row.candidate_key),
                str(row.family),
                str(row.market_id),
                str(row.token_id),
            ),
        )
        for cycle_id, rows in sorted(by_cycle.items())
    }


def _merge_shadow_observations_for_monetization(
    *groups: list[ShadowTradeObservation],
) -> list[ShadowTradeObservation]:
    by_identity: dict[tuple[object, ...], ShadowTradeObservation] = {}
    for rows in groups:
        for row in rows:
            by_identity[_shadow_observation_identity(row)] = row
    return sorted(
        by_identity.values(),
        key=lambda row: (
            int(row.cycle_id),
            str(row.candidate_key),
            str(row.family),
            str(row.market_id),
            str(row.token_id),
        ),
    )


def _monetization_live_readiness_blockers(config: CycleRunnerConfig) -> tuple[str, ...]:
    blockers: list[str] = []
    mode = str(config.execution_mode).strip().lower()
    if mode != "live_canary":
        blockers.append("execution_mode_not_live_canary")
    if not bool(config.enable_live):
        blockers.append("enable_live_false")
    if bool(config.kill_switch):
        blockers.append("kill_switch_enabled")
    if bool(config.executor_dry_run):
        blockers.append("executor_dry_run")
    if bool(config.executor_force_block):
        blockers.append("executor_force_block")
    if not bool(config.resting_order_lifecycle_ready):
        blockers.append("resting_order_lifecycle_not_ready")
    return _normalized_blockers(blockers)


def _shadow_markout_signature(row: ShadowTradeObservation) -> tuple[tuple[tuple[str, float | None], ...], tuple[tuple[str, str], ...]]:
    values = tuple((horizon, getattr(row, field_name)) for horizon, field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON)
    statuses = tuple(sorted(_shadow_markout_status_by_horizon(row).items()))
    return values, statuses


def _shadow_enrichment_score(row: ShadowTradeObservation, source_index: int) -> tuple[int, int, int]:
    statuses = _shadow_markout_status_by_horizon(row)
    observed_markouts = sum(1 for status in statuses.values() if status == "observed")
    return (observed_markouts, len(statuses), source_index)


def _has_new_observed_markout(
    original: ShadowTradeObservation,
    updated: ShadowTradeObservation,
) -> bool:
    original_statuses = _shadow_markout_status_by_horizon(original)
    updated_statuses = _shadow_markout_status_by_horizon(updated)
    for horizon, field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON:
        if original_statuses.get(horizon) == "observed":
            continue
        if updated_statuses.get(horizon) != "observed":
            continue
        value = getattr(updated, field_name)
        if value is not None and math.isfinite(value):
            return True
    return False


def _merge_shadow_markout_enrichment(
    original: ShadowTradeObservation,
    updated: ShadowTradeObservation,
) -> ShadowTradeObservation:
    original_statuses = _shadow_markout_status_by_horizon(original)
    merged_statuses = _shadow_markout_status_by_horizon(updated)
    replacements: dict[str, float | None] = {}
    for horizon, field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON:
        original_value = getattr(original, field_name)
        if original_statuses.get(horizon) == "observed" and original_value is not None:
            replacements[field_name] = original_value
            merged_statuses[horizon] = "observed"
        else:
            replacements[field_name] = getattr(updated, field_name)
    ordered_statuses = tuple(
        (horizon, merged_statuses[horizon])
        for horizon, _field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON
        if horizon in merged_statuses
    )
    known_horizons = {horizon for horizon, _field_name in _SHADOW_MARKOUT_FIELDS_BY_HORIZON}
    extra_statuses = tuple(
        (horizon, merged_statuses[horizon])
        for horizon in sorted(set(merged_statuses) - known_horizons)
    )
    return replace(updated, **replacements, markout_status_by_horizon=ordered_statuses + extra_statuses)


def _enrich_prior_shadow_trade_observations(
    prior_observations: list[ShadowTradeObservation],
    price_observations: list[ShadowPriceObservation],
    *,
    current_cycle_id: int,
) -> list[ShadowTradeObservation]:
    if not prior_observations or not price_observations:
        return []

    existing_signatures = {
        (_shadow_observation_identity(row), _shadow_markout_signature(row))
        for row in prior_observations
    }
    best_prior_by_identity: dict[tuple[object, ...], tuple[tuple[int, int, int], ShadowTradeObservation]] = {}
    for source_index, row in enumerate(prior_observations):
        if row.cycle_id == current_cycle_id or row.observation_status != "observed":
            continue
        identity = _shadow_observation_identity(row)
        scored = (_shadow_enrichment_score(row, source_index), row)
        if identity not in best_prior_by_identity or scored[0] >= best_prior_by_identity[identity][0]:
            best_prior_by_identity[identity] = scored

    enriched: list[ShadowTradeObservation] = []
    for _score, row in best_prior_by_identity.values():
        updated = apply_markouts_to_shadow_observation(row, price_observations)
        merged = _merge_shadow_markout_enrichment(row, updated)
        if not _has_new_observed_markout(row, merged):
            continue
        original_signature = _shadow_markout_signature(row)
        merged_signature = _shadow_markout_signature(merged)
        signature_key = (_shadow_observation_identity(merged), merged_signature)
        if merged_signature == original_signature or signature_key in existing_signatures:
            continue
        enriched.append(merged)
        existing_signatures.add(signature_key)
    return enriched


def _candidate_evidence_text(raw: Any) -> str:
    return str(raw).strip() if raw is not None else ""


def _candidate_evidence_strings(raw: Any) -> list[str]:
    if raw is None:
        return []
    sort_values = False
    if isinstance(raw, (str, bytes, bytearray)):
        values = (raw,)
    elif isinstance(raw, (set, frozenset)):
        values = tuple(raw)
        sort_values = True
    elif isinstance(raw, (list, tuple)):
        values = tuple(raw)
    else:
        values = (raw,)

    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _candidate_evidence_text(value)
        if text and text not in seen:
            seen.add(text)
            result.append(text)
    return sorted(result) if sort_values else result


def _candidate_evidence_key(*, family: str, market_id: str, token_id: str, trade_side: str, hypothesis_id: str) -> str:
    parts = (
        ("family", family),
        ("market_id", market_id),
        ("token_id", token_id),
        ("trade_side", trade_side),
        ("hypothesis_id", hypothesis_id),
    )
    return "v1|" + "|".join(f"{name}={quote(value, safe='')}" for name, value in parts)


_ADVISORY_FORECAST_PROBABILITY_VERSION = 1
_PROBABILITY_METADATA_FIELDS = (
    "model_probability",
    "predicted_probability",
    "forecast_probability",
    "hybrid_probability",
)


def _unit_probability_present(raw: Any) -> bool:
    if raw is None or str(raw).strip() == "":
        return False
    value = _safe_float(raw, math.nan)
    return math.isfinite(value) and 0.0 < value < 1.0


def _drop_zero_probability_placeholders(metadata: Mapping[str, Any]) -> dict[str, Any]:
    cleaned = dict(metadata)
    for field in _PROBABILITY_METADATA_FIELDS:
        raw = cleaned.get(field)
        if raw is None or str(raw).strip() == "":
            continue
        value = _safe_float(raw, math.nan)
        if math.isfinite(value) and value == 0.0:
            cleaned.pop(field, None)
    return cleaned


def _has_explicit_probability_metadata(metadata: Mapping[str, Any]) -> bool:
    return any(_unit_probability_present(metadata.get(field)) for field in _PROBABILITY_METADATA_FIELDS)


def _shadow_calibration_probability_gap_reduction(shadow: object) -> float:
    brier_current = _safe_float(getattr(shadow, "current_brier_improvement_gap", 0.0), 0.0)
    brier_shadow = _safe_float(getattr(shadow, "shadow_brier_improvement_gap", 0.0), 0.0)
    log_current = _safe_float(getattr(shadow, "current_log_loss_improvement_gap", 0.0), 0.0)
    log_shadow = _safe_float(getattr(shadow, "shadow_log_loss_improvement_gap", 0.0), 0.0)
    return round(max(0.0, brier_current - brier_shadow) + max(0.0, log_current - log_shadow), 8)


def _shadow_calibrated_forecast_candidate_by_family(
    forecast_scorecard_summary: ForecastScorecardSummary,
) -> dict[str, dict[str, str]]:
    candidates: dict[str, dict[str, str]] = {}
    for scorecard in tuple(forecast_scorecard_summary.scorecards or ()):
        family = str(getattr(scorecard, "family", "")).strip()
        horizon = _safe_count(getattr(scorecard, "horizon", 0), 0)
        shadow = getattr(scorecard, "calibration_shadow_experiment", None)
        if not family or horizon <= 0 or shadow is None:
            continue
        gap_reduction = _shadow_calibration_probability_gap_reduction(shadow)
        if gap_reduction <= 0.0:
            continue
        payload = {
            "shadow_calibrated_forecast_probability_candidate": "true",
            "shadow_calibrated_forecast_probability_source": str(getattr(shadow, "candidate_label", "")).strip(),
            "shadow_calibrated_forecast_probability_segment": f"{family}@{horizon}",
            "shadow_calibrated_forecast_probability_gap_reduction": str(round(gap_reduction, 8)),
            "shadow_calibrated_forecast_probability_shadow_accepted": str(bool(getattr(shadow, "shadow_accepted", False))).lower(),
            "shadow_calibrated_forecast_probability_advisory_only": "true",
            "shadow_calibrated_forecast_probability_compare_only": "true",
            "shadow_calibrated_forecast_probability_not_for_runtime_policy": "true",
        }
        existing = candidates.get(family)
        if existing is None or gap_reduction > _safe_float(
            existing.get("shadow_calibrated_forecast_probability_gap_reduction", 0.0), 0.0
        ):
            candidates[family] = payload
    return candidates


def _unavailable_advisory_forecast_probability_map(
    hypotheses: tuple[Hypothesis, ...],
    reason: str,
    shadow_candidates_by_family: Mapping[str, Mapping[str, str]] | None = None,
) -> dict[str, dict[str, str]]:
    unavailable_by_id: dict[str, dict[str, str]] = {}
    shadow_candidates = shadow_candidates_by_family or {}
    for hypothesis in hypotheses:
        hypothesis_id = str(hypothesis.hypothesis_id).strip()
        if not hypothesis_id:
            continue
        metadata = hypothesis.metadata if isinstance(hypothesis.metadata, Mapping) else {}
        if _has_explicit_probability_metadata(metadata):
            continue
        family = str(metadata.get("family", "")).strip()
        unavailable_payload = {
            "forecast_probability_unavailable_reason": reason,
            "advisory_forecast_probability_unavailable_reason": reason,
            "forecast_gate_reason": reason,
            "forecast_accepted": "false",
            "advisory_forecast_probability_advisory_only": "true",
            "advisory_forecast_probability_compare_only": "true",
            "advisory_forecast_probability_not_for_runtime_policy": "true",
        }
        if family and reason == "no_accepted_forecast_scorecard_segments":
            unavailable_payload.update(dict(shadow_candidates.get(family, {})))
        unavailable_by_id[hypothesis_id] = unavailable_payload
    return unavailable_by_id


def _parse_forecast_segment_key(raw_key: Any) -> tuple[str, int] | None:
    text = str(raw_key or "").strip()
    if "@" not in text:
        return None
    family, horizon_raw = text.rsplit("@", 1)
    family = family.strip()
    horizon_raw = horizon_raw.strip()
    if not family or not horizon_raw.isdigit():
        return None
    horizon = int(horizon_raw)
    if horizon <= 0:
        return None
    return family, horizon


def _accepted_advisory_forecast_segments(
    forecast_scorecard_summary: ForecastScorecardSummary,
) -> dict[str, tuple[int, ...]]:
    robust_families = {
        str(row.family).strip()
        for row in tuple(forecast_scorecard_summary.family_leaderboard or ())
        if str(row.family).strip()
        and str(row.leaderboard_tier).strip() == "robust"
        and bool(row.robust_across_horizons)
        and int(row.warning_signal_count) == 0
        and _safe_float(row.mean_brier_improvement, 0.0) > 0.0
        and _safe_float(row.mean_hybrid_net_pnl_bps, 0.0) > 0.0
    }
    horizons_by_family: dict[str, set[int]] = {}
    for raw_key in tuple(forecast_scorecard_summary.accepted_segment_keys or ()):
        parsed = _parse_forecast_segment_key(raw_key)
        if parsed is None:
            continue
        family, horizon = parsed
        if family not in robust_families:
            continue
        horizons_by_family.setdefault(family, set()).add(horizon)
    return {family: tuple(sorted(horizons)) for family, horizons in sorted(horizons_by_family.items())}


def _format_advisory_probability(value: float) -> str:
    probability = max(0.0, min(1.0, _safe_float(value, 0.5)))
    return str(round(probability, 8))


def _build_advisory_forecast_probability_map(
    hypotheses: tuple[Hypothesis, ...],
    *,
    historical_forecast_samples: tuple[ForecastTrainingSample, ...],
    forecast_scorecard_summary: ForecastScorecardSummary,
    feedback_summary: FeedbackSummary | None = None,
) -> dict[str, dict[str, str]]:
    accepted_segments = _accepted_advisory_forecast_segments(forecast_scorecard_summary)
    if not accepted_segments:
        rejected_segments = tuple(getattr(forecast_scorecard_summary, "rejected_segment_keys", ()) or ())
        reason = "no_accepted_forecast_scorecard_segments" if rejected_segments else "no_forecast_scorecard_segments"
        shadow_candidates = _shadow_calibrated_forecast_candidate_by_family(forecast_scorecard_summary)
        return _unavailable_advisory_forecast_probability_map(hypotheses, reason, shadow_candidates)
    if not historical_forecast_samples:
        return _unavailable_advisory_forecast_probability_map(hypotheses, "no_historical_forecast_samples")

    samples_by_segment: dict[tuple[str, int], list[ForecastTrainingSample]] = {}
    for sample in historical_forecast_samples:
        family = str(sample.feature_vector.family).strip()
        horizon = int(sample.horizon)
        if horizon in accepted_segments.get(family, ()):
            samples_by_segment.setdefault((family, horizon), []).append(sample)

    model_by_segment = {
        segment: fit_hybrid_model(sorted(samples, key=lambda sample: sample.timestamp))
        for segment, samples in samples_by_segment.items()
        if len(samples) >= 2
    }
    scorecard_by_segment = {
        (str(scorecard.family).strip(), int(scorecard.horizon)): scorecard
        for scorecard in tuple(forecast_scorecard_summary.scorecards or ())
        if str(scorecard.family).strip()
    }
    if not model_by_segment:
        return _unavailable_advisory_forecast_probability_map(hypotheses, "insufficient_forecast_training_samples")

    advisory_by_id: dict[str, dict[str, str]] = {}
    for hypothesis in hypotheses:
        hypothesis_id = str(hypothesis.hypothesis_id).strip()
        if not hypothesis_id:
            continue
        metadata = hypothesis.metadata if isinstance(hypothesis.metadata, Mapping) else {}
        if _has_explicit_probability_metadata(metadata):
            continue
        family = str(metadata.get("family", "")).strip()
        if not family:
            continue
        for horizon in accepted_segments.get(family, ()):
            model = model_by_segment.get((family, horizon))
            scorecard = scorecard_by_segment.get((family, horizon))
            if model is None:
                continue
            forecast_metric_metadata: dict[str, str] = {}
            if scorecard is not None:
                evaluation = scorecard.evaluation
                forecast_metric_metadata = {
                    "forecast_brier_score": str(round(_safe_float(evaluation.mean_hybrid_brier, 0.0), 8)),
                    "forecast_baseline_brier_score": str(round(_safe_float(evaluation.mean_baseline_brier, 0.0), 8)),
                    "forecast_log_loss": str(round(_safe_float(evaluation.mean_hybrid_log_loss, 0.0), 8)),
                    "forecast_baseline_log_loss": str(
                        round(_safe_float(evaluation.mean_baseline_log_loss, 0.0), 8)
                    ),
                    "calibration_bucket_count": str(
                        _safe_count(getattr(evaluation, "calibration_bucket_count", 0), 0)
                    ),
                    "forecast_metric_sample_count": str(
                        sum(_safe_count(getattr(fold, "test_size", 0), 0) for fold in tuple(evaluation.folds or ()))
                    ),
                    "forecast_metrics_advisory_only": "true",
                    "forecast_metrics_not_for_runtime_policy": "true",
                    "forecast_evaluation_mode": "walk_forward_oos",
                    "leakage_check_passed": "true",
                }
            if model is None:
                continue
            feature_vector = build_forecast_feature_vector(hypothesis, feedback_summary=feedback_summary)
            prediction = model.predict(feature_vector)
            probability = max(0.0, min(1.0, _safe_float(prediction.predicted_probability, 0.5)))
            advisory_by_id[hypothesis_id] = {
                "forecast_probability": _format_advisory_probability(probability),
                "forecast_model_version": f"advisory_forecast_probability_v{_ADVISORY_FORECAST_PROBABILITY_VERSION}",
                "forecast_gate_reason": "accepted_forecast_scorecard_hybrid_model",
                "forecast_accepted": "true",
                "advisory_forecast_probability": _format_advisory_probability(probability),
                "advisory_forecast_probability_version": str(_ADVISORY_FORECAST_PROBABILITY_VERSION),
                "advisory_forecast_probability_source": "accepted_forecast_scorecard_hybrid_model",
                "advisory_forecast_probability_horizon": str(horizon),
                "advisory_forecast_probability_samples": str(model.trained_samples),
                "advisory_forecast_probability_market_prior": _format_advisory_probability(prediction.market_prior),
                "advisory_forecast_probability_residual": str(round(_safe_float(prediction.residual, 0.0), 8)),
                "advisory_forecast_probability_feature_residual": str(
                    round(_safe_float(prediction.feature_residual, 0.0), 8)
                ),
                "advisory_forecast_probability_global_bias": str(
                    round(_safe_float(prediction.global_bias, 0.0), 8)
                ),
                "advisory_forecast_probability_family_bias": str(
                    round(_safe_float(prediction.family_bias, 0.0), 8)
                ),
                "advisory_forecast_probability_advisory_only": "true",
                "advisory_forecast_probability_compare_only": "true",
                "advisory_forecast_probability_not_for_runtime_policy": "true",
                **forecast_metric_metadata,
            }
            break
    return advisory_by_id


def _optional_float(raw: Any) -> float | None:
    value = _safe_float(raw, math.nan)
    return round(value, 8) if math.isfinite(value) else None


def _advisory_forecast_probability_evidence(metadata: Mapping[str, Any]) -> dict[str, Any]:
    probability = _safe_float(metadata.get("advisory_forecast_probability"), math.nan)
    available = math.isfinite(probability) and 0.0 <= probability <= 1.0
    shadow_candidate = _safe_bool(metadata.get("shadow_calibrated_forecast_probability_candidate", False), False)
    shadow_payload = {
        "available": shadow_candidate,
        "advisory_only": _safe_bool(
            metadata.get("shadow_calibrated_forecast_probability_advisory_only", True), True
        ),
        "compare_only": _safe_bool(metadata.get("shadow_calibrated_forecast_probability_compare_only", True), True),
        "not_for_runtime_policy": _safe_bool(
            metadata.get("shadow_calibrated_forecast_probability_not_for_runtime_policy", True), True
        ),
        "source": _candidate_evidence_text(metadata.get("shadow_calibrated_forecast_probability_source", "")),
        "segment": _candidate_evidence_text(metadata.get("shadow_calibrated_forecast_probability_segment", "")),
        "gap_reduction": _optional_float(metadata.get("shadow_calibrated_forecast_probability_gap_reduction")),
        "shadow_accepted": _safe_bool(metadata.get("shadow_calibrated_forecast_probability_shadow_accepted", False), False),
    }
    evidence_payload = {
        "version": int(_safe_float(metadata.get("advisory_forecast_probability_version"), 1.0)),
        "available": available,
        "advisory_only": _safe_bool(metadata.get("advisory_forecast_probability_advisory_only", True), True),
        "compare_only": _safe_bool(metadata.get("advisory_forecast_probability_compare_only", True), True),
        "not_for_runtime_policy": _safe_bool(
            metadata.get("advisory_forecast_probability_not_for_runtime_policy", True),
            True,
        ),
        "source": _candidate_evidence_text(metadata.get("advisory_forecast_probability_source", "missing"))
        or "missing",
        "unavailable_reason": _candidate_evidence_text(
            metadata.get("advisory_forecast_probability_unavailable_reason", "")
        )
        or _candidate_evidence_text(metadata.get("forecast_probability_unavailable_reason", "")),
        "probability": round(probability, 8) if available else None,
        "horizon": _candidate_evidence_text(metadata.get("advisory_forecast_probability_horizon", "")),
        "samples": _safe_count(metadata.get("advisory_forecast_probability_samples", 0), 0),
        "market_prior": _optional_float(metadata.get("advisory_forecast_probability_market_prior")),
        "residual": _optional_float(metadata.get("advisory_forecast_probability_residual")),
        "family_bias": _optional_float(metadata.get("advisory_forecast_probability_family_bias")),
        "global_bias": _optional_float(metadata.get("advisory_forecast_probability_global_bias")),
    }
    if shadow_candidate:
        evidence_payload["shadow_calibrated_candidate"] = shadow_payload
    return evidence_payload


def _build_advisory_forecast_probability_summary(
    candidate_evidence: list[dict[str, Any]],
    *,
    forecast_scorecard_summary: ForecastScorecardSummary | None = None,
) -> dict[str, Any]:
    advisory_pairs = [
        (row, row.get("forecast_probability_advisory"))
        for row in candidate_evidence
        if isinstance(row.get("forecast_probability_advisory"), Mapping)
    ]
    available_rows = [row for _candidate, row in advisory_pairs if _safe_bool(row.get("available", False), False)]
    source_counts: dict[str, int] = {}
    unavailable_reason_counts: dict[str, int] = {}
    missing_by_family: dict[str, int] = {}
    shadow_source_counts: dict[str, int] = {}
    shadow_segment_counts: dict[str, int] = {}
    shadow_candidate_count = 0
    shadow_accepted_count = 0
    shadow_gap_reduction_total = 0.0
    for row in available_rows:
        source = _candidate_evidence_text(row.get("source", "missing")) or "missing"
        source_counts[source] = source_counts.get(source, 0) + 1
    for candidate, row in advisory_pairs:
        if _safe_bool(row.get("available", False), False):
            continue
        reason = _candidate_evidence_text(row.get("unavailable_reason", ""))
        if not reason:
            reason = _candidate_evidence_text(row.get("source", "missing")) or "missing"
        unavailable_reason_counts[reason] = unavailable_reason_counts.get(reason, 0) + 1
        family = _candidate_evidence_text(candidate.get("family", "")) or "unknown"
        missing_by_family[family] = missing_by_family.get(family, 0) + 1
        shadow = row.get("shadow_calibrated_candidate")
        if isinstance(shadow, Mapping) and _safe_bool(shadow.get("available", False), False):
            shadow_candidate_count += 1
            if _safe_bool(shadow.get("shadow_accepted", False), False):
                shadow_accepted_count += 1
            shadow_source = _candidate_evidence_text(shadow.get("source", "")) or "missing"
            shadow_segment = _candidate_evidence_text(shadow.get("segment", "")) or "missing"
            shadow_source_counts[shadow_source] = shadow_source_counts.get(shadow_source, 0) + 1
            shadow_segment_counts[shadow_segment] = shadow_segment_counts.get(shadow_segment, 0) + 1
            gap_reduction = _safe_float(shadow.get("gap_reduction", 0.0), 0.0)
            if math.isfinite(gap_reduction) and gap_reduction > 0.0:
                shadow_gap_reduction_total += gap_reduction
    scorecard_sample_counts = _advisory_forecast_probability_scorecard_sample_counts(forecast_scorecard_summary)
    accepted_segments: list[str] = []
    rejected_segments: list[str] = []
    if forecast_scorecard_summary is not None:
        advisory_segments = _accepted_advisory_forecast_segments(forecast_scorecard_summary)
        accepted_segments = [
            f"{family}@{horizon}"
            for family, horizons in sorted(advisory_segments.items())
            for horizon in horizons
        ]
        raw_accepted_segments = {
            str(segment) for segment in tuple(forecast_scorecard_summary.accepted_segment_keys or ())
        }
        raw_rejected_segments = {
            str(segment) for segment in tuple(forecast_scorecard_summary.rejected_segment_keys or ())
        }
        rejected_segments = sorted((raw_accepted_segments | raw_rejected_segments) - set(accepted_segments))
    return {
        "advisory_forecast_probability_version": _ADVISORY_FORECAST_PROBABILITY_VERSION,
        "advisory_forecast_probability_advisory_only": True,
        "advisory_forecast_probability_compare_only": True,
        "advisory_forecast_probability_not_for_runtime_policy": True,
        "advisory_forecast_probability_available_count": len(available_rows),
        "advisory_forecast_probability_missing_count": max(0, len(candidate_evidence) - len(available_rows)),
        "advisory_forecast_probability_source_counts": {
            source: source_counts[source] for source in sorted(source_counts)
        },
        "advisory_forecast_probability_unavailable_reason_counts": {
            reason: unavailable_reason_counts[reason] for reason in sorted(unavailable_reason_counts)
        },
        "advisory_forecast_probability_missing_by_family": {
            family: missing_by_family[family] for family in sorted(missing_by_family)
        },
        "advisory_forecast_probability_accepted_segments": accepted_segments,
        "advisory_forecast_probability_rejected_segments": rejected_segments,
        "advisory_forecast_probability_scorecard_sample_counts": scorecard_sample_counts,
        "shadow_calibrated_forecast_probability_candidate_count": shadow_candidate_count,
        "shadow_calibrated_forecast_probability_shadow_accepted_count": shadow_accepted_count,
        "shadow_calibrated_forecast_probability_source_counts": {
            source: shadow_source_counts[source] for source in sorted(shadow_source_counts)
        },
        "shadow_calibrated_forecast_probability_segment_counts": {
            segment: shadow_segment_counts[segment] for segment in sorted(shadow_segment_counts)
        },
        "shadow_calibrated_forecast_probability_gap_reduction_total": round(
            shadow_gap_reduction_total, 8
        ),
        "shadow_calibrated_forecast_probability_not_for_runtime_policy": True,
    }


def _advisory_forecast_probability_scorecard_sample_counts(
    forecast_scorecard_summary: ForecastScorecardSummary | None,
) -> list[dict[str, Any]]:
    if forecast_scorecard_summary is None:
        return []
    rows: list[dict[str, Any]] = []
    for scorecard in tuple(forecast_scorecard_summary.scorecards or ()):
        family = str(getattr(scorecard, "family", "") or "").strip()
        if not family:
            continue
        horizon = int(_safe_float(getattr(scorecard, "horizon", 0), 0.0))
        evaluation = getattr(scorecard, "evaluation", None)
        folds = tuple(getattr(evaluation, "folds", ()) or ())
        metric_samples = sum(_safe_count(getattr(fold, "test_size", 0), 0) for fold in folds)
        rows.append(
            {
                "family": family,
                "horizon": horizon,
                "segment": f"{family}@{horizon}",
                "rows": _safe_count(getattr(scorecard, "rows", 0), 0),
                "forecast_metric_sample_count": metric_samples,
                "accepted": bool(getattr(evaluation, "accepted", False)),
            }
        )
    return sorted(rows, key=lambda row: (str(row["family"]), int(row["horizon"])))


def _forecast_segment_families(raw_keys: Iterable[Any]) -> set[str]:
    families: set[str] = set()
    for raw_key in raw_keys:
        parsed = _parse_forecast_segment_key(raw_key)
        if parsed is None:
            continue
        family, _horizon = parsed
        families.add(family)
    return families


def _candidate_has_forecast_gate_reason(row: Mapping[str, Any]) -> bool:
    for field in ("promotion_block_reasons", "validation_overlay_reasons", "degradation_reasons", "governance_reasons"):
        for reason in _candidate_evidence_strings(row.get(field)):
            if "forecast" in reason.lower():
                return True
    validation_reason = _candidate_evidence_text(row.get("validation_reason", ""))
    return "forecast" in validation_reason.lower()


def _build_forecast_gate_relaxation_summary(
    candidate_evidence: list[dict[str, Any]],
    forecast_scorecard_summary: ForecastScorecardSummary,
    *,
    promote_threshold: float,
) -> dict[str, Any]:
    """Compare-only diagnostics for answering whether forecast gates are too tight.

    These counts intentionally do not alter candidate selection, live safety, or
    advisory forecast probability generation. They only show how many score-positive
    rows would be visible under increasingly relaxed forecast-gate definitions.
    """

    strict_segments = _accepted_advisory_forecast_segments(forecast_scorecard_summary)
    strict_families = set(strict_segments)
    scorecard_accepted_families = _forecast_segment_families(forecast_scorecard_summary.accepted_segment_keys or ())
    alpha_positive_families = _forecast_segment_families(
        forecast_scorecard_summary.forecast_alpha_positive_segments or ()
    )
    clamped_threshold = max(0.0, min(1.0, _safe_float(promote_threshold, 0.0)))
    score_positive_rows = [
        row
        for row in candidate_evidence
        if _safe_float(row.get("adjusted_validation_score"), -math.inf) >= clamped_threshold
    ]

    def count_for_families(families: set[str]) -> int:
        if not families:
            return 0
        return sum(1 for row in score_positive_rows if _candidate_evidence_text(row.get("family", "")) in families)

    forecast_blocked_rows = [row for row in score_positive_rows if _candidate_has_forecast_gate_reason(row)]
    blocked_family_counts: dict[str, int] = {}
    for row in forecast_blocked_rows:
        family = _candidate_evidence_text(row.get("family", "")) or "unknown"
        blocked_family_counts[family] = blocked_family_counts.get(family, 0) + 1
    top_blocked_families = [
        {"family": family, "score_positive_forecast_blocked_count": count}
        for family, count in sorted(blocked_family_counts.items(), key=lambda item: (-item[1], item[0]))[:10]
    ]

    ladder = [
        {
            "tier": "strict_advisory_segments",
            "score_positive_candidate_count": count_for_families(strict_families),
        },
        {
            "tier": "scorecard_accepted_segments_no_family_robustness",
            "score_positive_candidate_count": count_for_families(scorecard_accepted_families),
        },
        {
            "tier": "alpha_positive_segments",
            "score_positive_candidate_count": count_for_families(alpha_positive_families),
        },
        {
            "tier": "no_forecast_gate_score_only",
            "score_positive_candidate_count": len(score_positive_rows),
        },
    ]

    return {
        "forecast_gate_relaxation_version": 1,
        "forecast_gate_relaxation_advisory_only": True,
        "forecast_gate_relaxation_compare_only": True,
        "forecast_gate_relaxation_not_for_runtime_policy": True,
        "forecast_gate_relaxation_promote_threshold": round(clamped_threshold, 6),
        "forecast_gate_relaxation_strict_advisory_segment_count": sum(len(horizons) for horizons in strict_segments.values()),
        "forecast_gate_relaxation_scorecard_accepted_segment_count": len(
            tuple(forecast_scorecard_summary.accepted_segment_keys or ())
        ),
        "forecast_gate_relaxation_alpha_positive_segment_count": len(
            tuple(forecast_scorecard_summary.forecast_alpha_positive_segments or ())
        ),
        "forecast_gate_relaxation_harmful_segment_count": len(
            tuple(forecast_scorecard_summary.forecast_harmful_segments or ())
        ),
        "forecast_gate_relaxation_insufficient_recent_segment_count": len(
            tuple(forecast_scorecard_summary.forecast_insufficient_recent_segments or ())
        ),
        "forecast_gate_relaxation_score_positive_candidate_count": len(score_positive_rows),
        "forecast_gate_relaxation_forecast_blocked_score_positive_count": len(forecast_blocked_rows),
        "forecast_gate_relaxation_ladder": ladder,
        "forecast_gate_relaxation_top_blocked_families": top_blocked_families,
    }


_REGIME_HARD_REASONS = {
    "extreme_volatility",
    "extreme_spread",
    "liquidity_breakdown",
    "fill_rate_collapse",
    "edge_decay_extreme",
}
_REGIME_SOFT_REASONS = {
    "high_volatility",
    "wide_spread",
    "shallow_depth",
    "fill_rate_drop",
    "edge_decay_rising",
}
_REJECTION_REASON_SOURCE_PRIORITY = {
    "governance_reasons": 0,
    "promotion_block_reasons": 1,
    "validation_overlay_reasons": 2,
    "drift_reasons": 3,
    "live_reasons": 4,
    "validation_reason": 5,
}


def _count_text_field(rows: Iterable[Mapping[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        value = _candidate_evidence_text(row.get(field, "")) or "unknown"
        counts[value] = counts.get(value, 0) + 1
    return _sorted_count_items(counts)


def _count_reason_field(rows: Iterable[Mapping[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        for reason in _candidate_evidence_strings(row.get(field)):
            counts[reason] = counts.get(reason, 0) + 1
    return _sorted_count_items(counts)


def _forecast_probability_missing(row: Mapping[str, Any]) -> bool:
    advisory = row.get("forecast_probability_advisory")
    if not isinstance(advisory, Mapping):
        return True
    return not _safe_bool(advisory.get("available", False), False)


def _rejection_reason_priority(reason: str) -> int:
    normalized = reason.strip().lower()
    if normalized == "regime_halt":
        return 0
    if normalized.startswith("forecast_"):
        return 1
    if normalized == "robustness_failed":
        return 2
    if "drift" in normalized:
        return 3
    return 4


def _build_top_family_reason_counts(candidate_evidence: list[dict[str, Any]], *, limit: int = 25) -> list[dict[str, Any]]:
    counts: dict[tuple[str, str, str], int] = {}
    first_seen: dict[tuple[str, str, str], int] = {}
    reason_fields = (
        "governance_reasons",
        "promotion_block_reasons",
        "validation_overlay_reasons",
        "drift_reasons",
        "live_reasons",
    )
    index = 0
    for row in candidate_evidence:
        family = _candidate_evidence_text(row.get("family", "")) or "unknown"
        for source in reason_fields:
            for reason in _candidate_evidence_strings(row.get(source)):
                key = (family, source, reason)
                counts[key] = counts.get(key, 0) + 1
                if key not in first_seen:
                    first_seen[key] = index
                    index += 1
        validation_reason = _candidate_evidence_text(row.get("validation_reason", ""))
        if validation_reason:
            key = (family, "validation_reason", validation_reason)
            counts[key] = counts.get(key, 0) + 1
            if key not in first_seen:
                first_seen[key] = index
                index += 1

    items = sorted(
        counts.items(),
        key=lambda item: (
            -item[1],
            _rejection_reason_priority(item[0][2]),
            _REJECTION_REASON_SOURCE_PRIORITY.get(item[0][1], 99),
            first_seen.get(item[0], 0),
            item[0][0],
            item[0][2],
        ),
    )[: max(0, int(limit))]
    return [
        {"family": family, "reason": reason, "source": source, "count": count}
        for (family, source, reason), count in items
        if count > 0
    ]


def _build_rejection_diagnostics_summary(
    candidate_evidence: list[dict[str, Any]],
    *,
    regime_reasons: Iterable[Any] = (),
    monitor_threshold: float,
    promote_threshold: float,
) -> dict[str, Any]:
    """Build compare-only rejection diagnostics for cycle artifacts.

    The summary is intentionally advisory: it explains why strict/live policy
    rejected candidates and what counterfactual buckets would need more evidence,
    but it does not feed back into validation, governance, or live execution.
    """

    rows = list(candidate_evidence)
    rejected_rows = [
        row
        for row in rows
        if (_candidate_evidence_text(row.get("decision", "")) or _candidate_evidence_text(row.get("governance_decision", ""))).lower()
        == "reject"
    ]
    monitor_threshold_value = max(0.0, min(1.0, _safe_float(monitor_threshold, 0.5)))
    promote_threshold_value = max(monitor_threshold_value, min(1.0, _safe_float(promote_threshold, 0.8)))
    affected_by_regime_rows = [
        row
        for row in rejected_rows
        if _candidate_evidence_text(row.get("regime_state", "")).lower() not in {"", "ok"}
    ]
    affected_by_regime_count = len(affected_by_regime_rows) or len(rejected_rows)
    normalized_regime_reasons = tuple(
        dict.fromkeys(
            reason
            for reason in (_candidate_evidence_text(reason) for reason in regime_reasons)
            if reason
        )
    )
    regime_hard_reason_counts = _sorted_count_items(
        {reason: affected_by_regime_count for reason in normalized_regime_reasons if reason in _REGIME_HARD_REASONS}
    )
    regime_soft_reason_counts = _sorted_count_items(
        {reason: affected_by_regime_count for reason in normalized_regime_reasons if reason in _REGIME_SOFT_REASONS}
    )

    def validation_score(row: Mapping[str, Any]) -> float:
        return _safe_float(row.get("validation_score"), 0.0)

    def adjusted_score(row: Mapping[str, Any]) -> float:
        return _safe_float(row.get("adjusted_validation_score"), 0.0)

    def relaxed_score(row: Mapping[str, Any]) -> float:
        return max(
            0.0,
            min(
                1.0,
                _safe_float(row.get("base_validation_score"), 0.0)
                - max(0.0, _safe_float(row.get("semantic_penalty"), 0.0)),
            ),
        )

    without_drift_monitor_count = sum(
        1
        for row in rejected_rows
        if validation_score(row) >= monitor_threshold_value and adjusted_score(row) < monitor_threshold_value
    )
    without_drift_promote_count = sum(
        1
        for row in rejected_rows
        if validation_score(row) >= promote_threshold_value and adjusted_score(row) < promote_threshold_value
    )
    without_regime_halt_monitor_count = sum(
        1
        for row in rejected_rows
        if (
            "regime_halt" in _candidate_evidence_strings(row.get("governance_reasons"))
            or _candidate_evidence_text(row.get("regime_state", "")).lower() == "halt"
        )
        and (
            _candidate_evidence_text(row.get("validation_decision", "")).lower() in {"monitor", "promote"}
            or validation_score(row) >= monitor_threshold_value
        )
    )
    monitor_before_governance_reject_count = sum(
        1
        for row in rejected_rows
        if _candidate_evidence_text(row.get("validation_decision", "")).lower() == "monitor"
        and _candidate_evidence_text(row.get("governance_decision", "")).lower() == "reject"
    )
    score_positive_forecast_blocked_count = sum(
        1 for row in rejected_rows if relaxed_score(row) >= promote_threshold_value and _candidate_has_forecast_gate_reason(row)
    )

    return {
        "rejection_diagnostics_version": 1,
        "rejection_diagnostics_compare_only": True,
        "rejection_diagnostics_not_for_runtime_policy": True,
        "rejection_diagnostics_candidate_count": len(rows),
        "rejection_diagnostics_rejected_count": len(rejected_rows),
        "rejection_diagnostics_monitor_threshold": round(monitor_threshold_value, 6),
        "rejection_diagnostics_promote_threshold": round(promote_threshold_value, 6),
        "rejection_diagnostics_decision_counts": _count_text_field(rows, "decision"),
        "rejection_diagnostics_validation_decision_counts": _count_text_field(rows, "validation_decision"),
        "rejection_diagnostics_governance_decision_counts": _count_text_field(rows, "governance_decision"),
        "rejection_diagnostics_regime_state_counts": _count_text_field(rows, "regime_state"),
        "rejection_diagnostics_governance_reason_counts": _count_reason_field(rows, "governance_reasons"),
        "rejection_diagnostics_promotion_block_reason_counts": _count_reason_field(rows, "promotion_block_reasons"),
        "rejection_diagnostics_validation_overlay_reason_counts": _count_reason_field(rows, "validation_overlay_reasons"),
        "rejection_diagnostics_drift_reason_counts": _count_reason_field(rows, "drift_reasons"),
        "rejection_diagnostics_live_reason_counts": _count_reason_field(rows, "live_reasons"),
        "rejection_diagnostics_regime_hard_reason_counts": regime_hard_reason_counts,
        "rejection_diagnostics_regime_soft_reason_counts": regime_soft_reason_counts,
        "rejection_diagnostics_family_counts": _count_text_field(rows, "family"),
        "rejection_diagnostics_rejected_family_counts": _count_text_field(rejected_rows, "family"),
        "rejection_diagnostics_counterfactual_without_drift_monitor_count": without_drift_monitor_count,
        "rejection_diagnostics_counterfactual_without_drift_promote_count": without_drift_promote_count,
        "rejection_diagnostics_counterfactual_without_regime_halt_monitor_count": without_regime_halt_monitor_count,
        "rejection_diagnostics_monitor_before_governance_reject_count": monitor_before_governance_reject_count,
        "rejection_diagnostics_score_positive_forecast_blocked_count": score_positive_forecast_blocked_count,
        "rejection_diagnostics_missing_forecast_probability_count": sum(
            1 for row in rows if _forecast_probability_missing(row)
        ),
        "rejection_diagnostics_top_family_reason_counts": _build_top_family_reason_counts(rows),
    }


_RELAXED_PAPER_DISCOVERY_PREFIX = "relaxed-paper-v1"
_RELAXED_PAPER_MIN_REFERENCE_PRICE = 0.02
_RELAXED_PAPER_STRICT_DECISIONS = {"promote", "monitor"}


def _sorted_count_items(counts: Mapping[str, int]) -> dict[str, int]:
    return {key: value for key, value in sorted(counts.items(), key=lambda item: (-item[1], item[0])) if value > 0}


def _journal_entry_candidate_key(entry: DecisionJournalEntry) -> str:
    return _candidate_evidence_key(
        family=_candidate_evidence_text(entry.family),
        market_id=_candidate_evidence_text(entry.market_id),
        token_id=_normalize_token_id(entry.token_id),
        trade_side=_candidate_evidence_text(entry.trade_side).lower(),
        hypothesis_id=_candidate_evidence_text(entry.hypothesis_id),
    )


def _relaxed_paper_score(row: Mapping[str, Any]) -> float:
    # Discovery-only learning deliberately removes forecast/history confidence penalties
    # that can create a zero-data loop. Semantic penalties still reduce score because
    # they are evidence about market/rules ambiguity, not model-history confidence.
    base_score = _safe_float(row.get("base_validation_score"), 0.0)
    semantic_penalty = max(0.0, _safe_float(row.get("semantic_penalty"), 0.0))
    return max(0.0, min(1.0, base_score - semantic_penalty))


def _relaxed_paper_reason_is_soft(reason: str) -> bool:
    normalized = reason.strip().lower()
    if not normalized:
        return True
    if normalized in {"score below monitor threshold", "score_below_monitor_threshold"}:
        return True
    if normalized.startswith(("score_below_", "adjusted_score_below_", "score_met_")):
        return True
    return False


def _relaxed_paper_block_reasons(row: Mapping[str, Any], entry: DecisionJournalEntry | None) -> tuple[str, ...]:
    reasons: list[str] = []
    for field in ("promotion_block_reasons", "validation_overlay_reasons", "governance_reasons", "live_reasons"):
        for reason in _candidate_evidence_strings(row.get(field)):
            if not _relaxed_paper_reason_is_soft(reason):
                reasons.append(reason)
    if entry is not None:
        for reason in _candidate_evidence_strings(str(getattr(entry, "live_reason", "")).split(",")):
            if not _relaxed_paper_reason_is_soft(reason):
                reasons.append(reason)
    regime_state = _candidate_evidence_text(row.get("regime_state", "")).lower()
    if regime_state and regime_state != "ok":
        reasons.append(f"regime_{regime_state}")
    return tuple(sorted(dict.fromkeys(reasons)))


def _relaxed_paper_entry_executable_price(entry: DecisionJournalEntry) -> float:
    side = _candidate_evidence_text(entry.trade_side).lower()
    if side == "buy":
        return _safe_float(entry.best_ask, 0.0) or _safe_float(entry.reference_price, 0.0)
    if side == "sell":
        return _safe_float(entry.best_bid, 0.0) or _safe_float(entry.reference_price, 0.0)
    return 0.0


def _relaxed_paper_discovery_row(
    row: Mapping[str, Any],
    entry: DecisionJournalEntry,
    *,
    relaxed_score: float,
    blocked_reasons: tuple[str, ...],
) -> dict[str, Any]:
    decision = _candidate_evidence_text(entry.decision).lower() or "unknown"
    reference_price = _safe_float(entry.reference_price, 0.0)
    executable_price = _relaxed_paper_entry_executable_price(entry)
    return {
        "candidate_key": _candidate_evidence_text(row.get("candidate_key", "")),
        "hypothesis_id": _candidate_evidence_text(row.get("hypothesis_id", "")),
        "family": _candidate_evidence_text(row.get("family", "")) or "unknown",
        "market_id": _candidate_evidence_text(entry.market_id),
        "token_id": _normalize_token_id(entry.token_id),
        "trade_side": _candidate_evidence_text(entry.trade_side).lower(),
        "strict_policy_decision": decision,
        "relaxed_paper_discovery_tier": "score_only_even_if_live_blocked",
        "paper_only": True,
        "not_for_live": True,
        "blocked_by_live_gates": bool(blocked_reasons),
        "blocked_by_live_gate_reasons": list(blocked_reasons),
        "relaxed_validation_score": round(relaxed_score, 6),
        "base_validation_score": round(_safe_float(row.get("base_validation_score"), 0.0), 6),
        "semantic_penalty": round(_safe_float(row.get("semantic_penalty"), 0.0), 6),
        "validation_score": round(_safe_float(row.get("validation_score"), 0.0), 6),
        "adjusted_validation_score": round(_safe_float(row.get("adjusted_validation_score"), 0.0), 6),
        "reference_price": round(reference_price, 6),
        "executable_price": round(executable_price, 6),
        "promotion_block_reasons": _candidate_evidence_strings(row.get("promotion_block_reasons")),
        "validation_overlay_reasons": _candidate_evidence_strings(row.get("validation_overlay_reasons")),
        "governance_reasons": _candidate_evidence_strings(row.get("governance_reasons")),
        "live_reasons": sorted(_candidate_evidence_strings(row.get("live_reasons"))),
    }


def _select_relaxed_paper_discovery_rows(
    candidate_evidence: list[dict[str, Any]],
    decision_journal_entries: list[DecisionJournalEntry],
    *,
    enabled: bool,
    score_threshold: float,
    max_observations: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    threshold = max(0.0, min(1.0, _safe_float(score_threshold, 0.60)))
    max_selected = max(0, int(max_observations))
    diagnostics: dict[str, Any] = {
        "score_threshold_candidate_count": 0,
        "blocked_by_live_gate_count": 0,
        "missing_journal_entry_count": 0,
        "invalid_candidate_count": 0,
        "blocked_by_live_gate_reason_counts": {},
        "invalid_reason_counts": {},
    }
    if not enabled or max_selected <= 0:
        return [], diagnostics

    journal_by_key = {_journal_entry_candidate_key(entry): entry for entry in decision_journal_entries}
    selected: list[dict[str, Any]] = []
    blocked_counts: dict[str, int] = {}
    invalid_counts: dict[str, int] = {}

    for row in candidate_evidence:
        relaxed_score = _relaxed_paper_score(row)
        if relaxed_score < threshold:
            continue
        diagnostics["score_threshold_candidate_count"] += 1
        candidate_key = _candidate_evidence_text(row.get("candidate_key", ""))
        entry = journal_by_key.get(candidate_key)
        if entry is None:
            diagnostics["missing_journal_entry_count"] += 1
            continue

        side = _candidate_evidence_text(entry.trade_side).lower()
        reference_price = _safe_float(entry.reference_price, 0.0)
        executable_price = _relaxed_paper_entry_executable_price(entry)
        if side not in {"buy", "sell"}:
            reason = "invalid_trade_side"
        elif reference_price < _RELAXED_PAPER_MIN_REFERENCE_PRICE or executable_price < _RELAXED_PAPER_MIN_REFERENCE_PRICE:
            reason = "non_executable_reference_price"
        elif reference_price >= 1.0 or executable_price >= 1.0:
            reason = "invalid_reference_price"
        elif not _candidate_evidence_text(entry.market_id) or not _normalize_token_id(entry.token_id):
            reason = "missing_market_or_token"
        else:
            reason = ""
        if reason:
            diagnostics["invalid_candidate_count"] += 1
            invalid_counts[reason] = invalid_counts.get(reason, 0) + 1
            continue

        blocked_reasons = _relaxed_paper_block_reasons(row, entry)
        if blocked_reasons:
            diagnostics["blocked_by_live_gate_count"] += 1
            for reason in blocked_reasons:
                blocked_counts[reason] = blocked_counts.get(reason, 0) + 1
        selected.append(_relaxed_paper_discovery_row(row, entry, relaxed_score=relaxed_score, blocked_reasons=blocked_reasons))

    selected.sort(
        key=lambda item: (
            -_safe_float(item.get("relaxed_validation_score"), 0.0),
            -_safe_float(item.get("adjusted_validation_score"), 0.0),
            str(item.get("candidate_key", "")),
        )
    )
    diagnostics["blocked_by_live_gate_reason_counts"] = _sorted_count_items(blocked_counts)
    diagnostics["invalid_reason_counts"] = _sorted_count_items(invalid_counts)
    return selected[:max_selected], diagnostics


def _build_relaxed_paper_discovery_summary(
    candidate_evidence: list[dict[str, Any]],
    decision_journal_entries: list[DecisionJournalEntry],
    *,
    enabled: bool,
    score_threshold: float,
    max_observations: int,
) -> dict[str, Any]:
    selected_rows, diagnostics = _select_relaxed_paper_discovery_rows(
        candidate_evidence,
        decision_journal_entries,
        enabled=enabled,
        score_threshold=score_threshold,
        max_observations=max_observations,
    )
    decision_counts: dict[str, int] = {}
    family_counts: dict[str, int] = {}
    incremental_keys: list[str] = []
    for row in selected_rows:
        decision = str(row.get("strict_policy_decision", "unknown")) or "unknown"
        family = str(row.get("family", "unknown")) or "unknown"
        decision_counts[decision] = decision_counts.get(decision, 0) + 1
        family_counts[family] = family_counts.get(family, 0) + 1
        if decision not in _RELAXED_PAPER_STRICT_DECISIONS:
            key = str(row.get("candidate_key", ""))
            if key:
                incremental_keys.append(key)

    threshold = max(0.0, min(1.0, _safe_float(score_threshold, 0.60)))
    max_selected = max(0, int(max_observations))
    return {
        "relaxed_paper_discovery_version": 1,
        "relaxed_paper_discovery_enabled": bool(enabled),
        "relaxed_paper_discovery_paper_only": True,
        "relaxed_paper_discovery_not_for_live": True,
        "relaxed_paper_discovery_policy": "score_only_even_if_live_blocked_shadow_learning",
        "relaxed_paper_discovery_score_threshold": round(threshold, 6),
        "relaxed_paper_discovery_max_observations": max_selected,
        "relaxed_paper_discovery_score_threshold_candidate_count": diagnostics["score_threshold_candidate_count"],
        "relaxed_paper_discovery_selected_candidate_count": len(selected_rows),
        "relaxed_paper_discovery_incremental_observation_count": len(incremental_keys),
        "relaxed_paper_discovery_blocked_by_live_gate_count": diagnostics["blocked_by_live_gate_count"],
        "relaxed_paper_discovery_missing_journal_entry_count": diagnostics["missing_journal_entry_count"],
        "relaxed_paper_discovery_invalid_candidate_count": diagnostics["invalid_candidate_count"],
        "relaxed_paper_discovery_blocked_by_live_gate_reason_counts": diagnostics[
            "blocked_by_live_gate_reason_counts"
        ],
        "relaxed_paper_discovery_invalid_reason_counts": diagnostics["invalid_reason_counts"],
        "relaxed_paper_discovery_selected_decision_counts": _sorted_count_items(decision_counts),
        "relaxed_paper_discovery_selected_family_counts": _sorted_count_items(family_counts),
        "relaxed_paper_discovery_incremental_candidate_keys": incremental_keys,
        "relaxed_paper_discovery_top_candidates": selected_rows[:25],
    }


def _build_relaxed_paper_shadow_observations(
    candidate_keys: list[str],
    decision_journal_entries: list[DecisionJournalEntry],
    *,
    default_requested_notional: float,
) -> list[ShadowTradeObservation]:
    journal_by_key = {_journal_entry_candidate_key(entry): entry for entry in decision_journal_entries}
    observations: list[ShadowTradeObservation] = []
    for candidate_key in dict.fromkeys(candidate_keys):
        entry = journal_by_key.get(candidate_key)
        if entry is None:
            continue
        shadow_input = shadow_trade_input_from_journal_entry(
            entry,
            default_requested_notional=default_requested_notional,
        )
        executable_price = _relaxed_paper_entry_executable_price(entry)
        relaxed_key = f"{_RELAXED_PAPER_DISCOVERY_PREFIX}|{shadow_input.candidate_key}"
        relaxed_case_id = f"{_RELAXED_PAPER_DISCOVERY_PREFIX}|{shadow_input.case_id}"
        relaxed_input = replace(
            shadow_input,
            candidate_key=relaxed_key,
            case_id=relaxed_case_id,
            decision="relaxed_paper_discovery",
            event_type="relaxed_paper_discovery_selected",
            reference_price=executable_price or shadow_input.reference_price,
        )
        observation = build_shadow_trade_observation(relaxed_input)
        observations.append(replace(observation, event_type="relaxed_paper_discovery_selected"))
    return observations


def _prefix_shadow_pnl_summary(summary: Mapping[str, Any], *, prefix: str) -> dict[str, Any]:
    prefixed: dict[str, Any] = {}
    for key, value in summary.items():
        if key.startswith("shadow_pnl_"):
            prefixed[f"{prefix}_{key[len('shadow_pnl_'):]}"] = value
    return prefixed


def _build_candidate_evidence(
    record: Any,
    *,
    advisory_forecast_probability_by_id: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    proposed_by_id = {
        _candidate_evidence_text(getattr(hypothesis, "hypothesis_id", "")): hypothesis
        for hypothesis in tuple(getattr(record, "proposed", ()) or ())
    }
    evidence: list[dict[str, Any]] = []
    for trace in tuple(getattr(record, "decision_traces", ()) or ()):
        hypothesis_id = _candidate_evidence_text(getattr(trace, "hypothesis_id", ""))
        source_hypothesis = proposed_by_id.get(hypothesis_id)
        metadata = getattr(source_hypothesis, "metadata", {}) if source_hypothesis is not None else {}
        if not isinstance(metadata, Mapping):
            metadata = {}
        advisory_metadata = dict((advisory_forecast_probability_by_id or {}).get(hypothesis_id, {}))
        diagnostic_metadata_source = _drop_zero_probability_placeholders(metadata) if advisory_metadata else metadata
        diagnostic_metadata = {**diagnostic_metadata_source, **advisory_metadata}

        market_id = _candidate_evidence_text(getattr(trace, "market_id", "")) or _candidate_evidence_text(
            metadata.get("market_id", "")
        )
        family = _candidate_evidence_text(metadata.get("family", ""))
        token_id = _normalize_token_id(metadata.get("token_id", ""))
        condition_id = _candidate_evidence_text(metadata.get("condition_id", ""))
        trade_side = _candidate_evidence_text(metadata.get("trade_side", "")).lower()
        source_type = _candidate_evidence_text(metadata.get("source_type", "missing")) or "missing"
        validation_reason = _candidate_evidence_text(getattr(trace, "validation_reason", ""))
        candidate_key = _candidate_evidence_key(
            family=family,
            market_id=market_id,
            token_id=token_id,
            trade_side=trade_side,
            hypothesis_id=hypothesis_id,
        )
        evidence.append(
            {
                "candidate_key": candidate_key,
                "candidate_key_stable": bool(hypothesis_id and market_id and family),
                "hypothesis_id": hypothesis_id,
                "market_id": market_id,
                "token_id": token_id,
                "condition_id": condition_id,
                "family": family,
                "trade_side": trade_side,
                "source_type": source_type,
                "advisory_only": True,
                "not_for_runtime_policy": True,
                "decision": _candidate_evidence_text(getattr(trace, "governance_decision", "")),
                "validation_decision": _candidate_evidence_text(getattr(trace, "validation_decision", "")),
                "governance_decision": _candidate_evidence_text(getattr(trace, "governance_decision", "")),
                "validation_reason": validation_reason,
                "governance_reasons": _candidate_evidence_strings(getattr(trace, "governance_reasons", ())),
                "degradation_reasons": [validation_reason] if validation_reason else [],
                "promotion_block_reasons": _candidate_evidence_strings(getattr(trace, "promotion_block_reasons", ())),
                "validation_overlay_reasons": _candidate_evidence_strings(
                    getattr(trace, "validation_overlay_reasons", ())
                ),
                "shadow_promotion_eligible": _safe_bool(getattr(trace, "shadow_promotion_eligible", True), True),
                "shadow_evidence_required": _safe_bool(getattr(trace, "shadow_evidence_required", False), False),
                "forecast_shadow_tier": _candidate_evidence_text(getattr(trace, "forecast_shadow_tier", "")),
                "base_validation_score": round(_safe_float(getattr(trace, "base_validation_score", 0.0), 0.0), 6),
                "validation_score": round(_safe_float(getattr(trace, "validation_score", 0.0), 0.0), 6),
                "adjusted_validation_score": round(
                    _safe_float(getattr(trace, "adjusted_validation_score", 0.0), 0.0), 6
                ),
                "semantic_penalty": round(_safe_float(getattr(trace, "semantic_penalty", 0.0), 0.0), 6),
                "forecast_penalty": round(_safe_float(getattr(trace, "forecast_penalty", 0.0), 0.0), 6),
                "confidence_multiplier": round(_safe_float(getattr(trace, "confidence_multiplier", 0.0), 0.0), 6),
                "drift_score": round(_safe_float(getattr(trace, "drift_score", 0.0), 0.0), 6),
                "drift_reasons": _candidate_evidence_strings(getattr(trace, "drift_reasons", ())),
                "regime_state": _candidate_evidence_text(getattr(trace, "regime_state", "")),
                "live_allowed": _safe_bool(getattr(trace, "live_allowed", False), False),
                "live_reasons": _candidate_evidence_strings(getattr(trace, "live_reasons", ())),
                "expected_value_diagnostics": build_expected_value_diagnostic(diagnostic_metadata),
                "expected_value_input_diagnostics": build_expected_value_input_diagnostic(diagnostic_metadata),
                "forecast_probability_advisory": _advisory_forecast_probability_evidence(diagnostic_metadata),
            }
        )
    evidence.sort(key=lambda row: (str(row.get("candidate_key", "")), str(row.get("hypothesis_id", ""))))
    return evidence


def _build_phase4_ev_operator_closeout_summary(
    diagnostics: Mapping[str, Any],
) -> dict[str, Any]:
    status = str(diagnostics.get("phase4_ev_status", "")).strip()
    next_action = str(diagnostics.get("phase4_ev_next_action", "")).strip()
    if not status:
        closeout_status = "phase4_ev_operator_closeout_blocked"
        next_action = "repair_missing_phase4_ev_status_before_policy_discussion"
    elif status in {
        "phase4_compare_only_no_trusted_ev_evidence",
        "phase4_compare_only_evidence_blocked",
    }:
        closeout_status = "phase4_ev_operator_closeout_blocked"
    elif status == "phase4_compare_only_policy_ev_mismatch_detected":
        closeout_status = "phase4_ev_operator_closeout_review_required"
    elif status == "phase4_compare_only_policy_ev_aligned_for_review":
        closeout_status = "phase4_ev_operator_closeout_human_review_only"
    else:
        closeout_status = "phase4_ev_operator_closeout_blocked"
        next_action = "repair_unknown_phase4_ev_status_before_policy_discussion"

    return {
        "phase4_ev_operator_closeout_version": 1,
        "phase4_ev_operator_closeout_advisory_only": True,
        "phase4_ev_operator_closeout_not_for_runtime_policy": True,
        "phase4_ev_operator_closeout_source_status": status or "missing",
        "phase4_ev_operator_closeout_status": closeout_status,
        "phase4_ev_operator_closeout_next_action": next_action or "repair_phase4_ev_evidence_before_policy_discussion",
        "phase4_ev_operator_closeout_runtime_policy_changed": False,
        "phase4_ev_operator_closeout_live_execution_authorized": False,
        "phase4_ev_operator_closeout_clob_submission_authorized": False,
        "phase4_ev_operator_closeout_clob_cancellation_authorized": False,
    }


def _build_polymarket_candidate_probe_quality_manifest(
    *,
    cycle_id: int,
    scan_volume_summary: Mapping[str, Any],
) -> dict[str, Any]:
    drop_reason_counts = _coerce_count_mapping(scan_volume_summary.get("discovery_drop_reason_counts", {}))
    probe_status_counts = _coerce_count_mapping(scan_volume_summary.get("probe_manifest_status_counts", {}))
    discovery_status_counts = _coerce_count_mapping(scan_volume_summary.get("discovery_manifest_status_counts", {}))
    candidate_budget = _safe_count(scan_volume_summary.get("discovery_candidate_budget", 0))
    candidate_rows_seen = _safe_count(scan_volume_summary.get("discovery_candidate_rows_seen", 0))
    discovered_total = _safe_count(scan_volume_summary.get("discovery_discovered_total", 0))
    prefilter_passed = _safe_count(scan_volume_summary.get("discovery_prefilter_passed_count", 0))
    book_probe_attempts = _safe_count(scan_volume_summary.get("discovery_book_probe_attempts", 0))
    usable_bundle_total = _safe_count(scan_volume_summary.get("discovery_usable_bundle_total", 0))
    unprobed_prefiltered = _safe_count(scan_volume_summary.get("discovery_coverage_unprobed_prefiltered_count", 0))
    quote_shortlist_count = book_probe_attempts + max(0, unprobed_prefiltered)
    market_limit_role = str(scan_volume_summary.get("discovery_market_limit_role", "") or "").strip()
    universe_blockers = _coerce_text_list(scan_volume_summary.get("discovery_universe_blockers", ()))
    coverage_gap_reason_counts = _coerce_count_mapping(scan_volume_summary.get("discovery_coverage_gap_reason_counts", {}))
    low_quality_batch_quote_count = drop_reason_counts.get("low_quality_batch_quote", 0)
    no_batch_quote_count = drop_reason_counts.get("no_batch_quote", 0)
    manifest_ready = _safe_bool(scan_volume_summary.get("discovery_manifest_ready", False)) and _safe_bool(
        scan_volume_summary.get("probe_manifest_ready", False)
    )
    market_limit_is_universe_cap = bool(market_limit_role and market_limit_role != "usable_bundle_target_not_universe_cap")
    blockers: list[str] = []
    if not manifest_ready:
        blockers.append("candidate_probe_manifest_not_ready")
    if candidate_rows_seen <= 0:
        blockers.append("no_candidate_rows_seen")
    if prefilter_passed <= 0:
        blockers.append("no_prefilter_passed_candidates")
    if quote_shortlist_count <= 0:
        blockers.append("no_quote_shortlist_candidates")
    if book_probe_attempts <= 0:
        blockers.append("no_book_probe_attempts")
    if market_limit_is_universe_cap:
        blockers.append("market_limit_is_universe_cap")
    for blocker in universe_blockers:
        blockers.append(f"universe:{blocker}")
    for reason, count in coverage_gap_reason_counts.items():
        if count > 0:
            blockers.append(f"coverage_gap:{reason}")

    unique_blockers = sorted(set(blockers))
    quality_ready = bool(
        manifest_ready
        and candidate_rows_seen > 0
        and prefilter_passed > 0
        and quote_shortlist_count > 0
        and book_probe_attempts > 0
    )
    no_edge_interpretation_allowed = bool(
        quality_ready and not unique_blockers and _safe_bool(scan_volume_summary.get("discovery_universe_complete", False))
    )

    return {
        "polymarket_candidate_probe_quality_manifest_version": 1,
        "polymarket_candidate_probe_quality_advisory_only": True,
        "polymarket_candidate_probe_quality_not_for_runtime_policy": True,
        "polymarket_candidate_probe_quality_cycle_id": int(cycle_id),
        "polymarket_candidate_probe_quality_ready": quality_ready,
        "polymarket_candidate_probe_quality_blockers": unique_blockers,
        "polymarket_candidate_probe_quality_no_edge_interpretation_allowed": no_edge_interpretation_allowed,
        "polymarket_candidate_probe_quality_low_quality_batch_quotes_executable_evidence": False,
        "polymarket_candidate_probe_quality_market_limit_is_universe_cap": market_limit_is_universe_cap,
        "polymarket_candidate_probe_quality_market_limit_role": market_limit_role,
        "polymarket_candidate_probe_quality_lifecycle_counts": {
            "universe_candidate_budget": candidate_budget,
            "universe_candidate_rows_seen": candidate_rows_seen,
            "deduped_discovered_markets": discovered_total,
            "prefilter_passed_candidates": prefilter_passed,
            "quote_shortlist_candidates": quote_shortlist_count,
            "book_probe_attempts": book_probe_attempts,
            "executable_evidence_bundles": usable_bundle_total,
        },
        "polymarket_candidate_probe_quality_drop_reason_counts": drop_reason_counts,
        "polymarket_candidate_probe_quality_coverage_gap_reason_counts": coverage_gap_reason_counts,
        "polymarket_candidate_probe_quality_discovery_manifest_status_counts": discovery_status_counts,
        "polymarket_candidate_probe_quality_probe_manifest_status_counts": probe_status_counts,
        "polymarket_candidate_probe_quality_low_quality_batch_quote_count": low_quality_batch_quote_count,
        "polymarket_candidate_probe_quality_no_batch_quote_count": no_batch_quote_count,
        "polymarket_candidate_probe_quality_unprobed_prefiltered_count": unprobed_prefiltered,
    }


def _build_scan_volume_summary(scanned: list[dict[str, Any]], scan_report: Any) -> dict[str, Any]:
    scan_family_counts = _coerce_count_mapping(getattr(scan_report, "scan_family_counts", {}))
    if not scan_family_counts:
        scan_family_counts = _count_scan_families(scanned)
    return {
        "discovery_markets_primary_count": _safe_count(
            getattr(scan_report, "discovery_markets_primary_count", 0)
        ),
        "discovery_markets_event_count": _safe_count(
            getattr(scan_report, "discovery_markets_event_count", 0)
        ),
        "discovery_discovered_total": _safe_count(
            getattr(scan_report, "discovery_discovered_total", 0)
        ),
        "discovery_usable_bundle_total": _safe_count(
            getattr(scan_report, "discovery_usable_bundle_total", 0)
        ),
        "discovery_drop_reason_counts": _coerce_count_mapping(
            getattr(scan_report, "discovery_drop_reason_counts", {})
        ),
        "discovery_usable_bundle_target": _safe_count(
            getattr(scan_report, "discovery_usable_bundle_target", 0)
        ),
        "discovery_candidate_budget": _safe_count(
            getattr(scan_report, "discovery_candidate_budget", 0)
        ),
        "discovery_candidate_rows_seen": _safe_count(
            getattr(scan_report, "discovery_candidate_rows_seen", 0)
        ),
        "discovery_duplicate_market_count": _safe_count(
            getattr(scan_report, "discovery_duplicate_market_count", 0)
        ),
        "discovery_book_probe_attempts": _safe_count(
            getattr(scan_report, "discovery_book_probe_attempts", 0)
        ),
        "discovery_wide_mode_enabled": _safe_bool(
            getattr(scan_report, "discovery_wide_mode_enabled", False)
        ),
        "discovery_prefilter_passed_count": _safe_count(
            getattr(scan_report, "discovery_prefilter_passed_count", 0)
        ),
        "discovery_book_probe_budget": _safe_count(
            getattr(scan_report, "discovery_book_probe_budget", 0)
        ),
        "discovery_book_probe_budget_exhausted": _safe_bool(
            getattr(scan_report, "discovery_book_probe_budget_exhausted", False)
        ),
        "discovery_book_probe_chunk_size": _safe_count(
            getattr(scan_report, "discovery_book_probe_chunk_size", 0)
        ),
        "discovery_book_probe_pause_count": _safe_count(
            getattr(scan_report, "discovery_book_probe_pause_count", 0)
        ),
        "discovery_usable_bundle_shortfall": _safe_count(
            getattr(scan_report, "discovery_usable_bundle_shortfall", 0)
        ),
        "discovery_budget_exhausted": _safe_bool(
            getattr(scan_report, "discovery_budget_exhausted", False)
        ),
        "discovery_exhaustion_reason_counts": _coerce_count_mapping(
            getattr(scan_report, "discovery_exhaustion_reason_counts", {})
        ),
        "discovery_gamma_pagination_enabled": _safe_bool(
            getattr(scan_report, "discovery_gamma_pagination_enabled", False)
        ),
        "discovery_gamma_page_size": _safe_count(
            getattr(scan_report, "discovery_gamma_page_size", 0)
        ),
        "discovery_gamma_markets_pages_fetched": _safe_count(
            getattr(scan_report, "discovery_gamma_markets_pages_fetched", 0)
        ),
        "discovery_gamma_events_pages_fetched": _safe_count(
            getattr(scan_report, "discovery_gamma_events_pages_fetched", 0)
        ),
        "discovery_gamma_market_offsets": _coerce_offset_list(
            getattr(scan_report, "discovery_gamma_market_offsets", ())
        ),
        "discovery_gamma_event_offsets": _coerce_offset_list(
            getattr(scan_report, "discovery_gamma_event_offsets", ())
        ),
        "discovery_gamma_pagination_mode": str(
            getattr(scan_report, "discovery_gamma_pagination_mode", "offset") or "offset"
        ).strip(),
        "discovery_gamma_keyset_missing_cursor_count": _safe_count(
            getattr(scan_report, "discovery_gamma_keyset_missing_cursor_count", 0)
        ),
        "discovery_gamma_keyset_duplicate_cursor_count": _safe_count(
            getattr(scan_report, "discovery_gamma_keyset_duplicate_cursor_count", 0)
        ),
        "collection_mode": str(getattr(scan_report, "collection_mode", "") or "").strip(),
        "data_mode_blocked_count": _safe_count(getattr(scan_report, "data_mode_blocked_count", 0)),
        "data_mode_blocked_family_counts": _coerce_count_mapping(
            getattr(scan_report, "data_mode_blocked_family_counts", {})
        ),
        "data_mode_blocked_reason_counts": _coerce_count_mapping(
            getattr(scan_report, "data_mode_blocked_reason_counts", {})
        ),
        "endpoint_call_counts": _coerce_count_mapping(getattr(scan_report, "endpoint_call_counts", {})),
        "endpoint_error_counts": _coerce_count_mapping(getattr(scan_report, "endpoint_error_counts", {})),
        "endpoint_error_samples": getattr(scan_report, "endpoint_error_samples", {}) or {},
        "schema_miss_counts": _coerce_count_mapping(getattr(scan_report, "schema_miss_counts", {})),
        "degraded": _safe_bool(getattr(scan_report, "degraded", False)),
        "degradation_reasons": _coerce_text_list(getattr(scan_report, "degradation_reasons", ())),
        "discovery_sampling_mode": str(getattr(scan_report, "discovery_sampling_mode", "") or "").strip(),
        "discovery_market_limit_role": str(getattr(scan_report, "discovery_market_limit_role", "") or "").strip(),
        "discovery_coverage_candidate_budget_exhausted": _safe_bool(
            getattr(scan_report, "discovery_coverage_candidate_budget_exhausted", False)
        ),
        "discovery_coverage_discovered_ratio": _safe_float(
            getattr(scan_report, "discovery_coverage_discovered_ratio", 0.0), 0.0
        ),
        "discovery_coverage_prefilter_ratio": _safe_float(
            getattr(scan_report, "discovery_coverage_prefilter_ratio", 0.0), 0.0
        ),
        "discovery_coverage_book_probe_ratio": _safe_float(
            getattr(scan_report, "discovery_coverage_book_probe_ratio", 0.0), 0.0
        ),
        "discovery_coverage_unprobed_prefiltered_count": _safe_count(
            getattr(scan_report, "discovery_coverage_unprobed_prefiltered_count", 0)
        ),
        "discovery_coverage_gap_reason_counts": _coerce_count_mapping(
            getattr(scan_report, "discovery_coverage_gap_reason_counts", {})
        ),
        "discovery_universe_complete": _safe_bool(getattr(scan_report, "discovery_universe_complete", False)),
        "discovery_universe_stop_reason": str(getattr(scan_report, "discovery_universe_stop_reason", "") or "").strip(),
        "discovery_universe_blockers": _coerce_text_list(
            getattr(scan_report, "discovery_universe_blockers", ())
        ),
        "discovery_manifest_ready": _safe_bool(getattr(scan_report, "discovery_manifest_ready", False)),
        "probe_manifest_ready": _safe_bool(getattr(scan_report, "probe_manifest_ready", False)),
        "discovery_manifest_row_count": len(_coerce_manifest_row_list(getattr(scan_report, "discovery_manifest_rows", ()))),
        "probe_manifest_row_count": len(_coerce_manifest_row_list(getattr(scan_report, "probe_manifest_rows", ()))),
        "discovery_manifest_rows_sample": _manifest_sample(
            getattr(scan_report, "discovery_manifest_rows", ())
        ),
        "probe_manifest_rows_sample": _manifest_sample(
            getattr(scan_report, "probe_manifest_rows", ())
        ),
        "discovery_manifest_truncated_count": _manifest_truncated_count(
            getattr(scan_report, "discovery_manifest_rows", ())
        ),
        "probe_manifest_truncated_count": _manifest_truncated_count(
            getattr(scan_report, "probe_manifest_rows", ())
        ),
        "discovery_manifest_status_counts": _manifest_status_counts(
            getattr(scan_report, "discovery_manifest_rows", ()), "prefilter_status"
        ),
        "probe_manifest_status_counts": _manifest_status_counts(
            getattr(scan_report, "probe_manifest_rows", ()), "probe_status"
        ),
        "scan_family_counts": scan_family_counts,
        "scan_source_counts": _coerce_count_mapping(getattr(scan_report, "scan_source_counts", {})),
        "quote_book_freshness_row_count": _safe_count(
            getattr(scan_report, "quote_book_freshness_row_count", 0)
        ),
        "quote_book_freshness_bundle_count": _safe_count(
            getattr(scan_report, "quote_book_freshness_bundle_count", 0)
        ),
        "quote_book_freshness_row_issue_counts": _coerce_count_mapping(
            getattr(scan_report, "quote_book_freshness_row_issue_counts", {})
        ),
        "quote_book_freshness_bundle_issue_counts": _coerce_count_mapping(
            getattr(scan_report, "quote_book_freshness_bundle_issue_counts", {})
        ),
        "quote_book_freshness_max_age_seconds": _safe_float(
            getattr(scan_report, "quote_book_freshness_max_age_seconds", 0.0),
            0.0,
        ),
        "quote_book_freshness_staleness_threshold_seconds": _safe_float(
            getattr(scan_report, "quote_book_freshness_staleness_threshold_seconds", 0.0),
            0.0,
        ),
        "quote_book_freshness_ready": _safe_bool(
            getattr(scan_report, "quote_book_freshness_ready", False)
        ),
        "polymarket_outcome_parity_scanned_row_count": _safe_count(
            getattr(scan_report, "polymarket_outcome_parity_scanned_row_count", 0)
        ),
        "polymarket_outcome_parity_scanned_market_count": _safe_count(
            getattr(scan_report, "polymarket_outcome_parity_scanned_market_count", 0)
        ),
        "polymarket_outcome_parity_no_edge_row_count": _safe_count(
            getattr(scan_report, "polymarket_outcome_parity_no_edge_row_count", 0)
        ),
        "polymarket_outcome_parity_no_edge_reason_counts": _coerce_count_mapping(
            getattr(scan_report, "polymarket_outcome_parity_no_edge_reason_counts", {})
        ),
        "polymarket_outcome_parity_scan_max_abs_gap_bps": _safe_float(
            getattr(scan_report, "polymarket_outcome_parity_scan_max_abs_gap_bps", 0.0),
            0.0,
        ),
        "polymarket_outcome_parity_scan_total_book_depth_notional": _safe_float(
            getattr(scan_report, "polymarket_outcome_parity_scan_total_book_depth_notional", 0.0),
            0.0,
        ),
        "polymarket_outcome_parity_scan_source_type_counts": _coerce_count_mapping(
            getattr(scan_report, "polymarket_outcome_parity_scan_source_type_counts", {})
        ),
    }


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
        return _next_auto_calibration_cycle_id(
            storage.list_decision_journal(max_rows=config.decision_journal_history_limit),
            config.artifacts_dir,
        )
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
        bid_book_levels = row.get("bid_book_levels", ())
        ask_book_levels = row.get("ask_book_levels", ())
        best_bid = _best_book_price_from_row(row.get("best_bid", 0.0), bid_book_levels)
        best_ask = _best_book_price_from_row(row.get("best_ask", 0.0), ask_book_levels)
        mid_price = _safe_float(row.get("mid_price", row.get("midpoint", reference_price)), reference_price)
        seed.append(
            Hypothesis(
                hypothesis_id=hypothesis_id,
                title=f"{family} on {market_id or 'unknown-market'}",
                rationale=f"scanner family={family}",
                confidence=confidence,
                metadata={
                    "market_id": market_id,
                    "token_id": token_id,
                    "family": family,
                    "trade_side": trade_side,
                    "reference_price": str(row.get("reference_price", reference_price)),
                    "schema_version": "2",
                    "case_id": str(row.get("case_id", "")),
                    "run_id": str(row.get("run_id", "")),
                    "event_version": "1",
                    "market_title": str(row.get("market_title", row.get("question", ""))),
                    "question": str(row.get("question", "")),
                    "rules": str(row.get("rules", row.get("rules_text", ""))),
                    "outcome": _outcome_text(row),
                    "outcome_names": _outcome_names_text(row),
                    "event_title": str(row.get("event_title", "")),
                    "condition_id": str(row.get("condition_id", "")),
                    "market_url": _market_url_from_row(row),
                    "market_category": _market_category_from_row(row),
                    "market_category_source": _market_category_source_from_row(row),
                    "market_tags": _market_tags_text(row),
                    "best_bid": str(best_bid),
                    "best_ask": str(best_ask),
                    "mid_price": str(mid_price),
                    "book_depth_notional": str(_safe_float(row.get("book_depth_notional", row.get("book_depth", 0.0)), 0.0)),
                    "bid_depth_notional": str(_safe_float(row.get("bid_depth_notional", 0.0), 0.0)),
                    "ask_depth_notional": str(_safe_float(row.get("ask_depth_notional", 0.0), 0.0)),
                    "book_ts": str(row.get("book_ts", row.get("market_snapshot_ts", ""))),
                    "bid_book_levels": _compact_json_text(bid_book_levels),
                    "ask_book_levels": _compact_json_text(ask_book_levels),
                    "forecast_model_version": str(row.get("forecast_model_version", "")),
                    "forecast_gate_reason": str(row.get("forecast_gate_reason", "")),
                    "forecast_accepted": str(bool(row.get("forecast_accepted", False))).lower(),
                    "ev": str(_safe_float(row.get("ev", row.get("expected_value", 0.0)), 0.0)),
                    "edge_bps": str(_safe_float(row.get("edge_bps", row.get("structural_pair_executable_edge_bps", 0.0)), 0.0)),
                    "fees_bps": str(_safe_float(row.get("fees_bps", row.get("taker_base_fee", 0.0)), 0.0)),
                    "slippage_bps": str(_safe_float(row.get("slippage_bps", row.get("structural_pair_slippage_reserve_bps", 0.0)), 0.0)),
                    "capacity_notional": str(
                        _safe_float(row.get("capacity_notional", row.get("structural_pair_depth_capacity_notional", 0.0)), 0.0)
                    ),
                    "model_probability": str(row.get("model_probability", "")),
                    "predicted_probability": str(row.get("predicted_probability", "")),
                    "forecast_probability": str(row.get("forecast_probability", "")),
                    "hybrid_probability": str(row.get("hybrid_probability", "")),
                    "market_prior": str(row.get("market_prior", "")),
                    "spread_bps": str(row.get("spread_bps", 18.0)),
                    "taker_base_fee": str(row.get("taker_base_fee", "")),
                    "signal_strength": str(row.get("signal_strength", signal_strength)),
                    "liquidity_score": str(row.get("liquidity_score", liquidity_score)),
                    "volume": str(row.get("volume", volume)),
                    "rules_hash": str(row.get("rules_hash", "")),
                    "market_snapshot_ts": str(row.get("market_snapshot_ts", "")),
                    "rules_snapshot_ts": str(row.get("rules_snapshot_ts", "")),
                    "source_type": str(row.get("source_type", "missing")),
                    "clarification_seen": str(bool(row.get("clarification_seen", False))).lower(),
                    "revised_data_sensitive": str(bool(row.get("revised_data_sensitive", False))).lower(),
                    "late_resolution_source_exposure": str(bool(row.get("late_resolution_source_exposure", False))).lower(),
                    "semantic_claim_id": str(row.get("semantic_claim_id", "")),
                    "semantic_claim_subject": str(row.get("semantic_claim_subject", "")),
                    "semantic_claim_comparator": str(row.get("semantic_claim_comparator", "unknown")),
                    "semantic_claim_threshold": str(row.get("semantic_claim_threshold", "")),
                    "semantic_claim_time_scope": str(row.get("semantic_claim_time_scope", "")),
                    "semantic_claim_resolution_authority": str(row.get("semantic_claim_resolution_authority", "")),
                    "semantic_claim_confidence": str(_safe_float(row.get("semantic_claim_confidence", 0.0), 0.0)),
                    "semantic_claim_provider": str(row.get("semantic_claim_provider", "")),
                    "semantic_ambiguity_score": str(_safe_float(row.get("semantic_ambiguity_score", 0.0), 0.0)),
                    "semantic_ambiguity_level": str(row.get("semantic_ambiguity_level", "low")),
                    "semantic_ambiguity_flags": ",".join(
                        str(token).strip() for token in row.get("semantic_ambiguity_flags", []) if str(token).strip()
                    ),
                    "semantic_ambiguity_blocked": str(bool(row.get("semantic_ambiguity_blocked", False))).lower(),
                    "semantic_ambiguity_provider": str(row.get("semantic_ambiguity_provider", "")),
                    "claim_cluster_id": str(row.get("claim_cluster_id", "")),
                    "claim_graph_peer_count": str(int(_safe_float(row.get("claim_graph_peer_count", 0.0), 0.0))),
                    "claim_graph_peer_market_ids": ",".join(
                        str(token).strip() for token in row.get("claim_graph_peer_market_ids", []) if str(token).strip()
                    ),
                    "claim_graph_relation_types": ",".join(
                        str(token).strip() for token in row.get("claim_graph_relation_types", []) if str(token).strip()
                    ),
                    "monitor_only": str(bool(row.get("monitor_only", False))).lower(),
                    "claim_relation_type": str(row.get("claim_relation_type", "")),
                    "claim_relation_peer_count": str(int(_safe_float(row.get("claim_relation_peer_count", 0.0), 0.0))),
                    "claim_relation_peer_market_ids": ",".join(
                        str(token).strip() for token in row.get("claim_relation_peer_market_ids", []) if str(token).strip()
                    ),
                    "semantic_risk_type": str(row.get("semantic_risk_type", "")),
                    "semantic_risk_score": str(_safe_float(row.get("semantic_risk_score", 0.0), 0.0)),
                    "semantic_risk_level": str(row.get("semantic_risk_level", "")),
                    "semantic_risk_flags": ",".join(
                        str(token).strip() for token in row.get("semantic_risk_flags", []) if str(token).strip()
                    ),
                    "structural_gap_bps": str(_safe_float(row.get("structural_gap_bps", 0.0), 0.0)),
                    "structural_gap_peer_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_gap_peer_market_ids", []) if str(token).strip()
                    ),
                    "structural_dislocation_case": str(row.get("structural_dislocation_case", "")),
                    "structural_dislocation_summary": str(row.get("structural_dislocation_summary", "")),
                    "structural_opportunity_score": str(_safe_float(row.get("structural_opportunity_score", 0.0), 0.0)),
                    "structural_opportunity_rank": str(int(_safe_float(row.get("structural_opportunity_rank", 0.0), 0.0))),
                    "structural_trade_template": str(row.get("structural_trade_template", "")),
                    "structural_anchor_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_anchor_market_ids", []) if str(token).strip()
                    ),
                    "structural_net_edge_bps": str(_safe_float(row.get("structural_net_edge_bps", 0.0), 0.0)),
                    "structural_pair_id": str(row.get("structural_pair_id", "")),
                    "structural_leg_plan": json.dumps(
                        row.get("structural_leg_plan", []),
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                    "structural_pair_notional_hint": str(_safe_float(row.get("structural_pair_notional_hint", 0.0), 0.0)),
                    "structural_pair_cost_floor_bps": str(_safe_float(row.get("structural_pair_cost_floor_bps", 0.0), 0.0)),
                    "structural_pair_displayed_edge_bps": str(_safe_float(row.get("structural_pair_displayed_edge_bps", 0.0), 0.0)),
                    "structural_pair_effective_spread_bps": str(_safe_float(row.get("structural_pair_effective_spread_bps", 0.0), 0.0)),
                    "structural_pair_slippage_reserve_bps": str(_safe_float(row.get("structural_pair_slippage_reserve_bps", 0.0), 0.0)),
                    "structural_pair_fee_floor_bps": str(_safe_float(row.get("structural_pair_fee_floor_bps", 0.0), 0.0)),
                    "structural_pair_target_notional": str(_safe_float(row.get("structural_pair_target_notional", 0.0), 0.0)),
                    "structural_pair_executable_notional": str(_safe_float(row.get("structural_pair_executable_notional", 0.0), 0.0)),
                    "structural_pair_unfilled_notional": str(_safe_float(row.get("structural_pair_unfilled_notional", 0.0), 0.0)),
                    "structural_pair_fill_ratio": str(_safe_float(row.get("structural_pair_fill_ratio", 0.0), 0.0)),
                    "structural_pair_partial_fill_status": str(row.get("structural_pair_partial_fill_status", "")),
                    "structural_pair_recommended_notional": str(_safe_float(row.get("structural_pair_recommended_notional", 0.0), 0.0)),
                    "structural_pair_composition_mode": str(row.get("structural_pair_composition_mode", "")),
                    "structural_pair_composition_leg_count": str(int(_safe_float(row.get("structural_pair_composition_leg_count", 0.0), 0.0))),
                    "structural_pair_composition_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_pair_composition_market_ids", []) if str(token).strip()
                    ),
                    "structural_pair_search_leg_count": str(int(_safe_float(row.get("structural_pair_search_leg_count", 0.0), 0.0))),
                    "structural_pair_search_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_pair_search_market_ids", []) if str(token).strip()
                    ),
                    "structural_pair_excluded_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_pair_excluded_market_ids", []) if str(token).strip()
                    ),
                    "structural_pair_selection_reason": str(row.get("structural_pair_selection_reason", "")),
                    "structural_pair_admissible_combination_count": str(
                        int(_safe_float(row.get("structural_pair_admissible_combination_count", 0.0), 0.0))
                    ),
                    "structural_pair_comparison_mode": str(row.get("structural_pair_comparison_mode", "")),
                    "structural_pair_comparison_reference_market_ids": ",".join(
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reference_market_ids", [])
                        if str(token).strip()
                    ),
                    "structural_pair_comparison_reference_leg_count": str(
                        int(_safe_float(row.get("structural_pair_comparison_reference_leg_count", 0.0), 0.0))
                    ),
                    "structural_pair_comparison_reference_partial_fill_status": str(
                        row.get("structural_pair_comparison_reference_partial_fill_status", "")
                    ),
                    "structural_pair_comparison_reference_viability_status": str(
                        row.get("structural_pair_comparison_reference_viability_status", "")
                    ),
                    "structural_pair_comparison_reference_score": str(
                        _safe_float(row.get("structural_pair_comparison_reference_score", 0.0), 0.0)
                    ),
                    "structural_pair_comparison_reference_recommended_notional": str(
                        _safe_float(row.get("structural_pair_comparison_reference_recommended_notional", 0.0), 0.0)
                    ),
                    "structural_pair_comparison_reference_recommended_edge_bps": str(
                        _safe_float(row.get("structural_pair_comparison_reference_recommended_edge_bps", 0.0), 0.0)
                    ),
                    "structural_pair_comparison_score_delta": str(
                        _safe_float(row.get("structural_pair_comparison_score_delta", 0.0), 0.0)
                    ),
                    "structural_pair_comparison_recommended_notional_delta": str(
                        _safe_float(row.get("structural_pair_comparison_recommended_notional_delta", 0.0), 0.0)
                    ),
                    "structural_pair_comparison_recommended_edge_bps_delta": str(
                        _safe_float(row.get("structural_pair_comparison_recommended_edge_bps_delta", 0.0), 0.0)
                    ),
                    "structural_pair_comparison_degraded_market_ids": ",".join(
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_degraded_market_ids", [])
                        if str(token).strip()
                    ),
                    "structural_pair_comparison_reasons": ",".join(
                        str(token).strip() for token in row.get("structural_pair_comparison_reasons", []) if str(token).strip()
                    ),
                    "structural_pair_comparison_reference_stress_leg_market_ids": ",".join(
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reference_stress_leg_market_ids", [])
                        if str(token).strip()
                    ),
                    "structural_pair_comparison_reference_stress_driver_reasons": ",".join(
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reference_stress_driver_reasons", [])
                        if str(token).strip()
                    ),
                    "structural_pair_depth_asymmetry_ratio": str(_safe_float(row.get("structural_pair_depth_asymmetry_ratio", 0.0), 0.0)),
                    "structural_pair_resize_driver": str(row.get("structural_pair_resize_driver", "")),
                    "structural_pair_resize_driver_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_pair_resize_driver_market_ids", []) if str(token).strip()
                    ),
                    "structural_pair_stress_leg_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_pair_stress_leg_market_ids", []) if str(token).strip()
                    ),
                    "structural_pair_stress_driver_reasons": ",".join(
                        str(token).strip() for token in row.get("structural_pair_stress_driver_reasons", []) if str(token).strip()
                    ),
                    "structural_pair_capacity_bottleneck_market_ids": ",".join(
                        str(token).strip() for token in row.get("structural_pair_capacity_bottleneck_market_ids", []) if str(token).strip()
                    ),
                    "structural_pair_depth_capacity_notional": str(_safe_float(row.get("structural_pair_depth_capacity_notional", 0.0), 0.0)),
                    "structural_pair_depth_utilization": str(_safe_float(row.get("structural_pair_depth_utilization", 0.0), 0.0)),
                    "structural_pair_executable_edge_bps": str(row.get("structural_pair_executable_edge_bps", "")),
                    "structural_pair_recommended_edge_bps": str(_safe_float(row.get("structural_pair_recommended_edge_bps", 0.0), 0.0)),
                    "structural_pair_viability_status": str(row.get("structural_pair_viability_status", "")),
                    "structural_pair_viability_reasons": ",".join(
                        str(token).strip() for token in row.get("structural_pair_viability_reasons", []) if str(token).strip()
                    ),
                    "structural_leg_fill_assumptions": json.dumps(
                        row.get("structural_leg_fill_assumptions", []),
                        ensure_ascii=False,
                        separators=(",", ":"),
                        sort_keys=True,
                    ),
                    "structural_pair_fill_confidence": str(_safe_float(row.get("structural_pair_fill_confidence", 0.0), 0.0)),
                    "structural_pair_simulated_edge_bps": str(_safe_float(row.get("structural_pair_simulated_edge_bps", 0.0), 0.0)),
                    "order_notional": "2",
                    "decision_ts": str(decision_ts),
                },
            )
        )
    return tuple(seed)


def _build_runtime_forecast_shadow_map(
    forecast_scorecard_summary: ForecastScorecardSummary,
    forecast_eval: dict[str, object] | None,
) -> dict[str, RuntimeForecastShadowEvidence]:
    evidence_required = bool(forecast_scorecard_summary.family_leaderboard)
    global_shadow_accepted = bool((forecast_eval or {}).get("accepted", False))
    shadow_map: dict[str, RuntimeForecastShadowEvidence] = {}
    for row in forecast_scorecard_summary.family_leaderboard:
        tier = str(row.leaderboard_tier).strip() or "missing"
        block_reason = None
        promotion_eligible = False
        if not global_shadow_accepted:
            block_reason = "forecast_global_shadow_not_accepted"
        elif not row.robust_across_horizons or tier != "robust":
            block_reason = "forecast_shadow_not_robust"
        elif row.mean_brier_improvement <= 0.0:
            block_reason = "forecast_shadow_nonpositive_brier"
        elif row.mean_hybrid_net_pnl_bps <= 0.0:
            block_reason = "forecast_shadow_nonpositive_net_pnl"
        else:
            promotion_eligible = True
        shadow_map[row.family] = RuntimeForecastShadowEvidence(
            evidence_required=evidence_required,
            supported=True,
            promotion_eligible=promotion_eligible,
            tier=tier,
            block_reason=block_reason,
            warning_signal_count=int(row.warning_signal_count),
            warning_reasons=tuple(str(reason) for reason in row.warning_reasons if str(reason)),
            accepted_horizon_share=float(row.accepted_horizon_share),
            mean_brier_improvement=float(row.mean_brier_improvement),
            mean_hybrid_net_pnl_bps=float(row.mean_hybrid_net_pnl_bps),
        )
    return shadow_map


def _attach_runtime_shadow_metadata(
    hypotheses: tuple[Hypothesis, ...],
    *,
    forecast_scorecard_summary: ForecastScorecardSummary,
    forecast_eval: dict[str, object] | None,
) -> tuple[Hypothesis, ...]:
    shadow_map = _build_runtime_forecast_shadow_map(forecast_scorecard_summary, forecast_eval)
    evidence_required = any(evidence.evidence_required for evidence in shadow_map.values())
    default_evidence = RuntimeForecastShadowEvidence(
        evidence_required=evidence_required,
        supported=False,
        promotion_eligible=not evidence_required,
        tier="missing",
        block_reason="forecast_shadow_missing" if evidence_required else None,
    )
    attached: list[Hypothesis] = []
    for hypothesis in hypotheses:
        family = str(hypothesis.metadata.get("family", "")).strip()
        evidence = shadow_map.get(family, default_evidence)
        attached.append(
            Hypothesis(
                hypothesis_id=hypothesis.hypothesis_id,
                title=hypothesis.title,
                rationale=hypothesis.rationale,
                confidence=hypothesis.confidence,
                metadata={
                    **hypothesis.metadata,
                    "runtime_shadow_evidence_required": str(evidence.evidence_required).lower(),
                    "runtime_forecast_supported": str(evidence.supported).lower(),
                    "runtime_forecast_promotion_eligible": str(evidence.promotion_eligible).lower(),
                    "runtime_forecast_tier": evidence.tier,
                    "runtime_forecast_block_reason": str(evidence.block_reason or ""),
                    "runtime_forecast_warning_signal_count": str(evidence.warning_signal_count),
                    "runtime_forecast_warning_reasons": ",".join(evidence.warning_reasons),
                    "runtime_forecast_accepted_horizon_share": str(evidence.accepted_horizon_share),
                    "runtime_forecast_mean_brier_improvement": str(evidence.mean_brier_improvement),
                    "runtime_forecast_mean_hybrid_net_pnl_bps": str(evidence.mean_hybrid_net_pnl_bps),
                },
            )
        )
    return tuple(attached)


def _shadow_counterfactual_family_block_reason(metadata: Mapping[str, Any]) -> str | None:
    supported = _safe_bool(metadata.get("runtime_forecast_supported", False), False)
    tier = str(metadata.get("runtime_forecast_tier", "")).strip().lower() or "missing"
    mean_brier_improvement = _safe_float(metadata.get("runtime_forecast_mean_brier_improvement", 0.0), 0.0)
    mean_hybrid_net_pnl_bps = _safe_float(metadata.get("runtime_forecast_mean_hybrid_net_pnl_bps", 0.0), 0.0)
    if not supported or tier == "missing":
        return "forecast_shadow_missing"
    if tier != "robust":
        return "forecast_shadow_not_robust"
    if mean_brier_improvement <= 0.0:
        return "forecast_shadow_nonpositive_brier"
    if mean_hybrid_net_pnl_bps <= 0.0:
        return "forecast_shadow_nonpositive_net_pnl"
    return None


def _shadow_counterfactual_score_without_forecast(trace: Any) -> float:
    base_score = _safe_float(getattr(trace, "base_validation_score", 0.0), 0.0)
    semantic_penalty = max(0.0, _safe_float(getattr(trace, "semantic_penalty", 0.0), 0.0))
    confidence_multiplier = max(0.0, _safe_float(getattr(trace, "confidence_multiplier", 1.0), 1.0))
    pre_drift_score = max(0.0, min(1.0, base_score - semantic_penalty))
    return max(0.0, min(1.0, pre_drift_score * confidence_multiplier))


def _build_shadow_counterfactual_metrics(
    record: Any,
    *,
    promote_threshold: float,
    governance_min_promote_confidence: float,
) -> dict[str, Any]:
    current_promotes = len(tuple(getattr(record, "promoted", ()) or ()))
    proposed_by_id = {
        str(getattr(hypothesis, "hypothesis_id", "")): hypothesis
        for hypothesis in tuple(getattr(record, "proposed", ()) or ())
    }
    recovered_family_counts: dict[str, int] = {}
    still_blocked_reason_counts: dict[str, int] = {}
    score_threshold = max(
        0.0,
        min(1.0, _safe_float(promote_threshold, 0.8)),
        min(1.0, _safe_float(governance_min_promote_confidence, 0.8)),
    )

    for trace in tuple(getattr(record, "decision_traces", ()) or ()):
        block_reasons = tuple(str(reason) for reason in tuple(getattr(trace, "promotion_block_reasons", ()) or ()) if str(reason))
        if "forecast_global_shadow_not_accepted" not in block_reasons:
            continue
        if any(not reason.startswith("forecast_") for reason in block_reasons):
            continue

        hypothesis = proposed_by_id.get(str(getattr(trace, "hypothesis_id", "")))
        metadata = dict(getattr(hypothesis, "metadata", {}) or {}) if hypothesis is not None else {}
        if _safe_bool(metadata.get("monitor_only", False), False):
            continue
        if str(getattr(trace, "regime_state", "ok")).strip() != "ok":
            continue
        if tuple(getattr(trace, "governance_reasons", ()) or ()):
            continue
        if _shadow_counterfactual_score_without_forecast(trace) < score_threshold:
            continue

        family_block_reason = _shadow_counterfactual_family_block_reason(metadata)
        if family_block_reason is not None:
            still_blocked_reason_counts[family_block_reason] = still_blocked_reason_counts.get(family_block_reason, 0) + 1
            continue

        family = str(metadata.get("family", "")).strip() or "unknown"
        recovered_family_counts[family] = recovered_family_counts.get(family, 0) + 1

    recovered_family_counts = {family: recovered_family_counts[family] for family in sorted(recovered_family_counts)}
    still_blocked_reason_counts = {
        reason: still_blocked_reason_counts[reason]
        for reason in sorted(still_blocked_reason_counts)
        if reason != "forecast_global_shadow_not_accepted"
    }
    recovered_promotions = sum(recovered_family_counts.values())
    return {
        "shadow_counterfactual_current_promotes": current_promotes,
        "shadow_counterfactual_no_global_gate_promotes": current_promotes + recovered_promotions,
        "shadow_counterfactual_recovered_promotions": recovered_promotions,
        "shadow_counterfactual_recovered_family_counts": recovered_family_counts,
        "shadow_counterfactual_still_blocked_reason_counts": still_blocked_reason_counts,
    }


def _resolve_allowed_markets(config: CycleRunnerConfig, summary: FeedbackSummary) -> tuple[tuple[str, ...], tuple[str, ...], bool]:
    dynamic_markets: tuple[str, ...] = ()
    effective_markets = config.allowed_markets
    dynamic_fail_closed = False
    if config.dynamic_allowlist_size > 0:
        dynamic_markets = select_dynamic_allowlist(
            summary,
            limit=config.dynamic_allowlist_size,
            min_score=config.dynamic_allowlist_min_score,
            min_samples=config.feedback_min_samples,
        )
        if config.allowed_markets:
            allowlist_filter = set(config.allowed_markets)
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


def _build_runtime_regime_metrics(hypotheses: tuple[Hypothesis, ...], summary: FeedbackSummary) -> dict[str, float]:
    if not hypotheses:
        return {"volatility": 0.3, "spread_bps": 30.0, "depth_score": 0.7, "fill_rate": 0.75, "edge_decay_bps": 15.0}
    spreads = []
    liquidities = []
    strengths = []
    market_observed = 0
    usable_stats = []
    for hypothesis in hypotheses:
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
        market_stats = summary.market.get(str(metadata.get("market_id", "")).strip())
        if market_stats is not None:
            usable_stats.append(market_stats.mean_markout_bps)
    mean_edge_bps = sum(usable_stats) / len(usable_stats) if usable_stats else 0.0
    avg_strength = sum(strengths) / len(strengths)
    regime_spread = statistics.median(spreads) if spreads else 18.0
    fill_rate = market_observed / len(hypotheses)
    return {
        "volatility": min(1.0, max(0.0, avg_strength * 0.35 + regime_spread / 300.0)),
        "spread_bps": regime_spread,
        "depth_score": min(1.0, max(0.0, sum(liquidities) / len(liquidities))),
        "fill_rate": fill_rate,
        "edge_decay_bps": max(0.0, 20.0 - max(0.0, mean_edge_bps)),
    }


def _build_runtime_drift_metrics(hypotheses: tuple[Hypothesis, ...], summary: FeedbackSummary) -> dict[str, float]:
    regime = _build_runtime_regime_metrics(hypotheses, summary)
    usable_edges = []
    for hypothesis in hypotheses:
        market_stats = summary.market.get(str(hypothesis.metadata.get("market_id", "")).strip())
        if market_stats is not None:
            usable_edges.append(_safe_float(market_stats.mean_markout_bps, 0.0))
    raw_realized_edge_bps = _safe_float(sum(usable_edges) / len(usable_edges), 20.0) if usable_edges else 20.0
    realized_edge_bps = max(0.0, min(20.0, raw_realized_edge_bps))
    return {
        "baseline_edge_bps": 20.0,
        "realized_edge_bps": realized_edge_bps,
        "baseline_fill_rate": 0.8,
        "realized_fill_rate": regime["fill_rate"],
        "baseline_volatility": 0.3,
        "realized_volatility": regime["volatility"],
    }


def _round_optional(value: float | None) -> float | None:
    if value is None:
        return None
    return round(_safe_float(value, 0.0), 6)


def _hyperliquid_book_artifact_row(row: HyperliquidOutcomeRow) -> dict[str, Any]:
    key = row.contract_key
    book_payload = None
    if row.book is not None:
        book_payload = {
            "best_bid": _round_optional(row.book.best_bid),
            "best_ask": _round_optional(row.book.best_ask),
            "mid_executable": _round_optional(row.book.mid_executable),
            "spread_bps": _round_optional(row.book.spread_bps),
            "depth_notional_1pct": round(_safe_float(row.book.depth_notional_1pct, 0.0), 6),
            "snapshot_ts_ms": row.book.snapshot_ts_ms,
            "is_two_sided": row.book.is_two_sided,
            "signal_block_reason": row.book.signal_block_reason,
        }
    return {
        "venue": key.venue,
        "venue_market_id": key.venue_market_id,
        "venue_token_id": key.venue_token_id,
        "asset_id": key.asset_id,
        "normalized_event_id": key.normalized_event_id,
        "side": key.side,
        "underlying": key.underlying,
        "expiry_ts_utc": key.expiry_ts_utc,
        "target_price": key.target_price,
        "settlement_source": key.settlement_source,
        "contract_class": key.contract_class,
        "executable_evidence": row.executable_evidence,
        "block_reason": row.block_reason,
        "book": book_payload,
    }


def _hyperliquid_observe_disabled_summary() -> dict[str, Any]:
    return {
        "hyperliquid_observe_enabled": False,
        "hyperliquid_observe_advisory_only": True,
        "hyperliquid_observe_not_for_runtime_policy": True,
        "hyperliquid_observe_all_mids_executable_evidence": False,
        "hyperliquid_observe_artifact_path": None,
        "hyperliquid_observe_rows": 0,
        "hyperliquid_observe_executable_evidence_rows": 0,
        "hyperliquid_outcomes_seen": 0,
        "hyperliquid_outcomes_parse_failed": 0,
        "hyperliquid_outcomes_parse_success": 0,
        "hyperliquid_outcome_parse_failure_reason_counts": {},
        "hyperliquid_outcome_parse_failure_samples": [],
        "hyperliquid_all_mids_reference_key_count": 0,
        "hyperliquid_books_valid": 0,
        "hyperliquid_books_one_sided": 0,
        "hyperliquid_books_crossed": 0,
        "hyperliquid_books_stale": 0,
        "hyperliquid_books_future": 0,
        "hyperliquid_books_schema_miss": 0,
        "hyperliquid_book_block_reason_counts": {},
        "hyperliquid_endpoint_error_counts": {},
        "hyperliquid_schema_miss_counts": {},
        "hyperliquid_degraded": False,
        "hyperliquid_degradation_reasons": [],
    }


def _hyperliquid_probability_disabled_summary() -> dict[str, Any]:
    return {
        "hyperliquid_probability_enabled": False,
        "hyperliquid_probability_advisory_only": True,
        "hyperliquid_probability_compare_only": True,
        "hyperliquid_probability_not_for_runtime_policy": True,
        "hyperliquid_probability_generates_signals": False,
        "hyperliquid_probability_all_mids_executable_evidence": False,
        "hyperliquid_probability_artifact_path": None,
        "hyperliquid_probability_row_count": 0,
        "hyperliquid_probability_available_count": 0,
        "hyperliquid_probability_unavailable_count": 0,
        "hyperliquid_probability_provenance_ready_count": 0,
        "hyperliquid_probability_input_source_counts": {},
        "hyperliquid_probability_runtime_policy_probability_bridge_enabled": False,
        "hyperliquid_probability_unavailable_reason_counts": {},
    }


def _build_hyperliquid_probability_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    report: HyperliquidOutcomeIngestReport | None,
) -> dict[str, Any]:
    if not config.hyperliquid_probability_enabled:
        return _hyperliquid_probability_disabled_summary()

    artifact_name = f"hyperliquid-probability-cycle-{cycle_id}.json"
    now_ts_utc = config.hyperliquid_probability_now_ts_utc
    now_ts_utc_source = config.hyperliquid_probability_now_ts_utc_source
    if now_ts_utc is None:
        now_ts_utc = _utc_now().timestamp()
        now_ts_utc_source = "cycle_started_at"
    artifact_payload = build_hyperliquid_probability_artifact(
        report,
        spot_price=config.hyperliquid_probability_spot_price,
        spot_price_source=config.hyperliquid_probability_spot_price_source,
        annualized_volatility=config.hyperliquid_probability_annualized_volatility,
        annualized_volatility_source=config.hyperliquid_probability_annualized_volatility_source,
        now_ts_utc=now_ts_utc,
        now_ts_utc_source=now_ts_utc_source,
        drift=config.hyperliquid_probability_drift,
        drift_source=config.hyperliquid_probability_drift_source,
    )
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "hyperliquid_probability_enabled": True,
        "hyperliquid_probability_advisory_only": True,
        "hyperliquid_probability_compare_only": True,
        "hyperliquid_probability_not_for_runtime_policy": True,
        "hyperliquid_probability_generates_signals": False,
        "hyperliquid_probability_all_mids_executable_evidence": False,
        "hyperliquid_probability_artifact_path": artifact_name,
        "hyperliquid_probability_row_count": int(artifact_payload.get("row_count", 0)),
        "hyperliquid_probability_available_count": int(artifact_payload.get("available_count", 0)),
        "hyperliquid_probability_unavailable_count": int(artifact_payload.get("unavailable_count", 0)),
        "hyperliquid_probability_provenance_ready_count": int(
            artifact_payload.get("probability_provenance_ready_count", 0)
        ),
        "hyperliquid_probability_input_source_counts": dict(artifact_payload.get("probability_input_source_counts", {})),
        "hyperliquid_probability_runtime_policy_probability_bridge_enabled": bool(
            artifact_payload.get("runtime_policy_probability_bridge_enabled") is True
        ),
        "hyperliquid_probability_unavailable_reason_counts": dict(artifact_payload.get("unavailable_reason_counts", {})),
    }


def _hyperliquid_probability_comparison_disabled_summary() -> dict[str, Any]:
    return {
        "hyperliquid_probability_comparison_enabled": False,
        "hyperliquid_probability_comparison_advisory_only": True,
        "hyperliquid_probability_comparison_compare_only": True,
        "hyperliquid_probability_comparison_not_for_runtime_policy": True,
        "hyperliquid_probability_comparison_generates_signals": False,
        "hyperliquid_probability_comparison_all_mids_executable_evidence": False,
        "hyperliquid_probability_comparison_artifact_path": None,
        "hyperliquid_probability_comparison_uncertainty_margin_bps": 0.0,
        "hyperliquid_probability_comparison_positive_after_cost_count": 0,
        "hyperliquid_probability_comparison_row_count": 0,
        "hyperliquid_probability_comparison_available_count": 0,
        "hyperliquid_probability_comparison_unavailable_count": 0,
        "hyperliquid_probability_comparison_unavailable_reason_counts": {},
    }


def _hyperliquid_probability_comparison_unavailable_summary(
    reason: str,
    *,
    uncertainty_margin_bps: float = 0.0,
) -> dict[str, Any]:
    return {
        "hyperliquid_probability_comparison_enabled": True,
        "hyperliquid_probability_comparison_advisory_only": True,
        "hyperliquid_probability_comparison_compare_only": True,
        "hyperliquid_probability_comparison_not_for_runtime_policy": True,
        "hyperliquid_probability_comparison_generates_signals": False,
        "hyperliquid_probability_comparison_all_mids_executable_evidence": False,
        "hyperliquid_probability_comparison_artifact_path": None,
        "hyperliquid_probability_comparison_uncertainty_margin_bps": float(uncertainty_margin_bps),
        "hyperliquid_probability_comparison_positive_after_cost_count": 0,
        "hyperliquid_probability_comparison_row_count": 0,
        "hyperliquid_probability_comparison_available_count": 0,
        "hyperliquid_probability_comparison_unavailable_count": 0,
        "hyperliquid_probability_comparison_unavailable_reason_counts": {reason: 1},
    }


def _load_json_artifact(path: Path) -> Mapping[str, object] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, Mapping) else None


def _source_artifact_rows(payload: Mapping[str, object] | None) -> list[Mapping[str, object]]:
    if not isinstance(payload, Mapping):
        return []
    rows = payload.get("rows", [])
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, Mapping)]


def _strict_reprobe_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _fair_value_reprobe_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    advisory = row.get("forecast_probability_advisory")
    if not isinstance(advisory, Mapping):
        return {}
    probability = _safe_float(advisory.get("probability"), math.nan)
    source = _strict_reprobe_text(advisory.get("source"))
    unavailable_reason = _strict_reprobe_text(advisory.get("unavailable_reason"))
    if advisory.get("available") is not True:
        payload: dict[str, Any] = {}
        if unavailable_reason:
            payload["fair_value_probability_unavailable_reason"] = unavailable_reason
        return payload
    if (
        not math.isfinite(probability)
        or not 0.0 < probability < 1.0
        or not source
        or advisory.get("available") is not True
        or advisory.get("advisory_only") is not True
        or advisory.get("compare_only") is not True
        or advisory.get("not_for_runtime_policy") is not True
    ):
        return {}
    return {
        "fair_value_probability": round(probability, 8),
        "fair_value_probability_source": source,
        "fair_value_probability_version": _strict_reprobe_text(advisory.get("version")),
        "fair_value_probability_horizon": _strict_reprobe_text(advisory.get("horizon")),
        "fair_value_probability_samples": max(0, _safe_count(advisory.get("samples", 0), 0)),
        "fair_value_probability_available": True,
        "fair_value_probability_advisory_only": True,
        "fair_value_probability_compare_only": True,
        "fair_value_probability_not_for_runtime_policy": True,
    }


def _broad_same_venue_reprobe_disabled_summary() -> dict[str, Any]:
    return {
        "broad_same_venue_reprobe_enabled": False,
        "broad_same_venue_reprobe_artifact_path": None,
        "broad_same_venue_reprobe_advisory_only": True,
        "broad_same_venue_reprobe_not_for_runtime_policy": True,
        "broad_same_venue_reprobe_candidate_count": 0,
        "broad_same_venue_reprobe_fresh_quote_candidate_count": 0,
        "broad_same_venue_reprobe_blocked_candidate_count": 0,
        "broad_same_venue_reprobe_fill_capacity_ready_count": 0,
        "broad_same_venue_reprobe_fair_value_available_count": 0,
        "broad_same_venue_reprobe_after_cost_edge_available_count": 0,
        "broad_same_venue_reprobe_positive_after_cost_edge_count": 0,
        "broad_same_venue_reprobe_capacity_supported_count": 0,
        "broad_same_venue_reprobe_capacity_constrained_count": 0,
        "broad_same_venue_reprobe_missing_fill_capacity_inputs_count": 0,
        "broad_same_venue_reprobe_fill_realism_label_counts": {},
        "broad_same_venue_reprobe_fill_realism_blocker_counts": {},
        "broad_same_venue_reprobe_total_top_of_book_capacity_notional": 0.0,
        "broad_same_venue_reprobe_fair_value_unavailable_reason_counts": {},
        "broad_same_venue_reprobe_fair_value_repair_label_counts": {},
        "broad_same_venue_reprobe_after_cost_segment_rollups": {},
        "broad_same_venue_reprobe_blocker_counts": {},
        "broad_same_venue_reprobe_endpoint_error_counts": {},
        "broad_same_venue_reprobe_paper_execution_authorized": False,
        "broad_same_venue_reprobe_live_execution_authorized": False,
    }


def _broad_same_venue_reprobe_candidates(
    candidate_evidence: Sequence[Mapping[str, Any]],
    *,
    limit: int,
    taker_fee_bps: float | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    seen_tokens: set[str] = set()
    sorted_candidates = sorted(
        [row for row in candidate_evidence if isinstance(row, Mapping)],
        key=lambda row: _safe_float(row.get("adjusted_validation_score"), 0.0),
        reverse=True,
    )
    for row in sorted_candidates:
        candidate_key = _strict_reprobe_text(row.get("candidate_key"))
        market_id = _strict_reprobe_text(row.get("market_id"))
        token_id = _strict_reprobe_text(row.get("token_id"))
        source_type = _strict_reprobe_text(row.get("source_type"))
        if not candidate_key or not market_id or not token_id:
            continue
        if source_type not in {"official", "platform"}:
            continue
        if token_id in seen_tokens:
            continue
        seen_tokens.add(token_id)
        candidate_payload = {
            "candidate_key": candidate_key,
            "family": _strict_reprobe_text(row.get("family")),
            "market_id": market_id,
            "token_id": token_id,
            "trade_side": _strict_reprobe_text(row.get("trade_side")),
            "requested_notional": _safe_float(row.get("requested_notional"), math.nan),
            "max_spread_bps": _safe_float(row.get("max_spread_bps"), math.nan),
            "max_depth_utilization": _safe_float(row.get("max_depth_utilization"), math.nan),
            "source_type": source_type,
            "adjusted_validation_score": _safe_float(row.get("adjusted_validation_score"), 0.0),
        }
        for cost_key in ("slippage_bps", "adverse_selection_bps"):
            cost_value = _safe_float(row.get(cost_key), math.nan)
            if math.isfinite(cost_value) and cost_value >= 0.0:
                candidate_payload[cost_key] = cost_value
        if taker_fee_bps is not None:
            candidate_payload["taker_fee_bps"] = max(0.0, _safe_float(taker_fee_bps, 0.0))
        candidate_payload.update(_fair_value_reprobe_payload(row))
        rows.append(candidate_payload)
        if len(rows) >= limit:
            break
    return rows


def _build_broad_same_venue_reprobe_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    candidate_evidence: Sequence[Mapping[str, Any]],
    client: Any | None = None,
    observed_ts_ms: int | None = None,
) -> dict[str, Any]:
    if not config.broad_same_venue_reprobe_enabled:
        return _broad_same_venue_reprobe_disabled_summary()
    observed_ms = observed_ts_ms or int(_utc_now().timestamp() * 1000)
    candidates = _broad_same_venue_reprobe_candidates(
        candidate_evidence,
        limit=max(1, int(config.broad_same_venue_reprobe_limit)),
        taker_fee_bps=max(0.0, _safe_float(config.feedback_fee_bps, 0.0)),
    )
    book_client = client or PolymarketClient()
    quote_books: dict[str, Mapping[str, Any]] = {}
    endpoint_error_counts: dict[str, int] = {}
    for candidate in candidates:
        token_id = _strict_reprobe_text(candidate.get("token_id"))
        try:
            book = book_client.get_book(token_id)
        except Exception as exc:  # pragma: no cover - network fail-closed guard
            key = f"get_book:{type(exc).__name__}"
            endpoint_error_counts[key] = endpoint_error_counts.get(key, 0) + 1
            continue
        if isinstance(book, Mapping):
            stamped = dict(book)
            stamped.setdefault("observed_ts_ms", observed_ms)
            quote_books[token_id] = stamped
    artifact_name = f"broad-same-venue-reprobe-cycle-{cycle_id}.json"
    artifact_payload = build_broad_same_venue_reprobe_artifact(
        cycle_id=cycle_id,
        candidates=candidates,
        quote_books=quote_books,
        observed_ts_ms=observed_ms,
        max_quote_age_ms=max(1, int(config.broad_same_venue_reprobe_max_quote_age_ms)),
    )
    artifact_payload["endpoint_error_counts"] = dict(endpoint_error_counts)
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "broad_same_venue_reprobe_enabled": True,
        "broad_same_venue_reprobe_artifact_path": artifact_name,
        "broad_same_venue_reprobe_advisory_only": True,
        "broad_same_venue_reprobe_not_for_runtime_policy": True,
        "broad_same_venue_reprobe_candidate_count": int(artifact_payload.get("candidate_count", 0)),
        "broad_same_venue_reprobe_fresh_quote_candidate_count": int(
            artifact_payload.get("fresh_quote_candidate_count", 0)
        ),
        "broad_same_venue_reprobe_blocked_candidate_count": int(artifact_payload.get("blocked_candidate_count", 0)),
        "broad_same_venue_reprobe_fill_capacity_ready_count": int(
            artifact_payload.get("fill_capacity_ready_count", 0)
        ),
        "broad_same_venue_reprobe_fair_value_available_count": int(
            artifact_payload.get("fair_value_available_count", 0)
        ),
        "broad_same_venue_reprobe_after_cost_edge_available_count": int(
            artifact_payload.get("after_cost_edge_available_count", 0)
        ),
        "broad_same_venue_reprobe_positive_after_cost_edge_count": int(
            artifact_payload.get("positive_after_cost_edge_count", 0)
        ),
        "broad_same_venue_reprobe_capacity_supported_count": int(
            artifact_payload.get("capacity_supported_count", 0)
        ),
        "broad_same_venue_reprobe_capacity_constrained_count": int(
            artifact_payload.get("capacity_constrained_count", 0)
        ),
        "broad_same_venue_reprobe_missing_fill_capacity_inputs_count": int(
            artifact_payload.get("missing_fill_capacity_inputs_count", 0)
        ),
        "broad_same_venue_reprobe_fill_realism_label_counts": dict(
            artifact_payload.get("fill_realism_label_counts", {})
        ),
        "broad_same_venue_reprobe_fill_realism_blocker_counts": dict(
            artifact_payload.get("fill_realism_blocker_counts", {})
        ),
        "broad_same_venue_reprobe_total_top_of_book_capacity_notional": _safe_float(
            artifact_payload.get("total_top_of_book_capacity_notional"),
            0.0,
        ),
        "broad_same_venue_reprobe_fair_value_unavailable_reason_counts": dict(
            artifact_payload.get("fair_value_unavailable_reason_counts", {})
        ),
        "broad_same_venue_reprobe_fair_value_repair_label_counts": dict(
            artifact_payload.get("fair_value_repair_label_counts", {})
        ),
        "broad_same_venue_reprobe_after_cost_segment_rollups": dict(
            artifact_payload.get("after_cost_segment_rollups", {})
        ),
        "broad_same_venue_reprobe_blocker_counts": dict(artifact_payload.get("blocker_counts", {})),
        "broad_same_venue_reprobe_endpoint_error_counts": dict(endpoint_error_counts),
        "broad_same_venue_reprobe_paper_execution_authorized": False,
        "broad_same_venue_reprobe_live_execution_authorized": False,
    }


def _build_forecast_scorecard_repair_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    forecast_scorecard_summary: ForecastScorecardSummary,
) -> dict[str, Any]:
    artifact_name = f"forecast-scorecard-repair-cycle-{cycle_id}.json"
    artifact_payload = build_forecast_scorecard_repair_artifact(
        cycle_id=cycle_id,
        forecast_scorecard_summary=forecast_scorecard_summary,
    )
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    strict_fv_review = artifact_payload.get("strict_fv_calibration_review", {})
    if not isinstance(strict_fv_review, Mapping):
        strict_fv_review = {}
    return {
        "forecast_scorecard_repair_artifact_path": artifact_name,
        "forecast_scorecard_repair_advisory_only": True,
        "forecast_scorecard_repair_not_for_runtime_policy": True,
        "forecast_scorecard_repair_paper_execution_authorized": False,
        "forecast_scorecard_repair_live_execution_authorized": False,
        "forecast_scorecard_repair_experiment_recommended": bool(
            artifact_payload.get("repair_experiment_recommended", False)
        ),
        "forecast_scorecard_repair_recommended_label": artifact_payload.get("recommended_repair_label"),
        "forecast_scorecard_repair_label_counts": dict(artifact_payload.get("repair_label_counts", {})),
        "forecast_scorecard_repair_action_counts": dict(artifact_payload.get("repair_action_counts", {})),
        "forecast_scorecard_repair_gap_totals": dict(artifact_payload.get("repair_gap_totals", {})),
        "forecast_scorecard_primary_repair_gap_counts": dict(artifact_payload.get("primary_repair_gap_counts", {})),
        "forecast_scorecard_shadow_calibration_candidate_count": int(
            artifact_payload.get("shadow_calibration_candidate_count", 0) or 0
        ),
        "forecast_scorecard_shadow_calibration_candidate_label_counts": dict(
            artifact_payload.get("shadow_calibration_candidate_label_counts", {})
        ),
        "forecast_scorecard_shadow_calibration_gap_reduction_totals": dict(
            artifact_payload.get("shadow_calibration_gap_reduction_totals", {})
        ),
        "forecast_scorecard_strict_fv_calibration_review_candidate_count": int(
            strict_fv_review.get("candidate_count", 0) or 0
        ),
        "forecast_scorecard_strict_fv_calibration_review_ready_count": int(
            strict_fv_review.get("strict_fv_ready_count", 0) or 0
        ),
        "forecast_scorecard_strict_fv_calibration_review_shadow_accepted_count": int(
            strict_fv_review.get("shadow_calibration_shadow_accepted_count", 0) or 0
        ),
        "forecast_scorecard_strict_fv_calibration_review_blocker_counts": dict(
            strict_fv_review.get("blocker_counts", {})
        ),
        "forecast_scorecard_repair_top_segments": list(artifact_payload.get("top_repair_segments", []) or ()),
        "forecast_scorecard_repair_rejection_reason_counts": dict(
            artifact_payload.get("rejection_reason_counts", {})
        ),
        "forecast_scorecard_repair_row_count": len(tuple(artifact_payload.get("repair_rows", ()) or ())),
    }


def _prediction_market_alpha_map_disabled_summary() -> dict[str, Any]:
    return {
        "prediction_market_alpha_map_artifact_path": None,
        "prediction_market_alpha_map_advisory_only": True,
        "prediction_market_alpha_map_not_for_runtime_policy": True,
        "prediction_market_alpha_map_paper_execution_authorized": False,
        "prediction_market_alpha_map_live_execution_authorized": False,
        "prediction_market_alpha_map_source_artifact_count": 0,
        "prediction_market_alpha_map_candidate_count": 0,
        "prediction_market_alpha_map_positive_edge_candidate_count": 0,
        "prediction_market_alpha_map_paper_review_candidate_count": 0,
        "prediction_market_alpha_map_blocked_candidate_count": 0,
        "prediction_market_alpha_map_blocker_counts": {},
        "prediction_market_alpha_map_top_alpha_score": None,
        "prediction_market_alpha_map_shortlist_count": 0,
    }


def _hyperliquid_probability_comparison_alpha_candidates(payload: Mapping[str, object] | None) -> list[dict[str, Any]]:
    if not isinstance(payload, Mapping):
        return []
    source_guardrails_ok = (
        payload.get("schema") == "hyperliquid_probability_market_comparison_v1"
        and payload.get("advisory_only") is True
        and payload.get("compare_only") is True
        and payload.get("not_for_runtime_policy") is True
        and payload.get("generates_signals") is False
        and payload.get("all_mids_executable_evidence") is False
    )
    candidates: list[dict[str, Any]] = []
    for row in _source_artifact_rows(payload):
        asset_id = str(row.get("asset_id") or "").strip()
        market_id = str(row.get("venue_market_id") or "").strip()
        outcome_id = str(row.get("venue_token_id") or asset_id).strip()
        if not asset_id or not market_id or not outcome_id or row.get("best_bid") is None or row.get("best_ask") is None:
            continue
        candidate_key = f"hyperliquid_probability_comparison:{asset_id}"
        blockers = [] if source_guardrails_ok else ["missing_public_source_provenance"]
        candidates.append(
            {
                "candidate_key": candidate_key,
                "family": "prediction_market_probability_dislocation",
                "venue": str(row.get("venue") or "hyperliquid"),
                "market_id": market_id,
                "outcome_id": outcome_id,
                "public_source_provenance": "hyperliquid_probability_comparison_artifact" if source_guardrails_ok else "",
                "best_bid": row.get("best_bid"),
                "best_ask": row.get("best_ask"),
                "depth_notional": row.get("capacity_notional", 0.0),
                "expected_edge_after_costs_bps": row.get("after_cost_edge_bps"),
                "fee_slippage_ready": row.get("status") == "available",
                "quote_freshness_ready": row.get("status") == "available",
                "fill_replay_ready": False,
                "resolution_risk_status": "",
                "manipulation_risk_status": "",
                "mnpi_or_sensitive_source_risk": False,
                "public_source_staleness_score": 0.0,
                "cross_venue_confirmed": False,
                "blockers": blockers,
            }
        )
    return candidates


def _cross_venue_ev_alpha_candidates(payload: Mapping[str, object] | None) -> list[dict[str, Any]]:
    if not isinstance(payload, Mapping):
        return []
    source_guardrails_ok = (
        payload.get("schema") == "cross_venue_ev_v1"
        and payload.get("advisory_only") is True
        and payload.get("not_for_runtime_policy") is True
        and payload.get("generates_signals") is False
        and payload.get("all_mids_executable_evidence") is False
    )
    candidates: list[dict[str, Any]] = []
    for idx, row in enumerate(_source_artifact_rows(payload)):
        market_id = str(row.get("equivalence_class") or "").strip()
        outcome_id = str(row.get("arbitrage_type") or "").strip()
        if not market_id or not outcome_id or row.get("buy_price") is None or row.get("sell_price") is None:
            continue
        candidates.append(
            {
                "candidate_key": f"cross_venue_ev:{idx}",
                "family": "cross_venue_exact_equivalence_ev",
                "venue": str(row.get("buy_venue") or "cross_venue"),
                "market_id": market_id,
                "outcome_id": outcome_id,
                "public_source_provenance": "cross_venue_ev_artifact" if source_guardrails_ok else "",
                "best_bid": row.get("buy_price"),
                "best_ask": row.get("sell_price"),
                "depth_notional": row.get("capacity_notional"),
                "expected_edge_after_costs": row.get("after_cost_edge"),
                "expected_edge_after_costs_bps": row.get("net_edge_bps"),
                "fee_slippage_ready": row.get("fee_provenance_ready") is True,
                "quote_freshness_ready": row.get("quote_freshness_ready") is True,
                "fill_replay_ready": False,
                "resolution_risk_status": "",
                "manipulation_risk_status": "",
                "mnpi_or_sensitive_source_risk": False,
                "public_source_staleness_score": 0.0,
                "cross_venue_confirmed": True,
                "blockers": [] if source_guardrails_ok and row.get("ev_available") is True else ["edge_unavailable"],
            }
        )
    return candidates


def _constraint_graph_alpha_candidates(payload: Mapping[str, object] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if not isinstance(payload, Mapping):
        return [], []
    source_guardrails_ok = (
        payload.get("artifact_type") == "polymarket_constraint_graph"
        and payload.get("advisory_only") is True
        and payload.get("not_for_runtime_policy") is True
        and payload.get("paper_execution_authorized") is False
        and payload.get("live_execution_authorized") is False
    )
    candidates: list[dict[str, Any]] = []
    raw_candidates = payload.get("candidates")
    if isinstance(raw_candidates, Sequence) and not isinstance(raw_candidates, (str, bytes, bytearray)):
        for row in raw_candidates:
            if not isinstance(row, Mapping):
                continue
            market_id = str(row.get("market_id") or "").strip()
            if not market_id:
                market_ids = row.get("market_ids")
                if isinstance(market_ids, Sequence) and not isinstance(market_ids, (str, bytes, bytearray)):
                    market_id = next((str(item).strip() for item in market_ids if str(item).strip()), "")
            outcome_id = str(row.get("outcome_id") or row.get("constraint_type") or "").strip()
            best_bid = row.get("best_bid")
            best_ask = row.get("best_ask")
            if not market_id or not outcome_id or best_bid is None or best_ask is None:
                continue
            fill_replay_source = row.get("fill_replay_source")
            manipulation_risk_source = row.get("manipulation_risk_source")
            candidate = dict(row)
            candidate.update(
                {
                    "candidate_key": str(row.get("candidate_key") or "").strip(),
                    "family": str(row.get("family") or "constraint_violation").strip(),
                    "venue": "polymarket",
                    "market_id": market_id,
                    "outcome_id": outcome_id,
                    "public_source_provenance": "polymarket_constraint_graph_artifact" if source_guardrails_ok else "",
                    "fee_slippage_ready": source_guardrails_ok,
                    "quote_freshness_ready": source_guardrails_ok,
                    "fill_replay_ready": row.get("fill_replay_ready") is True,
                    "fill_replay_source": fill_replay_source.strip() if isinstance(fill_replay_source, str) else "",
                    "fill_replay_price": row.get("fill_replay_price"),
                    "fill_replay_notional": row.get("fill_replay_notional"),
                    "resolution_risk_status": str(row.get("resolution_risk_status") or "").strip(),
                    "manipulation_risk_status": str(row.get("manipulation_risk_status") or "").strip(),
                    "manipulation_risk_source": manipulation_risk_source.strip() if isinstance(manipulation_risk_source, str) else "",
                    "wash_trading_check_passed": row.get("wash_trading_check_passed") is True,
                    "thin_book_check_passed": row.get("thin_book_check_passed") is True,
                    "mnpi_or_sensitive_source_risk": False,
                    "public_source_staleness_score": 0.0,
                    "cross_venue_confirmed": False,
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                    "paper_execution_authorized": False,
                    "live_execution_authorized": False,
                }
            )
            candidates.append(candidate)
    no_edge_rows: list[dict[str, Any]] = []
    raw_no_edge = payload.get("no_edge_rows")
    if isinstance(raw_no_edge, Sequence) and not isinstance(raw_no_edge, (str, bytes, bytearray)):
        no_edge_rows = [dict(row) for row in raw_no_edge if isinstance(row, Mapping)]
    return candidates, no_edge_rows


def _build_polymarket_constraint_graph_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    polymarket_bundles: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    source_artifact_name = f"polymarket-constraint-graph-source-rows-cycle-{cycle_id}.json"
    source_payload = materialize_polymarket_constraint_graph_source_rows(
        cycle_id=cycle_id,
        bundles=polymarket_bundles,
    )
    _write_json_artifact_atomic(config.artifacts_dir / source_artifact_name, source_payload)
    rows = source_payload.get("rows") if isinstance(source_payload.get("rows"), list) else []
    graph_artifact_name = None
    graph_payload: dict[str, Any] | None = None
    if rows:
        graph_artifact_name = f"polymarket-constraint-graph-cycle-{cycle_id}.json"
        graph_payload = build_polymarket_constraint_graph_artifact(cycle_id=cycle_id, rows=rows)
        _write_json_artifact_atomic(config.artifacts_dir / graph_artifact_name, graph_payload)
    return {
        "polymarket_constraint_graph_source_rows_artifact_path": source_artifact_name,
        "polymarket_constraint_graph_artifact_path": graph_artifact_name,
        "polymarket_constraint_graph_advisory_only": True,
        "polymarket_constraint_graph_not_for_runtime_policy": True,
        "polymarket_constraint_graph_paper_execution_authorized": False,
        "polymarket_constraint_graph_live_execution_authorized": False,
        "polymarket_constraint_graph_source_row_count": int(source_payload.get("source_row_count", 0)),
        "polymarket_constraint_graph_skipped_bundle_count": int(source_payload.get("skipped_bundle_count", 0)),
        "polymarket_constraint_graph_skipped_token_count": int(source_payload.get("skipped_token_count", 0)),
        "polymarket_constraint_graph_skip_reason_counts": dict(source_payload.get("skip_reason_counts", {})),
        "polymarket_constraint_graph_candidate_count": int((graph_payload or {}).get("candidate_count", 0)),
        "polymarket_constraint_graph_blocked_count": int((graph_payload or {}).get("blocked_count", 0)),
        "polymarket_constraint_graph_no_edge_count": int((graph_payload or {}).get("no_edge_count", 0)),
        "polymarket_constraint_graph_blocker_counts": dict((graph_payload or {}).get("blocker_counts", {})),
    }


def _build_prediction_market_alpha_map_summary(config: CycleRunnerConfig, *, cycle_id: int) -> dict[str, Any]:
    hyperliquid_probability_comparison = _load_json_artifact(
        config.artifacts_dir / f"hyperliquid-probability-comparison-cycle-{cycle_id}.json"
    )
    cross_venue_ev = _load_json_artifact(config.artifacts_dir / f"cross-venue-ev-cycle-{cycle_id}.json")
    constraint_graph = _load_json_artifact(config.artifacts_dir / f"polymarket-constraint-graph-cycle-{cycle_id}.json")
    constraint_graph_candidates, constraint_graph_no_edge_rows = _constraint_graph_alpha_candidates(constraint_graph)
    source_artifact_count = sum(
        1 for payload in (hyperliquid_probability_comparison, cross_venue_ev, constraint_graph) if payload is not None
    )
    candidates = [
        *_hyperliquid_probability_comparison_alpha_candidates(hyperliquid_probability_comparison),
        *_cross_venue_ev_alpha_candidates(cross_venue_ev),
        *constraint_graph_candidates,
    ]
    if source_artifact_count <= 0 or not candidates:
        summary = _prediction_market_alpha_map_disabled_summary()
        summary["prediction_market_alpha_map_source_artifact_count"] = source_artifact_count
        return summary

    artifact_name = f"prediction-market-alpha-map-cycle-{cycle_id}.json"
    artifact_payload = build_prediction_market_alpha_map_artifact(
        cycle_id=cycle_id,
        candidates=candidates,
        no_edge_rows=constraint_graph_no_edge_rows,
    )
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "prediction_market_alpha_map_artifact_path": artifact_name,
        "prediction_market_alpha_map_advisory_only": True,
        "prediction_market_alpha_map_not_for_runtime_policy": True,
        "prediction_market_alpha_map_paper_execution_authorized": False,
        "prediction_market_alpha_map_live_execution_authorized": False,
        "prediction_market_alpha_map_source_artifact_count": source_artifact_count,
        "prediction_market_alpha_map_candidate_count": int(artifact_payload.get("candidate_count", 0)),
        "prediction_market_alpha_map_positive_edge_candidate_count": int(
            artifact_payload.get("positive_edge_candidate_count", 0)
        ),
        "prediction_market_alpha_map_paper_review_candidate_count": int(
            artifact_payload.get("paper_review_candidate_count", 0)
        ),
        "prediction_market_alpha_map_blocked_candidate_count": int(artifact_payload.get("blocked_candidate_count", 0)),
        "prediction_market_alpha_map_blocker_counts": dict(artifact_payload.get("blocker_counts", {})),
        "prediction_market_alpha_map_top_alpha_score": artifact_payload.get("top_alpha_score"),
        "prediction_market_alpha_map_shortlist_count": int(
            (artifact_payload.get("paper_review_shortlist") or {}).get("candidate_count", 0)
        )
        if isinstance(artifact_payload.get("paper_review_shortlist"), Mapping)
        else 0,
    }


def _build_hyperliquid_probability_comparison_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    report: HyperliquidOutcomeIngestReport | None,
) -> dict[str, Any]:
    if not config.hyperliquid_probability_comparison_enabled:
        return _hyperliquid_probability_comparison_disabled_summary()
    if not config.hyperliquid_probability_enabled:
        return _hyperliquid_probability_comparison_unavailable_summary(
            "source_probability_artifact_disabled",
            uncertainty_margin_bps=config.hyperliquid_probability_comparison_uncertainty_margin_bps,
        )

    probability_artifact_name = f"hyperliquid-probability-cycle-{cycle_id}.json"
    probability_artifact = _load_json_artifact(config.artifacts_dir / probability_artifact_name)
    if probability_artifact is None:
        return _hyperliquid_probability_comparison_unavailable_summary(
            "source_probability_artifact_missing",
            uncertainty_margin_bps=config.hyperliquid_probability_comparison_uncertainty_margin_bps,
        )

    artifact_name = f"hyperliquid-probability-comparison-cycle-{cycle_id}.json"
    artifact_payload = build_hyperliquid_probability_comparison_artifact(
        probability_artifact,
        report,
        uncertainty_margin_bps=config.hyperliquid_probability_comparison_uncertainty_margin_bps,
    )
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "hyperliquid_probability_comparison_enabled": True,
        "hyperliquid_probability_comparison_advisory_only": True,
        "hyperliquid_probability_comparison_compare_only": True,
        "hyperliquid_probability_comparison_not_for_runtime_policy": True,
        "hyperliquid_probability_comparison_generates_signals": False,
        "hyperliquid_probability_comparison_all_mids_executable_evidence": False,
        "hyperliquid_probability_comparison_artifact_path": artifact_name,
        "hyperliquid_probability_comparison_uncertainty_margin_bps": float(
            artifact_payload.get("uncertainty_margin_bps", 0.0)
        ),
        "hyperliquid_probability_comparison_positive_after_cost_count": int(
            artifact_payload.get("positive_after_cost_count", 0)
        ),
        "hyperliquid_probability_comparison_row_count": int(artifact_payload.get("row_count", 0)),
        "hyperliquid_probability_comparison_available_count": int(artifact_payload.get("available_count", 0)),
        "hyperliquid_probability_comparison_unavailable_count": int(artifact_payload.get("unavailable_count", 0)),
        "hyperliquid_probability_comparison_unavailable_reason_counts": dict(
            artifact_payload.get("unavailable_reason_counts", {})
        ),
    }


def _ingest_hyperliquid_observe(config: CycleRunnerConfig) -> HyperliquidOutcomeIngestReport | None:
    if not config.hyperliquid_observe_enabled:
        return None
    try:
        ingestor = HyperliquidOutcomeIngestor(client=HyperliquidClient())
        ingestor.reference_diagnostics_enabled = True
        return ingestor.ingest()
    except Exception as exc:  # pragma: no cover - defensive fail-closed runtime guard
        return HyperliquidOutcomeIngestReport(
            rows=[],
            hyperliquid_outcomes_seen=0,
            hyperliquid_outcomes_parse_failed=0,
            hyperliquid_books_valid=0,
            hyperliquid_books_one_sided=0,
            hyperliquid_books_schema_miss=0,
            hyperliquid_all_mids_reference_key_count=0,
            endpoint_error_counts={"hyperliquid_observe_exception": 1},
            schema_miss_counts={},
            hyperliquid_degraded=True,
            hyperliquid_degradation_reasons=(f"hyperliquid_observe_exception:{type(exc).__name__}",),
        )


def _build_hyperliquid_observe_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    report: HyperliquidOutcomeIngestReport | None = None,
) -> dict[str, Any]:
    if not config.hyperliquid_observe_enabled:
        return _hyperliquid_observe_disabled_summary()

    artifact_name = f"hyperliquid-observe-cycle-{cycle_id}.json"
    if report is None:
        report = _ingest_hyperliquid_observe(config)
    if report is None:
        return _hyperliquid_observe_disabled_summary()

    rows = [_hyperliquid_book_artifact_row(row) for row in report.rows]
    artifact_payload = {
        "version": 1,
        "venue": "hyperliquid",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "all_mids_executable_evidence": False,
        "all_mids_reference_only": True,
        "all_mids_reference_key_count": report.hyperliquid_all_mids_reference_key_count,
        "outcome_meta_total": report.hyperliquid_outcomes_seen,
        "outcome_meta_parseable_count": report.hyperliquid_outcomes_parse_success,
        "outcome_meta_unparseable_count": report.hyperliquid_outcomes_parse_failed,
        "outcome_meta_parse_failure_reason_counts": dict(report.hyperliquid_outcome_parse_failure_reason_counts),
        "outcome_meta_parse_failure_samples": list(report.hyperliquid_outcome_parse_failure_samples),
        "observe_scope": "outcomeMeta_parseable_binary_only",
        "low_row_count_explanation": "rows_count_parseable_binary_outcomes_times_sides_not_venue_market_size",
        "rows": rows,
        "endpoint_error_counts": dict(report.endpoint_error_counts),
        "schema_miss_counts": dict(report.schema_miss_counts),
        "book_block_reason_counts": dict(report.hyperliquid_book_block_reason_counts),
        "hyperliquid_books_crossed": report.hyperliquid_books_crossed,
        "hyperliquid_books_stale": report.hyperliquid_books_stale,
        "hyperliquid_books_future": report.hyperliquid_books_future,
        "degraded": report.hyperliquid_degraded,
        "degradation_reasons": list(report.hyperliquid_degradation_reasons),
    }
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)

    return {
        "hyperliquid_observe_enabled": True,
        "hyperliquid_observe_advisory_only": True,
        "hyperliquid_observe_not_for_runtime_policy": True,
        "hyperliquid_observe_all_mids_executable_evidence": False,
        "hyperliquid_observe_artifact_path": artifact_name,
        "hyperliquid_observe_rows": len(report.rows),
        "hyperliquid_observe_executable_evidence_rows": sum(1 for row in report.rows if row.executable_evidence),
        "hyperliquid_outcomes_seen": report.hyperliquid_outcomes_seen,
        "hyperliquid_outcomes_parse_failed": report.hyperliquid_outcomes_parse_failed,
        "hyperliquid_outcomes_parse_success": report.hyperliquid_outcomes_parse_success,
        "hyperliquid_outcome_parse_failure_reason_counts": dict(report.hyperliquid_outcome_parse_failure_reason_counts),
        "hyperliquid_outcome_parse_failure_samples": list(report.hyperliquid_outcome_parse_failure_samples),
        "hyperliquid_all_mids_reference_key_count": report.hyperliquid_all_mids_reference_key_count,
        "hyperliquid_books_valid": report.hyperliquid_books_valid,
        "hyperliquid_books_one_sided": report.hyperliquid_books_one_sided,
        "hyperliquid_books_crossed": report.hyperliquid_books_crossed,
        "hyperliquid_books_stale": report.hyperliquid_books_stale,
        "hyperliquid_books_future": report.hyperliquid_books_future,
        "hyperliquid_books_schema_miss": report.hyperliquid_books_schema_miss,
        "hyperliquid_book_block_reason_counts": dict(report.hyperliquid_book_block_reason_counts),
        "hyperliquid_endpoint_error_counts": dict(report.endpoint_error_counts),
        "hyperliquid_schema_miss_counts": dict(report.schema_miss_counts),
        "hyperliquid_degraded": report.hyperliquid_degraded,
        "hyperliquid_degradation_reasons": list(report.hyperliquid_degradation_reasons),
    }


def _build_venue_evidence_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    polymarket_bundles: Iterable[Mapping[str, Any]],
    hyperliquid_report: HyperliquidOutcomeIngestReport | None,
) -> dict[str, Any]:
    artifact_name = f"venue-evidence-cycle-{cycle_id}.json"
    artifact_payload = build_venue_evidence_artifact(
        polymarket_bundles=polymarket_bundles,
        hyperliquid_report=hyperliquid_report,
    )
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "venue_evidence_artifact_path": artifact_name,
        "venue_evidence_advisory_only": True,
        "venue_evidence_not_for_runtime_policy": True,
        "venue_evidence_all_mids_executable_evidence": False,
        "venue_evidence_rows": len(artifact_payload.get("rows", [])),
        "venue_evidence_venue_counts": dict(artifact_payload.get("venue_counts", {})),
        "venue_evidence_executable_evidence_counts": dict(artifact_payload.get("executable_evidence_counts", {})),
        "venue_evidence_blocked_counts": dict(artifact_payload.get("blocked_counts", {})),
    }


def _build_cross_venue_equivalence_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    polymarket_bundles: Iterable[Mapping[str, Any]],
    hyperliquid_report: HyperliquidOutcomeIngestReport | None,
) -> dict[str, Any]:
    artifact_name = f"cross-venue-equivalence-cycle-{cycle_id}.json"
    normalized_rows = normalize_venue_evidence_rows(
        polymarket_bundles=polymarket_bundles,
        hyperliquid_report=hyperliquid_report,
    )
    artifact_payload = build_cross_venue_equivalence_artifact(normalized_rows)
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "cross_venue_equivalence_artifact_path": artifact_name,
        "cross_venue_equivalence_advisory_only": True,
        "cross_venue_equivalence_not_for_runtime_policy": True,
        "cross_venue_equivalence_generates_signals": False,
        "cross_venue_equivalence_all_mids_executable_evidence": False,
        "cross_venue_equivalence_rows": int(artifact_payload.get("row_count", 0)),
        "cross_venue_equivalence_pair_count": int(artifact_payload.get("pair_count", 0)),
        "cross_venue_equivalence_exact_pair_count": int(artifact_payload.get("exact_pair_count", 0)),
        "cross_venue_equivalence_actionable_pair_count": int(artifact_payload.get("actionable_pair_count", 0)),
        "cross_venue_equivalence_class_counts": dict(artifact_payload.get("class_counts", {})),
        "cross_venue_equivalence_strict_settlement_match_required": bool(
            artifact_payload.get("strict_settlement_match_required", True)
        ),
        "cross_venue_equivalence_title_similarity_match_allowed": bool(
            artifact_payload.get("title_similarity_match_allowed", False)
        ),
        "cross_venue_equivalence_non_exact_reason_counts": dict(
            artifact_payload.get("non_exact_reason_counts", {})
        ),
        "cross_venue_equivalence_coverage_blocker_counts": dict(
            artifact_payload.get("coverage_blocker_counts", {})
        ),
    }


def _build_cross_venue_outcome_arbitrage_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    polymarket_bundles: Iterable[Mapping[str, Any]],
    hyperliquid_report: HyperliquidOutcomeIngestReport | None,
) -> dict[str, Any]:
    artifact_name = f"cross-venue-outcome-arbitrage-cycle-{cycle_id}.json"
    normalized_rows = normalize_venue_evidence_rows(
        polymarket_bundles=polymarket_bundles,
        hyperliquid_report=hyperliquid_report,
    )
    as_of_ts_ms = max((row.book.snapshot_ts_ms for row in normalized_rows if row.book is not None), default=0)
    configured_fee_bps = config.cross_venue_taker_fee_bps
    taker_fee_bps = max(
        0.0,
        _safe_float(configured_fee_bps, _safe_float(config.feedback_fee_bps, 0.0)),
    )
    fee_state = str(config.cross_venue_fee_state or "").strip().lower()
    if not fee_state:
        fee_state = "fallback_fee" if taker_fee_bps > 0.0 else "missing_fee"
    artifact_payload = build_cross_venue_outcome_arbitrage_artifact(
        normalized_rows,
        min_notional=max(0.0, _safe_float(config.max_order_notional, 0.0)),
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=as_of_ts_ms,
        taker_fee_bps=taker_fee_bps,
        fee_state=fee_state,
        fee_source_url_or_artifact=config.cross_venue_fee_source_url_or_artifact,
        fee_last_verified_at=config.cross_venue_fee_last_verified_at,
    )
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "artifact_payload": artifact_payload,
        "summary": {
            "cross_venue_outcome_arbitrage_artifact_path": artifact_name,
            "cross_venue_outcome_arbitrage_advisory_only": True,
            "cross_venue_outcome_arbitrage_not_for_runtime_policy": True,
            "cross_venue_outcome_arbitrage_generates_signals": False,
            "cross_venue_outcome_arbitrage_all_mids_executable_evidence": False,
            "cross_venue_outcome_arbitrage_requires_exact_equivalence": True,
            "cross_venue_outcome_arbitrage_candidate_pair_count": int(
                artifact_payload.get("candidate_pair_count", 0)
            ),
            "cross_venue_outcome_arbitrage_pair_count": int(artifact_payload.get("pair_count", 0)),
            "cross_venue_outcome_arbitrage_prefiltered_pair_count": int(
                artifact_payload.get("prefiltered_pair_count", 0)
            ),
            "cross_venue_outcome_arbitrage_prefilter_blocker_counts": dict(
                artifact_payload.get("prefilter_blocker_counts", {})
            ),
            "cross_venue_outcome_arbitrage_non_exact_reason_counts": dict(
                artifact_payload.get("non_exact_reason_counts", {})
            ),
            "cross_venue_outcome_arbitrage_exact_pair_count": int(artifact_payload.get("exact_pair_count", 0)),
            "cross_venue_outcome_arbitrage_row_count": int(artifact_payload.get("row_count", 0)),
            "cross_venue_outcome_arbitrage_opportunity_count": int(artifact_payload.get("opportunity_count", 0)),
            "cross_venue_outcome_arbitrage_blocked_count": int(artifact_payload.get("blocked_count", 0)),
            "cross_venue_outcome_arbitrage_blocked_reason_counts": dict(artifact_payload.get("blocked_reason_counts", {})),
            "cross_venue_outcome_arbitrage_fee_state": str(artifact_payload.get("fee_state", "missing_fee")),
            "cross_venue_outcome_arbitrage_fee_source": str(artifact_payload.get("fee_source", "missing")),
            "cross_venue_outcome_arbitrage_fee_provenance_reason": str(
                artifact_payload.get("fee_provenance_reason", "missing")
            ),
            "cross_venue_outcome_arbitrage_fee_provenance_ready": bool(
                artifact_payload.get("fee_provenance_ready", False)
            ),
            "cross_venue_outcome_arbitrage_fee_state_counts": dict(artifact_payload.get("fee_state_counts", {})),
            "cross_venue_outcome_arbitrage_fee_provenance_blocked_count": int(
                artifact_payload.get("fee_provenance_blocked_count", 0)
            ),
        },
    }


def _build_cross_venue_ev_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    cross_venue_arbitrage_artifact: Mapping[str, Any],
) -> dict[str, Any]:
    artifact_name = f"cross-venue-ev-cycle-{cycle_id}.json"
    artifact_payload = build_cross_venue_ev_artifact(cross_venue_arbitrage_artifact, min_after_cost_edge_bps=0.0)
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    source_blocked_reason_counts = dict(artifact_payload.get("source_blocked_reason_counts", {}))
    coverage_reason_counts = dict(artifact_payload.get("coverage_reason_counts", {}))
    fee_state_counts = dict(artifact_payload.get("fee_state_counts", {}))
    return {
        "cross_venue_ev_artifact_path": artifact_name,
        "cross_venue_ev_advisory_only": True,
        "cross_venue_ev_not_for_runtime_policy": True,
        "cross_venue_ev_generates_signals": False,
        "cross_venue_ev_all_mids_executable_evidence": False,
        "cross_venue_ev_requires_exact_equivalence": True,
        "cross_venue_ev_row_count": int(artifact_payload.get("row_count", 0)),
        "cross_venue_ev_available_count": int(artifact_payload.get("ev_available_count", 0)),
        "cross_venue_ev_unavailable_count": int(artifact_payload.get("ev_unavailable_count", 0)),
        "cross_venue_ev_positive_after_cost_count": int(artifact_payload.get("positive_after_cost_count", 0)),
        "cross_venue_ev_blocked_count": int(artifact_payload.get("blocked_count", 0)),
        "cross_venue_ev_blocked_reason_counts": dict(artifact_payload.get("blocked_reason_counts", {})),
        "cross_venue_ev_source_pair_count": int(artifact_payload.get("source_pair_count", 0)),
        "cross_venue_ev_source_exact_pair_count": int(artifact_payload.get("source_exact_pair_count", 0)),
        "cross_venue_ev_source_opportunity_count": int(artifact_payload.get("source_opportunity_count", 0)),
        "cross_venue_ev_source_blocked_reason_counts": source_blocked_reason_counts,
        "cross_venue_ev_coverage_reason_counts": coverage_reason_counts,
        "cross_venue_ev_fee_state_counts": fee_state_counts,
        "cross_venue_ev_fee_provenance_blocked_count": int(artifact_payload.get("fee_provenance_blocked_count", 0)),
        "cross_venue_ev_requires_fee_provenance": bool(artifact_payload.get("requires_fee_provenance", False)),
        # Unprefixed aliases keep downstream scorecard helpers source-artifact-agnostic.
        "source_pair_count": int(artifact_payload.get("source_pair_count", 0)),
        "source_exact_pair_count": int(artifact_payload.get("source_exact_pair_count", 0)),
        "source_opportunity_count": int(artifact_payload.get("source_opportunity_count", 0)),
        "source_blocked_reason_counts": source_blocked_reason_counts,
        "coverage_reason_counts": coverage_reason_counts,
        "fee_state_counts": fee_state_counts,
        "fee_provenance_blocked_count": int(artifact_payload.get("fee_provenance_blocked_count", 0)),
    }


def _build_polymarket_outcome_parity_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    scanned: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    artifact_name = f"polymarket-outcome-parity-cycle-{cycle_id}.json"
    parity_rows: list[dict[str, Any]] = []
    market_ids: set[str] = set()
    source_type_counts: dict[str, int] = {}
    evidence_issue_counts: dict[str, int] = {}

    def _record_issue(issue: str) -> None:
        evidence_issue_counts[issue] = evidence_issue_counts.get(issue, 0) + 1

    for row in scanned:
        if str(row.get("family", "")) != "outcome_parity_mispricing":
            continue
        gap_bps = _safe_float(row.get("outcome_parity_gap_bps"), 0.0)
        if gap_bps == 0.0:
            continue
        market_id = str(row.get("market_id", "")).strip()
        token_id = str(row.get("token_id", "")).strip()
        outcome = str(row.get("outcome", "")).strip()
        source_type = str(row.get("source_type", "") or "missing").strip() or "missing"
        book_depth_notional = round(_safe_float(row.get("book_depth_notional"), 0.0), 6)
        row_issues: list[str] = []
        if not market_id:
            row_issues.append("missing_market_id")
        if not token_id:
            row_issues.append("missing_token_id")
        if not outcome:
            row_issues.append("missing_outcome")
        if source_type == "missing":
            row_issues.append("missing_source_type")
        if book_depth_notional <= 0.0:
            row_issues.append("zero_or_missing_book_depth")
        for issue in row_issues:
            _record_issue(issue)
        market_ids.add(market_id)
        source_type_counts[source_type] = source_type_counts.get(source_type, 0) + 1
        parity_rows.append(
            {
                "hypothesis_id": str(row.get("id", "")),
                "market_id": market_id,
                "token_id": token_id,
                "market_slug": str(row.get("market_slug", "")),
                "question": str(row.get("question", "")),
                "outcome": outcome,
                "outcome_index": _safe_count(row.get("outcome_index", -1)),
                "outcome_side": str(row.get("outcome_side", "")),
                "parity_type": "buy_all_underround" if gap_bps < 0 else "sell_all_overround",
                "outcome_parity_gap_bps": round(gap_bps, 6),
                "abs_gap_bps": round(abs(gap_bps), 6),
                "book_depth_notional": book_depth_notional,
                "signal_strength": round(_safe_float(row.get("signal_strength"), 0.0), 6),
                "source_type": source_type,
                "evidence_quality_ready": not row_issues,
                "evidence_issue_reasons": row_issues,
            }
        )

    underround_gaps = [row["outcome_parity_gap_bps"] for row in parity_rows if row["outcome_parity_gap_bps"] < 0]
    overround_gaps = [row["outcome_parity_gap_bps"] for row in parity_rows if row["outcome_parity_gap_bps"] > 0]
    depths = [row["book_depth_notional"] for row in parity_rows]
    artifact_payload = {
        "schema": "polymarket_outcome_parity_v1",
        "cycle_id": cycle_id,
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "paper_trade_authorized": False,
        "live_execution_authorized": False,
        "row_count": len(parity_rows),
        "market_count": len({market_id for market_id in market_ids if market_id}),
        "underround_count": len(underround_gaps),
        "overround_count": len(overround_gaps),
        "max_abs_gap_bps": round(max((row["abs_gap_bps"] for row in parity_rows), default=0.0), 6),
        "max_underround_gap_bps": round(min(underround_gaps, default=0.0), 6),
        "max_overround_gap_bps": round(max(overround_gaps, default=0.0), 6),
        "total_book_depth_notional": round(sum(depths), 6),
        "max_book_depth_notional": round(max(depths, default=0.0), 6),
        "source_type_counts": dict(sorted(source_type_counts.items())),
        "evidence_quality_ready_count": sum(1 for row in parity_rows if row["evidence_quality_ready"]),
        "evidence_quality_blocked_count": sum(1 for row in parity_rows if not row["evidence_quality_ready"]),
        "evidence_issue_counts": dict(sorted(evidence_issue_counts.items())),
        "evidence_quality_ready": bool(parity_rows) and not evidence_issue_counts,
        "rows": parity_rows,
    }
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "polymarket_outcome_parity_artifact_path": artifact_name,
        "polymarket_outcome_parity_advisory_only": True,
        "polymarket_outcome_parity_not_for_runtime_policy": True,
        "polymarket_outcome_parity_generates_signals": False,
        "polymarket_outcome_parity_paper_trade_authorized": False,
        "polymarket_outcome_parity_live_execution_authorized": False,
        "polymarket_outcome_parity_row_count": len(parity_rows),
        "polymarket_outcome_parity_market_count": artifact_payload["market_count"],
        "polymarket_outcome_parity_underround_count": len(underround_gaps),
        "polymarket_outcome_parity_overround_count": len(overround_gaps),
        "polymarket_outcome_parity_max_abs_gap_bps": artifact_payload["max_abs_gap_bps"],
        "polymarket_outcome_parity_max_underround_gap_bps": artifact_payload["max_underround_gap_bps"],
        "polymarket_outcome_parity_max_overround_gap_bps": artifact_payload["max_overround_gap_bps"],
        "polymarket_outcome_parity_total_book_depth_notional": artifact_payload["total_book_depth_notional"],
        "polymarket_outcome_parity_max_book_depth_notional": artifact_payload["max_book_depth_notional"],
        "polymarket_outcome_parity_source_type_counts": artifact_payload["source_type_counts"],
        "polymarket_outcome_parity_evidence_quality_ready": artifact_payload["evidence_quality_ready"],
        "polymarket_outcome_parity_evidence_quality_ready_count": artifact_payload["evidence_quality_ready_count"],
        "polymarket_outcome_parity_evidence_quality_blocked_count": artifact_payload[
            "evidence_quality_blocked_count"
        ],
        "polymarket_outcome_parity_evidence_issue_counts": artifact_payload["evidence_issue_counts"],
    }



def _build_hyperliquid_parity_summary(
    config: CycleRunnerConfig,
    *,
    cycle_id: int,
    polymarket_bundles: Iterable[Mapping[str, Any]],
    hyperliquid_report: HyperliquidOutcomeIngestReport | None,
) -> dict[str, Any]:
    artifact_name = f"hyperliquid-parity-cycle-{cycle_id}.json"
    normalized_rows = normalize_venue_evidence_rows(
        polymarket_bundles=polymarket_bundles,
        hyperliquid_report=hyperliquid_report,
    )
    as_of_ts_ms = max((row.book.snapshot_ts_ms for row in normalized_rows if row.book is not None), default=0)
    artifact_payload = build_hyperliquid_parity_artifact(
        normalized_rows,
        min_notional=max(0.0, _safe_float(config.max_order_notional, 0.0)),
        max_spread_bps=1_000.0,
        max_quote_age_ms=120_000,
        as_of_ts_ms=as_of_ts_ms,
        taker_fee_bps=max(0.0, _safe_float(config.feedback_fee_bps, 0.0)),
    )
    _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
    return {
        "hyperliquid_parity_artifact_path": artifact_name,
        "hyperliquid_parity_advisory_only": True,
        "hyperliquid_parity_not_for_runtime_policy": True,
        "hyperliquid_parity_generates_signals": False,
        "hyperliquid_parity_all_mids_executable_evidence": False,
        "hyperliquid_parity_pair_count": int(artifact_payload.get("pair_count", 0)),
        "hyperliquid_parity_row_count": int(artifact_payload.get("row_count", 0)),
        "hyperliquid_parity_opportunity_count": int(artifact_payload.get("opportunity_count", 0)),
        "hyperliquid_parity_opportunity_type_counts": dict(artifact_payload.get("opportunity_type_counts", {})),
        "hyperliquid_parity_max_after_cost_edge_bps": _safe_float(
            artifact_payload.get("max_after_cost_edge_bps"),
            0.0,
        ),
        "hyperliquid_parity_total_opportunity_capacity_notional": _safe_float(
            artifact_payload.get("total_opportunity_capacity_notional"),
            0.0,
        ),
        "hyperliquid_parity_max_opportunity_capacity_notional": _safe_float(
            artifact_payload.get("max_opportunity_capacity_notional"),
            0.0,
        ),
        "hyperliquid_parity_blocked_count": int(artifact_payload.get("blocked_count", 0)),
        "hyperliquid_parity_blocked_reason_counts": dict(artifact_payload.get("blocked_reason_counts", {})),
        "hyperliquid_parity_blocked_capacity_notional_min": _safe_float(
            artifact_payload.get("blocked_capacity_notional_min"),
            0.0,
        ),
        "hyperliquid_parity_blocked_capacity_notional_max": _safe_float(
            artifact_payload.get("blocked_capacity_notional_max"),
            0.0,
        ),
    }


def run_single_cycle(config: CycleRunnerConfig) -> dict[str, Any]:
    config.storage_dir.mkdir(parents=True, exist_ok=True)
    config.artifacts_dir.mkdir(parents=True, exist_ok=True)

    with _acquire_observe_cycle_lock(config.artifacts_dir, cycle_id=config.cycle_id):
        run_started_for_lineage_ts = _utc_now().timestamp()
        storage = JsonlStorage(root_dir=config.storage_dir)
        semantic_pipeline = None
        if config.semantic_shadow_enabled:
            semantic_pipeline = DSPySemanticPipeline(
                enabled=True,
                cache=JsonFileDSPyCache(config.storage_dir / "semantic_shadow_cache.json"),
            )
        scanner = InefficiencyScanner(
            ingestor=PolymarketIngestor(client=PolymarketClient()),
            semantic_pipeline=semantic_pipeline,
        )
        scan_kwargs: dict[str, int | float] = {}
        if config.discovery_limit is not None:
            scan_kwargs["discovery_limit"] = config.discovery_limit
        if config.book_probe_limit is not None:
            scan_kwargs["book_probe_limit"] = config.book_probe_limit
        if config.book_probe_chunk_size is not None:
            scan_kwargs["book_probe_chunk_size"] = config.book_probe_chunk_size
        if config.book_probe_chunk_sleep_seconds is not None:
            scan_kwargs["book_probe_chunk_sleep_seconds"] = config.book_probe_chunk_sleep_seconds
        scanned = scanner.scan(limit=config.market_limit, **scan_kwargs)
        polymarket_bundles = list(getattr(scanner, "last_ingest_bundles", []) or [])
        scan_volume_summary = _build_scan_volume_summary(scanned, getattr(scanner, "last_scan_report", None))
        journal_entries_before_cycle = storage.list_decision_journal(max_rows=config.decision_journal_history_limit)
        feedback_summary = summarize_feedback(
            journal_entries_before_cycle,
            scanned,
            min_samples=config.feedback_min_samples,
            fee_bps=config.feedback_fee_bps,
        )
        historical_forecast_horizons = (1, 2, 3)
        historical_forecast_samples = build_forecast_training_samples(
            journal_entries_before_cycle,
            current_scan_rows=[],
            horizons=historical_forecast_horizons,
            include_current_scan_fallback=False,
        )
        forecast_training_input_summary = summarize_forecast_training_input_coverage(
            journal_entries_before_cycle,
            horizons=historical_forecast_horizons,
        )
        forecast_coverage_summary = summarize_forecast_coverage(
            historical_forecast_samples,
            min_rows_per_family_horizon=3,
            concentration_threshold=0.7,
        )
        forecast_min_train_size = max(4, int(_safe_float(config.feedback_min_samples, 3.0)) * 2)
        forecast_scorecard_summary = build_forecast_scorecards(
            historical_forecast_samples,
            min_rows_per_slice=3,
            min_train_size=2,
            n_splits=2,
            cost_bps=max(0.0, _safe_float(config.feedback_fee_bps, 4.0)),
            current_scan_rows=scanned,
        )
        forecast_eval_by_horizon: dict[str, dict[str, object]] = {}
        for horizon in historical_forecast_horizons:
            horizon_samples = [sample for sample in historical_forecast_samples if sample.horizon == horizon]
            if len(horizon_samples) <= forecast_min_train_size:
                continue
            forecast_eval_by_horizon[str(horizon)] = asdict(
                evaluate_forecast_model(
                    list(horizon_samples),
                    min_train_size=forecast_min_train_size,
                    n_splits=3,
                    cost_bps=max(0.0, _safe_float(config.feedback_fee_bps, 4.0)),
                    current_scan_rows=scanned,
                )
            )
        forecast_eval_primary_horizon = None
        forecast_eval = None
        for horizon_key in sorted(forecast_eval_by_horizon, key=int):
            if bool(forecast_eval_by_horizon[horizon_key].get("accepted", False)):
                forecast_eval_primary_horizon = horizon_key
                forecast_eval = forecast_eval_by_horizon[horizon_key]
                break
        if forecast_eval is None and forecast_eval_by_horizon:
            forecast_eval_primary_horizon = sorted(forecast_eval_by_horizon, key=int)[0]
            forecast_eval = forecast_eval_by_horizon[forecast_eval_primary_horizon]

        hypotheses = _attach_runtime_shadow_metadata(
            _build_hypotheses(scanned, feedback_summary),
            forecast_scorecard_summary=forecast_scorecard_summary,
            forecast_eval=forecast_eval,
        )
        advisory_forecast_probability_by_id = _build_advisory_forecast_probability_map(
            tuple(hypotheses),
            historical_forecast_samples=tuple(historical_forecast_samples),
            forecast_scorecard_summary=forecast_scorecard_summary,
            feedback_summary=feedback_summary,
        )
        effective_allowed_markets, dynamic_allowed_markets, dynamic_allowlist_fail_closed = _resolve_allowed_markets(config, feedback_summary)
        live_safety_allowed_markets = effective_allowed_markets
        if config.enable_live and dynamic_allowlist_fail_closed:
            live_safety_allowed_markets = ("__dynamic_allowlist_empty__",)
        runtime_regime_metrics = _build_runtime_regime_metrics(hypotheses, feedback_summary)
        runtime_drift_metrics = _build_runtime_drift_metrics(hypotheses, feedback_summary)
        cycle_id = _resolve_cycle_id(config, storage)
        polymarket_candidate_probe_quality_summary = _build_polymarket_candidate_probe_quality_manifest(
            cycle_id=cycle_id,
            scan_volume_summary=scan_volume_summary,
        )
        polymarket_candidate_probe_quality_artifact_name = f"polymarket-probe-quality-cycle-{cycle_id}.json"
        _write_json_artifact_atomic(
            config.artifacts_dir / polymarket_candidate_probe_quality_artifact_name,
            polymarket_candidate_probe_quality_summary,
        )
        polymarket_candidate_probe_quality_summary = {
            **polymarket_candidate_probe_quality_summary,
            "polymarket_candidate_probe_quality_artifact_path": polymarket_candidate_probe_quality_artifact_name,
        }

        promote_threshold = max(0.0, min(1.0, config.promote_threshold))
        monitor_threshold = max(0.0, min(1.0, config.monitor_threshold))
        if monitor_threshold > promote_threshold:
            monitor_threshold = promote_threshold
        execution_mode = config.execution_mode if config.execution_mode in {"paper", "live_canary"} else "paper"
        real_submit_mode = config.enable_live and execution_mode == "live_canary" and not config.executor_dry_run
        runtime_control_plane_required = real_submit_mode and config.enable_target_adapter_runtime
        batch_live_blocked_families = _BATCH_LIVE_INELIGIBLE_FAMILIES if execution_mode == "live_canary" else ()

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
            governance_policy=GovernancePolicy(max_daily_drawdown_bps=config.max_daily_drawdown_bps),
            live_safety_config=LiveSafetyConfig(
                enabled=config.enable_live,
                kill_switch=config.kill_switch,
                allowed_markets=live_safety_allowed_markets,
                blocked_families=batch_live_blocked_families,
                require_resting_order_lifecycle_readiness=real_submit_mode,
                resting_order_lifecycle_ready=config.resting_order_lifecycle_ready,
                max_order_notional=config.max_order_notional,
            ),
            storage=storage,
            auto_calibration_config=calibration_config,
            auto_calibration_every_n_cycles=auto_calibration_every_n_cycles,
            auto_calibration_window_cycles=auto_calibration_window_cycles,
            decision_journal_metadata_by_hypothesis_id=advisory_forecast_probability_by_id,
        )

        record = coordinator.run_cycle(cycle_id=cycle_id, regime_metrics=runtime_regime_metrics, drift_metrics=runtime_drift_metrics)
        active_validation_policy = getattr(coordinator.validation_agent, "policy", None)
        active_promote_threshold = max(
            0.0,
            min(
                1.0,
                _safe_float(getattr(active_validation_policy, "promote_threshold", promote_threshold), promote_threshold),
            ),
        )
        active_monitor_threshold = max(
            0.0,
            min(
                active_promote_threshold,
                _safe_float(getattr(active_validation_policy, "monitor_threshold", monitor_threshold), monitor_threshold),
            ),
        )

        execution_config = PolymarketExecutionConfig(
            enabled=config.enable_live,
            mode=execution_mode,
            dry_run=config.executor_dry_run,
            require_resting_order_lifecycle_readiness=real_submit_mode,
            resting_order_lifecycle_ready=config.resting_order_lifecycle_ready,
            require_runtime_control_plane_readiness=runtime_control_plane_required,
            adapter_kind=config.polymarket_adapter_kind if config.polymarket_adapter_kind in {"legacy", "target"} else "target",
            enable_target_adapter_runtime=config.enable_target_adapter_runtime,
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
            fallback_taker_fee_bps=max(0.0, float(config.feedback_fee_bps)),
            runtime_state_dir=str(config.runtime_state_dir),
            pre_submit_intent_path=config.pre_submit_intent_path,
            allow_pre_submit_intent_path_override=config.allow_pre_submit_intent_path_override,
        )
        execution_results: list[ExecutionResult] = []
        execution_result_sides: list[str] = []
        execution_result_families: list[str] = []

        def _record_execution_result(result: ExecutionResult, trade_side: str, family: str | None = None) -> None:
            normalized_side = trade_side if trade_side in {"buy", "sell"} else "unknown"
            normalized_family = str(family or "").strip() or "unknown"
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

        trace_by_id = {trace.hypothesis_id: trace for trace in record.decision_traces}
        runtime_live_decisions_by_id: dict[str, LiveOrderDecision] = {}
        runtime_live_rows: list[tuple[LiveOrderDecision, str]] = []
        batch_live_family_gate_enabled = execution_config.mode == "live_canary"

        for idx, hypothesis in enumerate(record.promoted):
            family = str(hypothesis.metadata.get("family", "") or "").strip()
            base_live_decision = record.live_decisions[idx] if idx < len(record.live_decisions) else None
            if base_live_decision is None:
                trace = trace_by_id.get(hypothesis.hypothesis_id)
                base_live_decision = LiveOrderDecision(
                    allowed=bool(getattr(trace, "live_allowed", False)) if trace is not None else False,
                    reasons=tuple(getattr(trace, "live_reasons", ()) or ()) if trace is not None else (),
                )

            runtime_live_decision = LiveOrderDecision(
                allowed=bool(getattr(base_live_decision, "allowed", False)),
                reasons=tuple(getattr(base_live_decision, "reasons", ()) or ()),
            )

            if batch_live_family_gate_enabled and runtime_live_decision.allowed:
                trade_side = str(hypothesis.metadata.get("trade_side", "")).strip().lower()
                normalized_side = trade_side if trade_side in {"buy", "sell"} else "buy"
                family_eligibility = evaluate_live_family_eligibility(
                    request=LiveOrderRequest(
                        market_id=str(hypothesis.metadata.get("market_id", hypothesis.hypothesis_id)),
                        side=normalized_side,
                        notional=_safe_float(hypothesis.metadata.get("order_notional", config.max_order_notional), 0.0),
                        family=family,
                    ),
                    config=LiveSafetyConfig(blocked_families=batch_live_blocked_families),
                )
                if not family_eligibility.allowed:
                    runtime_live_decision = family_eligibility

            runtime_live_decisions_by_id[hypothesis.hypothesis_id] = runtime_live_decision
            runtime_live_rows.append((runtime_live_decision, family or "unknown"))

        live_allowed_ids = {
            hypothesis_id for hypothesis_id, live_decision in runtime_live_decisions_by_id.items() if live_decision.allowed
        }
        min_adjusted_score = max(0.0, min(1.0, _safe_float(config.execution_min_adjusted_score, 0.82)))
        executions_score_blocked = 0
        executions_allocation_blocked = 0
        executions_side_blocked = 0
        executions_cycle_cap_blocked = 0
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
        live_safety_reference_time = _utc_now()
        runtime_control_plane = (
            RuntimeControlPlane(
                heartbeat_watchdog=HeartbeatWatchdog(),
                max_active_notional=max_live_notional_per_cycle,
                max_active_market_notional=config.allocation_max_notional_per_market,
            )
            if runtime_control_plane_required
            else None
        )
        pre_submit_intent_recovery_summary = {
            "recovered_intent_count": 0,
            "recovered_submitted_order_count": 0,
            "pending_unresolved_intent_count": 0,
            "terminal_intent_count": 0,
            "malformed_row_count": 0,
            "blockers": [],
        }
        if runtime_control_plane_required and runtime_control_plane is not None:
            recovery_summary = runtime_control_plane.recover_pre_submit_intents(
                config.pre_submit_intent_path,
                observed_at=live_safety_reference_time.timestamp(),
            )
            pre_submit_intent_recovery_summary = {
                "recovered_intent_count": recovery_summary.recovered_intent_count,
                "recovered_submitted_order_count": recovery_summary.recovered_submitted_order_count,
                "pending_unresolved_intent_count": recovery_summary.pending_unresolved_intent_count,
                "terminal_intent_count": recovery_summary.terminal_intent_count,
                "malformed_row_count": recovery_summary.malformed_row_count,
                "blockers": list(recovery_summary.blockers),
            }
        if runtime_control_plane_required and runtime_control_plane is None:
            runtime_control_plane_readiness_blockers = ("runtime_control_plane_missing",)
        elif runtime_control_plane_required and runtime_control_plane is not None:
            runtime_control_plane_readiness_blockers = tuple(runtime_control_plane.readiness_blockers())
        else:
            runtime_control_plane_readiness_blockers = ()
        runtime_control_plane_ready = bool(runtime_control_plane_required and not runtime_control_plane_readiness_blockers)
        seen_real_submit_order_keys: set[str] = set()
        attempted_market_exposure: dict[str, float] = {}
        attempted_family_exposure: dict[str, float] = {}

        for idx, hypothesis in enumerate(record.promoted):
            if hypothesis.hypothesis_id not in live_allowed_ids:
                continue
            trace = next(trace for trace in record.decision_traces if trace.hypothesis_id == hypothesis.hypothesis_id)
            if trace.adjusted_validation_score < min_adjusted_score:
                executions_score_blocked += 1
                continue

            if allocation_metrics and hypothesis.hypothesis_id not in allocation_map:
                executions_allocation_blocked += 1
                continue

            metadata = dict(hypothesis.metadata)
            market_id = str(metadata.get("market_id", hypothesis.hypothesis_id))
            token_id = str(metadata.get("token_id", ""))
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
            side = trade_side
            notional_raw = allocation_map.get(hypothesis.hypothesis_id, metadata.get("order_notional", config.max_order_notional))
            notional = _safe_float(notional_raw, 0.0)
            duplicate_order_key = _build_duplicate_order_key(market_id=market_id, token_id=token_id, side=side)
            current_market_exposure = attempted_market_exposure.get(market_id, 0.0) if real_submit_mode else None
            current_family_exposure = attempted_family_exposure.get(family, 0.0) if real_submit_mode and family else None

            runtime_live_decision = evaluate_live_order(
                request=LiveOrderRequest(
                    market_id=market_id,
                    side=side,
                    notional=notional,
                    token_id=token_id,
                    family=family,
                    freshness_timestamp=str(metadata.get("market_snapshot_ts", "")),
                    duplicate_order_key=duplicate_order_key,
                    current_market_exposure=current_market_exposure,
                    current_family_exposure=current_family_exposure,
                ),
                config=LiveSafetyConfig(
                    enabled=execution_config.enabled,
                    kill_switch=config.kill_switch,
                    allowed_markets=live_safety_allowed_markets,
                    require_resting_order_lifecycle_readiness=real_submit_mode,
                    resting_order_lifecycle_ready=config.resting_order_lifecycle_ready,
                    max_order_notional=config.max_order_notional,
                    require_freshness=real_submit_mode,
                    max_data_age_seconds=_REAL_SUBMIT_MAX_DATA_AGE_SECONDS if real_submit_mode else None,
                    freshness_reference_time=live_safety_reference_time if real_submit_mode else None,
                    require_unique_order=real_submit_mode,
                    seen_order_keys=tuple(seen_real_submit_order_keys) if real_submit_mode else (),
                    enforce_market_exposure_limit=real_submit_mode,
                    max_cumulative_market_notional=config.allocation_max_notional_per_market if real_submit_mode else None,
                    enforce_family_exposure_limit=real_submit_mode,
                    max_cumulative_family_notional=config.allocation_max_notional_per_family if real_submit_mode else None,
                ),
            )
            if not runtime_live_decision.allowed:
                _record_execution_result(
                    ExecutionResult(
                        submitted=False,
                        status="blocked",
                        reasons=runtime_live_decision.reasons,
                    ),
                    side,
                    family,
                )
                continue

            request = ExecutionRequest(
                market_id=market_id,
                token_id=token_id,
                side=side,
                notional=notional,
                client_order_id=f"{record.cycle_id}:{hypothesis.hypothesis_id}:{idx}",
                taker_base_fee=_safe_float(hypothesis.metadata.get("taker_base_fee", 0.0), 0.0),
            )
            if real_submit_mode:
                if max_live_submits_per_cycle <= 0 or live_submit_attempts_in_cycle >= max_live_submits_per_cycle:
                    executions_cycle_cap_blocked += 1
                    _record_execution_result(
                        ExecutionResult(
                            submitted=False,
                            status="blocked",
                            reasons=("cycle_submit_cap_reached",),
                        ),
                        side,
                        family,
                    )
                    continue
                if max_live_notional_per_cycle <= 0.0 or (
                    live_submit_notional_attempted + request.notional > max_live_notional_per_cycle
                ):
                    executions_cycle_cap_blocked += 1
                    _record_execution_result(
                        ExecutionResult(
                            submitted=False,
                            status="blocked",
                            reasons=("cycle_notional_cap_reached",),
                        ),
                        side,
                        family,
                    )
                    continue

            result = execute_live_order(
                request,
                config=execution_config,
                runtime_control_plane=runtime_control_plane,
                guard_state=guard_state,
                force_block=config.executor_force_block,
            )
            _record_execution_result(result, side, family)
            if real_submit_mode and duplicate_order_key and (result.submitted or result.status == "error"):
                seen_real_submit_order_keys.add(duplicate_order_key)
            if real_submit_mode and (result.submitted or result.status == "error"):
                live_submit_attempts_in_cycle += 1
                live_submit_notional_attempted += request.notional
                attempted_market_exposure[market_id] = attempted_market_exposure.get(market_id, 0.0) + request.notional
                if family:
                    attempted_family_exposure[family] = attempted_family_exposure.get(family, 0.0) + request.notional

        save_guard_state(guard_path, guard_state)

        current_cycle_journal_entries = storage.list_decision_journal(cycle_id=record.cycle_id)
        post_cycle_journal_entries = storage.list_decision_journal(max_rows=config.decision_journal_history_limit)
        post_cycle_forecast_training_input_summary = summarize_forecast_training_input_coverage(
            post_cycle_journal_entries,
            horizons=historical_forecast_horizons,
        )
        post_cycle_forecast_samples = build_forecast_training_samples(
            post_cycle_journal_entries,
            current_scan_rows=[],
            horizons=historical_forecast_horizons,
            include_current_scan_fallback=False,
        )
        report = build_daily_operator_report(
            metrics=[],
            decision_journal_entries=current_cycle_journal_entries,
            current_cycles=(record.cycle_id,),
            previous_cycles=(),
        )
        execution_reasons = sorted({reason for row in execution_results for reason in row.reasons})
        execution_rows = tuple(zip(execution_results, execution_result_sides, execution_result_families, strict=True))
        live_block_reasons = sorted(
            {
                reason
                for live_decision, _ in runtime_live_rows
                if not live_decision.allowed
                for reason in live_decision.reasons
            }
        )
        runtime_shadow_traces = tuple(
            trace for trace in record.decision_traces if bool(getattr(trace, "shadow_evidence_required", False))
        )

        def _forecast_block_reasons(trace) -> tuple[str, ...]:
            return tuple(
                str(reason)
                for reason in tuple(getattr(trace, "promotion_block_reasons", ()) or ())
                if str(reason).startswith("forecast_")
            )

        runtime_shadow_forecast_tier_counts = {
            tier: sum(1 for trace in runtime_shadow_traces if getattr(trace, "forecast_shadow_tier", "") == tier)
            for tier in sorted(
                {
                    str(getattr(trace, "forecast_shadow_tier", "")).strip()
                    for trace in runtime_shadow_traces
                    if str(getattr(trace, "forecast_shadow_tier", "")).strip()
                }
            )
        }
        blocked_promotion_traces = tuple(
            trace
            for trace in runtime_shadow_traces
            if _forecast_block_reasons(trace)
            and max(
                0.0,
                float(getattr(trace, "base_validation_score", 0.0) or 0.0)
                - max(0.0, float(getattr(trace, "semantic_penalty", 0.0) or 0.0)),
            )
            >= active_promote_threshold
        )
        runtime_shadow_promotion_block_reason_counts = {
            reason: sum(1 for trace in blocked_promotion_traces if reason in _forecast_block_reasons(trace))
            for reason in sorted(
                {
                    reason
                    for trace in blocked_promotion_traces
                    for reason in _forecast_block_reasons(trace)
                    if reason
                }
            )
        }
        runtime_validation_overlay_reason_counts = {
            reason: sum(
                1
                for trace in record.decision_traces
                if reason in tuple(getattr(trace, "validation_overlay_reasons", ()) or ())
            )
            for reason in sorted(
                {
                    str(reason)
                    for trace in record.decision_traces
                    for reason in tuple(getattr(trace, "validation_overlay_reasons", ()) or ())
                    if str(reason)
                }
            )
        }
        shadow_counterfactual_metrics = _build_shadow_counterfactual_metrics(
            record,
            promote_threshold=active_promote_threshold,
            governance_min_promote_confidence=_safe_float(
                getattr(coordinator.governance_policy, "min_promote_confidence", active_promote_threshold),
                active_promote_threshold,
            ),
        )
        candidate_evidence = _build_candidate_evidence(
            record,
            advisory_forecast_probability_by_id=advisory_forecast_probability_by_id,
        )
        shadow_trade_observations = build_shadow_trade_observations(
            current_cycle_journal_entries,
            default_requested_notional=config.max_order_notional,
        )
        relaxed_paper_discovery_summary = _build_relaxed_paper_discovery_summary(
            candidate_evidence,
            current_cycle_journal_entries,
            enabled=config.relaxed_paper_discovery_enabled,
            score_threshold=config.relaxed_paper_discovery_score_threshold,
            max_observations=config.relaxed_paper_discovery_max_observations,
        )
        relaxed_paper_shadow_observations = _build_relaxed_paper_shadow_observations(
            list(relaxed_paper_discovery_summary.get("relaxed_paper_discovery_incremental_candidate_keys", [])),
            current_cycle_journal_entries,
            default_requested_notional=config.max_order_notional,
        )
        relaxed_paper_shadow_pnl_summary = _prefix_shadow_pnl_summary(
            _build_shadow_pnl_summary(relaxed_paper_shadow_observations),
            prefix="relaxed_paper_shadow_pnl",
        )
        shadow_price_observations = _build_shadow_price_observations(scanned, observed_ts=_utc_now().timestamp())
        prior_shadow_trade_observations = storage.list_shadow_trade_observations()
        enriched_shadow_trade_observations = _enrich_prior_shadow_trade_observations(
            prior_shadow_trade_observations,
            shadow_price_observations,
            current_cycle_id=record.cycle_id,
        )
        storage.save_shadow_trade_observations(
            enriched_shadow_trade_observations + shadow_trade_observations + relaxed_paper_shadow_observations
        )
        shadow_pnl_summary = _build_shadow_pnl_summary(shadow_trade_observations)
        shadow_execution_replay_observations_by_cycle = _shadow_execution_replay_observations_by_artifact_cycle(
            current_cycle_id=record.cycle_id,
            current_observations=shadow_trade_observations,
            prior_observations=prior_shadow_trade_observations,
            enriched_prior_observations=enriched_shadow_trade_observations,
        )
        shadow_execution_replay_rows = build_shadow_execution_replay(
            shadow_execution_replay_observations_by_cycle.get(record.cycle_id, [])
        )
        shadow_execution_replay_summary = summarize_shadow_execution_replay(shadow_execution_replay_rows)
        shadow_execution_replay_artifact_name = f"shadow-execution-replay-cycle-{record.cycle_id}.json"
        shadow_execution_replay_artifact_paths: list[str] = []
        for artifact_cycle_id, artifact_observations in shadow_execution_replay_observations_by_cycle.items():
            artifact_rows = build_shadow_execution_replay(artifact_observations)
            artifact_name = f"shadow-execution-replay-cycle-{artifact_cycle_id}.json"
            artifact_payload = build_shadow_execution_replay_artifact(
                artifact_cycle_id,
                artifact_rows,
            )
            _write_json_artifact_atomic(config.artifacts_dir / artifact_name, artifact_payload)
            shadow_execution_replay_artifact_paths.append(artifact_name)
        shadow_execution_replay_summary.update(
            {
                "shadow_execution_replay_artifact_available": True,
                "shadow_execution_replay_artifact_path": shadow_execution_replay_artifact_name,
                "shadow_execution_replay_artifact_paths": shadow_execution_replay_artifact_paths,
                "shadow_execution_replay_prior_artifact_update_count": max(
                    0,
                    len(shadow_execution_replay_artifact_paths) - 1,
                ),
                "shadow_execution_replay_artifact_schema_version": SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION,
                "shadow_execution_replay_artifact_row_count": len(shadow_execution_replay_rows),
                "shadow_execution_replay_artifact_schema_valid": True,
            }
        )
        shadow_markout_enrichment_summary = _build_shadow_markout_enrichment_summary(
            prior_observations=prior_shadow_trade_observations,
            price_observations=shadow_price_observations,
            enriched_observations=enriched_shadow_trade_observations,
        )
        monetization_observations = _merge_shadow_observations_for_monetization(
            prior_shadow_trade_observations,
            enriched_shadow_trade_observations,
            shadow_trade_observations,
            relaxed_paper_shadow_observations,
        )
        monetization_live_readiness_blockers = _normalized_blockers(
            (*_monetization_live_readiness_blockers(config), *runtime_control_plane_readiness_blockers)
        )
        monetization_scorecard_summary = _build_monetization_scorecard_summary(
            monetization_observations,
            intended_live_order_size=max(0.0, min(1.0, _safe_float(config.max_order_notional, 1.0))),
            live_readiness_blockers=monetization_live_readiness_blockers,
        )
        forecast_policy_shadow_pnl_summary = _build_forecast_policy_shadow_pnl_cycle_summary(
            monetization_observations,
            candidate_evidence,
            promote_threshold=active_promote_threshold,
        )
        oos_window_stability_summary = build_oos_window_stability_artifact(monetization_observations)
        monetization_candidate_distribution_summary = _build_monetization_candidate_distribution_summary(
            monetization_observations,
        )
        hyperliquid_report = _ingest_hyperliquid_observe(config)
        hyperliquid_observe_summary = _build_hyperliquid_observe_summary(
            config,
            cycle_id=record.cycle_id,
            report=hyperliquid_report,
        )
        hyperliquid_probability_summary = _build_hyperliquid_probability_summary(
            config,
            cycle_id=record.cycle_id,
            report=hyperliquid_report,
        )
        hyperliquid_probability_comparison_summary = _build_hyperliquid_probability_comparison_summary(
            config,
            cycle_id=record.cycle_id,
            report=hyperliquid_report,
        )
        venue_evidence_summary = _build_venue_evidence_summary(
            config,
            cycle_id=record.cycle_id,
            polymarket_bundles=polymarket_bundles,
            hyperliquid_report=hyperliquid_report,
        )
        cross_venue_equivalence_summary = _build_cross_venue_equivalence_summary(
            config,
            cycle_id=record.cycle_id,
            polymarket_bundles=polymarket_bundles,
            hyperliquid_report=hyperliquid_report,
        )
        cross_venue_outcome_arbitrage_result = _build_cross_venue_outcome_arbitrage_summary(
            config,
            cycle_id=record.cycle_id,
            polymarket_bundles=polymarket_bundles,
            hyperliquid_report=hyperliquid_report,
        )
        cross_venue_outcome_arbitrage_summary = dict(cross_venue_outcome_arbitrage_result["summary"])
        cross_venue_ev_summary = _build_cross_venue_ev_summary(
            config,
            cycle_id=record.cycle_id,
            cross_venue_arbitrage_artifact=cross_venue_outcome_arbitrage_result["artifact_payload"],
        )
        polymarket_constraint_graph_summary = _build_polymarket_constraint_graph_summary(
            config,
            cycle_id=record.cycle_id,
            polymarket_bundles=polymarket_bundles,
        )
        prediction_market_alpha_map_summary = _build_prediction_market_alpha_map_summary(
            config,
            cycle_id=record.cycle_id,
        )
        broad_same_venue_reprobe_summary = _build_broad_same_venue_reprobe_summary(
            config,
            cycle_id=record.cycle_id,
            candidate_evidence=candidate_evidence,
        )
        forecast_scorecard_repair_summary = _build_forecast_scorecard_repair_summary(
            config,
            cycle_id=record.cycle_id,
            forecast_scorecard_summary=forecast_scorecard_summary,
        )
        hyperliquid_parity_summary = _build_hyperliquid_parity_summary(
            config,
            cycle_id=record.cycle_id,
            polymarket_bundles=polymarket_bundles,
            hyperliquid_report=hyperliquid_report,
        )
        polymarket_outcome_parity_summary = _build_polymarket_outcome_parity_summary(
            config,
            cycle_id=record.cycle_id,
            scanned=scanned,
        )
        observe_sample_quality_summary = _build_observe_sample_quality_scorecard(
            cycle_id=record.cycle_id,
            scan_volume_summary=scan_volume_summary,
            shadow_execution_replay_summary=shadow_execution_replay_summary,
            hyperliquid_observe_summary=hyperliquid_observe_summary,
            cross_venue_ev_summary=cross_venue_ev_summary,
        )
        observe_sample_quality_artifact_name = f"observe-sample-quality-cycle-{record.cycle_id}.json"
        _write_json_artifact_atomic(config.artifacts_dir / observe_sample_quality_artifact_name, observe_sample_quality_summary)
        observe_sample_quality_summary = {
            **observe_sample_quality_summary,
            "observe_sample_quality_artifact_path": observe_sample_quality_artifact_name,
        }

        phase4_ev_promotion_diagnostics = build_phase4_ev_promotion_diagnostics(candidate_evidence)

        summary = {
            "cycle_id": record.cycle_id,
            "scanned_hypotheses": len(scanned),
            **scan_volume_summary,
            "proposed": len(record.proposed),
            "decisions": len(record.decisions),
            "promoted": len(record.promoted),
            "monitored": len(record.monitored),
            "rejected": len(record.rejected),
            "candidate_evidence_version": 1,
            "candidate_evidence_available": bool(candidate_evidence),
            "candidate_evidence_count": len(candidate_evidence),
            "candidate_evidence_truncated": False,
            "candidate_evidence": candidate_evidence,
            **_build_advisory_forecast_probability_summary(
                candidate_evidence,
                forecast_scorecard_summary=forecast_scorecard_summary,
            ),
            **_build_rejection_diagnostics_summary(
                candidate_evidence,
                regime_reasons=tuple(getattr(record.regime_decision, "reasons", ()) or ()),
                monitor_threshold=active_monitor_threshold,
                promote_threshold=active_promote_threshold,
            ),
            **_build_forecast_gate_relaxation_summary(
                candidate_evidence,
                forecast_scorecard_summary,
                promote_threshold=active_promote_threshold,
            ),
            **build_ev_counterfactual_summary(candidate_evidence),
            **phase4_ev_promotion_diagnostics,
            **_build_phase4_ev_operator_closeout_summary(phase4_ev_promotion_diagnostics),
            **polymarket_candidate_probe_quality_summary,
            **shadow_pnl_summary,
            **shadow_execution_replay_summary,
            **shadow_markout_enrichment_summary,
            **relaxed_paper_discovery_summary,
            **relaxed_paper_shadow_pnl_summary,
            **forecast_policy_shadow_pnl_summary,
            "oos_window_stability": oos_window_stability_summary,
            **monetization_scorecard_summary,
            **monetization_candidate_distribution_summary,
            **hyperliquid_observe_summary,
            **hyperliquid_probability_summary,
            **hyperliquid_probability_comparison_summary,
            **venue_evidence_summary,
            **cross_venue_equivalence_summary,
            **cross_venue_outcome_arbitrage_summary,
            **cross_venue_ev_summary,
            **polymarket_constraint_graph_summary,
            **prediction_market_alpha_map_summary,
            **broad_same_venue_reprobe_summary,
            **forecast_scorecard_repair_summary,
            **hyperliquid_parity_summary,
            **polymarket_outcome_parity_summary,
            **observe_sample_quality_summary,
            "effective_allowed_markets": list(effective_allowed_markets),
            "dynamic_allowed_markets": list(dynamic_allowed_markets),
            "dynamic_allowlist_fail_closed": dynamic_allowlist_fail_closed,
            "allocator_candidates": len(allocation_metrics),
            "allocated_notional_total": round(sum(allocation_map.values()), 6),
            "runtime_regime_metrics": runtime_regime_metrics,
            "runtime_drift_metrics": runtime_drift_metrics,
            "semantic_shadow_enabled": config.semantic_shadow_enabled,
            "semantic_shadow_claims": sum(
                1 for row in scanned if str(row.get("semantic_claim_id", "")).strip()
            ),
            "semantic_shadow_claim_provider_counts": {
                provider: sum(
                    1 for row in scanned if str(row.get("semantic_claim_provider", "")).strip() == provider
                )
                for provider in sorted(
                    {str(row.get("semantic_claim_provider", "")).strip() for row in scanned if str(row.get("semantic_claim_provider", "")).strip()}
                )
            },
            "semantic_shadow_ambiguity_provider_counts": {
                provider: sum(
                    1 for row in scanned if str(row.get("semantic_ambiguity_provider", "")).strip() == provider
                )
                for provider in sorted(
                    {str(row.get("semantic_ambiguity_provider", "")).strip() for row in scanned if str(row.get("semantic_ambiguity_provider", "")).strip()}
                )
            },
            "semantic_shadow_ambiguity_level_counts": {
                level: sum(
                    1 for row in scanned if str(row.get("semantic_ambiguity_level", "")).strip() == level
                )
                for level in sorted(
                    {str(row.get("semantic_ambiguity_level", "")).strip() for row in scanned if str(row.get("semantic_ambiguity_level", "")).strip()}
                )
            },
            "semantic_shadow_ambiguity_blocked": sum(
                1 for row in scanned if bool(row.get("semantic_ambiguity_blocked", False))
            ),
            "claim_graph_clustered_hypotheses": sum(
                1 for row in scanned if int(_safe_float(row.get("claim_graph_peer_count", 0.0), 0.0)) > 0
            ),
            "claim_graph_relation_type_counts": {
                relation_type: sum(
                    1
                    for row in scanned
                    if relation_type in {
                        str(token).strip()
                        for token in row.get("claim_graph_relation_types", [])
                        if str(token).strip()
                    }
                )
                for relation_type in sorted(
                    {
                        str(token).strip()
                        for row in scanned
                        for token in row.get("claim_graph_relation_types", [])
                        if str(token).strip()
                    }
                )
            },
            "structural_monitor_rows": sum(
                1 for row in scanned if bool(row.get("monitor_only", False)) and str(row.get("claim_relation_type", "")).strip()
            ),
            "structural_relation_type_counts": {
                relation_type: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("claim_relation_type", "")).strip() == relation_type
                )
                for relation_type in sorted(
                    {
                        str(row.get("claim_relation_type", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("claim_relation_type", "")).strip()
                    }
                )
            },
            "structural_dislocation_case_counts": {
                case: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("structural_dislocation_case", "")).strip() == case
                )
                for case in sorted(
                    {
                        str(row.get("structural_dislocation_case", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("structural_dislocation_case", "")).strip()
                    }
                )
            },
            "structural_opportunity_candidates": sum(
                1
                for row in scanned
                if bool(row.get("monitor_only", False))
                and _safe_float(row.get("structural_opportunity_score", 0.0), 0.0) > 0.0
            ),
            "structural_opportunity_family_counts": {
                family: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("family", "")).strip() == family
                    and _safe_float(row.get("structural_opportunity_score", 0.0), 0.0) > 0.0
                )
                for family in sorted(
                    {
                        str(row.get("family", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False))
                        and _safe_float(row.get("structural_opportunity_score", 0.0), 0.0) > 0.0
                        and str(row.get("family", "")).strip()
                    }
                )
            },
            "structural_trade_template_counts": {
                template: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("structural_trade_template", "")).strip() == template
                )
                for template in sorted(
                    {
                        str(row.get("structural_trade_template", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("structural_trade_template", "")).strip()
                    }
                )
            },
            "structural_pair_candidates": sum(
                1 for row in scanned if bool(row.get("monitor_only", False)) and str(row.get("structural_pair_id", "")).strip()
            ),
            "structural_pair_viability_counts": {
                status: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("structural_pair_viability_status", "")).strip() == status
                )
                for status in sorted(
                    {
                        str(row.get("structural_pair_viability_status", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("structural_pair_viability_status", "")).strip()
                    }
                )
            },
            "structural_pair_partial_fill_status_counts": {
                status: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("structural_pair_partial_fill_status", "")).strip() == status
                )
                for status in sorted(
                    {
                        str(row.get("structural_pair_partial_fill_status", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("structural_pair_partial_fill_status", "")).strip()
                    }
                )
            },
            "structural_pair_composition_mode_counts": {
                mode: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("structural_pair_composition_mode", "")).strip() == mode
                )
                for mode in sorted(
                    {
                        str(row.get("structural_pair_composition_mode", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("structural_pair_composition_mode", "")).strip()
                    }
                )
            },
            "structural_pair_selection_reason_counts": {
                reason: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("structural_pair_selection_reason", "")).strip() == reason
                )
                for reason in sorted(
                    {
                        str(row.get("structural_pair_selection_reason", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("structural_pair_selection_reason", "")).strip()
                    }
                )
            },
            "structural_pair_comparison_mode_counts": {
                mode: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("structural_pair_comparison_mode", "")).strip() == mode
                )
                for mode in sorted(
                    {
                        str(row.get("structural_pair_comparison_mode", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("structural_pair_comparison_mode", "")).strip()
                    }
                )
            },
            "structural_pair_stress_driver_reason_counts": {
                reason: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and reason in {
                        str(token).strip()
                        for token in row.get("structural_pair_stress_driver_reasons", [])
                        if str(token).strip()
                    }
                )
                for reason in sorted(
                    {
                        str(token).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False))
                        for token in row.get("structural_pair_stress_driver_reasons", [])
                        if str(token).strip()
                    }
                )
            },
            "structural_pair_comparison_reason_counts": {
                reason: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and reason in {
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reasons", [])
                        if str(token).strip()
                    }
                )
                for reason in sorted(
                    {
                        str(token).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False))
                        for token in row.get("structural_pair_comparison_reasons", [])
                        if str(token).strip()
                    }
                )
            },
            "structural_pair_comparison_degraded_market_counts": {
                market_id: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and market_id in {
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_degraded_market_ids", [])
                        if str(token).strip()
                    }
                )
                for market_id in sorted(
                    {
                        str(token).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False))
                        for token in row.get("structural_pair_comparison_degraded_market_ids", [])
                        if str(token).strip()
                    }
                )
            },
            "structural_pair_comparison_reference_stress_driver_reason_counts": {
                reason: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and reason in {
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reference_stress_driver_reasons", [])
                        if str(token).strip()
                    }
                )
                for reason in sorted(
                    {
                        str(token).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False))
                        for token in row.get("structural_pair_comparison_reference_stress_driver_reasons", [])
                        if str(token).strip()
                    }
                )
            },
            "structural_opportunity_max_score": max(
                [_safe_float(row.get("structural_opportunity_score", 0.0), 0.0) for row in scanned if bool(row.get("monitor_only", False))],
                default=0.0,
            ),
            "structural_opportunity_top_candidates": [
                {
                    "row_id": str(row.get("id", "")),
                    "market_id": str(row.get("market_id", "")),
                    "family": str(row.get("family", "")),
                    "score": _safe_float(row.get("structural_opportunity_score", 0.0), 0.0),
                    "gap_bps": _safe_float(row.get("structural_gap_bps", 0.0), 0.0),
                    "rank": int(_safe_float(row.get("structural_opportunity_rank", 0.0), 0.0)),
                    "case": str(row.get("structural_dislocation_case", "")),
                    "peer_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_gap_peer_market_ids", [])
                        if str(token).strip()
                    ],
                    "template": str(row.get("structural_trade_template", "")),
                    "anchor_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_anchor_market_ids", [])
                        if str(token).strip()
                    ],
                    "net_edge_bps": _safe_float(row.get("structural_net_edge_bps", 0.0), 0.0),
                    "pair_id": str(row.get("structural_pair_id", "")),
                    "leg_plan": [
                        {
                            "market_id": str(leg.get("market_id", "")).strip(),
                            "action": str(leg.get("action", "")).strip(),
                            "role": str(leg.get("role", "")).strip(),
                        }
                        for leg in row.get("structural_leg_plan", [])
                        if isinstance(leg, dict)
                    ],
                    "pair_notional_hint": _safe_float(row.get("structural_pair_notional_hint", 0.0), 0.0),
                    "pair_cost_floor_bps": _safe_float(row.get("structural_pair_cost_floor_bps", 0.0), 0.0),
                    "pair_displayed_edge_bps": _safe_float(row.get("structural_pair_displayed_edge_bps", 0.0), 0.0),
                    "pair_effective_spread_bps": _safe_float(row.get("structural_pair_effective_spread_bps", 0.0), 0.0),
                    "pair_slippage_reserve_bps": _safe_float(row.get("structural_pair_slippage_reserve_bps", 0.0), 0.0),
                    "pair_fee_floor_bps": _safe_float(row.get("structural_pair_fee_floor_bps", 0.0), 0.0),
                    "pair_target_notional": _safe_float(row.get("structural_pair_target_notional", 0.0), 0.0),
                    "pair_executable_notional": _safe_float(row.get("structural_pair_executable_notional", 0.0), 0.0),
                    "pair_unfilled_notional": _safe_float(row.get("structural_pair_unfilled_notional", 0.0), 0.0),
                    "pair_fill_ratio": _safe_float(row.get("structural_pair_fill_ratio", 0.0), 0.0),
                    "pair_partial_fill_status": str(row.get("structural_pair_partial_fill_status", "")),
                    "pair_recommended_notional": _safe_float(row.get("structural_pair_recommended_notional", 0.0), 0.0),
                    "pair_composition_mode": str(row.get("structural_pair_composition_mode", "")),
                    "pair_composition_leg_count": int(_safe_float(row.get("structural_pair_composition_leg_count", 0.0), 0.0)),
                    "pair_composition_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_composition_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_search_leg_count": int(_safe_float(row.get("structural_pair_search_leg_count", 0.0), 0.0)),
                    "pair_search_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_search_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_excluded_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_excluded_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_selection_reason": str(row.get("structural_pair_selection_reason", "")),
                    "pair_admissible_combination_count": int(
                        _safe_float(row.get("structural_pair_admissible_combination_count", 0.0), 0.0)
                    ),
                    "pair_comparison_mode": str(row.get("structural_pair_comparison_mode", "")),
                    "pair_comparison_reference_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reference_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_comparison_reference_leg_count": int(
                        _safe_float(row.get("structural_pair_comparison_reference_leg_count", 0.0), 0.0)
                    ),
                    "pair_comparison_reference_partial_fill_status": str(
                        row.get("structural_pair_comparison_reference_partial_fill_status", "")
                    ),
                    "pair_comparison_reference_viability_status": str(
                        row.get("structural_pair_comparison_reference_viability_status", "")
                    ),
                    "pair_comparison_reference_score": _safe_float(
                        row.get("structural_pair_comparison_reference_score", 0.0), 0.0
                    ),
                    "pair_comparison_reference_recommended_notional": _safe_float(
                        row.get("structural_pair_comparison_reference_recommended_notional", 0.0), 0.0
                    ),
                    "pair_comparison_reference_recommended_edge_bps": _safe_float(
                        row.get("structural_pair_comparison_reference_recommended_edge_bps", 0.0), 0.0
                    ),
                    "pair_comparison_score_delta": _safe_float(row.get("structural_pair_comparison_score_delta", 0.0), 0.0),
                    "pair_comparison_recommended_notional_delta": _safe_float(
                        row.get("structural_pair_comparison_recommended_notional_delta", 0.0), 0.0
                    ),
                    "pair_comparison_recommended_edge_bps_delta": _safe_float(
                        row.get("structural_pair_comparison_recommended_edge_bps_delta", 0.0), 0.0
                    ),
                    "pair_comparison_degraded_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_degraded_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_comparison_reasons": [
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reasons", [])
                        if str(token).strip()
                    ],
                    "pair_comparison_reference_stress_leg_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reference_stress_leg_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_comparison_reference_stress_driver_reasons": [
                        str(token).strip()
                        for token in row.get("structural_pair_comparison_reference_stress_driver_reasons", [])
                        if str(token).strip()
                    ],
                    "pair_depth_asymmetry_ratio": _safe_float(row.get("structural_pair_depth_asymmetry_ratio", 0.0), 0.0),
                    "pair_resize_driver": str(row.get("structural_pair_resize_driver", "")),
                    "pair_resize_driver_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_resize_driver_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_stress_leg_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_stress_leg_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_stress_driver_reasons": [
                        str(token).strip()
                        for token in row.get("structural_pair_stress_driver_reasons", [])
                        if str(token).strip()
                    ],
                    "pair_capacity_bottleneck_market_ids": [
                        str(token).strip()
                        for token in row.get("structural_pair_capacity_bottleneck_market_ids", [])
                        if str(token).strip()
                    ],
                    "pair_depth_capacity_notional": _safe_float(row.get("structural_pair_depth_capacity_notional", 0.0), 0.0),
                    "pair_depth_utilization": _safe_float(row.get("structural_pair_depth_utilization", 0.0), 0.0),
                    "pair_executable_edge_bps": _safe_float(row.get("structural_pair_executable_edge_bps", 0.0), 0.0),
                    "pair_recommended_edge_bps": _safe_float(row.get("structural_pair_recommended_edge_bps", 0.0), 0.0),
                    "pair_viability_status": str(row.get("structural_pair_viability_status", "")),
                    "pair_viability_reasons": [
                        str(token).strip()
                        for token in row.get("structural_pair_viability_reasons", [])
                        if str(token).strip()
                    ],
                    "simulated_edge_bps": _safe_float(row.get("structural_pair_simulated_edge_bps", 0.0), 0.0),
                    "fill_confidence": _safe_float(row.get("structural_pair_fill_confidence", 0.0), 0.0),
                    "leg_fill_assumptions": [
                        {
                            "market_id": str(leg.get("market_id", "")).strip(),
                            "action": str(leg.get("action", "")).strip(),
                            "reference_price": _safe_float(leg.get("reference_price", 0.0), 0.0),
                            "assumed_fill_price": _safe_float(leg.get("assumed_fill_price", 0.0), 0.0),
                            "half_spread_bps": _safe_float(leg.get("half_spread_bps", 0.0), 0.0),
                            "effective_spread_bps": _safe_float(leg.get("effective_spread_bps", 0.0), 0.0),
                            "target_notional": _safe_float(leg.get("target_notional", 0.0), 0.0),
                            "available_depth_notional": _safe_float(leg.get("available_depth_notional", 0.0), 0.0),
                            "depth_utilization": _safe_float(leg.get("depth_utilization", 0.0), 0.0),
                            "depth_penalty_bps": _safe_float(leg.get("depth_penalty_bps", 0.0), 0.0),
                            "filled_notional": _safe_float(leg.get("filled_notional", 0.0), 0.0),
                            "unfilled_notional": _safe_float(leg.get("unfilled_notional", 0.0), 0.0),
                            "levels_consumed": int(_safe_float(leg.get("levels_consumed", 0.0), 0.0)),
                            "slippage_bps": _safe_float(leg.get("slippage_bps", 0.0), 0.0),
                        }
                        for leg in row.get("structural_leg_fill_assumptions", [])
                        if isinstance(leg, dict)
                    ],
                }
                for row in sorted(
                    [
                        row
                        for row in scanned
                        if bool(row.get("monitor_only", False))
                        and _safe_float(row.get("structural_opportunity_score", 0.0), 0.0) > 0.0
                    ],
                    key=lambda row: (
                        int(_safe_float(row.get("structural_opportunity_rank", 0.0), 0.0)) or 999999,
                        -_safe_float(row.get("structural_opportunity_score", 0.0), 0.0),
                        str(row.get("id", "")),
                    ),
                )[:5]
            ],
            "semantic_risk_monitor_rows": sum(
                1 for row in scanned if bool(row.get("monitor_only", False)) and str(row.get("semantic_risk_type", "")).strip()
            ),
            "semantic_risk_type_counts": {
                risk_type: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("semantic_risk_type", "")).strip() == risk_type
                )
                for risk_type in sorted(
                    {
                        str(row.get("semantic_risk_type", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("semantic_risk_type", "")).strip()
                    }
                )
            },
            "semantic_risk_level_counts": {
                risk_level: sum(
                    1
                    for row in scanned
                    if bool(row.get("monitor_only", False))
                    and str(row.get("semantic_risk_level", "")).strip() == risk_level
                )
                for risk_level in sorted(
                    {
                        str(row.get("semantic_risk_level", "")).strip()
                        for row in scanned
                        if bool(row.get("monitor_only", False)) and str(row.get("semantic_risk_level", "")).strip()
                    }
                )
            },
            "calibration_report": asdict(record.calibration_report) if record.calibration_report is not None else None,
            "forecast_dataset_rows": len(historical_forecast_samples),
            "forecast_dataset_phase": "pre_cycle_runtime_evidence",
            "forecast_dataset_after_cycle_rows": len(post_cycle_forecast_samples),
            "forecast_dataset_after_cycle_phase": "post_cycle_diagnostics_not_for_runtime_policy",
            "forecast_dataset_family_counts": {
                family: sum(1 for sample in historical_forecast_samples if sample.feature_vector.family == family)
                for family in sorted({sample.feature_vector.family for sample in historical_forecast_samples})
            },
            "forecast_dataset_after_cycle_family_counts": {
                family: sum(1 for sample in post_cycle_forecast_samples if sample.feature_vector.family == family)
                for family in sorted({sample.feature_vector.family for sample in post_cycle_forecast_samples})
            },
            "forecast_dataset_horizon_counts": {
                str(horizon): sum(1 for sample in historical_forecast_samples if sample.horizon == horizon)
                for horizon in sorted({sample.horizon for sample in historical_forecast_samples})
            },
            "forecast_dataset_after_cycle_horizon_counts": {
                str(horizon): sum(1 for sample in post_cycle_forecast_samples if sample.horizon == horizon)
                for horizon in sorted({sample.horizon for sample in post_cycle_forecast_samples})
            },
            "forecast_dataset_label_source_counts": {
                source: sum(1 for sample in historical_forecast_samples if sample.label_source == source)
                for source in sorted({sample.label_source for sample in historical_forecast_samples})
            },
            "forecast_dataset_after_cycle_label_source_counts": {
                source: sum(1 for sample in post_cycle_forecast_samples if sample.label_source == source)
                for source in sorted({sample.label_source for sample in post_cycle_forecast_samples})
            },
            "forecast_dataset_input_summary": asdict(forecast_training_input_summary),
            "forecast_dataset_after_cycle_input_summary": asdict(post_cycle_forecast_training_input_summary),
            "forecast_coverage_family_horizon_counts": {
                family: dict(counts)
                for family, counts in forecast_coverage_summary.family_horizon_counts.items()
            },
            "forecast_coverage_market_counts": dict(forecast_coverage_summary.market_counts),
            "forecast_coverage_sparse_slices": [
                {"family": slice_.family, "horizon": str(slice_.horizon), "rows": slice_.rows}
                for slice_ in forecast_coverage_summary.sparse_family_horizon_slices
            ],
            "forecast_coverage_warning_codes": list(forecast_coverage_summary.warning_codes),
            "forecast_coverage_dominant_family": forecast_coverage_summary.dominant_family,
            "forecast_coverage_dominant_family_share": round(forecast_coverage_summary.dominant_family_share, 6),
            "forecast_coverage_dominant_market": forecast_coverage_summary.dominant_market,
            "forecast_coverage_dominant_market_share": round(forecast_coverage_summary.dominant_market_share, 6),
            "forecast_scorecards": [
                {
                    "family": scorecard.family,
                    "horizon": str(scorecard.horizon),
                    "rows": scorecard.rows,
                    "accepted": scorecard.evaluation.accepted,
                    "market_counts": dict(scorecard.market_counts),
                    "dominant_market": scorecard.dominant_market,
                    "dominant_market_share": round(scorecard.dominant_market_share, 6),
                    "dominance_warning": scorecard.dominance_warning,
                    "recency": {
                        "recent_rows": scorecard.recency.recent_rows,
                        "legacy_rows": scorecard.recency.legacy_rows,
                        "recent_row_share": round(scorecard.recency.recent_row_share, 6),
                        "sufficient_recent_rows": scorecard.recency.sufficient_recent_rows,
                        "staleness_warning": scorecard.recency.staleness_warning,
                    },
                    "evidence": {
                        "label_source_counts": dict(scorecard.evidence.label_source_counts),
                        "primary_label_source": scorecard.evidence.primary_label_source,
                        "primary_label_source_share": round(scorecard.evidence.primary_label_source_share, 6),
                        "future_journal_rows": scorecard.evidence.future_journal_rows,
                        "future_journal_share": round(scorecard.evidence.future_journal_share, 6),
                        "sufficient_future_journal_support": scorecard.evidence.sufficient_future_journal_support,
                        "evidence_warning": scorecard.evidence.evidence_warning,
                    },
                    "market_rollups": [
                        {
                            "market_id": rollup.market_id,
                            "rows": rollup.rows,
                            "row_share": round(rollup.row_share, 6),
                        }
                        for rollup in scorecard.market_rollups
                    ],
                    "skipped_market_slices": [
                        {
                            "market_id": skipped.market_id,
                            "rows": skipped.rows,
                            "reason": skipped.reason,
                        }
                        for skipped in scorecard.skipped_market_slices
                    ],
                    "forecast_calibration": (
                        asdict(scorecard.forecast_calibration)
                        if scorecard.forecast_calibration is not None
                        else None
                    ),
                    "forecast_oos_calibration_evidence": (
                        asdict(scorecard.forecast_oos_calibration_evidence)
                        if scorecard.forecast_oos_calibration_evidence is not None
                        else None
                    ),
                    "mean_baseline_brier": scorecard.evaluation.mean_baseline_brier,
                    "mean_hybrid_brier": scorecard.evaluation.mean_hybrid_brier,
                    "mean_baseline_log_loss": scorecard.evaluation.mean_baseline_log_loss,
                    "mean_hybrid_log_loss": scorecard.evaluation.mean_hybrid_log_loss,
                    "mean_baseline_net_pnl_bps": scorecard.evaluation.mean_baseline_net_pnl_bps,
                    "mean_hybrid_net_pnl_bps": scorecard.evaluation.mean_hybrid_net_pnl_bps,
                    "rejection_reasons": list(scorecard.evaluation.rejection_reasons),
                }
                for scorecard in forecast_scorecard_summary.scorecards
            ],
            "forecast_scorecard_accepted_segments": list(forecast_scorecard_summary.accepted_segment_keys),
            "forecast_scorecard_rejected_segments": list(forecast_scorecard_summary.rejected_segment_keys),
            "forecast_scorecard_rejection_reason_counts": dict(forecast_scorecard_summary.rejection_reason_counts),
            "forecast_scorecard_rejection_reasons_by_segment": {
                segment: list(reasons)
                for segment, reasons in forecast_scorecard_summary.rejection_reasons_by_segment.items()
            },
            "forecast_scorecard_dominance_warning_segments": list(forecast_scorecard_summary.dominance_warning_segments),
            "forecast_scorecard_market_rollup_segments": list(forecast_scorecard_summary.market_rollup_segments),
            "forecast_scorecard_recent_support_segments": list(forecast_scorecard_summary.recent_support_segments),
            "forecast_scorecard_stale_segments": list(forecast_scorecard_summary.stale_segments),
            "forecast_scorecard_future_journal_support_segments": list(forecast_scorecard_summary.future_journal_support_segments),
            "forecast_scorecard_evidence_warning_segments": list(forecast_scorecard_summary.evidence_warning_segments),
            "forecast_scorecard_calibration_report": (
                asdict(forecast_scorecard_summary.forecast_calibration_report)
                if forecast_scorecard_summary.forecast_calibration_report is not None
                else None
            ),
            "forecast_oos_calibration_report": (
                asdict(forecast_scorecard_summary.forecast_oos_calibration_report)
                if forecast_scorecard_summary.forecast_oos_calibration_report is not None
                else None
            ),
            "forecast_scorecard_alpha_positive_segments": list(forecast_scorecard_summary.forecast_alpha_positive_segments),
            "forecast_scorecard_harmful_segments": list(forecast_scorecard_summary.forecast_harmful_segments),
            "forecast_scorecard_insufficient_recent_segments": list(
                forecast_scorecard_summary.forecast_insufficient_recent_segments
            ),
            "forecast_scorecard_family_consistency": [
                {
                    "family": row.family,
                    "horizons_present": [str(horizon) for horizon in row.horizons_present],
                    "accepted_horizons": [str(horizon) for horizon in row.accepted_horizons],
                    "rejected_horizons": [str(horizon) for horizon in row.rejected_horizons],
                    "accepted_horizon_share": round(row.accepted_horizon_share, 6),
                    "robust_across_horizons": row.robust_across_horizons,
                    "consistency_warning": row.consistency_warning,
                    "inconsistent_adjacent_pairs": list(row.inconsistent_adjacent_pairs),
                }
                for row in forecast_scorecard_summary.family_consistency
            ],
            "forecast_scorecard_family_leaderboard": [
                {
                    "family": row.family,
                    "leaderboard_tier": row.leaderboard_tier,
                    "robust_across_horizons": row.robust_across_horizons,
                    "accepted_horizon_share": round(row.accepted_horizon_share, 6),
                    "recent_support_horizon_share": round(row.recent_support_horizon_share, 6),
                    "future_journal_support_horizon_share": round(row.future_journal_support_horizon_share, 6),
                    "warning_signal_count": row.warning_signal_count,
                    "warning_reasons": list(row.warning_reasons),
                    "mean_brier_improvement": round(row.mean_brier_improvement, 6),
                    "mean_hybrid_net_pnl_bps": round(row.mean_hybrid_net_pnl_bps, 6),
                }
                for row in forecast_scorecard_summary.family_leaderboard
            ],
            "forecast_scorecard_family_trends": [
                {
                    "family": row.family,
                    "full_history_horizon_count": row.full_history_horizon_count,
                    "recent_history_horizon_count": row.recent_history_horizon_count,
                    "full_history_tier": row.full_history_tier,
                    "recent_history_tier": row.recent_history_tier,
                    "full_history_robust_across_horizons": row.full_history_robust_across_horizons,
                    "recent_history_robust_across_horizons": row.recent_history_robust_across_horizons,
                    "full_history_accepted_horizon_share": round(row.full_history_accepted_horizon_share, 6),
                    "recent_history_accepted_horizon_share": (
                        round(row.recent_history_accepted_horizon_share, 6)
                        if row.recent_history_accepted_horizon_share is not None
                        else None
                    ),
                    "accepted_horizon_share_delta": (
                        round(row.accepted_horizon_share_delta, 6)
                        if row.accepted_horizon_share_delta is not None
                        else None
                    ),
                    "full_history_warning_signal_count": row.full_history_warning_signal_count,
                    "recent_history_warning_signal_count": row.recent_history_warning_signal_count,
                    "warning_signal_count_delta": row.warning_signal_count_delta,
                    "full_history_mean_brier_improvement": round(row.full_history_mean_brier_improvement, 6),
                    "recent_history_mean_brier_improvement": (
                        round(row.recent_history_mean_brier_improvement, 6)
                        if row.recent_history_mean_brier_improvement is not None
                        else None
                    ),
                    "mean_brier_improvement_delta": (
                        round(row.mean_brier_improvement_delta, 6)
                        if row.mean_brier_improvement_delta is not None
                        else None
                    ),
                    "full_history_mean_hybrid_net_pnl_bps": round(row.full_history_mean_hybrid_net_pnl_bps, 6),
                    "recent_history_mean_hybrid_net_pnl_bps": (
                        round(row.recent_history_mean_hybrid_net_pnl_bps, 6)
                        if row.recent_history_mean_hybrid_net_pnl_bps is not None
                        else None
                    ),
                    "mean_hybrid_net_pnl_bps_delta": (
                        round(row.mean_hybrid_net_pnl_bps_delta, 6)
                        if row.mean_hybrid_net_pnl_bps_delta is not None
                        else None
                    ),
                    "trend_label": row.trend_label,
                }
                for row in forecast_scorecard_summary.family_trends
            ],
            "forecast_scorecard_family_concentration_drift": [
                {
                    "family": row.family,
                    "full_history_horizon_count": row.full_history_horizon_count,
                    "recent_history_horizon_count": row.recent_history_horizon_count,
                    "full_history_market_ids": list(row.full_history_market_ids),
                    "recent_history_market_ids": list(row.recent_history_market_ids),
                    "full_history_supported_market_count": row.full_history_supported_market_count,
                    "recent_history_supported_market_count": row.recent_history_supported_market_count,
                    "supported_market_count_delta": row.supported_market_count_delta,
                    "full_history_mean_dominant_market_share": round(row.full_history_mean_dominant_market_share, 6),
                    "recent_history_mean_dominant_market_share": (
                        round(row.recent_history_mean_dominant_market_share, 6)
                        if row.recent_history_mean_dominant_market_share is not None
                        else None
                    ),
                    "dominant_market_share_delta": (
                        round(row.dominant_market_share_delta, 6)
                        if row.dominant_market_share_delta is not None
                        else None
                    ),
                    "full_history_dominance_warning_share": round(row.full_history_dominance_warning_share, 6),
                    "recent_history_dominance_warning_share": (
                        round(row.recent_history_dominance_warning_share, 6)
                        if row.recent_history_dominance_warning_share is not None
                        else None
                    ),
                    "dominance_warning_share_delta": (
                        round(row.dominance_warning_share_delta, 6)
                        if row.dominance_warning_share_delta is not None
                        else None
                    ),
                    "concentration_trend_label": row.concentration_trend_label,
                }
                for row in forecast_scorecard_summary.family_concentration_drift
            ],
            "forecast_scorecard_family_dominant_market_churn": [
                {
                    "family": row.family,
                    "full_history_horizon_count": row.full_history_horizon_count,
                    "recent_history_horizon_count": row.recent_history_horizon_count,
                    "full_history_dominant_market_ids": list(row.full_history_dominant_market_ids),
                    "recent_history_dominant_market_ids": list(row.recent_history_dominant_market_ids),
                    "full_history_primary_dominant_market": row.full_history_primary_dominant_market,
                    "recent_history_primary_dominant_market": row.recent_history_primary_dominant_market,
                    "stable_core_market_ids": list(row.stable_core_market_ids),
                    "dominant_market_overlap_count": row.dominant_market_overlap_count,
                    "dominant_market_turnover_count": row.dominant_market_turnover_count,
                    "dominant_market_overlap_share": (
                        round(row.dominant_market_overlap_share, 6)
                        if row.dominant_market_overlap_share is not None
                        else None
                    ),
                    "primary_dominant_market_changed": row.primary_dominant_market_changed,
                    "dominant_market_churn_label": row.dominant_market_churn_label,
                }
                for row in forecast_scorecard_summary.family_dominant_market_churn
            ],
            "forecast_scorecard_family_support_core_overlap": [
                {
                    "family": row.family,
                    "full_history_horizon_count": row.full_history_horizon_count,
                    "recent_history_horizon_count": row.recent_history_horizon_count,
                    "full_history_support_market_ids": list(row.full_history_support_market_ids),
                    "recent_history_support_market_ids": list(row.recent_history_support_market_ids),
                    "stable_support_core_market_ids": list(row.stable_support_core_market_ids),
                    "support_market_overlap_count": row.support_market_overlap_count,
                    "support_market_turnover_count": row.support_market_turnover_count,
                    "support_market_overlap_share": (
                        round(row.support_market_overlap_share, 6)
                        if row.support_market_overlap_share is not None
                        else None
                    ),
                    "dominant_market_changed_with_stable_support_core": row.dominant_market_changed_with_stable_support_core,
                    "support_core_overlap_label": row.support_core_overlap_label,
                }
                for row in forecast_scorecard_summary.family_support_core_overlap
            ],
            "forecast_scorecard_family_support_basket_stability": [
                {
                    "family": row.family,
                    "full_history_horizon_count": row.full_history_horizon_count,
                    "recent_history_horizon_count": row.recent_history_horizon_count,
                    "full_history_support_market_ids": list(row.full_history_support_market_ids),
                    "recent_history_support_market_ids": list(row.recent_history_support_market_ids),
                    "stable_support_core_market_ids": list(row.stable_support_core_market_ids),
                    "full_history_mean_dominant_market_share": round(row.full_history_mean_dominant_market_share, 6),
                    "recent_history_mean_dominant_market_share": (
                        round(row.recent_history_mean_dominant_market_share, 6)
                        if row.recent_history_mean_dominant_market_share is not None
                        else None
                    ),
                    "dominant_market_share_delta": (
                        round(row.dominant_market_share_delta, 6)
                        if row.dominant_market_share_delta is not None
                        else None
                    ),
                    "full_history_dominance_warning_share": round(row.full_history_dominance_warning_share, 6),
                    "recent_history_dominance_warning_share": (
                        round(row.recent_history_dominance_warning_share, 6)
                        if row.recent_history_dominance_warning_share is not None
                        else None
                    ),
                    "dominance_warning_share_delta": (
                        round(row.dominance_warning_share_delta, 6)
                        if row.dominance_warning_share_delta is not None
                        else None
                    ),
                    "dominant_market_changed_with_stable_support_core": row.dominant_market_changed_with_stable_support_core,
                    "support_basket_stability_label": row.support_basket_stability_label,
                }
                for row in forecast_scorecard_summary.family_support_basket_stability
            ],
            "forecast_scorecard_family_support_basket_balance_leaderboard": [
                {
                    "family": row.family,
                    "support_basket_stability_label": row.support_basket_stability_label,
                    "stable_support_core_size": row.stable_support_core_size,
                    "dominant_market_changed_with_stable_support_core": row.dominant_market_changed_with_stable_support_core,
                    "dominant_market_share_delta": (
                        round(row.dominant_market_share_delta, 6)
                        if row.dominant_market_share_delta is not None
                        else None
                    ),
                    "dominance_warning_share_delta": (
                        round(row.dominance_warning_share_delta, 6)
                        if row.dominance_warning_share_delta is not None
                        else None
                    ),
                    "balance_instability_score": (
                        round(row.balance_instability_score, 6)
                        if row.balance_instability_score is not None
                        else None
                    ),
                    "balance_leaderboard_tier": row.balance_leaderboard_tier,
                    "balance_leaderboard_rank": row.balance_leaderboard_rank,
                }
                for row in forecast_scorecard_summary.family_support_basket_balance_leaderboard
            ],
            "forecast_scorecard_family_support_basket_balance_contributors": [
                {
                    "family": row.family,
                    "support_basket_stability_label": row.support_basket_stability_label,
                    "balance_leaderboard_tier": row.balance_leaderboard_tier,
                    "balance_leaderboard_rank": row.balance_leaderboard_rank,
                    "balance_instability_score": (
                        round(row.balance_instability_score, 6)
                        if row.balance_instability_score is not None
                        else None
                    ),
                    "support_rotation_instability_component": (
                        round(row.support_rotation_instability_component, 6)
                        if row.support_rotation_instability_component is not None
                        else None
                    ),
                    "dominant_share_instability_component": (
                        round(row.dominant_share_instability_component, 6)
                        if row.dominant_share_instability_component is not None
                        else None
                    ),
                    "dominance_warning_instability_component": (
                        round(row.dominance_warning_instability_component, 6)
                        if row.dominance_warning_instability_component is not None
                        else None
                    ),
                    "dominant_market_switch_instability_component": (
                        round(row.dominant_market_switch_instability_component, 6)
                        if row.dominant_market_switch_instability_component is not None
                        else None
                    ),
                    "balance_contributor_label": row.balance_contributor_label,
                }
                for row in forecast_scorecard_summary.family_support_basket_balance_contributors
            ],
            "forecast_scorecard_family_support_basket_driver_concentration": [
                {
                    "family": row.family,
                    "balance_contributor_label": row.balance_contributor_label,
                    "balance_leaderboard_tier": row.balance_leaderboard_tier,
                    "balance_leaderboard_rank": row.balance_leaderboard_rank,
                    "balance_instability_score": (
                        round(row.balance_instability_score, 6)
                        if row.balance_instability_score is not None
                        else None
                    ),
                    "active_instability_driver_count": row.active_instability_driver_count,
                    "primary_instability_driver": row.primary_instability_driver,
                    "primary_instability_driver_score": (
                        round(row.primary_instability_driver_score, 6)
                        if row.primary_instability_driver_score is not None
                        else None
                    ),
                    "primary_instability_driver_share": (
                        round(row.primary_instability_driver_share, 6)
                        if row.primary_instability_driver_share is not None
                        else None
                    ),
                    "secondary_instability_driver": row.secondary_instability_driver,
                    "secondary_instability_driver_score": (
                        round(row.secondary_instability_driver_score, 6)
                        if row.secondary_instability_driver_score is not None
                        else None
                    ),
                    "driver_concentration_gap": (
                        round(row.driver_concentration_gap, 6)
                        if row.driver_concentration_gap is not None
                        else None
                    ),
                    "driver_concentration_label": row.driver_concentration_label,
                }
                for row in forecast_scorecard_summary.family_support_basket_driver_concentration
            ],
            "forecast_scorecard_family_support_basket_driver_persistence": [
                {
                    "family": row.family,
                    "balance_contributor_label": row.balance_contributor_label,
                    "driver_concentration_label": row.driver_concentration_label,
                    "balance_leaderboard_tier": row.balance_leaderboard_tier,
                    "balance_leaderboard_rank": row.balance_leaderboard_rank,
                    "balance_instability_score": (
                        round(row.balance_instability_score, 6)
                        if row.balance_instability_score is not None
                        else None
                    ),
                    "active_instability_driver_count": row.active_instability_driver_count,
                    "primary_instability_driver": row.primary_instability_driver,
                    "primary_instability_driver_score": (
                        round(row.primary_instability_driver_score, 6)
                        if row.primary_instability_driver_score is not None
                        else None
                    ),
                    "primary_instability_driver_share": (
                        round(row.primary_instability_driver_share, 6)
                        if row.primary_instability_driver_share is not None
                        else None
                    ),
                    "secondary_instability_driver": row.secondary_instability_driver,
                    "secondary_instability_driver_score": (
                        round(row.secondary_instability_driver_score, 6)
                        if row.secondary_instability_driver_score is not None
                        else None
                    ),
                    "driver_concentration_gap": (
                        round(row.driver_concentration_gap, 6)
                        if row.driver_concentration_gap is not None
                        else None
                    ),
                    "driver_persistence_label": row.driver_persistence_label,
                }
                for row in forecast_scorecard_summary.family_support_basket_driver_persistence
            ],
            "forecast_scorecard_family_support_basket_driver_switch_severity": [
                {
                    "family": row.family,
                    "driver_persistence_label": row.driver_persistence_label,
                    "balance_contributor_label": row.balance_contributor_label,
                    "driver_concentration_label": row.driver_concentration_label,
                    "balance_leaderboard_tier": row.balance_leaderboard_tier,
                    "balance_leaderboard_rank": row.balance_leaderboard_rank,
                    "balance_instability_score": (
                        round(row.balance_instability_score, 6)
                        if row.balance_instability_score is not None
                        else None
                    ),
                    "active_instability_driver_count": row.active_instability_driver_count,
                    "primary_instability_driver": row.primary_instability_driver,
                    "primary_instability_driver_share": (
                        round(row.primary_instability_driver_share, 6)
                        if row.primary_instability_driver_share is not None
                        else None
                    ),
                    "secondary_instability_driver": row.secondary_instability_driver,
                    "driver_concentration_gap": (
                        round(row.driver_concentration_gap, 6)
                        if row.driver_concentration_gap is not None
                        else None
                    ),
                    "driver_switching_pressure": (
                        round(row.driver_switching_pressure, 6)
                        if row.driver_switching_pressure is not None
                        else None
                    ),
                    "switch_severity_score": (
                        round(row.switch_severity_score, 6)
                        if row.switch_severity_score is not None
                        else None
                    ),
                    "switch_severity_label": row.switch_severity_label,
                }
                for row in forecast_scorecard_summary.family_support_basket_driver_switch_severity
            ],
            "forecast_scorecard_family_support_basket_driver_handoff": [
                {
                    "family": row.family,
                    "switch_severity_label": row.switch_severity_label,
                    "driver_persistence_label": row.driver_persistence_label,
                    "balance_contributor_label": row.balance_contributor_label,
                    "driver_concentration_label": row.driver_concentration_label,
                    "balance_leaderboard_tier": row.balance_leaderboard_tier,
                    "balance_leaderboard_rank": row.balance_leaderboard_rank,
                    "active_instability_driver_count": row.active_instability_driver_count,
                    "primary_instability_driver": row.primary_instability_driver,
                    "primary_instability_driver_share": (
                        round(row.primary_instability_driver_share, 6)
                        if row.primary_instability_driver_share is not None
                        else None
                    ),
                    "secondary_instability_driver": row.secondary_instability_driver,
                    "secondary_instability_driver_share": (
                        round(row.secondary_instability_driver_share, 6)
                        if row.secondary_instability_driver_share is not None
                        else None
                    ),
                    "switch_severity_score": (
                        round(row.switch_severity_score, 6)
                        if row.switch_severity_score is not None
                        else None
                    ),
                    "top_two_instability_driver_share": (
                        round(row.top_two_instability_driver_share, 6)
                        if row.top_two_instability_driver_share is not None
                        else None
                    ),
                    "driver_handoff": row.driver_handoff,
                    "driver_handoff_label": row.driver_handoff_label,
                }
                for row in forecast_scorecard_summary.family_support_basket_driver_handoff
            ],
            "forecast_scorecard_family_support_basket_driver_handoff_pair_leaderboard": [
                {
                    "driver_handoff": row.driver_handoff,
                    "families": list(row.families),
                    "handoff_pair_rank": row.handoff_pair_rank,
                    "family_count": row.family_count,
                    "clear_handoff_family_count": row.clear_handoff_family_count,
                    "ambiguous_switch_family_count": row.ambiguous_switch_family_count,
                    "severe_switch_family_count": row.severe_switch_family_count,
                    "mild_switch_family_count": row.mild_switch_family_count,
                    "severe_switch_share": round(row.severe_switch_share, 6),
                    "mild_switch_share": round(row.mild_switch_share, 6),
                    "mean_switch_severity_score": round(row.mean_switch_severity_score, 6),
                    "mean_top_two_instability_driver_share": round(row.mean_top_two_instability_driver_share, 6),
                    "handoff_pair_label": row.handoff_pair_label,
                    "switch_severity_mix_label": row.switch_severity_mix_label,
                }
                for row in forecast_scorecard_summary.family_support_basket_driver_handoff_pair_leaderboard
            ],
            "forecast_scorecard_robust_families": list(forecast_scorecard_summary.robust_families),
            "forecast_scorecard_consistency_warning_families": list(forecast_scorecard_summary.consistency_warning_families),
            "forecast_scorecard_top_robust_families": list(forecast_scorecard_summary.top_robust_families),
            "forecast_scorecard_top_warning_prone_families": list(forecast_scorecard_summary.top_warning_prone_families),
            "forecast_scorecard_top_improving_families": list(forecast_scorecard_summary.top_improving_families),
            "forecast_scorecard_top_decaying_families": list(forecast_scorecard_summary.top_decaying_families),
            "forecast_scorecard_top_broadening_families": list(forecast_scorecard_summary.top_broadening_families),
            "forecast_scorecard_top_narrowing_families": list(forecast_scorecard_summary.top_narrowing_families),
            "forecast_scorecard_top_rotating_families": list(forecast_scorecard_summary.top_rotating_families),
            "forecast_scorecard_top_stable_core_families": list(forecast_scorecard_summary.top_stable_core_families),
            "forecast_scorecard_top_support_rotation_families": list(forecast_scorecard_summary.top_support_rotation_families),
            "forecast_scorecard_top_stable_support_core_families": list(forecast_scorecard_summary.top_stable_support_core_families),
            "forecast_scorecard_top_weight_rotation_families": list(forecast_scorecard_summary.top_weight_rotation_families),
            "forecast_scorecard_top_stable_balance_families": list(forecast_scorecard_summary.top_stable_balance_families),
            "forecast_scorecard_top_dominant_share_drift_families": list(forecast_scorecard_summary.top_dominant_share_drift_families),
            "forecast_scorecard_top_dominance_warning_drift_families": list(forecast_scorecard_summary.top_dominance_warning_drift_families),
            "forecast_scorecard_top_mixed_driver_families": list(forecast_scorecard_summary.top_mixed_driver_families),
            "forecast_scorecard_top_concentrated_driver_families": list(forecast_scorecard_summary.top_concentrated_driver_families),
            "forecast_scorecard_top_persistent_driver_families": list(forecast_scorecard_summary.top_persistent_driver_families),
            "forecast_scorecard_top_driver_switching_families": list(forecast_scorecard_summary.top_driver_switching_families),
            "forecast_scorecard_top_severe_switch_families": list(forecast_scorecard_summary.top_severe_switch_families),
            "forecast_scorecard_top_mild_switch_families": list(forecast_scorecard_summary.top_mild_switch_families),
            "forecast_scorecard_top_clear_handoff_families": list(forecast_scorecard_summary.top_clear_handoff_families),
            "forecast_scorecard_top_ambiguous_switch_families": list(forecast_scorecard_summary.top_ambiguous_switch_families),
            "forecast_scorecard_top_recurring_clear_handoff_pairs": list(forecast_scorecard_summary.top_recurring_clear_handoff_pairs),
            "forecast_scorecard_top_recurring_ambiguous_switch_pairs": list(forecast_scorecard_summary.top_recurring_ambiguous_switch_pairs),
            "forecast_scorecard_top_severe_recurring_handoff_pairs": list(forecast_scorecard_summary.top_severe_recurring_handoff_pairs),
            "forecast_scorecard_top_mild_recurring_handoff_pairs": list(forecast_scorecard_summary.top_mild_recurring_handoff_pairs),
            "forecast_scorecard_skipped_slices": [
                {
                    "family": skipped.family,
                    "horizon": str(skipped.horizon),
                    "rows": skipped.rows,
                    "reason": skipped.reason,
                }
                for skipped in forecast_scorecard_summary.skipped_slices
            ],
            "forecast_scorecard_skipped_market_slices": [
                {
                    "family": skipped.family,
                    "horizon": str(skipped.horizon),
                    "market_id": skipped.market_id,
                    "rows": skipped.rows,
                    "reason": skipped.reason,
                }
                for skipped in forecast_scorecard_summary.skipped_market_slices
            ],
            "forecast_eval_primary_horizon": forecast_eval_primary_horizon,
            "forecast_eval": forecast_eval,
            "forecast_eval_by_horizon": forecast_eval_by_horizon or None,
            "runtime_shadow_evidence_required": bool(runtime_shadow_traces),
            "runtime_shadow_promotion_eligible_hypotheses": sum(
                1 for trace in runtime_shadow_traces if bool(getattr(trace, "shadow_promotion_eligible", False))
            ),
            "runtime_shadow_promotion_blocked_hypotheses": len(blocked_promotion_traces),
            "runtime_shadow_forecast_tier_counts": runtime_shadow_forecast_tier_counts,
            "runtime_shadow_promotion_block_reason_counts": runtime_shadow_promotion_block_reason_counts,
            **shadow_counterfactual_metrics,
            "runtime_validation_semantic_penalty_rows": sum(
                1 for trace in record.decision_traces if float(getattr(trace, "semantic_penalty", 0.0) or 0.0) > 0.0
            ),
            "runtime_validation_forecast_penalty_rows": sum(
                1 for trace in record.decision_traces if float(getattr(trace, "forecast_penalty", 0.0) or 0.0) > 0.0
            ),
            "runtime_validation_overlay_reason_counts": runtime_validation_overlay_reason_counts,
            "live_allowed": sum(1 for live_decision, _ in runtime_live_rows if live_decision.allowed),
            "live_blocked": sum(1 for live_decision, _ in runtime_live_rows if not live_decision.allowed),
            "live_block_reason_counts": {
                reason: sum(
                    1 for live_decision, _ in runtime_live_rows if (not live_decision.allowed and reason in live_decision.reasons)
                )
                for reason in live_block_reasons
            },
            "live_block_reason_family_counts": {
                reason: {
                    family: sum(
                        1
                        for live_decision, row_family in runtime_live_rows
                        if row_family == family and (not live_decision.allowed and reason in live_decision.reasons)
                    )
                    for family in sorted(
                        {
                            row_family
                            for live_decision, row_family in runtime_live_rows
                            if not live_decision.allowed and reason in live_decision.reasons
                        }
                    )
                }
                for reason in live_block_reasons
            },
            "execution_mode": execution_config.mode,
            "executor_dry_run": execution_config.dry_run,
            "target_adapter_runtime_enabled": config.enable_target_adapter_runtime,
            "runtime_control_plane_required": runtime_control_plane_required,
            "runtime_control_plane_ready": runtime_control_plane_ready,
            "runtime_control_plane_readiness_blockers": list(runtime_control_plane_readiness_blockers),
            "runtime_control_plane_readiness_blocker_counts": {
                reason: runtime_control_plane_readiness_blockers.count(reason)
                for reason in sorted(set(runtime_control_plane_readiness_blockers))
            },
            "pre_submit_intent_recovery": pre_submit_intent_recovery_summary,
            "executor_max_live_submits_per_cycle": max_live_submits_per_cycle,
            "executor_max_live_notional_per_cycle": max_live_notional_per_cycle,
            "live_submit_attempts_in_cycle": live_submit_attempts_in_cycle,
            "live_submit_notional_attempted": round(live_submit_notional_attempted, 6),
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
            "decision_traces": len(record.decision_traces),
            "journal_entries": len(current_cycle_journal_entries),
            "degradation_triggers": list(report.degradation_triggers),
        }

        summary.update(
            _build_artifact_lineage_summary(
                config.artifacts_dir,
                cycle_id=record.cycle_id,
                since_ts=run_started_for_lineage_ts,
            )
        )

        artifact_path = config.artifacts_dir / f"cycle-{record.cycle_id}.json"
        completion_marker_path = config.artifacts_dir / f"cycle-{record.cycle_id}.complete.json"
        summary.update(
            {
                "cycle_complete": True,
                "cycle_completion_marker_path": completion_marker_path.name,
                "cycle_completion_marker_schema": "cycle_completion_marker_v1",
            }
        )
        cycle_write_result = _write_json_artifact_atomic(artifact_path, summary)
        _write_json_artifact_atomic(
            completion_marker_path,
            {
                "schema_version": 1,
                "marker_schema": "cycle_completion_marker_v1",
                "cycle_id": record.cycle_id,
                "cycle_complete": True,
                "cycle_artifact_path": artifact_path.name,
                "cycle_artifact_sha256": cycle_write_result["artifact_sha256"],
                "cycle_artifact_bytes": cycle_write_result["artifact_bytes"],
                "created_at": _utc_now().isoformat(),
            },
        )
        return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run one ai-screener cycle against live market data.")
    parser.add_argument("--storage-dir", type=Path, default=None)
    parser.add_argument("--artifacts-dir", type=Path, default=None)
    parser.add_argument("--market-limit", type=int, default=None)
    parser.add_argument("--discovery-limit", type=int, default=None)
    parser.add_argument("--book-probe-limit", type=int, default=None)
    parser.add_argument("--book-probe-chunk-size", type=int, default=None)
    parser.add_argument("--book-probe-chunk-sleep-seconds", type=float, default=None)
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

    discovery_limit = _optional_positive_cli_int(
        getattr(args, "discovery_limit", None),
        "--discovery-limit",
    )
    book_probe_limit = _optional_positive_cli_int(
        getattr(args, "book_probe_limit", None),
        "--book-probe-limit",
    )
    book_probe_chunk_size = _optional_positive_cli_int(
        getattr(args, "book_probe_chunk_size", None),
        "--book-probe-chunk-size",
    )
    book_probe_chunk_sleep_seconds = _optional_positive_cli_float(
        getattr(args, "book_probe_chunk_sleep_seconds", None),
        "--book-probe-chunk-sleep-seconds",
    )

    return CycleRunnerConfig(
        storage_dir=args.storage_dir or base.storage_dir,
        artifacts_dir=args.artifacts_dir or base.artifacts_dir,
        runtime_state_dir=base.runtime_state_dir,
        market_limit=args.market_limit if args.market_limit is not None else base.market_limit,
        discovery_limit=discovery_limit if discovery_limit is not None else base.discovery_limit,
        book_probe_limit=book_probe_limit if book_probe_limit is not None else base.book_probe_limit,
        book_probe_chunk_size=(
            book_probe_chunk_size if book_probe_chunk_size is not None else base.book_probe_chunk_size
        ),
        book_probe_chunk_sleep_seconds=(
            book_probe_chunk_sleep_seconds
            if book_probe_chunk_sleep_seconds is not None
            else base.book_probe_chunk_sleep_seconds
        ),
        cycle_id=args.cycle_id if args.cycle_id is not None else base.cycle_id,
        enable_live=True if args.live_enabled else base.enable_live,
        kill_switch=False if args.disable_kill_switch else base.kill_switch,
        max_order_notional=max_order_notional,
        allowed_markets=_parse_markets(args.allowed_markets) if args.allowed_markets is not None else base.allowed_markets,
        dynamic_allowlist_size=base.dynamic_allowlist_size,
        dynamic_allowlist_min_score=base.dynamic_allowlist_min_score,
        feedback_min_samples=base.feedback_min_samples,
        feedback_fee_bps=base.feedback_fee_bps,
        decision_journal_history_limit=base.decision_journal_history_limit,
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
        resting_order_lifecycle_ready=base.resting_order_lifecycle_ready,
        polymarket_adapter_kind=base.polymarket_adapter_kind,
        enable_target_adapter_runtime=base.enable_target_adapter_runtime,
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
        pre_submit_intent_path=base.pre_submit_intent_path,
        execution_min_adjusted_score=base.execution_min_adjusted_score,
        polymarket_api_key=base.polymarket_api_key,
        polymarket_private_key=base.polymarket_private_key,
        polymarket_passphrase=base.polymarket_passphrase,
        polymarket_address=base.polymarket_address,
        polymarket_funder_address=base.polymarket_funder_address,
        polymarket_l1_private_key=base.polymarket_l1_private_key,
        polymarket_chain_id=base.polymarket_chain_id,
        polymarket_signature_type=base.polymarket_signature_type,
        semantic_shadow_enabled=base.semantic_shadow_enabled,
        relaxed_paper_discovery_enabled=base.relaxed_paper_discovery_enabled,
        relaxed_paper_discovery_score_threshold=base.relaxed_paper_discovery_score_threshold,
        relaxed_paper_discovery_max_observations=base.relaxed_paper_discovery_max_observations,
        hyperliquid_observe_enabled=base.hyperliquid_observe_enabled,
        hyperliquid_probability_enabled=base.hyperliquid_probability_enabled,
        hyperliquid_probability_comparison_enabled=base.hyperliquid_probability_comparison_enabled,
        hyperliquid_probability_comparison_uncertainty_margin_bps=(
            base.hyperliquid_probability_comparison_uncertainty_margin_bps
        ),
        hyperliquid_probability_spot_price=base.hyperliquid_probability_spot_price,
        hyperliquid_probability_spot_price_source=base.hyperliquid_probability_spot_price_source,
        hyperliquid_probability_annualized_volatility=base.hyperliquid_probability_annualized_volatility,
        hyperliquid_probability_annualized_volatility_source=base.hyperliquid_probability_annualized_volatility_source,
        hyperliquid_probability_now_ts_utc=base.hyperliquid_probability_now_ts_utc,
        hyperliquid_probability_now_ts_utc_source=base.hyperliquid_probability_now_ts_utc_source,
        hyperliquid_probability_drift=base.hyperliquid_probability_drift,
        hyperliquid_probability_drift_source=base.hyperliquid_probability_drift_source,
        cross_venue_taker_fee_bps=base.cross_venue_taker_fee_bps,
        cross_venue_fee_state=base.cross_venue_fee_state,
        cross_venue_fee_source_url_or_artifact=base.cross_venue_fee_source_url_or_artifact,
        cross_venue_fee_last_verified_at=base.cross_venue_fee_last_verified_at,
        broad_same_venue_reprobe_enabled=base.broad_same_venue_reprobe_enabled,
        broad_same_venue_reprobe_limit=base.broad_same_venue_reprobe_limit,
        broad_same_venue_reprobe_max_quote_age_ms=base.broad_same_venue_reprobe_max_quote_age_ms,
    )


def main() -> None:
    config = apply_cli_overrides(load_config_from_env(), parse_args())
    payload = run_single_cycle(config)
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
