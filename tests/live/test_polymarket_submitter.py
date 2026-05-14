from __future__ import annotations

import builtins
from contextlib import contextmanager
import json
import sys
from types import ModuleType, SimpleNamespace

import pytest

import src.live.polymarket_submitter as polymarket_submitter
from src.live.polymarket_submitter import (
    PolymarketSubmitterConfig,
    SubmitterRequestError,
    build_polymarket_reconciler,
    build_polymarket_submitter,
    build_target_polymarket_cancel_all,
    build_target_polymarket_canceler,
    build_target_polymarket_heartbeat,
    build_target_polymarket_reconciler,
    build_target_polymarket_submitter,
)

SIGNER_ADDRESS = "0x1111111111111111111111111111111111111111"
FUNDER_ADDRESS = "0x2222222222222222222222222222222222222222"
OTHER_ADDRESS = "0x3333333333333333333333333333333333333333"
L1_PRIVATE_KEY = "0xaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "market_id": "m-safe",
        "token_id": "tok-1",
        "side": "buy",
        "notional": 2.0,
        "client_order_id": "cid-1",
        "limit_price": 0.5,
    }
    payload.update(overrides)
    return payload


def _requester_config(**overrides: object) -> PolymarketSubmitterConfig:
    params = {
        "api_key": "***",
        "private_key": "api-secret",
        "passphrase": "pass-k",
        "address": SIGNER_ADDRESS,
        "l1_private_key": L1_PRIVATE_KEY,
        "client_factory": lambda _config: SimpleNamespace(
            get_midpoint=lambda token_id: {"mid": 0.5},
            get_balance_allowance=lambda params=None: {"balance": "10000000", "allowances": {}},
            get_order_book=lambda token_id: {"min_order_size": "1", "tick_size": "0.001"},
            create_order=lambda order_args, options=None: order_args,
            get_order=lambda order_id: {"status": "open"},
        ),
    }
    params.update(overrides)
    return PolymarketSubmitterConfig(**params)


def _install_fake_py_clob_client(monkeypatch, *, signer_address: str = SIGNER_ADDRESS) -> dict[str, object]:
    captured: dict[str, object] = {}

    package_mod = ModuleType("py_clob_client")
    package_mod.__path__ = []
    client_mod = ModuleType("py_clob_client.client")
    clob_types_mod = ModuleType("py_clob_client.clob_types")
    signer_mod = ModuleType("py_clob_client.signer")

    class FakeApiCreds:
        def __init__(self, api_key: str, api_secret: str, api_passphrase: str) -> None:
            self.api_key = api_key
            self.api_secret = api_secret
            self.api_passphrase = api_passphrase

    class FakeClobClient:
        def __init__(self, **kwargs: object) -> None:
            captured["client_init"] = kwargs

        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args: object, options: object = None) -> object:
            return order_args

        def post_order(self, order: object, orderType: object = None, post_only: bool = False) -> dict[str, str]:
            return {"order_id": "ord-1"}

        def get_order(self, order_id: str) -> dict[str, str]:
            return {"status": "open"}

    class FakeSigner:
        def __init__(self, key: str, chain_id: int) -> None:
            captured["signer_init"] = {"key": key, "chain_id": chain_id}

        def address(self) -> str:
            return signer_address

    client_mod.ClobClient = FakeClobClient
    clob_types_mod.ApiCreds = FakeApiCreds
    clob_types_mod.OrderArgs = lambda **kwargs: kwargs
    clob_types_mod.OrderType = SimpleNamespace(GTC="GTC")
    clob_types_mod.AssetType = SimpleNamespace(COLLATERAL="COLLATERAL", CONDITIONAL="CONDITIONAL")
    clob_types_mod.BalanceAllowanceParams = lambda **kwargs: SimpleNamespace(**kwargs)
    signer_mod.Signer = FakeSigner

    monkeypatch.setitem(sys.modules, "py_clob_client", package_mod)
    monkeypatch.setitem(sys.modules, "py_clob_client.client", client_mod)
    monkeypatch.setitem(sys.modules, "py_clob_client.clob_types", clob_types_mod)
    monkeypatch.setitem(sys.modules, "py_clob_client.signer", signer_mod)
    return captured


