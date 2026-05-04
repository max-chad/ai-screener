from __future__ import annotations

from pathlib import Path

from src.live.polymarket_capability_probe import probe_polymarket_capabilities

REPO_ROOT = Path(__file__).resolve().parents[2]
_SDK_MODULES = {
    "py_clob_client.client",
    "py_clob_client.signer",
    "py_clob_client.clob_types",
}


def _importer_for(available_modules: set[str]):
    def _importer(module_name: str) -> object:
        if module_name in available_modules:
            return object()
        raise ModuleNotFoundError(module_name)

    return _importer


def _write_repo_fixture(
    repo_root: Path,
    *,
    dependency_spec: str,
    submitter_source: str,
    legacy_transport_source: str | None = None,
    adapter_protocol_source: str | None = None,
    adapter_factory_source: str | None = None,
    legacy_adapter_source: str | None = None,
    target_adapter_source: str | None = None,
    order_manager_source: str | None = None,
    ws_user_channel_source: str | None = None,
    heartbeat_watchdog_source: str | None = None,
    ws_market_data_source: str | None = None,
    order_state_machine_source: str | None = None,
    runtime_control_plane_source: str | None = None,
    polymarket_executor_source: str | None = None,
    run_cycle_source: str | None = None,
) -> None:
    (repo_root / "src/live").mkdir(parents=True)
    (repo_root / "pyproject.toml").write_text(
        "\n".join(
            [
                "[project]",
                'name = "probe-fixture"',
                'version = "0.1.0"',
                "dependencies = [",
                f'    "{dependency_spec}",',
                "]",
                "",
            ]
        ),
        encoding="utf-8",
    )
    (repo_root / "src/live/polymarket_submitter.py").write_text(submitter_source, encoding="utf-8")
    if legacy_transport_source is not None:
        (repo_root / "src/live/polymarket_legacy_transport.py").write_text(
            legacy_transport_source,
            encoding="utf-8",
        )
    if adapter_protocol_source is not None:
        (repo_root / "src/live/polymarket_adapter_protocol.py").write_text(
            adapter_protocol_source,
            encoding="utf-8",
        )
    if adapter_factory_source is not None:
        (repo_root / "src/live/polymarket_adapter_factory.py").write_text(
            adapter_factory_source,
            encoding="utf-8",
        )
    if legacy_adapter_source is not None:
        (repo_root / "src/live/polymarket_legacy_adapter.py").write_text(
            legacy_adapter_source,
            encoding="utf-8",
        )
    if target_adapter_source is not None:
        (repo_root / "src/live/polymarket_target_adapter.py").write_text(
            target_adapter_source,
            encoding="utf-8",
        )
    if order_manager_source is not None:
        (repo_root / "src/live/order_manager.py").write_text(
            order_manager_source,
            encoding="utf-8",
        )
    if ws_user_channel_source is not None:
        (repo_root / "src/live/ws_user_channel.py").write_text(
            ws_user_channel_source,
            encoding="utf-8",
        )
    if heartbeat_watchdog_source is not None:
        (repo_root / "src/live/heartbeat_watchdog.py").write_text(
            heartbeat_watchdog_source,
            encoding="utf-8",
        )
    if ws_market_data_source is not None:
        (repo_root / "src/live/ws_market_data.py").write_text(
            ws_market_data_source,
            encoding="utf-8",
        )
    if order_state_machine_source is not None:
        (repo_root / "src/live/order_state_machine.py").write_text(
            order_state_machine_source,
            encoding="utf-8",
        )
    if runtime_control_plane_source is not None:
        (repo_root / "src/live/runtime_control_plane.py").write_text(
            runtime_control_plane_source,
            encoding="utf-8",
        )
    if polymarket_executor_source is not None:
        (repo_root / "src/live/polymarket_executor.py").write_text(
            polymarket_executor_source,
            encoding="utf-8",
        )
    if run_cycle_source is not None:
        (repo_root / "src/run_cycle.py").write_text(run_cycle_source, encoding="utf-8")


