from __future__ import annotations

import pytest

from src.live.polymarket_adapter_protocol import PolymarketAdapterOperationUnsupportedError
from src.live.polymarket_submitter import PolymarketSubmitterConfig, SubmitterRequestError
from src.live.polymarket_target_adapter import TargetPolymarketAdapter


def test_target_adapter_advertises_bounded_submit_and_reconcile_support() -> None:
    adapter = TargetPolymarketAdapter(config=PolymarketSubmitterConfig())

    assert adapter.capabilities.submit is True
    assert adapter.capabilities.reconcile is True
    assert adapter.capabilities.cancel is False
    assert adapter.capabilities.cancel_all is False
    assert adapter.capabilities.heartbeat is False

    assert adapter.capabilities.supports("submit") is True
    assert adapter.capabilities.supports("reconcile") is True
    assert adapter.capabilities.supports("cancel") is False
    assert adapter.capabilities.supports("cancel_all") is False
    assert adapter.capabilities.supports("heartbeat") is False


@pytest.mark.parametrize(
    ("operation_name", "args"),
    [
        ("submit", ({"market_id": "m-1"},)),
        ("reconcile", ("ord-target",)),
    ],
)
def test_target_adapter_fails_closed_without_runtime_opt_in(
    operation_name: str,
    args: tuple[object, ...],
) -> None:
    adapter = TargetPolymarketAdapter(config=PolymarketSubmitterConfig())

    operation = getattr(adapter, operation_name)
    with pytest.raises(SubmitterRequestError) as excinfo:
        operation(*args)

    assert excinfo.value.kind == "target_adapter_runtime_not_ready"


def test_target_adapter_delegates_submit_and_reconcile_when_runtime_opted_in() -> None:
    submit_calls: list[dict[str, object]] = []
    reconcile_calls: list[str] = []

    def _submitter_builder(_config: PolymarketSubmitterConfig):
        def _submit(payload: dict[str, object]) -> dict[str, object]:
            submit_calls.append(payload)
            return {"order_id": "ord-target"}

        return _submit

    def _reconciler_builder(_config: PolymarketSubmitterConfig):
        def _reconcile(order_id: str) -> dict[str, object]:
            reconcile_calls.append(order_id)
            return {"status": "open"}

        return _reconcile

    adapter = TargetPolymarketAdapter(
        config=PolymarketSubmitterConfig(enable_target_adapter_runtime=True),
        submitter_builder=_submitter_builder,
        reconciler_builder=_reconciler_builder,
    )

    submit_response = adapter.submit({"market_id": "m-1", "token_id": "tok-1"})
    reconcile_response = adapter.reconcile("ord-target")

    assert submit_response == {"order_id": "ord-target"}
    assert reconcile_response == {"status": "open"}
    assert submit_calls == [{"market_id": "m-1", "token_id": "tok-1"}]
    assert reconcile_calls == ["ord-target"]


@pytest.mark.parametrize(
    ("operation_name", "args"),
    [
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
