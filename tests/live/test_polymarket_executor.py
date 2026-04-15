from __future__ import annotations

from src.live.polymarket_executor import (
    ExecutionRequest,
    PolymarketExecutionConfig,
    execute_live_order,
)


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
