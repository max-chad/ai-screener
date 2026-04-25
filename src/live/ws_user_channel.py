from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Mapping

from src.live.order_manager import ManagedOrder, OrderManager

UserChannelEventType = Literal["order", "trade", "snapshot", "unknown"]


@dataclass(slots=True, frozen=True)
class UserChannelSnapshot:
    message_count: int = 0
    last_sequence: int | None = None
    sequence_gap_count: int = 0
    last_activity_at: float | None = None


@dataclass(slots=True, frozen=True)
class UserChannelOrderUpdate:
    sequence: int
    event_type: UserChannelEventType
    order_id: str
    status: str
    client_order_id: str = ""
    market_id: str = ""
    token_id: str = ""
    side: str = ""
    size_matched: float | None = None
    size_remaining: float | None = None
    received_at: float | None = None
    managed_order: ManagedOrder | None = None
    raw_payload: Mapping[str, object] | None = None


def _as_mapping(candidate: object) -> Mapping[str, object]:
    if isinstance(candidate, Mapping):
        return candidate
    return {}


def _coalesce_text(*candidates: object) -> str:
    for candidate in candidates:
        text = str(candidate or "").strip()
        if text:
            return text
    return ""


def _coalesce_float(*candidates: object) -> float | None:
    for candidate in candidates:
        if candidate in (None, ""):
            continue
        try:
            return float(candidate)
        except (TypeError, ValueError):
            continue
    return None


def _normalize_status(raw_status: object) -> str:
    return str(raw_status or "").strip().lower().replace("-", "_").replace(" ", "_")


def _normalize_event_type(raw_event_type: object) -> UserChannelEventType:
    event_type = _normalize_status(raw_event_type)
    if event_type in {"order", "orders", "placement", "update"}:
        return "order"
    if event_type in {"trade", "trades", "fill", "filled"}:
        return "trade"
    if event_type == "snapshot":
        return "snapshot"
    return "unknown"


def _parse_sequence(payload: Mapping[str, object]) -> int:
    for key in ("sequence", "seq", "offset"):
        raw_value = payload.get(key)
        if raw_value in (None, ""):
            continue
        try:
            sequence = int(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError("sequence must be an integer") from exc
        if sequence < 0:
            raise ValueError("sequence must be non-negative")
        return sequence
    raise ValueError("sequence is required")


class PolymarketUserChannel:
    def __init__(self, *, order_manager: OrderManager | None = None) -> None:
        self._order_manager = order_manager
        self._message_count = 0
        self._last_sequence: int | None = None
        self._sequence_gap_count = 0
        self._last_activity_at: float | None = None

    def consume(
        self,
        payload: Mapping[str, object],
        *,
        received_at: float | None = None,
    ) -> UserChannelOrderUpdate:
        envelope = _as_mapping(payload)
        order_payload = _as_mapping(envelope.get("order"))
        sequence = _parse_sequence(envelope)

        if self._last_sequence is not None:
            if sequence <= self._last_sequence:
                raise ValueError("sequence must increase monotonically")
            self._sequence_gap_count += max(0, sequence - self._last_sequence - 1)

        observed_at = _coalesce_float(received_at, envelope.get("timestamp"), envelope.get("ts"), envelope.get("time"))
        order_id = _coalesce_text(order_payload.get("order_id"), envelope.get("order_id"), order_payload.get("id"), envelope.get("id"))
        status = _normalize_status(order_payload.get("status") or envelope.get("status"))
        update = UserChannelOrderUpdate(
            sequence=sequence,
            event_type=_normalize_event_type(envelope.get("event_type") or envelope.get("event") or envelope.get("type")),
            order_id=order_id,
            status=status,
            client_order_id=_coalesce_text(order_payload.get("client_order_id"), envelope.get("client_order_id")),
            market_id=_coalesce_text(order_payload.get("market_id"), envelope.get("market_id")),
            token_id=_coalesce_text(order_payload.get("asset_id"), order_payload.get("token_id"), envelope.get("asset_id"), envelope.get("token_id")),
            side=_normalize_status(order_payload.get("side") or envelope.get("side")),
            size_matched=_coalesce_float(
                envelope.get("size_matched"),
                envelope.get("matched_size"),
                envelope.get("filled_size"),
                order_payload.get("size_matched"),
                order_payload.get("matched_size"),
            ),
            size_remaining=_coalesce_float(
                envelope.get("size_remaining"),
                envelope.get("remaining_size"),
                order_payload.get("size_remaining"),
                order_payload.get("remaining_size"),
            ),
            received_at=observed_at,
            managed_order=self._apply_order_update(order_id=order_id, status=status),
            raw_payload=envelope,
        )

        self._message_count += 1
        self._last_sequence = sequence
        if observed_at is not None:
            self._last_activity_at = observed_at
        return update

    def snapshot(self) -> UserChannelSnapshot:
        return UserChannelSnapshot(
            message_count=self._message_count,
            last_sequence=self._last_sequence,
            sequence_gap_count=self._sequence_gap_count,
            last_activity_at=self._last_activity_at,
        )

    def _apply_order_update(self, *, order_id: str, status: str) -> ManagedOrder | None:
        if self._order_manager is None or not order_id or not status:
            return None
        if self._order_manager.get(order_id) is None:
            return None
        return self._order_manager.apply_reconcile(order_id, {"status": status})


__all__ = [
    "PolymarketUserChannel",
    "UserChannelEventType",
    "UserChannelOrderUpdate",
    "UserChannelSnapshot",
]
