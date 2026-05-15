from __future__ import annotations

import json
import time

import pytest

from src.live.heartbeat_watchdog import HeartbeatWatchdog
from src.live.order_manager import OrderManager
from src.live.polymarket_adapter_protocol import PolymarketAdapterCapabilities
from src.live.polymarket_executor import (
    ExecutionBurstGuardState,
    ExecutionRequest,
    PolymarketExecutionConfig,
    execute_live_order,
)
from src.live.polymarket_submitter import (
    PolymarketSubmitterConfig,
    SubmitterRequestError,
    build_polymarket_reconciler,
    build_polymarket_submitter,
)
from src.live.runtime_control_plane import RuntimeControlPlane, RuntimeOrderIntent


@pytest.fixture(autouse=True)
def _isolate_default_pre_submit_intent_store(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)




def _ready_runtime_control_plane(*, now_ts: float = 1001.0) -> RuntimeControlPlane:
    watchdog = HeartbeatWatchdog()
    watchdog.record_heartbeat_sent(sent_at=now_ts - 1.0, heartbeat_id="hb-1")
    watchdog.record_heartbeat_ack(ack_at=now_ts - 0.5, heartbeat_id="hb-1")
    watchdog.observe_channel_activity(observed_at=now_ts - 0.25, sequence=1)
    return RuntimeControlPlane(heartbeat_watchdog=watchdog)

def _request(*, limit_price: float | None = 0.5, client_order_id: str = "cid-1", freshness_timestamp: float | None = None) -> ExecutionRequest:
    return ExecutionRequest(
        market_id="m-safe",
        token_id="token-1",
        side="buy",
        notional=2.0,
        client_order_id=client_order_id,
        limit_price=limit_price,
        freshness_timestamp=time.time() if freshness_timestamp is None else freshness_timestamp,
    )


def _fake_client_factory(_config):
    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            return order_args

        def get_order(self, order_id: str) -> dict[str, str]:
            return {"status": "open"}

    return _FakeClient()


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


@pytest.mark.parametrize(
    ("execution_request", "expected_reason"),
    [
        (ExecutionRequest(market_id="m-safe", token_id="", side="buy", notional=2.0, client_order_id="cid-paper", limit_price=0.5), "token_id_missing"),
        (ExecutionRequest(market_id="m-safe", token_id="token-1", side="hold", notional=2.0, client_order_id="cid-paper", limit_price=0.5), "trade_side_invalid"),
        (ExecutionRequest(market_id="m-safe", token_id="token-1", side="buy", notional=2.0, client_order_id="cid-paper", limit_price=None), "limit_price_required"),
        (ExecutionRequest(market_id="m-safe", token_id="token-1", side="buy", notional=2.0, client_order_id="cid-paper", limit_price=1.0), "limit_price_invalid"),
    ],
)
def test_executor_paper_mode_validates_order_shape_before_success(execution_request: ExecutionRequest, expected_reason: str) -> None:
    result = execute_live_order(
        execution_request,
        config=PolymarketExecutionConfig(enabled=True, mode="paper", dry_run=True),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == (expected_reason,)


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


def test_executor_blocks_resting_order_mode_when_lifecycle_readiness_is_required() -> None:
    submit_calls = {"n": 0}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            require_resting_order_lifecycle_readiness=True,
            resting_order_lifecycle_ready=False,
        ),
        submitter=_submitter,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("resting_order_mode_unsupported",)
    assert submit_calls["n"] == 0


def test_executor_blocks_when_runtime_control_plane_readiness_is_required_but_missing() -> None:
    submit_calls = {"n": 0}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            require_runtime_control_plane_readiness=True,
        ),
        submitter=_submitter,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("runtime_control_plane_missing",)
    assert submit_calls["n"] == 0


def test_executor_blocks_when_required_runtime_control_plane_has_no_heartbeat_evidence() -> None:
    submit_calls = {"n": 0}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            require_runtime_control_plane_readiness=True,
        ),
        submitter=_submitter,
        runtime_control_plane=RuntimeControlPlane(),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("runtime_heartbeat_missing",)
    assert submit_calls["n"] == 0



