from __future__ import annotations

import pytest

from src.live.polymarket_adapter_protocol import PolymarketAdapterOperationUnsupportedError
from src.live.polymarket_submitter import PolymarketSubmitterConfig
from src.live.polymarket_target_adapter import TargetPolymarketAdapter


def test_target_adapter_is_explicitly_fail_closed() -> None:
    adapter = TargetPolymarketAdapter(config=PolymarketSubmitterConfig())

    assert adapter.capabilities.submit is False
    assert adapter.capabilities.reconcile is False
    assert adapter.capabilities.cancel is False
    assert adapter.capabilities.cancel_all is False
    assert adapter.capabilities.heartbeat is False

    for operation_name in ("submit", "reconcile", "cancel", "cancel_all", "heartbeat"):
        assert adapter.capabilities.supports(operation_name) is False


@pytest.mark.parametrize(
    ("operation_name", "args"),
    [
        ("submit", ({"market_id": "m-1"},)),
        ("reconcile", ("ord-target",)),
        ("cancel", ("ord-target",)),
        ("cancel_all", ()),
        ("heartbeat", ()),
    ],
)
def test_target_adapter_reports_unsupported_operations_explicitly(
    operation_name: str,
    args: tuple[object, ...],
) -> None:
    adapter = TargetPolymarketAdapter(config=PolymarketSubmitterConfig())

    operation = getattr(adapter, operation_name)
    with pytest.raises(PolymarketAdapterOperationUnsupportedError) as excinfo:
        operation(*args)

    assert excinfo.value.adapter_name == "target"
    assert excinfo.value.operation == operation_name
    assert str(excinfo.value) == f"target adapter does not support {operation_name}"
