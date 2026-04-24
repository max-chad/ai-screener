from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from src.live.polymarket_adapter_protocol import (
    PolymarketAdapterCapabilities,
    PolymarketAdapterOperation,
    PolymarketAdapterOperationUnsupportedError,
)
from src.live.polymarket_submitter import (
    PolymarketSubmitterConfig,
    Reconciler,
    Submitter,
    SubmitterRequestError,
    build_target_polymarket_reconciler,
    build_target_polymarket_submitter,
)

TARGET_POLYMARKET_ADAPTER_CAPABILITIES = PolymarketAdapterCapabilities(
    submit=True,
    reconcile=True,
    cancel=False,
    cancel_all=False,
    heartbeat=False,
)

SubmitterBuilder = Callable[[PolymarketSubmitterConfig], Submitter]
ReconcilerBuilder = Callable[[PolymarketSubmitterConfig], Reconciler]


@dataclass(slots=True)
class TargetPolymarketAdapter:
    config: PolymarketSubmitterConfig
    submitter_builder: SubmitterBuilder = build_target_polymarket_submitter
    reconciler_builder: ReconcilerBuilder = build_target_polymarket_reconciler
    _submitter: Submitter | None = field(default=None, init=False, repr=False)
    _reconciler: Reconciler | None = field(default=None, init=False, repr=False)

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
        raise self._unsupported("cancel")

    def cancel_all(self) -> dict[str, Any]:
        raise self._unsupported("cancel_all")

    def heartbeat(self) -> dict[str, Any]:
        raise self._unsupported("heartbeat")

    def _unsupported(
        self,
        operation: PolymarketAdapterOperation,
    ) -> PolymarketAdapterOperationUnsupportedError:
        return PolymarketAdapterOperationUnsupportedError(operation, adapter_name="target")

    def _assert_runtime_ready(self) -> None:
        if not self.config.enable_target_adapter_runtime:
            raise SubmitterRequestError("target_adapter_runtime_not_ready", retriable=False)


__all__ = [
    "ReconcilerBuilder",
    "SubmitterBuilder",
    "TARGET_POLYMARKET_ADAPTER_CAPABILITIES",
    "TargetPolymarketAdapter",
]