def _block_py_clob_client_clob_types_import(monkeypatch) -> None:
    real_import = builtins.__import__

    def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "py_clob_client.clob_types":
            raise ModuleNotFoundError("No module named 'py_clob_client.clob_types'")
        return real_import(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", _guarded_import)


@pytest.mark.parametrize(
    "payload",
    [
        _payload(token_id=""),
        _payload(token_id="none"),
        _payload(side="hold"),
        _payload(notional=0.0),
        _payload(notional=float("nan")),
    ],
)
def test_requester_submitter_blocks_invalid_payload_before_http(payload: dict[str, object]) -> None:
    calls = {"n": 0}

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls["n"] += 1
        return {"order_id": "ord-unexpected"}

    submitter = build_polymarket_submitter(_requester_config(requester=_requester))

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(payload)

    assert excinfo.value.kind == "payload_invalid"
    assert calls["n"] == 0


def test_build_polymarket_submitter_requires_l1_private_key_for_clob_client(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)

    with pytest.raises(SubmitterRequestError) as excinfo:
        build_polymarket_submitter(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=SIGNER_ADDRESS,
            )
        )

    assert excinfo.value.kind == "l1_private_key_missing"


def test_build_polymarket_submitter_blocks_resting_order_mode_when_lifecycle_readiness_is_required() -> None:
    with pytest.raises(SubmitterRequestError) as excinfo:
        build_polymarket_submitter(
            _requester_config(
                require_resting_order_lifecycle_readiness=True,
                resting_order_lifecycle_ready=False,
            )
        )

    assert excinfo.value.kind == "resting_order_mode_unsupported"


def test_build_polymarket_submitter_passes_signer_and_funder_split_to_clob_client(monkeypatch) -> None:
    captured = _install_fake_py_clob_client(monkeypatch)

    build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS.upper(),
            funder_address=FUNDER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
        )
    )

    assert captured["signer_init"] == {"key": L1_PRIVATE_KEY, "chain_id": 137}
    client_init = captured["client_init"]
    assert client_init["chain_id"] == 137
    assert client_init["key"] == L1_PRIVATE_KEY
    assert client_init["funder"] == FUNDER_ADDRESS
    creds = client_init["creds"]
    assert creds.api_key == "api-k"
    assert creds.api_secret == "api-secret"
    assert creds.api_passphrase == "pass-k"


def test_build_polymarket_submitter_rejects_proxy_wallet_without_funder(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)

    with pytest.raises(SubmitterRequestError) as excinfo:
        build_polymarket_submitter(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=SIGNER_ADDRESS,
                l1_private_key=L1_PRIVATE_KEY,
                signature_type=2,
            )
        )

    assert excinfo.value.kind == "funder_address_missing"


def test_build_polymarket_submitter_rejects_proxy_wallet_with_signer_funder(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)

    with pytest.raises(SubmitterRequestError) as excinfo:
        build_polymarket_submitter(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=SIGNER_ADDRESS,
                funder_address=SIGNER_ADDRESS,
                l1_private_key=L1_PRIVATE_KEY,
                signature_type=2,
            )
        )

    assert excinfo.value.kind == "funder_matches_signer"


def test_build_polymarket_submitter_rejects_signer_address_mismatch(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch, signer_address=SIGNER_ADDRESS)

    with pytest.raises(SubmitterRequestError) as excinfo:
        build_polymarket_submitter(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=OTHER_ADDRESS,
                l1_private_key=L1_PRIVATE_KEY,
            )
        )

    assert excinfo.value.kind == "signer_address_mismatch"


def test_signed_submitter_posts_http_order_with_idempotency_header(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)
    calls: list[tuple[str, str, dict[str, str], object | None]] = []

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        payload = body.decode("utf-8") if body else None
        calls.append((method, url, headers, payload))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            return {"order_id": "ord-transport"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
        )
    )

    response = submitter(_payload())

    assert response["order_id"] == "ord-transport"
    assert len(calls) == 2
    assert calls[0][0] == "GET"
    assert calls[1][0] == "POST"
    post_headers = calls[1][2]
    assert post_headers["X-Idempotency-Key"] == "cid-1"
    assert post_headers["POLY_API_KEY"] == "api-k"
    assert post_headers["POLY_PASSPHRASE"] == "pass-k"
    assert post_headers["POLY_SIGNATURE"]
    assert '"order"' in str(calls[1][3])
    assert '"owner":"api-k"' in str(calls[1][3])


