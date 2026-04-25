from __future__ import annotations

import pytest

from src.live.polymarket_submitter import PolymarketSubmitterConfig, SubmitterRequestError
from src.live.polymarket_target_adapter import TargetPolymarketAdapter


def test_target_adapter_advertises_bounded_target_control_support() -> None:
    adapter = TargetPolymarketAdapter(config=PolymarketSubmitterConfig())

    assert adapter.capabilities.submit is True
    assert adapter.capabilities.reconcile is True
    assert adapter.capabilities.cancel is True
    assert adapter.capabilities.cancel_all is True
    assert adapter.capabilities.heartbeat is True

    assert adapter.capabilities.supports("submit") is True
    assert adapter.capabilities.supports("reconcile") is True
    assert adapter.capabilities.supports("cancel") is True
    assert adapter.capabilities.supports("cancel_all") is True
    assert adapter.capabilities.supports("heartbeat") is True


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
def test_target_adapter_fails_closed_without_runtime_opt_in(
    operation_name: str,
    args: tuple[object, ...],
) -> None:
    adapter = TargetPolymarketAdapter(config=PolymarketSubmitterConfig())

    operation = getattr(adapter, operation_name)
    with pytest.raises(SubmitterRequestError) as excinfo:
        operation(*args)

    assert excinfo.value.kind == "target_adapter_runtime_not_ready"


def test_target_adapter_delegates_all_supported_operations_when_runtime_opted_in() -> None:
    submit_calls: list[dict[str, object]] = []
    reconcile_calls: list[str] = []
    cancel_calls: list[str] = []
    cancel_all_calls: list[str] = []
    heartbeat_calls: list[str] = []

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

    def _canceler_builder(_config: PolymarketSubmitterConfig):
        def _cancel(order_id: str) -> dict[str, object]:
            cancel_calls.append(order_id)
            return {"canceled": [order_id]}

        return _cancel

    def _cancel_all_builder(_config: PolymarketSubmitterConfig):
        def _cancel_all() -> dict[str, object]:
            cancel_all_calls.append("cancel_all")
            return {"canceled": ["ord-target", "ord-other"]}

        return _cancel_all

    def _heartbeat_builder(_config: PolymarketSubmitterConfig):
        def _heartbeat() -> dict[str, object]:
            heartbeat_calls.append("heartbeat")
            return {"status": "ok", "heartbeat_id": None}

        return _heartbeat

    adapter = TargetPolymarketAdapter(
        config=PolymarketSubmitterConfig(enable_target_adapter_runtime=True),
        submitter_builder=_submitter_builder,
        reconciler_builder=_reconciler_builder,
        canceler_builder=_canceler_builder,
        cancel_all_builder=_cancel_all_builder,
        heartbeat_builder=_heartbeat_builder,
    )

    submit_response = adapter.submit({"market_id": "m-1", "token_id": "tok-1"})
    reconcile_response = adapter.reconcile("ord-target")
    cancel_response = adapter.cancel("ord-target")
    cancel_all_response = adapter.cancel_all()
    heartbeat_response = adapter.heartbeat()

    assert submit_response == {"order_id": "ord-target"}
    assert reconcile_response == {"status": "open"}
    assert cancel_response == {"canceled": ["ord-target"]}
    assert cancel_all_response == {"canceled": ["ord-target", "ord-other"]}
    assert heartbeat_response == {"status": "ok", "heartbeat_id": None}
    assert submit_calls == [{"market_id": "m-1", "token_id": "tok-1"}]
    assert reconcile_calls == ["ord-target"]
    assert cancel_calls == ["ord-target"]
    assert cancel_all_calls == ["cancel_all"]
    assert heartbeat_calls == ["heartbeat"]
