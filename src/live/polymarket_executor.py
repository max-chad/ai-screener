from __future__ import annotations

import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal

from src.live.order_manager import OrderManager
from src.live.polymarket_adapter_factory import PolymarketAdapterKind, build_polymarket_adapter
from src.live.polymarket_legacy_adapter import build_legacy_polymarket_adapter
from src.live.polymarket_submitter import (
    PolymarketSubmitterConfig,
    SubmitterRequestError,
    _append_pre_submit_intent_status,
    _persist_pre_submit_intent,
)
from src.live.runtime_control_plane import RuntimeControlPlane, RuntimeOrderIntent

ExecutionMode = Literal["paper", "live_canary"]
Submitter = Callable[[dict[str, Any]], dict[str, Any]]
Reconciler = Callable[[str], dict[str, Any]]
BalanceChecker = Callable[["ExecutionRequest"], tuple[str, ...]]
_PRE_SUBMIT_BLOCK_KINDS = {
    "collateral_balance_insufficient",
    "conditional_token_balance_insufficient",
    "order_size_below_minimum",
    "book_unavailable",
    "balance_unavailable",
    "payload_invalid",
    "price_unavailable",
    "limit_price_required",
    "market_token_unverified",
    "token_market_mismatch",
    "credentials_missing",
    "l1_private_key_missing",
    "signer_address_mismatch",
    "client_dependency_missing",
    "resting_order_mode_unsupported",
    "target_adapter_runtime_not_ready",
    "legacy_adapter_retired",
    "pre_submit_intent_store_missing",
    "pre_submit_intent_store_unavailable",
    "pre_submit_intent_store_corrupt",
    "pre_submit_intent_duplicate",
    "pre_submit_intent_conflict",
}


@dataclass(slots=True, frozen=True)
class PolymarketExecutionConfig:
    enabled: bool = False
    mode: ExecutionMode = "paper"
    dry_run: bool = True
    require_resting_order_lifecycle_readiness: bool = False
    resting_order_lifecycle_ready: bool = False
    require_runtime_control_plane_readiness: bool = False
    adapter_kind: PolymarketAdapterKind = "target"
    enable_target_adapter_runtime: bool = False
    api_key: str = ""
    private_key: str = ""
    passphrase: str = ""
    address: str = ""
    funder_address: str = ""
    l1_private_key: str = ""
    chain_id: int = 137
    signature_type: int = 0
    error_burst_limit: int = 3
    error_cooldown_seconds: float = 60.0
    submit_max_attempts: int = 3
    reconcile_max_attempts: int = 3
    submit_backoff_seconds: float = 0.1
    reconcile_backoff_seconds: float = 0.1
    fallback_taker_fee_bps: float = 4.0
    runtime_state_dir: str = "runtime"
    pre_submit_intent_path: str = "runtime/pre_submit_intents.jsonl"
    allow_pre_submit_intent_path_override: bool = False
    max_data_age_seconds: float = 300.0
    max_future_data_age_seconds: float = 5.0


@dataclass(slots=True)
class ExecutionBurstGuardState:
    error_streak: int = 0
    submit_error_streak: int = 0
    reconcile_error_streak: int = 0
    tripped: bool = False
    cooldown_until: float | None = None


@dataclass(slots=True, frozen=True)
class ExecutionRequest:
    market_id: str
    token_id: str
    side: Literal["buy", "sell"]
    notional: float
    client_order_id: str
    limit_price: float | None = None
    taker_base_fee: float | None = None
    freshness_timestamp: float | None = None


@dataclass(slots=True, frozen=True)
class ExecutionResult:
    submitted: bool
    status: str
    reasons: tuple[str, ...]
    order_id: str | None = None
    reconciliation_status: str | None = None


def _guard_register(
    guard_state: ExecutionBurstGuardState | None,
    *,
    outcome: Literal["healthy", "submit_error", "reconcile_error"],
    limit: int,
    now_ts: float,
    cooldown_seconds: float,
) -> None:
    if guard_state is None:
        return
    if outcome == "healthy":
        guard_state.error_streak = 0
        guard_state.submit_error_streak = 0
        guard_state.reconcile_error_streak = 0
        return

    guard_state.error_streak += 1
    if outcome == "submit_error":
        guard_state.submit_error_streak += 1
        guard_state.reconcile_error_streak = 0
    elif outcome == "reconcile_error":
        guard_state.reconcile_error_streak += 1
        guard_state.submit_error_streak = 0

    if guard_state.error_streak >= max(1, limit):
        guard_state.tripped = True
        guard_state.cooldown_until = now_ts + max(0.0, cooldown_seconds)