def test_signed_submitter_persists_pre_submit_intent_before_http_order(monkeypatch, tmp_path) -> None:
    _install_fake_py_clob_client(monkeypatch)
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    calls: list[str] = []
    lock_modes: list[str] = []

    @contextmanager
    def _recording_lock(handle, mode: str):
        lock_modes.append(mode)
        yield

    monkeypatch.setattr(polymarket_submitter, "advisory_file_lock", _recording_lock)

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            assert intent_path.exists()
            rows = [json.loads(line) for line in intent_path.read_text().splitlines()]
            assert rows[0]["type"] == "pre_submit_intent"
            assert rows[0]["status"] == "pending"
            assert rows[0]["intent"]["client_order_id"] == "cid-1"
            assert rows[0]["intent"]["token_id"] == "tok-1"
            calls.append("post")
            return {"order_id": "ord-transport"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            require_pre_submit_intent_store=True,
            pre_submit_intent_path=str(intent_path),
        )
    )

    response = submitter(_payload())

    assert response == {"order_id": "ord-transport"}
    assert calls == ["post"]
    assert lock_modes == ["exclusive"]


def test_signed_submitter_blocks_without_required_pre_submit_intent_store(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)
    calls: list[str] = []

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append(method)
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            require_pre_submit_intent_store=True,
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload())

    assert excinfo.value.kind == "pre_submit_intent_store_missing"
    assert calls == ["GET"]


def test_signed_submitter_blocks_duplicate_pre_submit_intent_before_post(monkeypatch, tmp_path) -> None:
    _install_fake_py_clob_client(monkeypatch)
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    post_count = 0

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        nonlocal post_count
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            post_count += 1
            return {"order_id": f"ord-{post_count}"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            require_pre_submit_intent_store=True,
            pre_submit_intent_path=str(intent_path),
        )
    )

    assert submitter(_payload()) == {"order_id": "ord-1"}
    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload())

    assert excinfo.value.kind == "submit_acceptance_uncertain"
    assert post_count == 1


def test_build_polymarket_submitter_delegates_rest_submit_through_legacy_transport(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)
    observed: dict[str, object] = {}

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected transport call {method} {url}")

    def _submit_via_legacy_transport(config, requester, *, retry, order, order_type, client_order_id, post_only=False):
        observed.update(
            {
                "config": config,
                "requester": requester,
                "order": order,
                "order_type": order_type,
                "client_order_id": client_order_id,
                "post_only": post_only,
            }
        )
        return {"order_id": "ord-legacy-transport"}

    monkeypatch.setattr(
        polymarket_submitter,
        "submit_order_via_legacy_rest",
        _submit_via_legacy_transport,
        raising=False,
    )

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
        )
    )

    response = submitter(_payload())

    assert response == {"order_id": "ord-legacy-transport"}
    assert observed["requester"] is _transport
    assert observed["client_order_id"] == "cid-1"
    assert observed["post_only"] is False
    assert observed["order_type"] == "GTC"
    assert isinstance(observed["config"], object)
    assert observed["order"] == {
        "token_id": "tok-1",
        "price": 0.5,
        "size": 4.0,
        "side": "BUY",
        "nonce": observed["order"]["nonce"],
    }



def test_build_polymarket_reconciler_delegates_requester_path_through_legacy_transport(monkeypatch) -> None:
    observed: dict[str, object] = {}

    def _requester(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        raise AssertionError(f"unexpected requester call {method} {url}")

    def _reconcile_via_legacy_transport(config, requester, *, retry, order_id):
        observed.update(
            {
                "config": config,
                "requester": requester,
                "order_id": order_id,
            }
        )
        return {"status": "open"}

    monkeypatch.setattr(
        polymarket_submitter,
        "reconcile_order_via_legacy_rest",
        _reconcile_via_legacy_transport,
        raising=False,
    )

    reconciler = build_polymarket_reconciler(_requester_config(requester=_requester))

    response = reconciler("ord-123")

    assert response == {"status": "open"}
    assert observed["requester"] is _requester
    assert observed["order_id"] == "ord-123"


def test_build_target_polymarket_submitter_blocks_without_runtime_opt_in() -> None:
    with pytest.raises(SubmitterRequestError) as excinfo:
        build_target_polymarket_submitter(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=SIGNER_ADDRESS,
                l1_private_key=L1_PRIVATE_KEY,
                client_factory=lambda _config: SimpleNamespace(),
            )
        )

    assert excinfo.value.kind == "target_adapter_runtime_not_ready"