def _legacy_submitter_source() -> str:
    return """
def build_polymarket_submitter(config):
    return lambda payload: {"ok": True}
"""


def _legacy_transport_source() -> str:
    return """
def _auth_headers(config, *, method, path, body, idempotency_key=None):
    return {
        "POLY_SIGNATURE": "sig",
        "POLY_API_KEY": "key",
    }


def submit_order_via_legacy_rest(config, requester, *, retry, order, order_type, client_order_id, post_only=False):
    order_path = "/order"
    headers = _auth_headers(config, method="POST", path=order_path, body=b"{}", idempotency_key=client_order_id)
    return {"headers": headers}


def reconcile_order_via_legacy_rest(config, requester, *, retry, order_id):
    order_path = f"/orders/{order_id}"
    headers = _auth_headers(config, method="GET", path=order_path, body=None, idempotency_key=None)
    return {"headers": headers}
"""


def _target_submitter_source() -> str:
    return """
def build_polymarket_submitter(config):
    return lambda payload: {"ok": True}
"""


def _adapter_protocol_source() -> str:
    return """
class PolymarketAdapterProtocol:
    pass
"""


def _adapter_factory_source() -> str:
    return """
def build_polymarket_adapter(config, *, adapter_kind="legacy"):
    return {"adapter_kind": adapter_kind}
"""


def _legacy_adapter_source() -> str:
    return """
LEGACY_POLYMARKET_ADAPTER_CAPABILITIES = PolymarketAdapterCapabilities(
    submit=True,
    reconcile=True,
    cancel=False,
    cancel_all=False,
    heartbeat=False,
)


class LegacyPolymarketAdapter:
    pass
"""


def _target_adapter_source(
    *,
    submit: bool = False,
    reconcile: bool = False,
    cancel: bool = False,
    cancel_all: bool = False,
    heartbeat: bool = False,
) -> str:
    return f"""
TARGET_POLYMARKET_ADAPTER_CAPABILITIES = PolymarketAdapterCapabilities(
    submit={submit},
    reconcile={reconcile},
    cancel={cancel},
    cancel_all={cancel_all},
    heartbeat={heartbeat},
)


class TargetPolymarketAdapter:
    pass
"""


def _order_manager_source(*, seeded: bool = True) -> str:
    return f"""
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class OrderManagerSubstrateCapabilities:
    open_order_ledger: bool = {seeded}
    terminal_state_tracking: bool = {seeded}
    cancel_request_tracking: bool = {seeded}


ORDER_MANAGER_SUBSTRATE_CAPABILITIES = OrderManagerSubstrateCapabilities(
    open_order_ledger={seeded},
    terminal_state_tracking={seeded},
    cancel_request_tracking={seeded},
)


class OrderManager:
    pass
"""


def _ws_user_channel_source() -> str:
    return """
class PolymarketUserChannel:
    pass
"""


def _heartbeat_watchdog_source() -> str:
    return """
class HeartbeatWatchdog:
    pass
"""


def _ws_market_data_source() -> str:
    return """
class PolymarketMarketDataChannel:
    pass
"""


def _order_state_machine_source() -> str:
    return """
class OrderStateMachine:
    pass
"""


def _runtime_control_plane_source(
    *,
    open_order_dedupe: bool = True,
    heartbeat_gate: bool = True,
    cancel_replace_guard: bool = True,
    cancel_all_guard: bool = True,
    reconnect_reconciliation_guard: bool = True,
    active_notional_cap_guard: bool = True,
) -> str:
    return f"""
from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class RuntimeControlPlaneCapabilities:
    open_order_dedupe: bool = {open_order_dedupe}
    heartbeat_gate: bool = {heartbeat_gate}
    cancel_replace_guard: bool = {cancel_replace_guard}
    cancel_all_guard: bool = {cancel_all_guard}
    reconnect_reconciliation_guard: bool = {reconnect_reconciliation_guard}
    active_notional_cap_guard: bool = {active_notional_cap_guard}


RUNTIME_CONTROL_PLANE_CAPABILITIES = RuntimeControlPlaneCapabilities(
    open_order_dedupe={open_order_dedupe},
    heartbeat_gate={heartbeat_gate},
    cancel_replace_guard={cancel_replace_guard},
    cancel_all_guard={cancel_all_guard},
    reconnect_reconciliation_guard={reconnect_reconciliation_guard},
    active_notional_cap_guard={active_notional_cap_guard},
)


class RuntimeControlPlane:
    def readiness_blockers(self):
        return ()

    def request_cancel_replace(self):
        pass

    def mark_reconnect_required(self):
        pass

    def complete_reconnect_sync(self):
        pass

    def _active_notional_cap_reasons(self):
        return ()
"""


