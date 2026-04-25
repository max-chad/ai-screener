from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal, Mapping

OrderLifecycleState = Literal[
    "submitted",
    "open",
    "partially_filled",
    "cancel_requested",
    "filled",
    "canceled",
    "rejected",
    "failed",
    "expired",
    "unknown",
]


@dataclass(slots=True, frozen=True)
class OrderManagerSubstrateCapabilities:
    open_order_ledger: bool = False
    terminal_state_tracking: bool = False
    cancel_request_tracking: bool = False


ORDER_MANAGER_SUBSTRATE_CAPABILITIES = OrderManagerSubstrateCapabilities(
    open_order_ledger=True,
    terminal_state_tracking=True,
    cancel_request_tracking=True,
)


@dataclass(slots=True, frozen=True)
class ManagedOrder:
    order_id: str
    market_id: str
    token_id: str
    side: str
    client_order_id: str
    limit_price: float | None
    notional: float
    adapter_kind: str
    lifecycle_state: OrderLifecycleState
    terminal: bool
    cancel_requested: bool = False
    cancel_reason: str = ""
    last_reconcile_status: str = ""


_TERMINAL_STATUS_TO_STATE: dict[str, OrderLifecycleState] = {
    "filled": "filled",
    "matched": "filled",
    "canceled": "canceled",
    "cancelled": "canceled",
    "rejected": "rejected",
    "failed": "failed",
    "expired": "expired",
}

_NON_TERMINAL_STATUS_TO_STATE: dict[str, OrderLifecycleState] = {
    "submitted": "submitted",
    "pending": "submitted",
    "accepted": "open",
    "open": "open",
    "live": "open",
    "unmatched": "open",
    "partially_filled": "partially_filled",
    "partial_fill": "partially_filled",
    "partiallyfilled": "partially_filled",
}


def _normalize_status(raw_status: object) -> str:
    return str(raw_status or "").strip().lower().replace("-", "_").replace(" ", "_")


def _lifecycle_from_status(status: str) -> tuple[OrderLifecycleState, bool]:
    if status in _TERMINAL_STATUS_TO_STATE:
        return _TERMINAL_STATUS_TO_STATE[status], True
    if status in _NON_TERMINAL_STATUS_TO_STATE:
        return _NON_TERMINAL_STATUS_TO_STATE[status], False
    return "unknown", False


class OrderManager:
    def __init__(self) -> None:
        self._orders: dict[str, ManagedOrder] = {}

    def register_submitted(
        self,
        order_id: str,
        *,
        market_id: str,
        token_id: str,
        side: str,
        client_order_id: str,
        limit_price: float | None,
        notional: float,
        adapter_kind: str,
    ) -> ManagedOrder:
        normalized_order_id = str(order_id or "").strip()
        if not normalized_order_id:
            raise ValueError("order_id is required")
        order = ManagedOrder(
            order_id=normalized_order_id,
            market_id=str(market_id or "").strip(),
            token_id=str(token_id or "").strip(),
            side=str(side or "").strip().lower(),
            client_order_id=str(client_order_id or "").strip(),
            limit_price=limit_price,
            notional=float(notional),
            adapter_kind=str(adapter_kind or "").strip() or "legacy",
            lifecycle_state="submitted",
            terminal=False,
        )
        self._orders[normalized_order_id] = order
        return order

    def get(self, order_id: str) -> ManagedOrder | None:
        return self._orders.get(str(order_id or "").strip())

    def active_order_ids(self) -> tuple[str, ...]:
        return tuple(order.order_id for order in self._orders.values() if not order.terminal)

    def active_orders(self) -> tuple[ManagedOrder, ...]:
        return tuple(order for order in self._orders.values() if not order.terminal)

    def mark_cancel_requested(self, order_id: str, *, reason: str | None = None) -> ManagedOrder:
        order = self._require(order_id)
        if order.terminal:
            return order
        updated = replace(
            order,
            lifecycle_state="cancel_requested",
            cancel_requested=True,
            cancel_reason=str(reason or "").strip(),
        )
        self._orders[updated.order_id] = updated
        return updated

    def apply_reconcile(self, order_id: str, payload: Mapping[str, object]) -> ManagedOrder:
        order = self._require(order_id)
        status = _normalize_status(payload.get("status"))
        if not status:
            raise ValueError("reconcile payload must include status")
        lifecycle_state, terminal = _lifecycle_from_status(status)
        updated = replace(
            order,
            lifecycle_state=lifecycle_state,
            terminal=terminal,
            cancel_requested=order.cancel_requested and not terminal,
            last_reconcile_status=status,
        )
        self._orders[updated.order_id] = updated
        return updated

    def _require(self, order_id: str) -> ManagedOrder:
        normalized_order_id = str(order_id or "").strip()
        if not normalized_order_id or normalized_order_id not in self._orders:
            raise KeyError(order_id)
        return self._orders[normalized_order_id]


__all__ = [
    "ManagedOrder",
    "OrderLifecycleState",
    "OrderManager",
    "OrderManagerSubstrateCapabilities",
    "ORDER_MANAGER_SUBSTRATE_CAPABILITIES",
]
