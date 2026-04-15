from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Literal

from src.live.polymarket_submitter import (
    PolymarketSubmitterConfig,
    build_polymarket_reconciler,
    build_polymarket_submitter,
)

ExecutionMode = Literal["paper", "live_canary"]
Submitter = Callable[[dict[str, Any]], dict[str, Any]]
Reconciler = Callable[[str], dict[str, Any]]


@dataclass(slots=True, frozen=True)
class PolymarketExecutionConfig:
    enabled: bool = False
    mode: ExecutionMode = "paper"
    dry_run: bool = True
    api_key: str = ""
    private_key: str = ""


@dataclass(slots=True, frozen=True)
class ExecutionRequest:
    market_id: str
    token_id: str
    side: Literal["buy", "sell"]
    notional: float
    client_order_id: str


@dataclass(slots=True, frozen=True)
class ExecutionResult:
    submitted: bool
    status: str
    reasons: tuple[str, ...]
    order_id: str | None = None
    reconciliation_status: str | None = None


def execute_live_order(
    request: ExecutionRequest,
    *,
    config: PolymarketExecutionConfig,
    submitter: Submitter | None = None,
    reconciler: Reconciler | None = None,
) -> ExecutionResult:
    reasons: list[str] = []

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

    if config.mode == "paper":
        return ExecutionResult(submitted=False, status="paper_mode", reasons=("paper_mode",))

    if not request.token_id:
        return ExecutionResult(submitted=False, status="blocked", reasons=("token_id_missing",))

    if config.dry_run:
        return ExecutionResult(submitted=False, status="dry_run", reasons=("dry_run",))

    if not config.api_key or not config.private_key:
        return ExecutionResult(submitted=False, status="blocked", reasons=("credentials_missing",))

    submitter_config = PolymarketSubmitterConfig(
        api_key=config.api_key,
        private_key=config.private_key,
    )
    active_submitter = submitter or build_polymarket_submitter(submitter_config)
    active_reconciler = reconciler or build_polymarket_reconciler(submitter_config)

    payload = {
        "market_id": request.market_id,
        "token_id": request.token_id,
        "side": request.side,
        "notional": request.notional,
        "client_order_id": request.client_order_id,
    }
    try:
        response = active_submitter(payload)
    except Exception:
        return ExecutionResult(submitted=False, status="error", reasons=("submit_error",))

    order_id = str(response.get("order_id", "")).strip() if isinstance(response, dict) else ""
    if not order_id:
        return ExecutionResult(submitted=False, status="error", reasons=("order_id_missing",))

    try:
        reconcile_payload = active_reconciler(order_id)
    except Exception:
        return ExecutionResult(
            submitted=True,
            status="submitted",
            reasons=("reconcile_error",),
            order_id=order_id,
            reconciliation_status=None,
        )

    reconciliation_status = ""
    if isinstance(reconcile_payload, dict):
        reconciliation_status = str(reconcile_payload.get("status", "")).strip()

    if not reconciliation_status:
        return ExecutionResult(
            submitted=True,
            status="submitted",
            reasons=("reconcile_status_missing",),
            order_id=order_id,
            reconciliation_status=None,
        )

    return ExecutionResult(
        submitted=True,
        status="submitted",
        reasons=(),
        order_id=order_id,
        reconciliation_status=reconciliation_status,
    )