def _executor_source(*, wired: bool = True) -> str:
    if not wired:
        return """
def execute_live_order(request, *, config):
    return None
"""
    return """
def execute_live_order(request, *, config, runtime_control_plane=None):
    if runtime_control_plane is not None and getattr(config, "require_runtime_control_plane_readiness", False):
        runtime_control_plane.readiness_blockers()
    if runtime_control_plane is not None:
        decision = runtime_control_plane.evaluate_submit(request)
        runtime_control_plane.record_submitted("order-id", intent=request, notional=1.0, adapter_kind="target")
        runtime_control_plane.apply_reconcile("order-id", {"status": "open"})
    return decision
"""


def _run_cycle_source(*, injected: bool = True, enable_target_adapter_runtime: bool | None = None) -> str:
    target_runtime_line = ""
    if enable_target_adapter_runtime is not None:
        target_runtime_line = f"enable_target_adapter_runtime: bool = {enable_target_adapter_runtime!r}\n"
    if not injected:
        return f"""
{target_runtime_line}def run_single_cycle(config):
    execute_live_order(request, config=config)
"""
    return f"""
{target_runtime_line}from src.live.runtime_control_plane import RuntimeControlPlane


def run_single_cycle(config):
    runtime_control_plane = RuntimeControlPlane() if config.enable_live else None
    execute_live_order(request, config=config, runtime_control_plane=runtime_control_plane)
"""



def test_probe_reports_current_repo_target_ready_after_legacy_runtime_retirement() -> None:
    report = probe_polymarket_capabilities(REPO_ROOT, importer=_importer_for(set(_SDK_MODULES)))

    assert report.client_import_available is True
    assert report.signer_import_available is True
    assert report.clob_types_import_available is True
    assert report.manual_rest_signing_in_submitter is False
    assert report.manual_rest_signing_in_legacy_transport is True
    assert report.legacy_dependency_pin_present is False
    assert report.mode == "target_ready"
    assert report.readiness.stage == "runtime_control_plane_seeded"
    assert report.readiness.adapter_seam_present is True
    assert report.readiness.legacy_transport_active is False
    assert report.readiness.legacy_transport_isolated is True
    assert report.readiness.target_adapter_present is True
    assert report.readiness.target_submit_supported is True
    assert report.readiness.target_reconcile_supported is True
    assert report.readiness.target_cancel_supported is True
    assert report.readiness.target_cancel_all_supported is True
    assert report.readiness.target_heartbeat_supported is True
    assert report.readiness.order_manager_present is True
    assert report.readiness.order_manager_seeded is True
    assert report.readiness.user_channel_present is True
    assert report.readiness.heartbeat_watchdog_present is True
    assert report.readiness.ws_market_data_present is True
    assert report.readiness.order_state_machine_present is True
    assert report.readiness.runtime_control_plane_present is True
    assert report.readiness.runtime_control_plane_wired is True
    assert report.readiness.runtime_cancel_replace_present is True
    assert report.readiness.runtime_reconnect_reconciliation_present is True
    assert report.readiness.lifecycle_substrate_ready is True
    assert report.readiness.runtime_active_notional_cap_present is True
    assert report.readiness.target_adapter_runtime_enabled is False
    assert report.readiness.operationally_ready is False
    assert report.readiness.blockers == ("target_adapter_runtime_disabled",)


