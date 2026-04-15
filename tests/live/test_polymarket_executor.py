from __future__ import annotations

from src.live.polymarket_executor import (
    ExecutionRequest,
    PolymarketExecutionConfig,
    execute_live_order,
)
from src.live.polymarket_submitter import PolymarketSubmitterConfig, build_polymarket_submitter


def _request() -> ExecutionRequest:
    return ExecutionRequest(
        market_id="m-safe",
        token_id="token-1",
        side="buy",
        notional=2.0,
        client_order_id="cid-1",
    )


def test_executor_blocks_when_disabled() -> None:
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=False, mode="paper", dry_run=True),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert "execution_disabled" in result.reasons


def test_executor_returns_paper_mode_without_submission() -> None:
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="paper", dry_run=True),
    )

    assert result.submitted is False
    assert result.status == "paper_mode"
    assert result.reasons == ("paper_mode",)


def test_executor_live_canary_dry_run() -> None:
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=True),
    )

    assert result.submitted is False
    assert result.status == "dry_run"
    assert result.reasons == ("dry_run",)


def test_executor_live_canary_requires_credentials_when_not_dry_run() -> None:
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert "credentials_missing" in result.reasons


def test_executor_live_canary_submits_via_submitter() -> None:
    called_payload = {}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        called_payload.update(payload)
        return {"order_id": "ord-123"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
        ),
        submitter=_submitter,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-123"
    assert called_payload["token_id"] == "token-1"


def test_executor_blocks_missing_token_id_in_live_canary() -> None:
    result = execute_live_order(
        ExecutionRequest(
            market_id="m-safe",
            token_id="",
            side="buy",
            notional=2.0,
            client_order_id="cid-1",
        ),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p"),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert "token_id_missing" in result.reasons


def test_executor_uses_default_submitter_builder_when_not_injected(monkeypatch) -> None:
    called = {"build": 0, "submit": 0}

    def _fake_build_submitter(config):
        called["build"] += 1

        def _submit(payload: dict[str, object]) -> dict[str, object]:
            called["submit"] += 1
            return {"order_id": "ord-from-builder"}

        return _submit

    monkeypatch.setattr("src.live.polymarket_executor.build_polymarket_submitter", _fake_build_submitter)

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p"),
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-from-builder"
    assert called == {"build": 1, "submit": 1}


def test_executor_reconciles_submitted_order_status() -> None:
    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-123"}

    def _reconcile(order_id: str) -> dict[str, object]:
        assert order_id == "ord-123"
        return {"status": "open"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p"),
        submitter=_submit,
        reconciler=_reconcile,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-123"
    assert result.reconciliation_status == "open"


def test_build_polymarket_submitter_sets_idempotency_header() -> None:
    captured: dict[str, object] = {}

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        captured["method"] = method
        captured["url"] = url
        captured["headers"] = headers
        captured["body"] = body.decode("utf-8") if body else None
        captured["timeout"] = timeout
        return {"order_id": "ord-9"}

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            clob_base="https://clob.polymarket.com",
            api_key="api-k",
            private_key="pk-k",
            requester=_requester,
        )
    )

    response = submitter(
        {
            "market_id": "m-safe",
            "token_id": "tok-1",
            "side": "buy",
            "notional": 2.0,
            "client_order_id": "cid-xyz",
        }
    )

    assert response["order_id"] == "ord-9"
    assert captured["method"] == "POST"
    assert str(captured["url"]).endswith("/orders")
    headers = captured["headers"]
    assert headers["X-Idempotency-Key"] == "cid-xyz"
    assert headers["POLYMARKET-API-KEY"] == "api-k"
    assert headers["POLYMARKET-PRIVATE-KEY"] == "pk-k"


def test_executor_keeps_submission_but_marks_reconcile_error() -> None:
    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-err"}

    def _reconcile(order_id: str) -> dict[str, object]:
        raise RuntimeError("boom")

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p"),
        submitter=_submit,
        reconciler=_reconcile,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-err"
    assert result.reconciliation_status is None
    assert "reconcile_error" in result.reasons
