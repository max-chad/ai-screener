from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from src.live.polymarket_adapter_protocol import PolymarketAdapterCapabilities
from src.live.polymarket_submitter import (
    CancelAller,
    Canceler,
    HeartbeatSender,
    PolymarketSubmitterConfig,
    Reconciler,
    Submitter,
    SubmitterRequestError,
    build_target_polymarket_cancel_all,
    build_target_polymarket_canceler,
    build_target_polymarket_heartbeat,
    build_target_polymarket_reconciler,
    build_target_polymarket_submitter,
)

TARGET_POLYMARKET_ADAPTER_CAPABILITIES = PolymarketAdapterCapabilities(
    submit=True,
    reconcile=True,
    cancel=True,
    cancel_all=True,
    heartbeat=True,
)

SubmitterBuilder = Callable[[PolymarketSubmitterConfig], Submitter]
ReconcilerBuilder = Callable[[PolymarketSubmitterConfig], Reconciler]
CancelerBuilder = Callable[[PolymarketSubmitterConfig], Canceler]
CancelAllBuilder = Callable[[PolymarketSubmitterConfig], CancelAller]
HeartbeatBuilder = Callable[[PolymarketSubmitterConfig], HeartbeatSender]


@dataclass(slots=True)
class TargetPolymarketAdapter:
    config: PolymarketSubmitterConfig
    submitter_builder: SubmitterBuilder = build_target_polymarket_submitter
    reconciler_builder: ReconcilerBuilder = build_target_polymarket_reconciler
    canceler_builder: CancelerBuilder = build_target_polymarket_canceler
    cancel_all_builder: CancelAllBuilder = build_target_polymarket_cancel_all
    heartbeat_builder: HeartbeatBuilder = build_target_polymarket_heartbeat
    _submitter: Submitter | None = field(default=None, init=False, repr=False)
    _reconciler: Reconciler | None = field(default=None, init=False, repr=False)
    _canceler: Canceler | None = field(default=None, init=False, repr=False)
    _cancel_all: CancelAller | None = field(default=None, init=False, repr=False)
    _heartbeat: HeartbeatSender | None = field(default=None, init=False, repr=False)

    @property
    def capabilities(self) -> PolymarketAdapterCapabilities:
        return TARGET_POLYMARKET_ADAPTER_CAPABILITIES

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._assert_runtime_ready()
        if self._submitter is None:
            self._submitter = self.submitter_builder(self.config)
        return self._submitter(payload)

    def reconcile(self, order_id: str) -> dict[str, Any]:
        self._assert_runtime_ready()
        if self._reconciler is None:
            self._reconciler = self.reconciler_builder(self.config)
        return self._reconciler(order_id)

    def cancel(self, order_id: str) -> dict[str, Any]:
        self._assert_runtime_ready()
        if self._canceler is None:
            self._canceler = self.canceler_builder(self.config)
        return self._canceler(order_id)

    def cancel_all(self) -> dict[str, Any]:
        self._assert_runtime_ready()
        if self._cancel_all is None:
            self._cancel_all = self.cancel_all_builder(self.config)
        return self._cancel_all()

    def heartbeat(self) -> dict[str, Any]:
        self._assert_runtime_ready()
        if self._heartbeat is None:
            self._heartbeat = self.heartbeat_builder(self.config)
        return self._heartbeat()

    def _assert_runtime_ready(self) -> None:
        if not self.config.enable_target_adapter_runtime:
            raise SubmitterRequestError("target_adapter_runtime_not_ready", retriable=False)


__all__ = [
    "CancelAllBuilder",
    "CancelerBuilder",
    "HeartbeatBuilder",
    "ReconcilerBuilder",
    "SubmitterBuilder",
    "TARGET_POLYMARKET_ADAPTER_CAPABILITIES",
    "TargetPolymarketAdapter",
]
