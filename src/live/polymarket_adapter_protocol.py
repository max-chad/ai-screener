from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

PolymarketAdapterOperation = Literal["submit", "reconcile", "cancel", "cancel_all", "heartbeat"]


@dataclass(slots=True, frozen=True)
class PolymarketAdapterCapabilities:
    submit: bool = False
    reconcile: bool = False
    cancel: bool = False
    cancel_all: bool = False
    heartbeat: bool = False

    def supports(self, operation: PolymarketAdapterOperation) -> bool:
        if operation == "submit":
            return self.submit
        if operation == "reconcile":
            return self.reconcile
        if operation == "cancel":
            return self.cancel
        if operation == "cancel_all":
            return self.cancel_all
        return self.heartbeat


class PolymarketAdapterOperationUnsupportedError(NotImplementedError):
    def __init__(self, operation: PolymarketAdapterOperation, *, adapter_name: str):
        super().__init__(f"{adapter_name} adapter does not support {operation}")
        self.operation = operation
        self.adapter_name = adapter_name


class PolymarketAdapterProtocol(Protocol):
    @property
    def capabilities(self) -> PolymarketAdapterCapabilities:
        ...

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        ...

    def reconcile(self, order_id: str) -> dict[str, Any]:
        ...

    def cancel(self, order_id: str) -> dict[str, Any]:
        ...

    def cancel_all(self) -> dict[str, Any]:
        ...

    def heartbeat(self) -> dict[str, Any]:
        ...


__all__ = [
    "PolymarketAdapterCapabilities",
    "PolymarketAdapterOperation",
    "PolymarketAdapterOperationUnsupportedError",
    "PolymarketAdapterProtocol",
]