def _error_reason(prefix: str, exc: Exception, fallback: str) -> tuple[str, ...]:
    if isinstance(exc, SubmitterRequestError):
        return (f"{prefix}_{exc.kind}",)
    return (fallback,)


def _normalize_token_id(raw_token_id: Any) -> str:
    token_id = str(raw_token_id).strip()
    if not token_id:
        return ""
    if token_id.lower() in {"none", "null", "nan"}:
        return ""
    return token_id


def _normalize_side(raw_side: Any) -> str:
    side = str(raw_side or "").strip().lower()
    if side not in {"buy", "sell"}:
        return ""
    return side



def _live_freshness_reasons(request: ExecutionRequest, config: PolymarketExecutionConfig, *, now_ts: float) -> tuple[str, ...]:
    raw_timestamp = request.freshness_timestamp
    if raw_timestamp is None:
        return ("freshness_timestamp_missing",)
    if isinstance(raw_timestamp, bool):
        return ("freshness_timestamp_invalid",)
    try:
        timestamp = float(raw_timestamp)
    except (TypeError, ValueError):
        return ("freshness_timestamp_invalid",)
    if not math.isfinite(timestamp):
        return ("freshness_timestamp_invalid",)

    max_data_age_seconds = float(config.max_data_age_seconds)
    if not math.isfinite(max_data_age_seconds) or max_data_age_seconds <= 0.0:
        return ("invalid_max_data_age_seconds_config",)
    max_future_data_age_seconds = float(config.max_future_data_age_seconds)
    if not math.isfinite(max_future_data_age_seconds) or max_future_data_age_seconds < 0.0:
        return ("invalid_max_future_data_age_seconds_config",)

    age_seconds = float(now_ts) - timestamp
    if age_seconds < -max_future_data_age_seconds:
        return ("freshness_timestamp_future",)
    if age_seconds > max_data_age_seconds:
        return ("freshness_timestamp_stale",)
    return ()


def _pre_submit_ledger_path_reasons(config: PolymarketExecutionConfig) -> tuple[str, ...]:
    if config.allow_pre_submit_intent_path_override:
        return ()
    raw_path = str(config.pre_submit_intent_path or "").strip()
    raw_runtime_dir = str(config.runtime_state_dir or "").strip()
    if not raw_path or not raw_runtime_dir:
        return ()
    try:
        ledger_path = Path(raw_path).expanduser().resolve()
        runtime_dir = Path(raw_runtime_dir).expanduser().resolve()
        ledger_path.relative_to(runtime_dir)
    except (OSError, RuntimeError, ValueError):
        return ("pre_submit_intent_path_outside_runtime_state_dir",)
    return ()


def _build_submitter_config(config: PolymarketExecutionConfig) -> PolymarketSubmitterConfig:
    return PolymarketSubmitterConfig(
        api_key=config.api_key,
        private_key=config.private_key,
        passphrase=config.passphrase,
        address=config.address,
        funder_address=config.funder_address,
        l1_private_key=config.l1_private_key,
        chain_id=max(1, int(config.chain_id)),
        signature_type=max(0, int(config.signature_type)),
        submit_max_attempts=max(1, int(config.submit_max_attempts)),
        reconcile_max_attempts=max(1, int(config.reconcile_max_attempts)),
        submit_backoff_seconds=max(0.0, float(config.submit_backoff_seconds)),
        reconcile_backoff_seconds=max(0.0, float(config.reconcile_backoff_seconds)),
        require_resting_order_lifecycle_readiness=config.require_resting_order_lifecycle_readiness,
        resting_order_lifecycle_ready=config.resting_order_lifecycle_ready,
        enable_target_adapter_runtime=config.enable_target_adapter_runtime,
        fallback_taker_fee_bps=max(0.0, float(config.fallback_taker_fee_bps)),
        require_pre_submit_intent_store=not config.dry_run,
        pre_submit_intent_path=config.pre_submit_intent_path,
    )