def test_executor_real_live_canary_requires_runtime_control_plane_by_default() -> None:
    result = execute_live_order(
        _request(freshness_timestamp=1000.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("runtime_control_plane_missing",)



def test_executor_real_live_canary_requires_ready_runtime_control_plane_by_default(monkeypatch, tmp_path) -> None:
    calls = {"factory": 0}

    def _fake_build_adapter(config, *, adapter_kind: str = "target"):
        calls["factory"] += 1
        raise AssertionError("adapter factory should not be reached without runtime readiness")

    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent_path.write_text("", encoding="utf-8")
    monkeypatch.setattr("src.live.polymarket_executor.build_polymarket_adapter", _fake_build_adapter)

    result = execute_live_order(
        _request(freshness_timestamp=1000.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(tmp_path),
            pre_submit_intent_path=str(intent_path),
        ),
        runtime_control_plane=RuntimeControlPlane(),
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("runtime_heartbeat_missing",)
    assert calls == {"factory": 0}


def test_executor_real_live_canary_requires_existing_pre_submit_recovery_store(monkeypatch, tmp_path) -> None:
    calls = {"factory": 0}

    def _fake_build_adapter(config, *, adapter_kind: str = "target"):
        calls["factory"] += 1
        raise AssertionError("adapter factory should not be reached without recovery store")

    missing_intent_path = tmp_path / "missing" / "pre_submit_intents.jsonl"
    monkeypatch.setattr("src.live.polymarket_executor.build_polymarket_adapter", _fake_build_adapter)

    result = execute_live_order(
        _request(freshness_timestamp=1000.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(tmp_path),
            pre_submit_intent_path=str(missing_intent_path),
        ),
        runtime_control_plane=_ready_runtime_control_plane(now_ts=1001.0),
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("pre_submit_intent_recovery_store_missing",)
    assert calls == {"factory": 0}



def test_executor_partial_injection_with_real_submitter_requires_runtime_control_plane() -> None:
    reconcile_calls = {"n": 0}

    def _reconciler(order_id: str) -> dict[str, object]:
        reconcile_calls["n"] += 1
        return {"status": "open"}

    result = execute_live_order(
        _request(freshness_timestamp=1000.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        reconciler=_reconciler,
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("runtime_control_plane_missing",)
    assert reconcile_calls == {"n": 0}


def test_executor_live_canary_requires_freshness_at_primitive_level() -> None:
    control_plane = RuntimeControlPlane()
    result = execute_live_order(
        ExecutionRequest(
            market_id="m-safe",
            token_id="token-1",
            side="buy",
            notional=2.0,
            client_order_id="cid-missing-freshness",
            limit_price=0.5,
            freshness_timestamp=None,
        ),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        runtime_control_plane=control_plane,
        submitter=lambda payload: {"order_id": "ord-unexpected"},
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("freshness_timestamp_missing",)


def test_executor_live_canary_blocks_future_freshness_at_primitive_level() -> None:
    control_plane = RuntimeControlPlane()
    result = execute_live_order(
        _request(freshness_timestamp=1010.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        runtime_control_plane=control_plane,
        submitter=lambda payload: {"order_id": "ord-unexpected"},
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("freshness_timestamp_future",)


def test_executor_live_canary_blocks_stale_freshness_at_primitive_level() -> None:
    control_plane = RuntimeControlPlane()
    result = execute_live_order(
        _request(freshness_timestamp=600.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            max_data_age_seconds=300.0,
        ),
        runtime_control_plane=control_plane,
        submitter=lambda payload: {"order_id": "ord-unexpected"},
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("freshness_timestamp_stale",)


def test_executor_blocks_proxy_wallet_without_explicit_funder() -> None:
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            funder_address="",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            signature_type=2,
        ),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("funder_address_missing",)


def test_executor_blocks_proxy_wallet_when_funder_matches_signer() -> None:
    signer = "0x1111111111111111111111111111111111111111"
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address=signer,
            funder_address=signer,
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            signature_type=2,
        ),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("funder_matches_signer",)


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
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submitter,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-123"
    assert called_payload["token_id"] == "token-1"


def test_executor_passes_limit_price_to_submitter_payload() -> None:
    called_payload = {}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        called_payload.update(payload)
        return {"order_id": "ord-limit"}

    result = execute_live_order(
        ExecutionRequest(
            market_id="m-safe",
            token_id="token-1",
            side="sell",
            notional=1.0,
            client_order_id="cid-limit",
            limit_price=0.42,
        ),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submitter,
        balance_checker=lambda request: (),
    )

    assert result.submitted is True
    assert called_payload["limit_price"] == pytest.approx(0.42)


def test_executor_treats_limit_price_required_as_pre_submit_block() -> None:
    guard = ExecutionBurstGuardState()
    called_payload = {}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        called_payload.update(payload)
        raise SubmitterRequestError(kind="limit_price_required", retriable=False)

    result = execute_live_order(
        _request(limit_price=None),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submitter,
        guard_state=guard,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("limit_price_required",)
    assert "limit_price" not in called_payload
    assert guard.error_streak == 0
    assert guard.submit_error_streak == 0
    assert guard.reconcile_error_streak == 0
    assert guard.tripped is False


def test_executor_blocks_pre_submit_ledger_outside_runtime_state_dir(tmp_path) -> None:
    submit_calls = {"n": 0}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    runtime_dir = tmp_path / "runtime-state"
    outside_ledger = tmp_path / "wrong-mount" / "pre_submit_intents.jsonl"

    result = execute_live_order(
        _request(freshness_timestamp=1000.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(runtime_dir),
            pre_submit_intent_path=str(outside_ledger),
        ),
        submitter=_submitter,
        runtime_control_plane=_ready_runtime_control_plane(now_ts=1001.0),
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("pre_submit_intent_path_outside_runtime_state_dir",)
    assert submit_calls["n"] == 0


def test_executor_allows_explicit_pre_submit_ledger_path_override(tmp_path) -> None:
    submit_calls = {"n": 0}

    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-override"}

    def _reconciler(order_id: str) -> dict[str, object]:
        return {"status": "open"}

    runtime_dir = tmp_path / "runtime-state"
    outside_ledger = tmp_path / "audited-override" / "pre_submit_intents.jsonl"

    result = execute_live_order(
        _request(freshness_timestamp=1000.0, client_order_id="cid-override"),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(runtime_dir),
            pre_submit_intent_path=str(outside_ledger),
            allow_pre_submit_intent_path_override=True,
        ),
        submitter=_submitter,
        reconciler=_reconciler,
        runtime_control_plane=_ready_runtime_control_plane(now_ts=1001.0),
        now_ts=1001.0,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-override"
    assert submit_calls["n"] == 1
    assert outside_ledger.exists()


def test_executor_blocks_missing_token_id_in_live_canary() -> None:
    for raw_token in ("", "   ", "none", "None", "NULL", "null", "nan", "NaN"):
        result = execute_live_order(
            ExecutionRequest(
                market_id="m-safe",
                token_id=raw_token,
                side="buy",
                notional=2.0,
                client_order_id="cid-1",
            ),
            config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p", passphrase="pp", address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111"),
        )

        assert result.submitted is False
        assert result.status == "blocked"
        assert "token_id_missing" in result.reasons


def test_executor_blocks_invalid_side_before_submit() -> None:
    submit_calls = {"n": 0}

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    def _reconcile(order_id: str) -> dict[str, object]:
        return {"status": "open"}

    result = execute_live_order(
        ExecutionRequest(
            market_id="m-safe",
            token_id="token-1",
            side="hold",
            notional=2.0,
            client_order_id="cid-1",
        ),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        reconciler=_reconcile,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("trade_side_invalid",)
    assert submit_calls["n"] == 0


def test_executor_blocks_when_inventory_check_fails_before_submit() -> None:
    submit_calls = {"n": 0}

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    result = execute_live_order(
        ExecutionRequest(
            market_id="m-safe",
            token_id="token-1",
            side="sell",
            notional=2.0,
            client_order_id="cid-1",
        ),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        balance_checker=lambda request: ("conditional_token_balance_insufficient",),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("conditional_token_balance_insufficient",)
    assert submit_calls["n"] == 0


def test_executor_blocks_invalid_notional_before_submit() -> None:
    for raw_notional in (0.0, -1.0, float("nan"), float("inf")):
        submit_calls = {"n": 0}

        def _submit(payload: dict[str, object]) -> dict[str, object]:
            submit_calls["n"] += 1
            return {"order_id": "ord-unexpected"}

        result = execute_live_order(
            ExecutionRequest(
                market_id="m-safe",
                token_id="token-1",
                side="buy",
                notional=raw_notional,
                client_order_id="cid-1",
            ),
            config=PolymarketExecutionConfig(
                enabled=True,
                mode="live_canary",
                dry_run=False,
                api_key="k",
                private_key="p",
                passphrase="pp",
                address="0x1111111111111111111111111111111111111111",
                l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            ),
            submitter=_submit,
        )

        assert result.submitted is False
        assert result.status == "blocked"
        assert "order_notional_invalid" in result.reasons
        assert submit_calls["n"] == 0


def test_executor_live_canary_requires_l1_signer_key_when_not_dry_run() -> None:
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
        ),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("credentials_missing",)


def test_executor_uses_adapter_factory_when_submitter_and_reconciler_are_not_injected(monkeypatch, tmp_path) -> None:
    called = {"factory": 0, "submit": 0, "reconcile": 0}

    class _FakeAdapter:
        @property
        def capabilities(self) -> PolymarketAdapterCapabilities:
            return PolymarketAdapterCapabilities(submit=True, reconcile=True)

        def submit(self, payload: dict[str, object]) -> dict[str, object]:
            called["submit"] += 1
            return {"order_id": "ord-from-adapter"}

        def reconcile(self, order_id: str) -> dict[str, object]:
            called["reconcile"] += 1
            assert order_id == "ord-from-adapter"
            return {"status": "open"}

        def cancel(self, order_id: str) -> dict[str, object]:
            raise AssertionError("unexpected cancel")

        def cancel_all(self) -> dict[str, object]:
            raise AssertionError("unexpected cancel_all")

        def heartbeat(self) -> dict[str, object]:
            raise AssertionError("unexpected heartbeat")

    def _fake_build_adapter(config, *, adapter_kind: str = "target"):
        called["factory"] += 1
        assert config.address == "0x1111111111111111111111111111111111111111"
        assert adapter_kind == "target"
        return _FakeAdapter()

    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent_path.write_text("", encoding="utf-8")
    monkeypatch.setattr("src.live.polymarket_executor.build_polymarket_adapter", _fake_build_adapter)

    result = execute_live_order(
        _request(freshness_timestamp=1000.0),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p", passphrase="pp", address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111", runtime_state_dir=str(tmp_path), pre_submit_intent_path=str(intent_path)),
        runtime_control_plane=_ready_runtime_control_plane(now_ts=1001.0),
        now_ts=1001.0,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-from-adapter"
    assert result.reconciliation_status == "open"
    assert called == {"factory": 1, "submit": 1, "reconcile": 1}


def test_executor_blocks_explicit_legacy_adapter_before_submit_on_live_path(monkeypatch) -> None:
    calls = {"factory": 0}

    def _fake_build_adapter(config, *, adapter_kind: str = "target"):
        calls["factory"] += 1
        raise AssertionError("legacy adapter factory should not be reached")

    monkeypatch.setattr("src.live.polymarket_executor.build_polymarket_adapter", _fake_build_adapter)

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            adapter_kind="legacy",
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("legacy_adapter_retired",)
    assert calls == {"factory": 0}


def test_executor_blocks_target_adapter_when_default_live_path_is_not_ready(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    intent_path.write_text("", encoding="utf-8")
    result = execute_live_order(
        _request(freshness_timestamp=1000.0),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            adapter_kind="target",
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(tmp_path),
            pre_submit_intent_path=str(intent_path),
        ),
        runtime_control_plane=_ready_runtime_control_plane(now_ts=1001.0),
        now_ts=1001.0,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("target_adapter_runtime_not_ready",)


def test_executor_wraps_submitter_overrides_behind_legacy_adapter(monkeypatch) -> None:
    called = {"legacy_builder": 0, "submit": 0, "reconcile": 0}

    class _FakeAdapter:
        @property
        def capabilities(self) -> PolymarketAdapterCapabilities:
            return PolymarketAdapterCapabilities(submit=True, reconcile=True)

        def submit(self, payload: dict[str, object]) -> dict[str, object]:
            called["submit"] += 1
            assert payload["client_order_id"] == "cid-1"
            return {"order_id": "ord-legacy-override"}

        def reconcile(self, order_id: str) -> dict[str, object]:
            called["reconcile"] += 1
            assert order_id == "ord-legacy-override"
            return {"status": "matched"}

        def cancel(self, order_id: str) -> dict[str, object]:
            raise AssertionError("unexpected cancel")

        def cancel_all(self) -> dict[str, object]:
            raise AssertionError("unexpected cancel_all")

        def heartbeat(self) -> dict[str, object]:
            raise AssertionError("unexpected heartbeat")

    def _fake_build_legacy_adapter(config, *, submitter=None, reconciler=None):
        called["legacy_builder"] += 1
        assert submitter is not None
        assert reconciler is None
        return _FakeAdapter()

    monkeypatch.setattr("src.live.polymarket_executor.build_legacy_polymarket_adapter", _fake_build_legacy_adapter)

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=lambda payload: {"order_id": "should-not-be-called-directly"},
    )

    assert result.submitted is True
    assert result.order_id == "ord-legacy-override"
    assert result.reconciliation_status == "matched"
    assert called == {"legacy_builder": 1, "submit": 1, "reconcile": 1}


def test_executor_reconciles_submitted_order_status() -> None:
    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-123"}

    def _reconcile(order_id: str) -> dict[str, object]:
        assert order_id == "ord-123"
        return {"status": "open"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p", passphrase="pp", address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111"),
        submitter=_submit,
        reconciler=_reconcile,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-123"
    assert result.reconciliation_status == "open"



def test_executor_does_not_persist_intent_or_call_injected_submitter_when_limit_price_missing(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    submit_calls = {"n": 0}

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    result = execute_live_order(
        _request(limit_price=None, client_order_id="cid-missing-limit"),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(tmp_path),
            pre_submit_intent_path=str(intent_path),
        ),
        submitter=_submit,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("limit_price_required",)
    assert submit_calls["n"] == 0
    assert not intent_path.exists()


def test_executor_does_not_persist_intent_or_call_injected_submitter_when_limit_price_invalid(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    submit_calls = {"n": 0}

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    result = execute_live_order(
        _request(limit_price=1.2, client_order_id="cid-invalid-limit"),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(tmp_path),
            pre_submit_intent_path=str(intent_path),
        ),
        submitter=_submit,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("limit_price_invalid",)
    assert submit_calls["n"] == 0
    assert not intent_path.exists()


def test_executor_appends_intent_lifecycle_rows_for_submit_and_reconcile(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-intent"}

    def _reconcile(order_id: str) -> dict[str, object]:
        assert order_id == "ord-intent"
        return {"status": "matched"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(tmp_path),
            pre_submit_intent_path=str(intent_path),
        ),
        submitter=_submit,
        reconciler=_reconcile,
    )

    rows = [json.loads(line) for line in intent_path.read_text().splitlines()]

    assert result.submitted is True
    assert result.reconciliation_status == "matched"
    assert [row["type"] for row in rows] == [
        "pre_submit_intent",
        "pre_submit_intent_status",
        "pre_submit_intent_status",
    ]
    assert rows[0]["status"] == "pending"
    assert rows[1] == {
        "client_order_id": "cid-1",
        "order_id": "ord-intent",
        "status": "submitted",
        "status_sequence": 1,
        "terminal": False,
        "type": "pre_submit_intent_status",
        "version": 1,
    }
    assert rows[2] == {
        "client_order_id": "cid-1",
        "order_id": "ord-intent",
        "reconciliation_status": "matched",
        "status": "reconciled_terminal",
        "status_sequence": 2,
        "terminal": True,
        "type": "pre_submit_intent_status",
        "version": 1,
    }



def test_executor_appends_reconcile_error_intent_lifecycle_row(tmp_path) -> None:
    intent_path = tmp_path / "pre_submit_intents.jsonl"

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-intent-error"}

    def _reconcile(order_id: str) -> dict[str, object]:
        raise RuntimeError("boom")

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            runtime_state_dir=str(tmp_path),
            pre_submit_intent_path=str(intent_path),
        ),
        submitter=_submit,
        reconciler=_reconcile,
    )

    rows = [json.loads(line) for line in intent_path.read_text().splitlines()]

    assert result.submitted is True
    assert result.reconciliation_status is None
    assert rows[-1] == {
        "client_order_id": "cid-1",
        "order_id": "ord-intent-error",
        "reason": "reconcile_error",
        "status": "reconcile_error",
        "status_sequence": 2,
        "terminal": False,
        "type": "pre_submit_intent_status",
        "version": 1,
    }



def test_executor_records_submit_and_reconcile_transitions_in_order_manager() -> None:
    manager = OrderManager()

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        assert payload["client_order_id"] == "cid-1"
        return {"order_id": "ord-managed"}

    def _reconcile(order_id: str) -> dict[str, object]:
        assert order_id == "ord-managed"
        return {"status": "open"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        reconciler=_reconcile,
        order_manager=manager,
    )

    tracked = manager.get("ord-managed")

    assert result.submitted is True
    assert result.order_id == "ord-managed"
    assert tracked is not None
    assert tracked.client_order_id == "cid-1"
    assert tracked.lifecycle_state == "open"
    assert tracked.terminal is False
    assert manager.active_order_ids() == ("ord-managed",)


def test_executor_blocks_runtime_control_plane_equivalent_order_before_submit() -> None:
    control_plane = RuntimeControlPlane()
    control_plane.record_submitted(
        "ord-existing",
        intent=RuntimeOrderIntent(
            market_id="m-safe",
            token_id="token-1",
            side="buy",
            limit_price=0.5,
            client_order_id="cid-existing",
        ),
        notional=2.0,
        adapter_kind="target",
    )
    submit_calls = {"n": 0}

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        submit_calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    result = execute_live_order(
        _request(limit_price=0.5),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        runtime_control_plane=control_plane,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("equivalent_open_order_active",)
    assert submit_calls["n"] == 0


def test_executor_records_successful_submit_and_reconcile_through_runtime_control_plane() -> None:
    control_plane = RuntimeControlPlane()

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-runtime"}

    def _reconcile(order_id: str) -> dict[str, object]:
        assert order_id == "ord-runtime"
        return {"status": "open"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        reconciler=_reconcile,
        runtime_control_plane=control_plane,
    )

    managed = control_plane.order_manager.get("ord-runtime")
    snapshot = control_plane.order_state_machine.get("ord-runtime")

    assert result.submitted is True
    assert result.order_id == "ord-runtime"
    assert result.reconciliation_status == "open"
    assert managed.lifecycle_state == "open"
    assert snapshot.state == "open"


def test_executor_returns_controlled_result_when_runtime_control_reconcile_fails_after_submit() -> None:
    control_plane = RuntimeControlPlane()
    guard_state = ExecutionBurstGuardState()

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-runtime-fail"}

    def _reconcile(order_id: str) -> dict[str, object]:
        assert order_id == "ord-runtime-fail"
        return {"status": "mystery_live_status"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        reconciler=_reconcile,
        runtime_control_plane=control_plane,
        guard_state=guard_state,
    )

    managed = control_plane.order_manager.get("ord-runtime-fail")

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-runtime-fail"
    assert result.reconciliation_status == "mystery_live_status"
    assert result.reasons == ("runtime_control_plane_reconcile_error",)
    assert managed.lifecycle_state == "submitted"
    assert guard_state.reconcile_error_streak == 1


def test_executor_does_not_double_register_when_order_manager_matches_runtime_control_plane() -> None:
    control_plane = RuntimeControlPlane()

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-shared"}

    def _reconcile(order_id: str) -> dict[str, object]:
        return {"status": "open"}

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        reconciler=_reconcile,
        order_manager=control_plane.order_manager,
        runtime_control_plane=control_plane,
    )

    assert result.submitted is True
    assert control_plane.order_manager.active_order_ids() == ("ord-shared",)



def test_executor_keeps_submitted_order_tracked_when_reconcile_errors() -> None:
    manager = OrderManager()

    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-err"}

    def _reconcile(order_id: str) -> dict[str, object]:
        raise RuntimeError("boom")

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(
            enabled=True,
            mode="live_canary",
            dry_run=False,
            api_key="k",
            private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        ),
        submitter=_submit,
        reconciler=_reconcile,
        order_manager=manager,
    )

    tracked = manager.get("ord-err")

    assert result.submitted is True
    assert result.order_id == "ord-err"
    assert result.reconciliation_status is None
    assert tracked is not None
    assert tracked.lifecycle_state == "submitted"
    assert tracked.terminal is False
    assert manager.active_order_ids() == ("ord-err",)



def test_build_polymarket_submitter_sets_idempotency_header() -> None:
    calls: list[tuple[str, str, dict[str, str], str | None]] = []

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        payload = body.decode("utf-8") if body else None
        calls.append((method, url, headers, payload))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            return {"order_id": "ord-9"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            clob_base="https://clob.polymarket.com",
            api_key="api-k",
            private_key="pk-k",
            passphrase="pass-k",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            requester=_requester,
            client_factory=_fake_client_factory,
        )
    )

    response = submitter(
        {
            "market_id": "m-safe",
            "token_id": "tok-1",
            "side": "buy",
            "notional": 2.0,
            "client_order_id": "cid-xyz",
            "limit_price": 0.5,
        }
    )

    assert response["order_id"] == "ord-9"
    assert calls[0][0] == "GET"
    assert calls[1][0] == "POST"
    assert calls[1][1].endswith("/order")
    headers = calls[1][2]
    assert headers["X-Idempotency-Key"] == "cid-xyz"
    assert headers["POLY_API_KEY"] == "api-k"
    assert headers["POLY_TIMESTAMP"]
    assert headers["POLY_SIGNATURE"]
    assert headers["POLY_PASSPHRASE"] == "pass-k"
    assert headers["POLY_ADDRESS"] == "0x1111111111111111111111111111111111111111"
    assert "POLYMARKET-PRIVATE-KEY" not in headers


def test_executor_keeps_submission_but_marks_reconcile_error() -> None:
    def _submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-err"}

    def _reconcile(order_id: str) -> dict[str, object]:
        raise RuntimeError("boom")

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p", passphrase="pp", address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111"),
        submitter=_submit,
        reconciler=_reconcile,
    )

    assert result.submitted is True
    assert result.status == "submitted"
    assert result.order_id == "ord-err"
    assert result.reconciliation_status is None
    assert "reconcile_error" in result.reasons


def test_build_polymarket_submitter_retries_transient_failures() -> None:
    calls = {"post": 0, "get": 0}

    def _flaky_requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET":
            calls["get"] += 1
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        calls["post"] += 1
        if calls["post"] < 3:
            raise RuntimeError("transient")
        return {"order_id": "ord-retry"}

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="pk-k",
            passphrase="pass-k",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            requester=_flaky_requester,
            client_factory=_fake_client_factory,
            submit_max_attempts=3,
            submit_backoff_seconds=0.0,
        )
    )

    payload = {
        "market_id": "m-safe",
        "token_id": "tok-1",
        "side": "buy",
        "notional": 2.0,
        "client_order_id": "cid-retry",
        "limit_price": 0.5,
    }
    response = submitter(payload)

    assert response["order_id"] == "ord-retry"
    assert calls == {"get": 1, "post": 3}


def test_build_polymarket_submitter_adds_signature_headers() -> None:
    captured: dict[str, object] = {}

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET":
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        captured["headers"] = headers
        return {"order_id": "ord-signed"}

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="pk-k",
            passphrase="pass-k",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
            requester=_requester,
            client_factory=_fake_client_factory,
            timestamp_provider=lambda: 1700000000,
        )
    )

    submitter(
        {
            "market_id": "m-safe",
            "token_id": "tok-1",
            "side": "buy",
            "notional": 2.0,
            "client_order_id": "cid-sign",
            "limit_price": 0.5,
        }
    )

    headers = captured["headers"]
    assert headers["POLY_API_KEY"] == "api-k"
    assert headers["POLY_TIMESTAMP"] == "1700000000"
    assert headers["POLY_SIGNATURE"]
    assert headers["POLY_PASSPHRASE"] == "pass-k"
    assert headers["POLY_ADDRESS"] == "0x1111111111111111111111111111111111111111"
    assert "POLYMARKET-PRIVATE-KEY" not in headers


def test_executor_trips_burst_kill_switch_after_repeated_errors() -> None:
    calls = {"n": 0}

    def _always_fail(payload: dict[str, object]) -> dict[str, object]:
        calls["n"] += 1
        raise RuntimeError("submit boom")

    guard = ExecutionBurstGuardState()
    config = PolymarketExecutionConfig(
        enabled=True,
        mode="live_canary",
        dry_run=False,
        api_key="k",
        private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        error_burst_limit=2,
    )

    first = execute_live_order(_request(client_order_id="cid-burst-1"), config=config, submitter=_always_fail, guard_state=guard)
    second = execute_live_order(_request(client_order_id="cid-burst-2"), config=config, submitter=_always_fail, guard_state=guard)
    third = execute_live_order(_request(client_order_id="cid-burst-3"), config=config, submitter=_always_fail, guard_state=guard)

    assert first.status == "error"
    assert second.status == "error"
    assert third.status == "blocked"
    assert "execution_kill_switch_burst" in third.reasons
    assert calls["n"] == 2


def test_submitter_uses_separate_retry_policies_for_submit_and_reconcile() -> None:
    submit_calls = {"n": 0}
    reconcile_calls = {"n": 0}
    market_calls = {"n": 0}

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "POST":
            submit_calls["n"] += 1
            return {"order_id": "ord-ok"}
        if url.endswith("/markets/m-safe"):
            market_calls["n"] += 1
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        reconcile_calls["n"] += 1
        if reconcile_calls["n"] < 4:
            raise RuntimeError("reconcile transient")
        return {"status": "open"}

    cfg = PolymarketSubmitterConfig(
        api_key="api-k",
        private_key="pk-k",
        passphrase="pass-k",
        address="0x1111111111111111111111111111111111111111",
        l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        requester=_requester,
        client_factory=_fake_client_factory,
        submit_max_attempts=1,
        reconcile_max_attempts=4,
        submit_backoff_seconds=0.0,
        reconcile_backoff_seconds=0.0,
    )
    submitter = build_polymarket_submitter(cfg)
    reconciler = build_polymarket_reconciler(cfg)

    submit_resp = submitter(
        {
            "market_id": "m-safe",
            "token_id": "tok-1",
            "side": "buy",
            "notional": 2.0,
            "client_order_id": "cid-split",
            "limit_price": 0.5,
        }
    )
    reconcile_resp = reconciler("ord-ok")

    assert submit_resp["order_id"] == "ord-ok"
    assert reconcile_resp["status"] == "open"
    assert submit_calls["n"] == 1
    assert market_calls["n"] == 1
    assert reconcile_calls["n"] == 4


def test_executor_surfaces_error_taxonomy_reason_from_submitter() -> None:
    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        raise SubmitterRequestError(kind="rate_limited")

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p", passphrase="pp", address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111"),
        submitter=_submitter,
    )

    assert result.submitted is False
    assert result.status == "error"
    assert "submit_rate_limited" in result.reasons


