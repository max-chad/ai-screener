from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

OrderStateValue = Literal[
    "submitted",
    "open",
    "partially_filled",
    "cancel_requested",
    "filled",
    "canceled",
    "rejected",
    "failed",
    "expired",
]


@dataclass(slots=True, frozen=True)
class OrderStateSnapshot:
    order_id: str
    state: OrderStateValue
    terminal: bool
    cancel_requested: bool
    last_status: str
    updated_at: float | None
    terminal_at: float | None = None
    transition_count: int = 0


_TERMINAL_STATES = frozenset({"filled", "canceled", "rejected", "failed", "expired"})
_STATUS_TO_STATE: dict[str, OrderStateValue] = {
    "submitted": "submitted",
    "pending": "submitted",
    "accepted": "open",
    "open": "open",
    "live": "open",
    "unmatched": "open",
    "partially_filled": "partially_filled",
    "partial_fill": "partially_filled",
    "partiallyfilled": "partially_filled",
    "cancel_requested": "cancel_requested",
    "cancel_pending": "cancel_requested",
    "filled": "filled",
    "matched": "filled",
    "canceled": "canceled",
    "cancelled": "canceled",
    "rejected": "rejected",
    "failed": "failed",
    "expired": "expired",
}
_ALLOWED_TRANSITIONS: dict[OrderStateValue, set[OrderStateValue]] = {
    "submitted": {
        "submitted",
        "open",
        "partially_filled",
        "cancel_requested",
        "filled",
        "canceled",
        "rejected",
        "failed",
        "expired",
    },
    "open": {
        "open",
        "partially_filled",
        "cancel_requested",
        "filled",
        "canceled",
        "rejected",
        "failed",
        "expired",
    },
    "partially_filled": {
        "partially_filled",
        "cancel_requested",
        "filled",
        "canceled",
        "failed",
        "expired",
    },
    "cancel_requested": {
        "cancel_requested",
        "open",
        "partially_filled",
        "filled",
        "canceled",
        "failed",
        "expired",
    },
    "filled": {"filled"},
    "canceled": {"canceled"},
    "rejected": {"rejected"},
    "failed": {"failed"},
    "expired": {"expired"},
}


def _normalize_status(raw_status: object) -> str:
    return str(raw_status or "").strip().lower().replace("-", "_").replace(" ", "_")


def _state_from_status(status: str) -> tuple[OrderStateValue, bool]:
    if status not in _STATUS_TO_STATE:
        raise ValueError(f"unsupported order status: {status or '<empty>'}")
    state = _STATUS_TO_STATE[status]
    return state, state in _TERMINAL_STATES


def _normalize_order_id(order_id: str) -> str:
    normalized_order_id = str(order_id or "").strip()
    if not normalized_order_id:
        raise ValueError("order_id is required")
    return normalized_order_id


def _normalize_timestamp(observed_at: float | None, current: float | None) -> float | None:
    if observed_at is None:
        return current
    return float(observed_at)


class OrderStateMachine:
    def __init__(self) -> None:
        self._orders: dict[str, OrderStateSnapshot] = {}

    def record_submission(self, order_id: str, *, observed_at: float | None = None) -> OrderStateSnapshot:
        normalized_order_id = _normalize_order_id(order_id)
        if normalized_order_id in self._orders:
            raise ValueError(f"order already tracked: {normalized_order_id}")
        snapshot = OrderStateSnapshot(
            order_id=normalized_order_id,
            state="submitted",
            terminal=False,
            cancel_requested=False,
            last_status="submitted",
            updated_at=_normalize_timestamp(observed_at, None),
            transition_count=1,
        )
        self._orders[normalized_order_id] = snapshot
        return snapshot

    def get(self, order_id: str) -> OrderStateSnapshot | None:
        return self._orders.get(str(order_id or "").strip())

    def active_order_ids(self) -> tuple[str, ...]:
        return tuple(order.order_id for order in self._orders.values() if not order.terminal)

    def mark_cancel_requested(
        self,
        order_id: str,
        *,
        observed_at: float | None = None,
    ) -> OrderStateSnapshot:
        snapshot = self._require(order_id)
        if snapshot.terminal:
            return snapshot
        updated_at = _normalize_timestamp(observed_at, snapshot.updated_at)
        if snapshot.state == "cancel_requested" and snapshot.cancel_requested:
            updated = replace(snapshot, updated_at=updated_at)
        else:
            updated = replace(
                snapshot,
                state="cancel_requested",
                cancel_requested=True,
                last_status="cancel_requested",
                updated_at=updated_at,
                transition_count=snapshot.transition_count + 1,
            )
        self._orders[updated.order_id] = updated
        return updated

    def apply_status(
        self,
        order_id: str,
        status: str,
        *,
        observed_at: float | None = None,
    ) -> OrderStateSnapshot:
        snapshot = self._require(order_id)
        normalized_status = _normalize_status(status)
        next_state, terminal = _state_from_status(normalized_status)

        if snapshot.terminal and next_state != snapshot.state:
            raise ValueError("cannot transition terminal order")
        if next_state not in _ALLOWED_TRANSITIONS[snapshot.state]:
            raise ValueError(f"invalid transition: {snapshot.state} -> {next_state}")

        updated_at = _normalize_timestamp(observed_at, snapshot.updated_at)
        if snapshot.state == "cancel_requested" and snapshot.cancel_requested and not terminal:
            resolved_state = "cancel_requested"
            cancel_requested = True
        else:
            resolved_state = next_state
            cancel_requested = next_state == "cancel_requested"
            if terminal:
                cancel_requested = False

        transition_count = snapshot.transition_count
        if resolved_state != snapshot.state or cancel_requested != snapshot.cancel_requested:
            transition_count += 1

        updated = replace(
            snapshot,
            state=resolved_state,
            terminal=terminal,
            cancel_requested=cancel_requested,
            last_status=normalized_status,
            updated_at=updated_at,
            terminal_at=updated_at if terminal else snapshot.terminal_at,
            transition_count=transition_count,
        )
        self._orders[updated.order_id] = updated
        return updated

    def _require(self, order_id: str) -> OrderStateSnapshot:
        normalized_order_id = str(order_id or "").strip()
        if not normalized_order_id or normalized_order_id not in self._orders:
            raise KeyError(order_id)
        return self._orders[normalized_order_id]


__all__ = ["OrderStateMachine", "OrderStateSnapshot", "OrderStateValue"]
