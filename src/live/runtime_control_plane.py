from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from src.live.heartbeat_watchdog import HeartbeatWatchdog
from src.live.order_manager import ManagedOrder, OrderManager
from src.live.order_state_machine import OrderStateMachine, OrderStateSnapshot
from src.system.file_lock import FileLockUnavailable, advisory_file_lock


@dataclass(slots=True, frozen=True)
class RuntimeOrderIntent:
    market_id: str
    token_id: str
    side: str
    limit_price: float | None
    client_order_id: str
    notional: float = 0.0


@dataclass(slots=True, frozen=True)
class RuntimeControlDecision:
    allowed: bool
    reasons: tuple[str, ...]


@dataclass(slots=True, frozen=True)
class RuntimeIntentRecoverySummary:
    recovered_intent_count: int = 0
    recovered_submitted_order_count: int = 0
    pending_unresolved_intent_count: int = 0
    terminal_intent_count: int = 0
    malformed_row_count: int = 0
    blockers: tuple[str, ...] = ()


@dataclass(slots=True, frozen=True)
class RuntimeOrderRecord:
    order: ManagedOrder
    state: OrderStateSnapshot


@dataclass(slots=True, frozen=True)
class RuntimeControlPlaneCapabilities:
    open_order_dedupe: bool = False
    heartbeat_gate: bool = False
    cancel_replace_guard: bool = False
    cancel_all_guard: bool = False
    reconnect_reconciliation_guard: bool = False
    active_notional_cap_guard: bool = False


RUNTIME_CONTROL_PLANE_CAPABILITIES = RuntimeControlPlaneCapabilities(
    open_order_dedupe=True,
    heartbeat_gate=True,
    cancel_replace_guard=True,
    cancel_all_guard=True,
    reconnect_reconciliation_guard=True,
    active_notional_cap_guard=True,
)


