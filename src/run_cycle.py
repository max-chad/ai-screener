from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.agents.coordinator import Coordinator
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
    PolymarketExecutionConfig,
    execute_live_order,
)
from src.live.safe_adapter import LiveSafetyConfig
from src.reporting.daily_report import build_daily_operator_report
from src.signals.scanner import InefficiencyScanner
from src.storage import JsonlStorage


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
    promote_threshold: float = 0.8
    monitor_threshold: float = 0.5
    max_daily_drawdown_bps: float = 200.0
    execution_mode: str = "paper"
    executor_dry_run: bool = True
    executor_error_burst_limit: int = 3
    executor_error_cooldown_seconds: float = 60.0
    executor_force_block: bool = False
    executor_manual_reset: bool = False
    submit_max_attempts: int = 3
    reconcile_max_attempts: int = 3
    submit_backoff_seconds: float = 0.1
    reconcile_backoff_seconds: float = 0.1
    execution_min_adjusted_score: float = 0.82
    polymarket_api_key: str = ""
    polymarket_private_key: str = ""


_FAMILY_CONFIDENCE = {
    "oracle_lag_update_lag": 0.86,
    "spread_dislocation_mean_reversion": 0.84,
    "cross_market_coupling_divergence": 0.83,
    "catalyst_to_price_lag_window": 0.82,
    "orderbook_imbalance_reversion": 0.78,
    "liquidity_vacuum_recovery": 0.77,
    "short_term_momentum_exhaustion": 0.76,
    "outcome_parity_gap_rebalance": 0.75,
}


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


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
        return float(raw)
    except ValueError:
        return default


def load_config_from_env() -> CycleRunnerConfig:
    storage_dir = Path(os.getenv("AI_SCREENER_STORAGE_DIR", "/var/lib/ai-screener"))
    artifacts_dir = Path(os.getenv("AI_SCREENER_ARTIFACTS_DIR", str(storage_dir / "artifacts")))
    cycle_id_raw = os.getenv("AI_SCREENER_CYCLE_ID")
    cycle_id = int(cycle_id_raw) if cycle_id_raw and cycle_id_raw.isdigit() else None
    return CycleRunnerConfig(
        storage_dir=storage_dir,
        artifacts_dir=artifacts_dir,
        market_limit=_int_env("AI_SCREENER_MARKET_LIMIT", 50),
        cycle_id=cycle_id,
        enable_live=_parse_bool(os.getenv("AI_SCREENER_LIVE_ENABLED"), False),
        kill_switch=_parse_bool(os.getenv("AI_SCREENER_KILL_SWITCH"), True),
        max_order_notional=_float_env("AI_SCREENER_MAX_ORDER_NOTIONAL", 2.0),
        allowed_markets=_parse_markets(os.getenv("AI_SCREENER_ALLOWED_MARKETS")),
        promote_threshold=_float_env("AI_SCREENER_PROMOTE_THRESHOLD", 0.8),
        monitor_threshold=_float_env("AI_SCREENER_MONITOR_THRESHOLD", 0.5),
        max_daily_drawdown_bps=_float_env("AI_SCREENER_MAX_DAILY_DRAWDOWN_BPS", 200.0),
        execution_mode=str(os.getenv("AI_SCREENER_EXECUTION_MODE", "paper") or "paper").strip(),
        executor_dry_run=_parse_bool(os.getenv("AI_SCREENER_EXECUTOR_DRY_RUN"), True),
        executor_error_burst_limit=_int_env("AI_SCREENER_EXECUTOR_ERROR_BURST_LIMIT", 3),
        executor_error_cooldown_seconds=_float_env("AI_SCREENER_EXECUTOR_ERROR_COOLDOWN_SECONDS", 60.0),
        executor_force_block=_parse_bool(os.getenv("AI_SCREENER_EXECUTOR_FORCE_BLOCK"), False),
        executor_manual_reset=_parse_bool(os.getenv("AI_SCREENER_EXECUTOR_MANUAL_RESET"), False),
        submit_max_attempts=_int_env("AI_SCREENER_SUBMIT_MAX_ATTEMPTS", 3),
        reconcile_max_attempts=_int_env("AI_SCREENER_RECONCILE_MAX_ATTEMPTS", 3),
        submit_backoff_seconds=_float_env("AI_SCREENER_SUBMIT_BACKOFF_SECONDS", 0.1),
        reconcile_backoff_seconds=_float_env("AI_SCREENER_RECONCILE_BACKOFF_SECONDS", 0.1),
        execution_min_adjusted_score=_float_env("AI_SCREENER_EXECUTION_MIN_ADJUSTED_SCORE", 0.82),
        polymarket_api_key=str(os.getenv("POLYMARKET_API_KEY", "") or ""),
        polymarket_private_key=str(os.getenv("POLYMARKET_PRIVATE_KEY", "") or ""),
    )