def test_build_target_polymarket_submitter_uses_sdk_post_order_without_legacy_transport(monkeypatch) -> None:
    calls: list[tuple[str, object]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            calls.append(("create_order", order_args))
            return {"signed": order_args}

        def post_order(self, order, orderType=None, post_only: bool = False) -> dict[str, str]:
            calls.append(("post_order", {"order": order, "orderType": orderType, "post_only": post_only}))
            return {"order_id": "ord-target-sdk"}

        def get_order(self, order_id: str) -> dict[str, str]:
            return {"status": "open"}

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected transport call {method} {url}")

    monkeypatch.setattr(
        polymarket_submitter,
        "submit_order_via_legacy_rest",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy transport should not be used")),
        raising=False,
    )

    submitter = build_target_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
            enable_target_adapter_runtime=True,
        )
    )

    response = submitter(_payload())

    assert response == {"order_id": "ord-target-sdk"}
    assert calls == [
        (
            "create_order",
            {
                "token_id": "tok-1",
                "price": 0.5,
                "size": 4.0,
                "side": "BUY",
                "nonce": calls[0][1]["nonce"],
            },
        ),
        (
            "post_order",
            {
                "order": {"signed": calls[0][1]},
                "orderType": "GTC",
                "post_only": False,
            },
        ),
    ]


def test_build_target_polymarket_reconciler_blocks_without_runtime_opt_in() -> None:
    with pytest.raises(SubmitterRequestError) as excinfo:
        build_target_polymarket_reconciler(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=SIGNER_ADDRESS,
                l1_private_key=L1_PRIVATE_KEY,
                client_factory=lambda _config: SimpleNamespace(),
            )
        )

    assert excinfo.value.kind == "target_adapter_runtime_not_ready"



def test_build_target_polymarket_reconciler_uses_sdk_get_order_without_legacy_transport(monkeypatch) -> None:
    calls: list[str] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            return order_args

        def post_order(self, order, orderType=None, post_only: bool = False) -> dict[str, str]:
            return {"order_id": "ord-target-sdk"}

        def get_order(self, order_id: str) -> dict[str, str]:
            calls.append(order_id)
            return {"status": "filled"}

    monkeypatch.setattr(
        polymarket_submitter,
        "reconcile_order_via_legacy_rest",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("legacy transport should not be used")),
        raising=False,
    )

    reconciler = build_target_polymarket_reconciler(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            requester=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("requester path should not be used")),
            client_factory=lambda _config: _FakeClient(),
            enable_target_adapter_runtime=True,
        )
    )

    response = reconciler("ord-123")

    assert response == {"status": "filled"}
    assert calls == ["ord-123"]


@pytest.mark.parametrize(
    "builder",
    [
        build_target_polymarket_canceler,
        build_target_polymarket_cancel_all,
        build_target_polymarket_heartbeat,
    ],
)
def test_target_lifecycle_control_builders_block_without_runtime_opt_in(builder) -> None:
    with pytest.raises(SubmitterRequestError) as excinfo:
        builder(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=SIGNER_ADDRESS,
                l1_private_key=L1_PRIVATE_KEY,
                client_factory=lambda _config: SimpleNamespace(),
            )
        )

    assert excinfo.value.kind == "target_adapter_runtime_not_ready"



def test_build_target_polymarket_canceler_uses_sdk_cancel_without_legacy_transport() -> None:
    calls: list[str] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            return order_args

        def post_order(self, order, orderType=None, post_only: bool = False) -> dict[str, str]:
            return {"order_id": "ord-target-sdk"}

        def get_order(self, order_id: str) -> dict[str, str]:
            return {"status": "open"}

        def cancel(self, order_id: str) -> dict[str, object]:
            calls.append(order_id)
            return {"canceled": [order_id]}

    canceler = build_target_polymarket_canceler(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            requester=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("requester path should not be used")),
            client_factory=lambda _config: _FakeClient(),
            enable_target_adapter_runtime=True,
        )
    )

    response = canceler("ord-123")

    assert response == {"canceled": ["ord-123"]}
    assert calls == ["ord-123"]