class RuntimeControlPlane:
    def __init__(
        self,
        *,
        order_manager: OrderManager | None = None,
        order_state_machine: OrderStateMachine | None = None,
        heartbeat_watchdog: HeartbeatWatchdog | None = None,
        limit_price_tolerance: float = 0.000001,
        max_active_notional: float | None = None,
        max_active_market_notional: float | None = None,
    ) -> None:
        self.order_manager = order_manager or OrderManager()
        self.order_state_machine = order_state_machine or OrderStateMachine()
        self.heartbeat_watchdog = heartbeat_watchdog
        self.limit_price_tolerance = max(0.0, float(limit_price_tolerance))
        self.max_active_notional = _positive_finite_or_none(max_active_notional)
        self.max_active_market_notional = _positive_finite_or_none(max_active_market_notional)
        self._reconnect_sync_required = False
        self._reconnect_pending_order_ids: set[str] = set()
        self._cancel_replace_pending_order_ids: set[str] = set()
        self._cancel_all_pending = False
        self._recovered_unreconciled_order_ids: set[str] = set()
        self._recovery_blockers: list[str] = []

    def recover_pre_submit_intents(
        self,
        ledger_path: str | Path,
        *,
        observed_at: float | None = None,
        require_existing: bool = False,
    ) -> RuntimeIntentRecoverySummary:
        raw_ledger_path = str(ledger_path or "").strip()
        if not raw_ledger_path:
            if require_existing:
                if "pre_submit_intent_recovery_store_missing" not in self._recovery_blockers:
                    self._recovery_blockers.append("pre_submit_intent_recovery_store_missing")
                return RuntimeIntentRecoverySummary(blockers=("pre_submit_intent_recovery_store_missing",))
            return RuntimeIntentRecoverySummary()
        path = Path(raw_ledger_path)
        intents_by_client_id: dict[str, Mapping[str, object]] = {}
        intent_fingerprints_by_client_id: dict[str, str] = {}
        status_rows_by_client_id: dict[str, list[Mapping[str, object]]] = {}
        latest_status_by_client_id: dict[str, Mapping[str, object]] = {}
        malformed_row_count = 0
        conflicting_fingerprint_count = 0
        ambiguous_status_sequence_count = 0

        try:
            with path.open("r", encoding="utf-8") as handle:
                with advisory_file_lock(handle, "shared"):
                    lines = handle.read().splitlines()
        except FileNotFoundError:
            if require_existing:
                if "pre_submit_intent_recovery_store_missing" not in self._recovery_blockers:
                    self._recovery_blockers.append("pre_submit_intent_recovery_store_missing")
                return RuntimeIntentRecoverySummary(blockers=("pre_submit_intent_recovery_store_missing",))
            return RuntimeIntentRecoverySummary()
        except (OSError, FileLockUnavailable):
            if "pre_submit_intent_recovery_store_unavailable" not in self._recovery_blockers:
                self._recovery_blockers.append("pre_submit_intent_recovery_store_unavailable")
            return RuntimeIntentRecoverySummary(
                blockers=("pre_submit_intent_recovery_store_unavailable",)
            )

        for raw_line in lines:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                row = json.loads(stripped)
            except json.JSONDecodeError:
                malformed_row_count += 1
                continue
            if not isinstance(row, dict):
                malformed_row_count += 1
                continue
            row_type = row.get("type")
            if row_type == "pre_submit_intent":
                intent = row.get("intent")
                if not isinstance(intent, dict):
                    malformed_row_count += 1
                    continue
                client_order_id = str(intent.get("client_order_id", "")).strip()
                if not client_order_id:
                    malformed_row_count += 1
                    continue
                fingerprint = str(row.get("fingerprint", "")).strip()
                existing_fingerprint = intent_fingerprints_by_client_id.get(client_order_id)
                if existing_fingerprint is not None and existing_fingerprint != fingerprint:
                    conflicting_fingerprint_count += 1
                    continue
                if client_order_id in intents_by_client_id and existing_fingerprint == fingerprint:
                    continue
                intents_by_client_id[client_order_id] = intent
                intent_fingerprints_by_client_id[client_order_id] = fingerprint
            elif row_type == "pre_submit_intent_status":
                client_order_id = str(row.get("client_order_id", "")).strip()
                if not client_order_id:
                    malformed_row_count += 1
                    continue
                status_rows_by_client_id.setdefault(client_order_id, []).append(row)

        for client_order_id, status_rows in status_rows_by_client_id.items():
            selected_status = _select_latest_status_row(status_rows)
            if selected_status is None:
                ambiguous_status_sequence_count += 1
                continue
            latest_status_by_client_id[client_order_id] = selected_status

        recovered_submitted_order_count = 0
        pending_unresolved_intent_count = 0
        terminal_intent_count = 0
        for client_order_id, intent_payload in intents_by_client_id.items():
            status_payload = latest_status_by_client_id.get(client_order_id)
            if status_payload is None:
                pending_unresolved_intent_count += 1
                continue
            if bool(status_payload.get("terminal")):
                terminal_intent_count += 1
                continue
            status = _normalize_status(status_payload.get("status"))
            order_id = str(status_payload.get("order_id", "")).strip()
            if status != "submitted" or not order_id:
                pending_unresolved_intent_count += 1
                continue
            intent = _runtime_intent_from_payload(intent_payload)
            if intent is None:
                malformed_row_count += 1
                continue
            notional = _positive_notional(intent.notional)
            adapter_kind = str(intent_payload.get("adapter_kind") or "recovered").strip() or "recovered"
            self.record_submitted(
                order_id,
                intent=intent,
                notional=notional,
                adapter_kind=adapter_kind,
                observed_at=observed_at,
            )
            self._recovered_unreconciled_order_ids.add(order_id)
            recovered_submitted_order_count += 1

        blockers: list[str] = []
        if malformed_row_count > 0:
            blockers.append("pre_submit_intent_recovery_malformed_rows")
        if conflicting_fingerprint_count > 0:
            blockers.append("pre_submit_intent_recovery_conflicting_fingerprints")
        if ambiguous_status_sequence_count > 0:
            blockers.append("pre_submit_intent_recovery_ambiguous_status_sequence")
        if pending_unresolved_intent_count > 0:
            blockers.append("submit_acceptance_uncertain")
        if recovered_submitted_order_count > 0:
            blockers.append("runtime_recovered_intents_require_reconcile")
        for blocker in blockers:
            if blocker not in self._recovery_blockers:
                self._recovery_blockers.append(blocker)
        return RuntimeIntentRecoverySummary(
            recovered_intent_count=len(intents_by_client_id),
            recovered_submitted_order_count=recovered_submitted_order_count,
            pending_unresolved_intent_count=pending_unresolved_intent_count,
            terminal_intent_count=terminal_intent_count,
            malformed_row_count=malformed_row_count,
            blockers=tuple(blockers),
        )

    def can_submit(self, intent: RuntimeOrderIntent, *, now_ts: float | None = None) -> RuntimeControlDecision:
        return self.evaluate_submit(intent, now_ts=now_ts)

    def evaluate_submit(
        self,
        intent: RuntimeOrderIntent,
        *,
        now_ts: float | None = None,
    ) -> RuntimeControlDecision:
        reasons: list[str] = []
        if self._heartbeat_is_stale(now_ts=now_ts):
            reasons.append("runtime_heartbeat_stale")
        if self._reconnect_sync_required:
            reasons.append("runtime_reconnect_sync_required")
        if self._cancel_all_pending:
            reasons.append("cancel_all_pending")

        active_notional_reasons = self._active_notional_cap_reasons(intent)
        reasons.extend(active_notional_reasons)

        pending_cancel_replace_order = self._find_pending_cancel_replace_order(intent)
        if pending_cancel_replace_order is not None:
            reasons.append("cancel_replace_pending")
        else:
            equivalent_active_order = self._find_equivalent_active_order(intent)
            if equivalent_active_order is not None:
                reasons.append("equivalent_open_order_active")

        return RuntimeControlDecision(allowed=not reasons, reasons=tuple(reasons))

    def record_submitted(
        self,
        order_id: str,
        *,
        intent: RuntimeOrderIntent,
        notional: float,
        adapter_kind: str,
        observed_at: float | None = None,
    ) -> RuntimeOrderRecord:
        existing_order = self.order_manager.get(order_id)
        if existing_order is None:
            order = self.order_manager.register_submitted(
                order_id,
                market_id=intent.market_id,
                token_id=intent.token_id,
                side=intent.side,
                client_order_id=intent.client_order_id,
                limit_price=intent.limit_price,
                notional=notional,
                adapter_kind=adapter_kind,
            )
        else:
            order = existing_order

        existing_state = self.order_state_machine.get(order_id)
        if existing_state is None:
            state = self.order_state_machine.record_submission(order_id, observed_at=observed_at)
        else:
            state = existing_state
        return RuntimeOrderRecord(order=order, state=state)

    def apply_reconcile(
        self,
        order_id: str,
        payload: Mapping[str, object],
        *,
        observed_at: float | None = None,
    ) -> RuntimeOrderRecord:
        status = _normalize_status(payload.get("status"))
        if not status:
            raise ValueError("reconcile payload must include status")

        if status in {"cancel_requested", "cancel_pending"}:
            state = self.order_state_machine.mark_cancel_requested(order_id, observed_at=observed_at)
            order = self.order_manager.mark_cancel_requested(order_id, reason="reconcile_cancel_requested")
        else:
            state = self.order_state_machine.apply_status(order_id, status, observed_at=observed_at)
            order = self.order_manager.apply_reconcile(order_id, payload)

        if state.terminal:
            normalized_order_id = str(order_id or "").strip()
            self._cancel_replace_pending_order_ids.discard(normalized_order_id)
            self._reconnect_pending_order_ids.discard(normalized_order_id)
            self._recovered_unreconciled_order_ids.discard(normalized_order_id)
            if not self._recovered_unreconciled_order_ids:
                self._recovery_blockers = [
                    blocker
                    for blocker in self._recovery_blockers
                    if blocker != "runtime_recovered_intents_require_reconcile"
                ]
            if not self.order_manager.active_order_ids():
                self._cancel_all_pending = False
        return RuntimeOrderRecord(order=order, state=state)

    def request_cancel_replace(
        self,
        order_id: str,
        *,
        reason: str = "cancel_replace",
        observed_at: float | None = None,
    ) -> RuntimeOrderRecord:
        normalized_order_id = str(order_id or "").strip()
        order = self.order_manager.mark_cancel_requested(normalized_order_id, reason=reason)
        state = self.order_state_machine.mark_cancel_requested(normalized_order_id, observed_at=observed_at)
        if not order.terminal and not state.terminal:
            self._cancel_replace_pending_order_ids.add(normalized_order_id)
        return RuntimeOrderRecord(order=order, state=state)

    def cancel_all(
        self,
        *,
        reason: str = "cancel_all",
        observed_at: float | None = None,
    ) -> tuple[str, ...]:
        active_order_ids = self.order_manager.active_order_ids()
        if active_order_ids:
            self._cancel_all_pending = True
        for order_id in active_order_ids:
            self.order_manager.mark_cancel_requested(order_id, reason=reason)
            self.order_state_machine.mark_cancel_requested(order_id, observed_at=observed_at)
        return active_order_ids

    def mark_reconnect_required(self) -> None:
        self._reconnect_sync_required = True
        self._reconnect_pending_order_ids = {
            str(order_id or "").strip() for order_id in self.order_manager.active_order_ids()
        }

    def complete_reconnect_sync(
        self,
        reconcile_payloads: Mapping[str, Mapping[str, object]],
        *,
        observed_at: float | None = None,
    ) -> tuple[RuntimeOrderRecord, ...]:
        records = tuple(
            self.apply_reconcile(order_id, payload, observed_at=observed_at)
            for order_id, payload in reconcile_payloads.items()
        )
        if self._reconnect_sync_required:
            for order_id in reconcile_payloads:
                self._reconnect_pending_order_ids.discard(str(order_id or "").strip())
            self._reconnect_sync_required = bool(self._reconnect_pending_order_ids)
        return records

    def readiness_blockers(self, *, now_ts: float | None = None) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.heartbeat_watchdog is None:
            reasons.append("runtime_heartbeat_missing")
        else:
            ts = float(now_ts) if now_ts is not None else time.monotonic()
            status = self.heartbeat_watchdog.assess(now=ts)
            if status.last_channel_activity_at is None and status.last_heartbeat_ack_at is None:
                reasons.append("runtime_heartbeat_unknown")
            elif status.level == "stale":
                reasons.append("runtime_heartbeat_stale")
            elif status.level == "degraded":
                reasons.append("runtime_heartbeat_degraded")
        if self._reconnect_sync_required:
            reasons.append("runtime_reconnect_sync_required")
        if self._cancel_all_pending:
            reasons.append("cancel_all_pending")
        reasons.extend(self._recovery_blockers)
        return tuple(reasons)

    def _heartbeat_is_stale(self, *, now_ts: float | None) -> bool:
        if self.heartbeat_watchdog is None:
            return False
        ts = float(now_ts) if now_ts is not None else time.monotonic()
        return self.heartbeat_watchdog.assess(now=ts).level == "stale"

    def _find_pending_cancel_replace_order(self, intent: RuntimeOrderIntent) -> ManagedOrder | None:
        normalized_market_id = str(intent.market_id or "").strip()
        normalized_token_id = str(intent.token_id or "").strip()
        normalized_side = str(intent.side or "").strip().lower()
        for order in self.order_manager.active_orders():
            if order.order_id not in self._cancel_replace_pending_order_ids:
                continue
            if order.market_id != normalized_market_id:
                continue
            if order.token_id != normalized_token_id:
                continue
            if order.side == normalized_side:
                return order
        return None

    def _active_notional_cap_reasons(self, intent: RuntimeOrderIntent) -> tuple[str, ...]:
        requested_notional = _positive_finite_or_none(intent.notional)
        if requested_notional is None:
            return ()

        reasons: list[str] = []
        active_orders = self.order_manager.active_orders()
        if self.max_active_notional is not None:
            active_notional = sum(_positive_notional(order.notional) for order in active_orders)
            if active_notional + requested_notional > self.max_active_notional:
                reasons.append("active_notional_cap_exceeded")

        if self.max_active_market_notional is not None:
            market_id = str(intent.market_id or "").strip()
            active_market_notional = sum(
                _positive_notional(order.notional)
                for order in active_orders
                if order.market_id == market_id
            )
            if active_market_notional + requested_notional > self.max_active_market_notional:
                reasons.append("active_market_notional_cap_exceeded")

        return tuple(reasons)

    def _find_equivalent_active_order(self, intent: RuntimeOrderIntent) -> ManagedOrder | None:
        normalized_market_id = str(intent.market_id or "").strip()
        normalized_token_id = str(intent.token_id or "").strip()
        normalized_side = str(intent.side or "").strip().lower()
        for order in self.order_manager.active_orders():
            if order.market_id != normalized_market_id:
                continue
            if order.token_id != normalized_token_id:
                continue
            if order.side != normalized_side:
                continue
            if _limit_prices_match(order.limit_price, intent.limit_price, tolerance=self.limit_price_tolerance):
                return order
        return None