def _adapter_unsupported_reasons(adapter_kind: PolymarketAdapterKind, *, submit: bool, reconcile: bool) -> tuple[str, ...]:
    reasons: list[str] = []
    if not submit:
        reasons.append(f"{adapter_kind}_adapter_submit_unsupported")
    if not reconcile:
        reasons.append(f"{adapter_kind}_adapter_reconcile_unsupported")
    return tuple(reasons)


def _is_terminal_reconcile_status(status: str) -> bool:
    return status.strip().lower().replace("-", "_").replace(" ", "_") in {
        "filled",
        "matched",
        "canceled",
        "cancelled",
        "rejected",
        "failed",
        "expired",
    }


def _append_intent_status_best_effort(
    submitter_config: PolymarketSubmitterConfig,
    *,
    client_order_id: str,
    status: str,
    order_id: str | None = None,
    reconciliation_status: str | None = None,
    terminal: bool = False,
    reason: str | None = None,
) -> tuple[str, ...]:
    try:
        _append_pre_submit_intent_status(
            submitter_config,
            client_order_id=client_order_id,
            status=status,
            order_id=order_id,
            reconciliation_status=reconciliation_status,
            terminal=terminal,
            reason=reason,
        )
    except SubmitterRequestError as exc:
        return (f"pre_submit_intent_status_{exc.kind}",)
    return ()