def test_executor_treats_min_order_size_failure_as_pre_submit_block() -> None:
    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        raise SubmitterRequestError(kind="order_size_below_minimum", retriable=False)

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p", passphrase="pp", address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111"),
        submitter=_submitter,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("order_size_below_minimum",)


def test_executor_treats_book_lookup_failures_as_pre_submit_block() -> None:
    def _submitter(payload: dict[str, object]) -> dict[str, object]:
        raise SubmitterRequestError(kind="book_unavailable", retriable=False)

    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=False, api_key="k", private_key="p", passphrase="pp", address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111"),
        submitter=_submitter,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("book_unavailable",)


def test_executor_auto_cooldown_untrips_after_window() -> None:
    guard = ExecutionBurstGuardState()
    config = PolymarketExecutionConfig(
        enabled=True,
        mode="live_canary",
        dry_run=False,
        api_key="k",
        private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        error_burst_limit=2,
        error_cooldown_seconds=60.0,
    )

    def _always_fail(payload: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("submit boom")

    first = execute_live_order(_request(client_order_id="cid-cooldown-1"), config=config, submitter=_always_fail, guard_state=guard, now_ts=1000.0)
    second = execute_live_order(_request(client_order_id="cid-cooldown-2"), config=config, submitter=_always_fail, guard_state=guard, now_ts=1001.0)
    blocked = execute_live_order(_request(client_order_id="cid-cooldown-3"), config=config, submitter=_always_fail, guard_state=guard, now_ts=1020.0)

    def _ok_submit(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-ok"}

    def _ok_reconcile(order_id: str) -> dict[str, object]:
        return {"status": "open"}

    recovered = execute_live_order(
        _request(client_order_id="cid-cooldown-recovered"),
        config=config,
        submitter=_ok_submit,
        reconciler=_ok_reconcile,
        guard_state=guard,
        now_ts=1062.0,
    )

    assert first.status == "error"
    assert second.status == "error"
    assert "execution_kill_switch_burst" in blocked.reasons
    assert recovered.status == "submitted"
    assert recovered.submitted is True


def test_executor_force_block_overrides_other_modes() -> None:
    result = execute_live_order(
        _request(),
        config=PolymarketExecutionConfig(enabled=True, mode="live_canary", dry_run=True, api_key="k", private_key="p"),
        force_block=True,
    )

    assert result.submitted is False
    assert result.status == "blocked"
    assert result.reasons == ("execution_kill_switch_forced",)


def test_executor_tracks_submit_and_reconcile_streaks_separately() -> None:
    guard = ExecutionBurstGuardState()
    config = PolymarketExecutionConfig(
        enabled=True,
        mode="live_canary",
        dry_run=False,
        api_key="k",
        private_key="p",
            passphrase="pp",
            address="0x1111111111111111111111111111111111111111",
            l1_private_key="0x1111111111111111111111111111111111111111111111111111111111111111",
        error_burst_limit=5,
    )

    def _submit_fails(payload: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("submit down")

    first = execute_live_order(_request(client_order_id="cid-streak-submit"), config=config, submitter=_submit_fails, guard_state=guard)
    assert first.status == "error"
    assert guard.error_streak == 1
    assert guard.submit_error_streak == 1
    assert guard.reconcile_error_streak == 0

    def _submit_ok(payload: dict[str, object]) -> dict[str, object]:
        return {"order_id": "ord-1"}

    def _reconcile_fails(order_id: str) -> dict[str, object]:
        raise RuntimeError("reconcile down")

    second = execute_live_order(
        _request(client_order_id="cid-streak-reconcile"),
        config=config,
        submitter=_submit_ok,
        reconciler=_reconcile_fails,
        guard_state=guard,
    )
    assert second.status == "submitted"
    assert "reconcile_error" in second.reasons
    assert guard.error_streak == 2
    assert guard.submit_error_streak == 0
    assert guard.reconcile_error_streak == 1

    def _reconcile_ok(order_id: str) -> dict[str, object]:
        return {"status": "open"}

    third = execute_live_order(
        _request(client_order_id="cid-streak-ok"),
        config=config,
        submitter=_submit_ok,
        reconciler=_reconcile_ok,
        guard_state=guard,
    )
    assert third.status == "submitted"
    assert guard.error_streak == 0
    assert guard.submit_error_streak == 0
    assert guard.reconcile_error_streak == 0