def test_probe_reports_current_repo_dry_run_target_runtime_preflight_ready() -> None:
    report = probe_polymarket_capabilities(
        REPO_ROOT,
        importer=_importer_for(set(_SDK_MODULES)),
        target_adapter_runtime_enabled=True,
    )

    assert report.mode == "target_ready"
    assert report.readiness.stage == "runtime_control_plane_seeded"
    assert report.readiness.target_adapter_runtime_enabled is True
    assert report.readiness.operationally_ready is True
    assert report.readiness.blockers == ()



def test_probe_reports_missing_sdk_imports_without_requiring_real_sdk_install() -> None:
    report = probe_polymarket_capabilities(REPO_ROOT, importer=_importer_for({"py_clob_client.client"}))

    assert report.client_import_available is True
    assert report.signer_import_available is False
    assert report.clob_types_import_available is False
    assert report.manual_rest_signing_in_submitter is False
    assert report.manual_rest_signing_in_legacy_transport is True
    assert report.legacy_dependency_pin_present is False
    assert report.mode == "dual_ready"



def test_probe_reports_target_ready_when_legacy_markers_are_absent(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.manual_rest_signing_in_submitter is False
    assert report.manual_rest_signing_in_legacy_transport is False
    assert report.legacy_dependency_pin_present is False
    assert report.mode == "target_ready"



def test_probe_reports_dual_ready_for_mixed_transition_state(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
        legacy_transport_source=_legacy_transport_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.client_import_available is True
    assert report.signer_import_available is True
    assert report.clob_types_import_available is True
    assert report.manual_rest_signing_in_submitter is False
    assert report.manual_rest_signing_in_legacy_transport is True
    assert report.legacy_dependency_pin_present is False
    assert report.mode == "dual_ready"



def test_probe_reports_transport_isolated_legacy_when_target_adapter_is_absent(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.34.6,<0.35",
        submitter_source=_target_submitter_source(),
        legacy_transport_source=_legacy_transport_source(),
        adapter_protocol_source=_adapter_protocol_source(),
        adapter_factory_source=_adapter_factory_source(),
        legacy_adapter_source=_legacy_adapter_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.mode == "legacy_only"
    assert report.readiness.stage == "transport_isolated_legacy"
    assert report.readiness.adapter_seam_present is True
    assert report.readiness.legacy_transport_active is True
    assert report.readiness.legacy_transport_isolated is True
    assert report.readiness.target_adapter_present is False
    assert report.readiness.operationally_ready is False
    assert {
        "compatibility_mode_legacy_only",
        "legacy_transport_active",
        "target_adapter_missing",
    }.issubset(set(report.readiness.blockers))



def test_probe_reports_legacy_only_when_adapter_seam_is_absent(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.34.6,<0.35",
        submitter_source=_target_submitter_source(),
        legacy_transport_source=_legacy_transport_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.mode == "legacy_only"
    assert report.readiness.stage == "legacy_only"
    assert report.readiness.adapter_seam_present is False
    assert report.readiness.target_adapter_present is False
    assert report.readiness.operationally_ready is False



def test_probe_reports_target_compatibility_with_seeded_order_manager_but_missing_ws_watchdog(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
        adapter_protocol_source=_adapter_protocol_source(),
        adapter_factory_source=_adapter_factory_source(),
        legacy_adapter_source=_legacy_adapter_source(),
        target_adapter_source=_target_adapter_source(
            submit=True,
            reconcile=True,
            cancel=True,
            cancel_all=True,
            heartbeat=True,
        ),
        order_manager_source=_order_manager_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.mode == "target_ready"
    assert report.readiness.stage == "order_manager_seeded"
    assert report.readiness.target_adapter_present is True
    assert report.readiness.target_submit_supported is True
    assert report.readiness.target_reconcile_supported is True
    assert report.readiness.target_cancel_supported is True
    assert report.readiness.target_cancel_all_supported is True
    assert report.readiness.target_heartbeat_supported is True
    assert report.readiness.order_manager_present is True
    assert report.readiness.order_manager_seeded is True
    assert report.readiness.user_channel_present is False
    assert report.readiness.heartbeat_watchdog_present is False
    assert report.readiness.ws_market_data_present is False
    assert report.readiness.order_state_machine_present is False
    assert report.readiness.lifecycle_substrate_ready is False
    assert report.readiness.operationally_ready is False
    assert {
        "user_channel_missing",
        "heartbeat_watchdog_missing",
        "ws_market_data_missing",
        "order_state_machine_missing",
        "runtime_control_plane_missing",
        "runtime_control_plane_not_wired",
        "runtime_cancel_replace_missing",
        "runtime_reconnect_reconciliation_missing",
        "lifecycle_substrate_missing",
    }.issubset(set(report.readiness.blockers))



def test_probe_keeps_seeded_target_substrate_non_operational_without_ws_market_data_and_state_machine(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
        adapter_protocol_source=_adapter_protocol_source(),
        adapter_factory_source=_adapter_factory_source(),
        legacy_adapter_source=_legacy_adapter_source(),
        target_adapter_source=_target_adapter_source(
            submit=True,
            reconcile=True,
            cancel=True,
            cancel_all=True,
            heartbeat=True,
        ),
        order_manager_source=_order_manager_source(),
        ws_user_channel_source=_ws_user_channel_source(),
        heartbeat_watchdog_source=_heartbeat_watchdog_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.mode == "target_ready"
    assert report.readiness.stage == "control_plane_seeded"
    assert report.readiness.order_manager_present is True
    assert report.readiness.order_manager_seeded is True
    assert report.readiness.user_channel_present is True
    assert report.readiness.heartbeat_watchdog_present is True
    assert report.readiness.ws_market_data_present is False
    assert report.readiness.order_state_machine_present is False
    assert report.readiness.lifecycle_substrate_ready is True
    assert report.readiness.operationally_ready is False
    assert {
        "ws_market_data_missing",
        "order_state_machine_missing",
        "runtime_control_plane_missing",
        "runtime_control_plane_not_wired",
        "runtime_cancel_replace_missing",
        "runtime_reconnect_reconciliation_missing",
    }.issubset(set(report.readiness.blockers))
    assert "lifecycle_substrate_missing" not in report.readiness.blockers


def test_probe_keeps_target_ready_substrate_non_operational_without_runtime_control_plane(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
        adapter_protocol_source=_adapter_protocol_source(),
        adapter_factory_source=_adapter_factory_source(),
        legacy_adapter_source=_legacy_adapter_source(),
        target_adapter_source=_target_adapter_source(
            submit=True,
            reconcile=True,
            cancel=True,
            cancel_all=True,
            heartbeat=True,
        ),
        order_manager_source=_order_manager_source(),
        ws_user_channel_source=_ws_user_channel_source(),
        heartbeat_watchdog_source=_heartbeat_watchdog_source(),
        ws_market_data_source=_ws_market_data_source(),
        order_state_machine_source=_order_state_machine_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.mode == "target_ready"
    assert report.readiness.stage == "control_plane_seeded"
    assert report.readiness.runtime_control_plane_present is False
    assert report.readiness.runtime_control_plane_wired is False
    assert report.readiness.operationally_ready is False
    assert {
        "runtime_control_plane_missing",
        "runtime_control_plane_not_wired",
        "runtime_cancel_replace_missing",
        "runtime_reconnect_reconciliation_missing",
    }.issubset(set(report.readiness.blockers))


def test_probe_keeps_target_ready_substrate_non_operational_without_runtime_active_notional_cap(
    tmp_path: Path,
) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
        adapter_protocol_source=_adapter_protocol_source(),
        adapter_factory_source=_adapter_factory_source(),
        legacy_adapter_source=_legacy_adapter_source(),
        target_adapter_source=_target_adapter_source(
            submit=True,
            reconcile=True,
            cancel=True,
            cancel_all=True,
            heartbeat=True,
        ),
        order_manager_source=_order_manager_source(),
        ws_user_channel_source=_ws_user_channel_source(),
        heartbeat_watchdog_source=_heartbeat_watchdog_source(),
        ws_market_data_source=_ws_market_data_source(),
        order_state_machine_source=_order_state_machine_source(),
        runtime_control_plane_source=_runtime_control_plane_source(active_notional_cap_guard=False),
        polymarket_executor_source=_executor_source(),
        run_cycle_source=_run_cycle_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.mode == "target_ready"
    assert report.readiness.stage == "control_plane_seeded"
    assert report.readiness.runtime_control_plane_present is True
    assert report.readiness.runtime_active_notional_cap_present is False
    assert report.readiness.operationally_ready is False
    assert "runtime_active_notional_cap_missing" in report.readiness.blockers


def test_probe_reports_operationally_ready_only_when_runtime_control_plane_evidence_exists(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
        adapter_protocol_source=_adapter_protocol_source(),
        adapter_factory_source=_adapter_factory_source(),
        legacy_adapter_source=_legacy_adapter_source(),
        target_adapter_source=_target_adapter_source(
            submit=True,
            reconcile=True,
            cancel=True,
            cancel_all=True,
            heartbeat=True,
        ),
        order_manager_source=_order_manager_source(),
        ws_user_channel_source=_ws_user_channel_source(),
        heartbeat_watchdog_source=_heartbeat_watchdog_source(),
        ws_market_data_source=_ws_market_data_source(),
        order_state_machine_source=_order_state_machine_source(),
        runtime_control_plane_source=_runtime_control_plane_source(),
        polymarket_executor_source=_executor_source(),
        run_cycle_source=_run_cycle_source(),
    )

    report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))

    assert report.mode == "target_ready"
    assert report.readiness.stage == "runtime_control_plane_seeded"
    assert report.readiness.runtime_control_plane_present is True
    assert report.readiness.runtime_control_plane_wired is True
    assert report.readiness.runtime_cancel_replace_present is True
    assert report.readiness.runtime_reconnect_reconciliation_present is True
    assert report.readiness.operationally_ready is True
    assert report.readiness.blockers == ()


def test_probe_can_apply_explicit_target_runtime_opt_in_for_dry_run_preflight(tmp_path: Path) -> None:
    _write_repo_fixture(
        tmp_path,
        dependency_spec="py-clob-client>=0.35",
        submitter_source=_target_submitter_source(),
        adapter_protocol_source=_adapter_protocol_source(),
        adapter_factory_source=_adapter_factory_source(),
        legacy_adapter_source=_legacy_adapter_source(),
        target_adapter_source=_target_adapter_source(
            submit=True,
            reconcile=True,
            cancel=True,
            cancel_all=True,
            heartbeat=True,
        ),
        order_manager_source=_order_manager_source(),
        ws_user_channel_source=_ws_user_channel_source(),
        heartbeat_watchdog_source=_heartbeat_watchdog_source(),
        ws_market_data_source=_ws_market_data_source(),
        order_state_machine_source=_order_state_machine_source(),
        runtime_control_plane_source=_runtime_control_plane_source(),
        polymarket_executor_source=_executor_source(),
        run_cycle_source=_run_cycle_source(enable_target_adapter_runtime=False),
    )

    default_report = probe_polymarket_capabilities(tmp_path, importer=_importer_for(set(_SDK_MODULES)))
    opt_in_report = probe_polymarket_capabilities(
        tmp_path,
        importer=_importer_for(set(_SDK_MODULES)),
        target_adapter_runtime_enabled=True,
    )

    assert default_report.readiness.target_adapter_runtime_enabled is False
    assert default_report.readiness.blockers == ("target_adapter_runtime_disabled",)
    assert default_report.readiness.operationally_ready is False
    assert opt_in_report.readiness.target_adapter_runtime_enabled is True
    assert opt_in_report.readiness.blockers == ()
    assert opt_in_report.readiness.operationally_ready is True