def _build_hypotheses(scan_rows: list[dict[str, Any]]) -> tuple[Hypothesis, ...]:
    seed: list[Hypothesis] = []
    for idx, row in enumerate(scan_rows):
        market_id = str(row.get("market_id", "")).strip()
        token_id = _normalize_token_id(row.get("token_id", ""))
        family = str(row.get("family", "unknown")).strip() or "unknown"
        hypothesis_id = str(row.get("id", "")).strip() or f"detected-{idx}"
        confidence = _FAMILY_CONFIDENCE.get(family, 0.7)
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
                    "order_notional": "2",
                },
            )
        )
    return tuple(seed)


def run_single_cycle(config: CycleRunnerConfig) -> dict[str, Any]:
    config.storage_dir.mkdir(parents=True, exist_ok=True)
    config.artifacts_dir.mkdir(parents=True, exist_ok=True)

    storage = JsonlStorage(root_dir=config.storage_dir)
    scanner = InefficiencyScanner(ingestor=PolymarketIngestor(client=PolymarketClient()))
    scanned = scanner.scan(limit=config.market_limit)
    hypotheses = _build_hypotheses(scanned)

    promote_threshold = max(0.0, min(1.0, config.promote_threshold))
    monitor_threshold = max(0.0, min(1.0, config.monitor_threshold))
    if monitor_threshold > promote_threshold:
        monitor_threshold = promote_threshold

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
            allowed_markets=config.allowed_markets,
            max_order_notional=config.max_order_notional,
        ),
        storage=storage,
    )

    cycle_id = config.cycle_id or int(dt.datetime.now(tz=dt.timezone.utc).timestamp())
    record = coordinator.run_cycle(cycle_id=cycle_id)

    execution_config = PolymarketExecutionConfig(
        enabled=config.enable_live,
        mode=config.execution_mode if config.execution_mode in {"paper", "live_canary"} else "paper",
        dry_run=config.executor_dry_run,
        api_key=config.polymarket_api_key,
        private_key=config.polymarket_private_key,
        error_burst_limit=max(1, int(config.executor_error_burst_limit)),
        error_cooldown_seconds=max(0.0, float(config.executor_error_cooldown_seconds)),
        submit_max_attempts=max(1, int(config.submit_max_attempts)),
        reconcile_max_attempts=max(1, int(config.reconcile_max_attempts)),
        submit_backoff_seconds=max(0.0, float(config.submit_backoff_seconds)),
        reconcile_backoff_seconds=max(0.0, float(config.reconcile_backoff_seconds)),
    )
    execution_results = []
    guard_path = config.storage_dir / "execution_guard.json"
    loaded_guard = load_guard_state(guard_path)
    guard_control = ExecutionGuardControl(
        force_block=config.executor_force_block,
        manual_reset=config.executor_manual_reset,
    )
    guard_state = apply_guard_control(loaded_guard, guard_control)

    live_allowed_traces = {trace.hypothesis_id: trace for trace in record.decision_traces if trace.live_allowed}
    min_adjusted_score = max(0.0, min(1.0, float(config.execution_min_adjusted_score)))
    executions_score_blocked = 0

    for idx, hypothesis in enumerate(record.promoted):
        trace = live_allowed_traces.get(hypothesis.hypothesis_id)
        if trace is None:
            continue
        if trace.adjusted_validation_score < min_adjusted_score:
            executions_score_blocked += 1
            continue

        metadata = dict(hypothesis.metadata)
        market_id = str(metadata.get("market_id", hypothesis.hypothesis_id))
        token_id = str(metadata.get("token_id", ""))
        notional_raw = metadata.get("order_notional", config.max_order_notional)
        try:
            notional = float(notional_raw)
        except (TypeError, ValueError):
            notional = float("nan")
        request = ExecutionRequest(
            market_id=market_id,
            token_id=token_id,
            side="buy",
            notional=notional,
            client_order_id=f"{record.cycle_id}:{hypothesis.hypothesis_id}:{idx}",
        )
        execution_results.append(
            execute_live_order(
                request,
                config=execution_config,
                guard_state=guard_state,
                force_block=config.executor_force_block,
            )
        )

    save_guard_state(guard_path, guard_state)

    report = build_daily_operator_report(
        metrics=[],
        decision_journal_entries=storage.list_decision_journal(),
        current_cycles=(record.cycle_id,),
        previous_cycles=(),
    )

    summary = {
        "cycle_id": record.cycle_id,
        "scanned_hypotheses": len(scanned),
        "proposed": len(record.proposed),
        "decisions": len(record.decisions),
        "promoted": len(record.promoted),
        "monitored": len(record.monitored),
        "rejected": len(record.rejected),
        "live_allowed": sum(1 for row in record.live_decisions if row.allowed),
        "live_blocked": sum(1 for row in record.live_decisions if not row.allowed),
        "live_block_reason_counts": {
            reason: sum(1 for row in record.live_decisions if not row.allowed and reason in row.reasons)
            for reason in sorted({reason for row in record.live_decisions if not row.allowed for reason in row.reasons})
        },
        "execution_mode": execution_config.mode,
        "executor_dry_run": execution_config.dry_run,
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
            for reason in sorted({reason for row in execution_results for reason in row.reasons})
        },
        "regime_state": record.regime_decision.state if record.regime_decision else "unknown",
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
    return CycleRunnerConfig(
        storage_dir=args.storage_dir or base.storage_dir,
        artifacts_dir=args.artifacts_dir or base.artifacts_dir,
        market_limit=args.market_limit if args.market_limit is not None else base.market_limit,
        cycle_id=args.cycle_id if args.cycle_id is not None else base.cycle_id,
        enable_live=True if args.live_enabled else base.enable_live,
        kill_switch=False if args.disable_kill_switch else base.kill_switch,
        max_order_notional=args.max_order_notional if args.max_order_notional is not None else base.max_order_notional,
        allowed_markets=_parse_markets(args.allowed_markets) if args.allowed_markets is not None else base.allowed_markets,
        promote_threshold=base.promote_threshold,
        monitor_threshold=base.monitor_threshold,
        max_daily_drawdown_bps=base.max_daily_drawdown_bps,
        execution_mode=args.execution_mode or base.execution_mode,
        executor_dry_run=False if args.executor_no_dry_run else base.executor_dry_run,
        executor_error_burst_limit=base.executor_error_burst_limit,
        executor_error_cooldown_seconds=base.executor_error_cooldown_seconds,
        executor_force_block=base.executor_force_block,
        executor_manual_reset=base.executor_manual_reset,
        submit_max_attempts=base.submit_max_attempts,
        reconcile_max_attempts=base.reconcile_max_attempts,
        submit_backoff_seconds=base.submit_backoff_seconds,
        reconcile_backoff_seconds=base.reconcile_backoff_seconds,
        polymarket_api_key=base.polymarket_api_key,
        polymarket_private_key=base.polymarket_private_key,
    )


def main() -> None:
    config = apply_cli_overrides(load_config_from_env(), parse_args())
    payload = run_single_cycle(config)
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == "__main__":
    main()
