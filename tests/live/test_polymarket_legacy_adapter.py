from __future__ import annotations

import pytest

from src.live.polymarket_adapter_protocol import PolymarketAdapterOperationUnsupportedError
from src.live.polymarket_legacy_adapter import LegacyPolymarketAdapter, build_legacy_polymarket_adapter
from src.live.polymarket_submitter import PolymarketSubmitterConfig


def test_legacy_adapter_delegates_submit_via_existing_builder() -> None:
    build_calls = {"submit": 0}
    submitted_payload: dict[str, object] = {}

    def _submitter_builder(config: PolymarketSubmitterConfig):
        build_calls["submit"] += 1

        def _submit(payload: dict[str, object]) -> dict[str, object]:
            submitted_payload.update(payload)
            return {
                "order_id": "ord-legacy",
                "address": config.address,
            }

        return _submit

    adapter = LegacyPolymarketAdapter(
        config=PolymarketSubmitterConfig(address="0xabc"),
        submitter_builder=_submitter_builder,
    )

    response = adapter.submit(
        {
            "market_id": "m-1",
            "token_id": "token-1",
            "side": "buy",
            "notional": 2.5,
            "client_order_id": "cid-1",
            "limit_price": 0.42,
        }
    )

    assert build_calls == {"submit": 1}
    assert submitted_payload["token_id"] == "token-1"
    assert response == {"order_id": "ord-legacy", "address": "0xabc"}


def test_legacy_adapter_delegates_reconcile_via_existing_builder() -> None:
    build_calls = {"reconcile": 0}
    reconciled_order_ids: list[str] = []

    def _reconciler_builder(config: PolymarketSubmitterConfig):
        build_calls["reconcile"] += 1

        def _reconcile(order_id: str) -> dict[str, object]:
            reconciled_order_ids.append(order_id)
            return {
                "status": "open",
                "address": config.address,
            }

        return _reconcile

    adapter = LegacyPolymarketAdapter(
        config=PolymarketSubmitterConfig(address="0xdef"),
        reconciler_builder=_reconciler_builder,
    )

    response = adapter.reconcile("ord-legacy")

    assert build_calls == {"reconcile": 1}
    assert reconciled_order_ids == ["ord-legacy"]
    assert response == {"status": "open", "address": "0xdef"}


def test_build_legacy_polymarket_adapter_wraps_override_callables() -> None:
    observed = {"submit": [], "reconcile": []}

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        observed["submit"].append(payload)
        return {"order_id": "ord-override"}

    def _reconcile(order_id: str) -> dict[str, object]:
        observed["reconcile"].append(order_id)
        return {"status": "filled"}

    adapter = build_legacy_polymarket_adapter(
        PolymarketSubmitterConfig(address="0xabc"),
        submitter=_submit,
        reconciler=_reconcile,
    )

    submit_response = adapter.submit({"market_id": "m-1", "client_order_id": "cid-1"})
    reconcile_response = adapter.reconcile("ord-override")

    assert submit_response == {"order_id": "ord-override"}
    assert reconcile_response == {"status": "filled"}
    assert observed == {
        "submit": [{"market_id": "m-1", "client_order_id": "cid-1"}],
        "reconcile": ["ord-override"],
    }


@pytest.mark.parametrize(
    ("operation_name", "args"),
    [
        ("cancel", ("ord-legacy",)),
        ("cancel_all", ()),
        ("heartbeat", ()),
    ],
)
def test_legacy_adapter_reports_unsupported_operations_explicitly(
    operation_name: str,
    args: tuple[object, ...],
) -> None:
    adapter = LegacyPolymarketAdapter(config=PolymarketSubmitterConfig())

    assert adapter.capabilities.submit is True
    assert adapter.capabilities.reconcile is True
    assert adapter.capabilities.supports(operation_name) is False

    operation = getattr(adapter, operation_name)
    with pytest.raises(PolymarketAdapterOperationUnsupportedError) as excinfo:
        operation(*args)

    assert excinfo.value.adapter_name == "legacy"
    assert excinfo.value.operation == operation_name
    assert str(excinfo.value) == f"legacy adapter does not support {operation_name}"
