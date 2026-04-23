from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.live.polymarket_adapter_protocol import (
    PolymarketAdapterCapabilities,
    PolymarketAdapterOperation,
    PolymarketAdapterOperationUnsupportedError,
)
from src.live.polymarket_submitter import PolymarketSubmitterConfig

TARGET_POLYMARKET_ADAPTER_CAPABILITIES = PolymarketAdapterCapabilities(
    submit=False,
    reconcile=False,
    cancel=False,
    cancel_all=False,
    heartbeat=False,
)


@dataclass(slots=True)
class TargetPolymarketAdapter:
    config: PolymarketSubmitterConfig

    @property
    def capabilities(self) -> PolymarketAdapterCapabilities:
        return TARGET_POLYMARKET_ADAPTER_CAPABILITIES

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        raise self._unsupported("submit")

    def reconcile(self, order_id: str) -> dict[str, Any]:
        raise self._unsupported("reconcile")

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


__all__ = [
    "TARGET_POLYMARKET_ADAPTER_CAPABILITIES",
    "TargetPolymarketAdapter",
]