def _select_latest_status_row(status_rows: list[Mapping[str, object]]) -> Mapping[str, object] | None:
    if not status_rows:
        return None

    sequences_in_append_order: list[int] = []
    for row in status_rows:
        raw_sequence = row.get("status_sequence")
        if isinstance(raw_sequence, bool) or not isinstance(raw_sequence, (int, str)):
            return None
        try:
            sequence = int(raw_sequence)
        except (TypeError, ValueError):
            return None
        if sequence <= 0:
            return None
        sequences_in_append_order.append(sequence)

    expected = list(range(1, len(status_rows) + 1))
    if sequences_in_append_order != expected:
        return None
    return status_rows[-1]


def _normalize_status(raw_status: object) -> str:
    return str(raw_status or "").strip().lower().replace("-", "_").replace(" ", "_")


def _positive_finite_or_none(raw: object) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or value <= 0.0:
        return None
    return value


def _positive_notional(raw: object) -> float:
    return _positive_finite_or_none(raw) or 0.0


def _limit_prices_match(left: float | None, right: float | None, *, tolerance: float) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if not math.isfinite(left) or not math.isfinite(right):
        return False
    return abs(float(left) - float(right)) <= tolerance


def _runtime_intent_from_payload(payload: Mapping[str, object]) -> RuntimeOrderIntent | None:
    market_id = str(payload.get("market_id", "")).strip()
    token_id = str(payload.get("token_id", "")).strip()
    side = str(payload.get("side", "")).strip().lower()
    client_order_id = str(payload.get("client_order_id", "")).strip()
    if not market_id or not token_id or side not in {"buy", "sell"} or not client_order_id:
        return None
    limit_price_raw = payload.get("limit_price")
    limit_price: float | None
    if limit_price_raw is None:
        limit_price = None
    else:
        try:
            limit_price = float(limit_price_raw)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(limit_price):
            return None
    notional = _positive_notional(payload.get("notional"))
    return RuntimeOrderIntent(
        market_id=market_id,
        token_id=token_id,
        side=side,
        limit_price=limit_price,
        client_order_id=client_order_id,
        notional=notional,
    )


__all__ = [
    "RUNTIME_CONTROL_PLANE_CAPABILITIES",
    "RuntimeControlDecision",
    "RuntimeIntentRecoverySummary",
    "RuntimeControlPlane",
    "RuntimeControlPlaneCapabilities",
    "RuntimeOrderIntent",
    "RuntimeOrderRecord",
]