def test_build_target_polymarket_cancel_all_uses_sdk_cancel_all() -> None:
    calls: list[str] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            return order_args

        def post_order(self, order, orderType=None, post_only: bool = False) -> dict[str, str]:
            return {"order_id": "ord-target-sdk"}

        def get_order(self, order_id: str) -> dict[str, str]:
            return {"status": "open"}

        def cancel_all(self) -> dict[str, object]:
            calls.append("cancel_all")
            return {"canceled": ["ord-123", "ord-456"]}

    cancel_all = build_target_polymarket_cancel_all(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            requester=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("requester path should not be used")),
            client_factory=lambda _config: _FakeClient(),
            enable_target_adapter_runtime=True,
        )
    )

    response = cancel_all()

    assert response == {"canceled": ["ord-123", "ord-456"]}
    assert calls == ["cancel_all"]



def test_build_target_polymarket_heartbeat_uses_sdk_post_heartbeat() -> None:
    calls: list[object] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            return order_args

        def post_order(self, order, orderType=None, post_only: bool = False) -> dict[str, str]:
            return {"order_id": "ord-target-sdk"}

        def get_order(self, order_id: str) -> dict[str, str]:
            return {"status": "open"}

        def post_heartbeat(self, heartbeat_id):
            calls.append(heartbeat_id)
            return {"status": "ok", "heartbeat_id": heartbeat_id}

    heartbeat = build_target_polymarket_heartbeat(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            requester=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("requester path should not be used")),
            client_factory=lambda _config: _FakeClient(),
            enable_target_adapter_runtime=True,
        )
    )

    response = heartbeat()

    assert response == {"status": "ok", "heartbeat_id": None}
    assert calls == [None]



def test_signed_submitter_blocks_token_market_mismatch_before_post(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)
    calls: list[tuple[str, str]] = []

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["other-token"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload())

    assert excinfo.value.kind == "token_market_mismatch"
    assert calls == [("GET", "https://gamma-api.polymarket.com/markets/m-safe")]


def test_signed_submitter_blocks_when_market_tokens_cannot_be_verified(monkeypatch) -> None:
    _install_fake_py_clob_client(monkeypatch)
    calls: list[tuple[str, str]] = []

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": []}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload())

    assert excinfo.value.kind == "market_token_unverified"
    assert calls == [("GET", "https://gamma-api.polymarket.com/markets/m-safe")]