def execute_live_order(
    request: ExecutionRequest,
    *,
    config: PolymarketExecutionConfig,
    submitter: Submitter | None = None,
    reconciler: Reconciler | None = None,
    balance_checker: BalanceChecker | None = None,
    order_manager: OrderManager | None = None,
    runtime_control_plane: RuntimeControlPlane | None = None,
    guard_state: ExecutionBurstGuardState | None = None,
    now_ts: float | None = None,
    force_block: bool = False,
) -> ExecutionResult:
    reasons: list[str] = []
    ts = float(now_ts) if now_ts is not None else time.time()

    if force_block:
        return ExecutionResult(submitted=False, status="blocked", reasons=("execution_kill_switch_forced",))

    if guard_state is not None and guard_state.tripped:
        if guard_state.cooldown_until is None or ts < guard_state.cooldown_until:
            return ExecutionResult(submitted=False, status="blocked", reasons=("execution_kill_switch_burst",))
        guard_state.tripped = False
        guard_state.error_streak = 0
        guard_state.submit_error_streak = 0
        guard_state.reconcile_error_streak = 0
        guard_state.cooldown_until = None

    if not config.enabled:
        return ExecutionResult(submitted=False, status="blocked", reasons=("execution_disabled",))

    if config.mode not in {"paper", "live_canary"}:
        return ExecutionResult(submitted=False, status="blocked", reasons=("execution_mode_invalid",))

    if not math.isfinite(request.notional) or request.notional <= 0:
        reasons.append("order_notional_invalid")
    if not request.market_id:
        reasons.append("market_id_missing")
    if not request.client_order_id:
        reasons.append("client_order_id_missing")

    if reasons:
        return ExecutionResult(submitted=False, status="blocked", reasons=tuple(reasons))

    token_id = _normalize_token_id(request.token_id)
    if not token_id:
        return ExecutionResult(submitted=False, status="blocked", reasons=("token_id_missing",))

    side = _normalize_side(request.side)
    if not side:
        return ExecutionResult(submitted=False, status="blocked", reasons=("trade_side_invalid",))

    if config.mode == "paper":
        if request.limit_price is None:
            return ExecutionResult(submitted=False, status="blocked", reasons=("limit_price_required",))
        if (
            isinstance(request.limit_price, bool)
            or not math.isfinite(request.limit_price)
            or request.limit_price <= 0.0
            or request.limit_price >= 1.0
        ):
            return ExecutionResult(submitted=False, status="blocked", reasons=("limit_price_invalid",))
        return ExecutionResult(submitted=False, status="paper_mode", reasons=("paper_mode",))

    if config.dry_run:
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))
    if config.require_resting_order_lifecycle_readiness and not config.resting_order_lifecycle_ready:
        return ExecutionResult(submitted=False, status="blocked", reasons=("resting_order_mode_unsupported",))

    if (
        not config.api_key
        or not config.private_key
        or not config.passphrase
        or not config.address
        or not config.l1_private_key
    ):
        return ExecutionResult(submitted=False, status="blocked", reasons=("credentials_missing",))

    normalized_signer = str(config.address or "").strip().lower()
    normalized_funder = str(config.funder_address or "").strip().lower()
    normalized_signature_type = max(0, int(config.signature_type))
    if normalized_signature_type in {1, 2}:
        if not normalized_funder:
            return ExecutionResult(submitted=False, status="blocked", reasons=("funder_address_missing",))
        if normalized_funder == normalized_signer:
            return ExecutionResult(submitted=False, status="blocked", reasons=("funder_matches_signer",))

    if config.adapter_kind == "legacy":
        return ExecutionResult(submitted=False, status="blocked", reasons=("legacy_adapter_retired",))

    real_submit_path = submitter is None
    if runtime_control_plane is None and real_submit_path:
        return ExecutionResult(submitted=False, status="blocked", reasons=("runtime_control_plane_missing",))

    if runtime_control_plane is not None or real_submit_path:
        ledger_path_reasons = _pre_submit_ledger_path_reasons(config)
        if ledger_path_reasons:
            return ExecutionResult(submitted=False, status="blocked", reasons=ledger_path_reasons)

    if runtime_control_plane is not None or real_submit_path:
        freshness_reasons = _live_freshness_reasons(request, config, now_ts=ts)
        if freshness_reasons:
            return ExecutionResult(submitted=False, status="blocked", reasons=freshness_reasons)

    if real_submit_path:
        if runtime_control_plane is None:
            return ExecutionResult(submitted=False, status="blocked", reasons=("runtime_control_plane_missing",))
        recovery_summary = runtime_control_plane.recover_pre_submit_intents(
            config.pre_submit_intent_path,
            observed_at=ts,
            require_existing=True,
        )
        if recovery_summary.blockers:
            return ExecutionResult(submitted=False, status="blocked", reasons=recovery_summary.blockers)
        runtime_readiness_reasons = runtime_control_plane.readiness_blockers(now_ts=ts)
        if runtime_readiness_reasons:
            return ExecutionResult(submitted=False, status="blocked", reasons=runtime_readiness_reasons)
    elif config.require_runtime_control_plane_readiness:
        if runtime_control_plane is None:
            return ExecutionResult(submitted=False, status="blocked", reasons=("runtime_control_plane_missing",))
        runtime_readiness_reasons = runtime_control_plane.readiness_blockers(now_ts=ts)
        if runtime_readiness_reasons:
            return ExecutionResult(submitted=False, status="blocked", reasons=runtime_readiness_reasons)

    runtime_intent: RuntimeOrderIntent | None = None
    if runtime_control_plane is not None:
        runtime_intent = RuntimeOrderIntent(
            market_id=request.market_id,
            token_id=token_id,
            side=side,
            limit_price=request.limit_price,
            client_order_id=request.client_order_id,
            notional=request.notional,
        )
        runtime_decision = runtime_control_plane.evaluate_submit(runtime_intent, now_ts=ts)
        if not runtime_decision.allowed:
            return ExecutionResult(submitted=False, status="blocked", reasons=runtime_decision.reasons)

    submitter_config = _build_submitter_config(config)

    try:
        inventory_reasons = tuple(balance_checker(request)) if balance_checker is not None else ()
    except Exception as exc:
        return ExecutionResult(
            submitted=False,
            status="blocked",
            reasons=_error_reason("inventory", exc, "inventory_check_error"),
        )
    if inventory_reasons:
        return ExecutionResult(submitted=False, status="blocked", reasons=inventory_reasons)

    active_submitter = submitter
    active_reconciler = reconciler
    injected_submitter = active_submitter is not None
    if active_submitter is None and active_reconciler is None:
        adapter = build_polymarket_adapter(submitter_config, adapter_kind=config.adapter_kind)
        unsupported_reasons = _adapter_unsupported_reasons(
            config.adapter_kind,
            submit=adapter.capabilities.submit,
            reconcile=adapter.capabilities.reconcile,
        )
        if unsupported_reasons:
            return ExecutionResult(submitted=False, status="blocked", reasons=unsupported_reasons)
    else:
        adapter = build_legacy_polymarket_adapter(
            submitter_config,
            submitter=active_submitter,
            reconciler=active_reconciler,
        )

    active_submitter = adapter.submit
    active_reconciler = adapter.reconcile

    payload = {
        "market_id": request.market_id,
        "token_id": token_id,
        "side": side,
        "notional": request.notional,
        "client_order_id": request.client_order_id,
    }
    if request.limit_price is not None:
        payload["limit_price"] = request.limit_price
    if request.taker_base_fee is not None and math.isfinite(request.taker_base_fee) and request.taker_base_fee >= 0.0:
        payload["taker_base_fee"] = request.taker_base_fee
    if injected_submitter:
        if request.limit_price is None:
            return ExecutionResult(submitted=False, status="blocked", reasons=("limit_price_required",))
        if (
            isinstance(request.limit_price, bool)
            or not math.isfinite(request.limit_price)
            or request.limit_price <= 0.0
            or request.limit_price >= 1.0
        ):
            return ExecutionResult(submitted=False, status="blocked", reasons=("limit_price_invalid",))
        try:
            _persist_pre_submit_intent(
                submitter_config,
                adapter_kind=config.adapter_kind,
                market_id=request.market_id,
                token_id=token_id,
                side=side,
                notional=request.notional,
                limit_price=request.limit_price,
                size=None,
                client_order_id=request.client_order_id,
            )
        except SubmitterRequestError as exc:
            return ExecutionResult(submitted=False, status="blocked", reasons=(exc.kind,))

    try:
        response = active_submitter(payload)
    except Exception as exc:
        if isinstance(exc, SubmitterRequestError) and exc.kind in _PRE_SUBMIT_BLOCK_KINDS:
            return ExecutionResult(submitted=False, status="blocked", reasons=(exc.kind,))
        _guard_register(
            guard_state,
            outcome="submit_error",
            limit=config.error_burst_limit,
            now_ts=ts,
            cooldown_seconds=config.error_cooldown_seconds,
        )
        return ExecutionResult(submitted=False, status="error", reasons=_error_reason("submit", exc, "submit_error"))

    order_id = str(response.get("order_id", "")).strip() if isinstance(response, dict) else ""
    if not order_id:
        _guard_register(
            guard_state,
            outcome="submit_error",
            limit=config.error_burst_limit,
            now_ts=ts,
            cooldown_seconds=config.error_cooldown_seconds,
        )
        return ExecutionResult(submitted=False, status="error", reasons=("order_id_missing",))

    intent_status_reasons = _append_intent_status_best_effort(
        submitter_config,
        client_order_id=request.client_order_id,
        status="submitted",
        order_id=order_id,
        terminal=False,
    )
    if intent_status_reasons:
        _guard_register(
            guard_state,
            outcome="reconcile_error",
            limit=config.error_burst_limit,
            now_ts=ts,
            cooldown_seconds=config.error_cooldown_seconds,
        )
        return ExecutionResult(
            submitted=True,
            status="submitted",
            reasons=intent_status_reasons,
            order_id=order_id,
            reconciliation_status=None,
        )

    if runtime_control_plane is not None and runtime_intent is not None:
        try:
            runtime_control_plane.record_submitted(
                order_id,
                intent=runtime_intent,
                notional=request.notional,
                adapter_kind=config.adapter_kind,
                observed_at=ts,
            )
        except Exception:
            _guard_register(
                guard_state,
                outcome="reconcile_error",
                limit=config.error_burst_limit,
                now_ts=ts,
                cooldown_seconds=config.error_cooldown_seconds,
            )
            return ExecutionResult(
                submitted=True,
                status="submitted",
                reasons=("runtime_control_plane_record_error",),
                order_id=order_id,
                reconciliation_status=None,
            )

    if order_manager is not None and (
        runtime_control_plane is None or order_manager is not runtime_control_plane.order_manager
    ):
        order_manager.register_submitted(
            order_id,
            market_id=request.market_id,
            token_id=token_id,
            side=side,
            client_order_id=request.client_order_id,
            limit_price=request.limit_price,
            notional=request.notional,
            adapter_kind=config.adapter_kind,
        )

    try:
        reconcile_payload = active_reconciler(order_id)
    except Exception as exc:
        _guard_register(
            guard_state,
            outcome="reconcile_error",
            limit=config.error_burst_limit,
            now_ts=ts,
            cooldown_seconds=config.error_cooldown_seconds,
        )
        reasons = _error_reason("reconcile", exc, "reconcile_error")
        intent_status_reasons = _append_intent_status_best_effort(
            submitter_config,
            client_order_id=request.client_order_id,
            status="reconcile_error",
            order_id=order_id,
            terminal=False,
            reason=reasons[0] if reasons else "reconcile_error",
        )
        return ExecutionResult(
            submitted=True,
            status="submitted",
            reasons=reasons + intent_status_reasons,
            order_id=order_id,
            reconciliation_status=None,
        )

    reconciliation_status = ""
    if isinstance(reconcile_payload, dict):
        reconciliation_status = str(reconcile_payload.get("status", "")).strip()

    if not reconciliation_status:
        _guard_register(
            guard_state,
            outcome="reconcile_error",
            limit=config.error_burst_limit,
            now_ts=ts,
            cooldown_seconds=config.error_cooldown_seconds,
        )
        intent_status_reasons = _append_intent_status_best_effort(
            submitter_config,
            client_order_id=request.client_order_id,
            status="reconcile_error",
            order_id=order_id,
            terminal=False,
            reason="reconcile_status_missing",
        )
        return ExecutionResult(
            submitted=True,
            status="submitted",
            reasons=("reconcile_status_missing",) + intent_status_reasons,
            order_id=order_id,
            reconciliation_status=None,
        )

    reconcile_terminal = _is_terminal_reconcile_status(reconciliation_status)

    if runtime_control_plane is not None and isinstance(reconcile_payload, dict):
        try:
            runtime_control_plane.apply_reconcile(order_id, reconcile_payload, observed_at=ts)
        except Exception:
            _guard_register(
                guard_state,
                outcome="reconcile_error",
                limit=config.error_burst_limit,
                now_ts=ts,
                cooldown_seconds=config.error_cooldown_seconds,
            )
            intent_status_reasons = _append_intent_status_best_effort(
                submitter_config,
                client_order_id=request.client_order_id,
                status="reconcile_error",
                order_id=order_id,
                reconciliation_status=reconciliation_status,
                terminal=False,
                reason="runtime_control_plane_reconcile_error",
            )
            return ExecutionResult(
                submitted=True,
                status="submitted",
                reasons=("runtime_control_plane_reconcile_error",) + intent_status_reasons,
                order_id=order_id,
                reconciliation_status=reconciliation_status,
            )

    if (
        order_manager is not None
        and isinstance(reconcile_payload, dict)
        and (runtime_control_plane is None or order_manager is not runtime_control_plane.order_manager)
    ):
        order_manager.apply_reconcile(order_id, reconcile_payload)

    terminal_status = "reconciled_terminal" if reconcile_terminal else "reconciled_active"
    intent_status_reasons = _append_intent_status_best_effort(
        submitter_config,
        client_order_id=request.client_order_id,
        status=terminal_status,
        order_id=order_id,
        reconciliation_status=reconciliation_status,
        terminal=reconcile_terminal,
    )
    if intent_status_reasons:
        _guard_register(
            guard_state,
            outcome="reconcile_error",
            limit=config.error_burst_limit,
            now_ts=ts,
            cooldown_seconds=config.error_cooldown_seconds,
        )
        return ExecutionResult(
            submitted=True,
            status="submitted",
            reasons=intent_status_reasons,
            order_id=order_id,
            reconciliation_status=reconciliation_status,
        )

    _guard_register(
        guard_state,
        outcome="healthy",
        limit=config.error_burst_limit,
        now_ts=ts,
        cooldown_seconds=config.error_cooldown_seconds,
    )
    return ExecutionResult(
        submitted=True,
        status="submitted",
        reasons=(),
        order_id=order_id,
        reconciliation_status=reconciliation_status,
    )
