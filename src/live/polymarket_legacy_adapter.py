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
    build_polymarket_reconciler,
    build_polymarket_submitter,
)

SubmitterBuilder = Callable[[PolymarketSubmitterConfig], Submitter]
ReconcilerBuilder = Callable[[PolymarketSubmitterConfig], Reconciler]


def _constant_submitter_builder(submitter: Submitter) -> SubmitterBuilder:
    return lambda _config: submitter


def _constant_reconciler_builder(reconciler: Reconciler) -> ReconcilerBuilder:
    return lambda _config: reconciler

LEGACY_POLYMARKET_ADAPTER_CAPABILITIES = PolymarketAdapterCapabilities(
    submit=True,
    reconcile=True,
    cancel=False,
    cancel_all=False,
    heartbeat=False,
)


@dataclass(slots=True)
class LegacyPolymarketAdapter:
    config: PolymarketSubmitterConfig
    submitter_builder: SubmitterBuilder = build_polymarket_submitter
    reconciler_builder: ReconcilerBuilder = build_polymarket_reconciler
    _submitter: Submitter | None = field(default=None, init=False, repr=False)
    _reconciler: Reconciler | None = field(default=None, init=False, repr=False)

    @property
    def capabilities(self) -> PolymarketAdapterCapabilities:
        return LEGACY_POLYMARKET_ADAPTER_CAPABILITIES

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        if self._submitter is None:
            self._submitter = self.submitter_builder(self.config)
        return self._submitter(payload)

    def reconcile(self, order_id: str) -> dict[str, Any]:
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
        return PolymarketAdapterOperationUnsupportedError(operation, adapter_name="legacy")


def build_legacy_polymarket_adapter(
    config: PolymarketSubmitterConfig,
    *,
    submitter: Submitter | None = None,
    reconciler: Reconciler | None = None,
    submitter_builder: SubmitterBuilder | None = None,
    reconciler_builder: ReconcilerBuilder | None = None,
) -> LegacyPolymarketAdapter:
    resolved_submitter_builder = submitter_builder
    if resolved_submitter_builder is None:
        resolved_submitter_builder = _constant_submitter_builder(submitter) if submitter is not None else build_polymarket_submitter

    resolved_reconciler_builder = reconciler_builder
    if resolved_reconciler_builder is None:
        resolved_reconciler_builder = _constant_reconciler_builder(reconciler) if reconciler is not None else build_polymarket_reconciler

    return LegacyPolymarketAdapter(
        config=config,
        submitter_builder=resolved_submitter_builder,
        reconciler_builder=resolved_reconciler_builder,
    )


__all__ = [
    "LEGACY_POLYMARKET_ADAPTER_CAPABILITIES",
    "LegacyPolymarketAdapter",
    "build_legacy_polymarket_adapter",
]