def test_signed_submitter_blocks_buy_when_collateral_balance_is_insufficient() -> None:
    calls: list[tuple[str, str]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def get_balance_allowance(self, params) -> dict[str, object]:
            return {"balance": "0", "allowances": {}}

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when collateral is insufficient")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(side="buy", notional=1.0))

    assert excinfo.value.kind == "collateral_balance_insufficient"
    assert calls == [("GET", "https://gamma-api.polymarket.com/markets/m-safe")]


def test_signed_submitter_blocks_marketable_buy_when_collateral_does_not_cover_fee_buffer() -> None:
    calls: list[tuple[str, str]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {
                "min_order_size": "1",
                "tick_size": "0.001",
                "asks": [{"price": "0.5", "size": "20"}],
            }

        def get_balance_allowance(self, params) -> dict[str, object]:
            return {"balance": "1000000", "allowances": {}}

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when marketable buy fee buffer is missing")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(side="buy", notional=1.0, limit_price=0.5, taker_base_fee=400))

    assert excinfo.value.kind == "collateral_balance_insufficient"
    assert calls == [("GET", "https://gamma-api.polymarket.com/markets/m-safe")]


def test_signed_submitter_allows_non_marketable_buy_without_marketable_fee_buffer() -> None:
    calls: list[tuple[str, str]] = []
    create_order_calls: list[dict[str, object]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {
                "min_order_size": "1",
                "tick_size": "0.001",
                "asks": [{"price": "0.51", "size": "20"}],
            }

        def get_balance_allowance(self, params) -> dict[str, object]:
            return {"balance": "1000000", "allowances": {}}

        def create_order(self, order_args, options=None):
            create_order_calls.append(order_args)
            return order_args

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            return {"order_id": "ord-non-marketable-buy"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    response = submitter(_payload(side="buy", notional=1.0, limit_price=0.5, taker_base_fee=400))

    assert response["order_id"] == "ord-non-marketable-buy"
    assert create_order_calls
    assert calls == [
        ("GET", "https://gamma-api.polymarket.com/markets/m-safe"),
        ("POST", "https://clob.polymarket.com/order"),
    ]


def test_signed_submitter_blocks_sell_when_conditional_balance_is_insufficient() -> None:
    calls: list[tuple[str, str]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def get_balance_allowance(self, params) -> dict[str, object]:
            return {"balance": "0", "allowances": {}}

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when conditional balance is insufficient")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(side="sell", notional=1.0))

    assert excinfo.value.kind == "conditional_token_balance_insufficient"
    assert calls == [("GET", "https://gamma-api.polymarket.com/markets/m-safe")]


@pytest.mark.parametrize(
    ("side", "expected_kind", "expected_asset_type", "expected_token_id"),
    [
        ("buy", "collateral_balance_insufficient", "COLLATERAL", None),
        ("sell", "conditional_token_balance_insufficient", "CONDITIONAL", "tok-1"),
    ],
)
def test_signed_submitter_uses_fake_client_balance_checks_without_clob_types(
    monkeypatch,
    side: str,
    expected_kind: str,
    expected_asset_type: str,
    expected_token_id: str | None,
) -> None:
    _block_py_clob_client_clob_types_import(monkeypatch)
    calls: list[tuple[str, str]] = []
    balance_params: list[object] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.5}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def get_balance_allowance(self, params) -> dict[str, object]:
            balance_params.append(params)
            return {"balance": "0", "allowances": {}}

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when balance is insufficient")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(side=side, notional=1.0))

    assert excinfo.value.kind == expected_kind
    assert calls == [("GET", "https://gamma-api.polymarket.com/markets/m-safe")]
    assert len(balance_params) == 1
    params = balance_params[0]
    assert getattr(params, "asset_type") == expected_asset_type
    assert getattr(params, "token_id") == expected_token_id
    assert getattr(params, "signature_type") == 0


def test_build_polymarket_submitter_keeps_real_client_path_fail_closed_when_clob_types_missing(monkeypatch) -> None:
    _block_py_clob_client_clob_types_import(monkeypatch)

    with pytest.raises(SubmitterRequestError) as excinfo:
        build_polymarket_submitter(
            PolymarketSubmitterConfig(
                api_key="api-k",
                private_key="api-secret",
                passphrase="pass-k",
                address=SIGNER_ADDRESS,
                l1_private_key=L1_PRIVATE_KEY,
            )
        )

    assert excinfo.value.kind == "client_dependency_missing"


def test_signed_submitter_accepts_order_book_summary_objects() -> None:
    calls: list[tuple[str, str]] = []
    create_order_calls: list[object] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> object:
            return SimpleNamespace(min_order_size="5", tick_size="0.001")

        def create_order(self, order_args, options=None):
            create_order_calls.append(order_args)
            return order_args

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            return {"order_id": "ord-book-object"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    response = submitter(_payload(side="buy", notional=1.0, limit_price=0.2))

    assert response["order_id"] == "ord-book-object"
    assert create_order_calls
    assert calls == [
        ("GET", "https://gamma-api.polymarket.com/markets/m-safe"),
        ("POST", "https://clob.polymarket.com/order"),
    ]


def test_signed_submitter_uses_explicit_limit_price_when_provided() -> None:
    create_order_calls: list[dict[str, object]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            create_order_calls.append(order_args)
            return order_args

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            return {"order_id": "ord-limit"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    submitter(_payload(side="buy", notional=1.0, limit_price=0.123))

    assert create_order_calls
    assert create_order_calls[0]["price"] == pytest.approx(0.123)


def test_signed_submitter_requires_limit_price_without_fetching_midpoint() -> None:
    midpoint_calls = {"n": 0}
    transport_calls = {"n": 0}

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            midpoint_calls["n"] += 1
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            raise AssertionError("balance lookup should not run when limit_price is missing")

        def get_order_book(self, token_id: str) -> dict[str, object]:
            raise AssertionError("book lookup should not run when limit_price is missing")

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when limit_price is missing")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        transport_calls["n"] += 1
        raise AssertionError("transport should not run when limit_price is missing")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(limit_price=None))

    assert excinfo.value.kind == "limit_price_required"
    assert midpoint_calls["n"] == 0
    assert transport_calls["n"] == 0


def test_signed_submitter_rounds_sell_limit_price_up_to_tick() -> None:
    create_order_calls: list[dict[str, object]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            create_order_calls.append(order_args)
            return order_args

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            return {"order_id": "ord-rounded-sell"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    submitter(_payload(side="sell", notional=0.32, limit_price=0.031146))

    assert create_order_calls
    assert create_order_calls[0]["price"] == pytest.approx(0.032)


def test_signed_submitter_rejects_sell_limit_price_that_would_round_worse() -> None:
    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when price would round below sell limit")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(side="sell", notional=0.5, limit_price=0.9996))

    assert excinfo.value.kind == "payload_invalid"


def test_signed_submitter_rejects_buy_limit_price_that_would_round_worse() -> None:
    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "1", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when price would round above buy limit")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(side="buy", notional=0.5, limit_price=0.0004))

    assert excinfo.value.kind == "payload_invalid"


@pytest.mark.parametrize(
    ("signature_type", "expected_nonce"),
    [
        (0, None),
        (2, 0),
    ],
)
def test_signed_submitter_uses_wallet_compatible_nonce(signature_type: int, expected_nonce: int | None) -> None:
    create_order_calls: list[dict[str, object]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "5", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            create_order_calls.append(order_args)
            return order_args

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            return {"order_id": "ord-nonce"}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            signature_type=signature_type,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    submitter(_payload(side="buy", notional=1.0, client_order_id="cid-wallet-nonce", limit_price=0.2))

    assert create_order_calls
    nonce = create_order_calls[0]["nonce"]
    if expected_nonce is None:
        assert nonce != 0
    else:
        assert nonce == expected_nonce


def test_signed_submitter_blocks_when_order_size_is_below_book_minimum() -> None:
    calls: list[tuple[str, str]] = []

    class _FakeClient:
        def get_midpoint(self, token_id: str) -> dict[str, float]:
            return {"mid": 0.2}

        def get_balance_allowance(self, params=None) -> dict[str, object]:
            return {"balance": "10000000", "allowances": {}}

        def get_order_book(self, token_id: str) -> dict[str, object]:
            return {"min_order_size": "5", "tick_size": "0.001"}

        def create_order(self, order_args, options=None):
            raise AssertionError("create_order should not run when order size is below minimum")

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        calls.append((method, url))
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            client_factory=lambda _config: _FakeClient(),
        )
    )

    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload(side="buy", notional=0.5))

    assert excinfo.value.kind == "order_size_below_minimum"
    assert calls == [("GET", "https://gamma-api.polymarket.com/markets/m-safe")]


def test_signed_submitter_blocks_retry_after_accepted_timeout_as_uncertain(monkeypatch, tmp_path) -> None:
    _install_fake_py_clob_client(monkeypatch)
    intent_path = tmp_path / "pre_submit_intents.jsonl"
    post_count = 0

    def _transport(method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: float):
        nonlocal post_count
        if method == "GET" and url.endswith("/markets/m-safe"):
            return {"id": "m-safe", "clobTokenIds": ["tok-1"]}
        if method == "POST" and url.endswith("/order"):
            post_count += 1
            raise TimeoutError("accepted internally but response timed out")
        raise AssertionError(f"unexpected request {method} {url}")

    submitter = build_polymarket_submitter(
        PolymarketSubmitterConfig(
            api_key="api-k",
            private_key="api-secret",
            passphrase="pass-k",
            address=SIGNER_ADDRESS,
            l1_private_key=L1_PRIVATE_KEY,
            transport_requester=_transport,
            require_pre_submit_intent_store=True,
            pre_submit_intent_path=str(intent_path),
            submit_max_attempts=1,
        )
    )

    with pytest.raises(SubmitterRequestError) as first_excinfo:
        submitter(_payload())
    with pytest.raises(SubmitterRequestError) as excinfo:
        submitter(_payload())

    assert first_excinfo.value.kind == "network_timeout"
    assert excinfo.value.kind == "submit_acceptance_uncertain"
    assert post_count == 1
