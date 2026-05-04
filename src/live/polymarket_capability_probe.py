from __future__ import annotations

import ast
import importlib
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

CapabilityMode = Literal["legacy_only", "dual_ready", "target_ready"]
ReadinessStage = Literal[
    "legacy_only",
    "transport_isolated_legacy",
    "bounded_target",
    "order_manager_seeded",
    "control_plane_seeded",
    "runtime_control_plane_seeded",
]
ModuleImporter = Callable[[str], object]
_ADAPTER_CAPABILITY_KEYS = ("submit", "reconcile", "cancel", "cancel_all", "heartbeat")
_ORDER_MANAGER_CAPABILITY_KEYS = ("open_order_ledger", "terminal_state_tracking", "cancel_request_tracking")
_RUNTIME_CONTROL_PLANE_CAPABILITY_KEYS = (
    "open_order_dedupe",
    "heartbeat_gate",
    "cancel_replace_guard",
    "cancel_all_guard",
    "reconnect_reconciliation_guard",
    "active_notional_cap_guard",
)

_LEGACY_PY_CLOB_CLIENT_UPPER_BOUND = "<0.35"
_MANUAL_SIGNING_MARKERS = (
    "def _auth_headers(",
    '"POLY_SIGNATURE"',
    '"POLY_API_KEY"',
    '"/order"',
)
_LEGACY_TRANSPORT_MARKERS = _MANUAL_SIGNING_MARKERS + ('"/orders/',)


@dataclass(slots=True, frozen=True)
class PolymarketReadinessReport:
    stage: ReadinessStage
    adapter_seam_present: bool
    legacy_transport_active: bool
    legacy_transport_isolated: bool
    target_adapter_present: bool
    target_submit_supported: bool
    target_reconcile_supported: bool
    target_cancel_supported: bool
    target_cancel_all_supported: bool
    target_heartbeat_supported: bool
    order_manager_present: bool
    order_manager_seeded: bool
    user_channel_present: bool
    heartbeat_watchdog_present: bool
    ws_market_data_present: bool
    order_state_machine_present: bool
    runtime_control_plane_present: bool
    runtime_control_plane_wired: bool
    runtime_readiness_gate_present: bool
    runtime_control_plane_runtime_injected: bool
    target_adapter_runtime_enabled: bool
    runtime_cancel_replace_present: bool
    runtime_reconnect_reconciliation_present: bool
    runtime_active_notional_cap_present: bool
    lifecycle_substrate_ready: bool
    operationally_ready: bool
    blockers: tuple[str, ...]


@dataclass(slots=True, frozen=True)
class PolymarketCapabilityReport:
    client_import_available: bool
    signer_import_available: bool
    clob_types_import_available: bool
    manual_rest_signing_in_submitter: bool
    manual_rest_signing_in_legacy_transport: bool
    legacy_dependency_pin_present: bool
    mode: CapabilityMode
    readiness: PolymarketReadinessReport


def probe_polymarket_capabilities(
    repo_root: str | Path | None = None,
    *,
    importer: ModuleImporter | None = None,
    target_adapter_runtime_enabled: bool | None = None,
) -> PolymarketCapabilityReport:
    resolved_root = _resolve_repo_root(repo_root)
    import_module = importer or importlib.import_module
    submitter_source = _read_text(resolved_root / "src/live/polymarket_submitter.py")
    legacy_transport_source = _read_text(resolved_root / "src/live/polymarket_legacy_transport.py")
    adapter_protocol_source = _read_text(resolved_root / "src/live/polymarket_adapter_protocol.py")
    adapter_factory_source = _read_text(resolved_root / "src/live/polymarket_adapter_factory.py")
    legacy_adapter_source = _read_text(resolved_root / "src/live/polymarket_legacy_adapter.py")
    target_adapter_source = _read_text(resolved_root / "src/live/polymarket_target_adapter.py")
    order_manager_source = _read_text(resolved_root / "src/live/order_manager.py")
    ws_user_channel_source = _read_text(resolved_root / "src/live/ws_user_channel.py")
    heartbeat_watchdog_source = _read_text(resolved_root / "src/live/heartbeat_watchdog.py")
    ws_market_data_source = _read_text(resolved_root / "src/live/ws_market_data.py")
    order_state_machine_source = _read_text(resolved_root / "src/live/order_state_machine.py")
    runtime_control_plane_source = _read_text(resolved_root / "src/live/runtime_control_plane.py")
    polymarket_executor_source = _read_text(resolved_root / "src/live/polymarket_executor.py")
    run_cycle_source = _read_text(resolved_root / "src/run_cycle.py")
    pyproject_text = _read_text(resolved_root / "pyproject.toml")

    client_import_available = _import_available("py_clob_client.client", import_module)
    signer_import_available = _import_available("py_clob_client.signer", import_module)
    clob_types_import_available = _import_available("py_clob_client.clob_types", import_module)
    manual_rest_signing_in_submitter = _has_manual_rest_signing_in_submitter(submitter_source)
    manual_rest_signing_in_legacy_transport = _has_manual_rest_signing_in_legacy_transport(legacy_transport_source)
    legacy_dependency_pin_present = _has_legacy_py_clob_client_pin(pyproject_text)
    legacy_transport_active = _legacy_transport_active(
        manual_rest_signing_in_submitter=manual_rest_signing_in_submitter,
        manual_rest_signing_in_legacy_transport=manual_rest_signing_in_legacy_transport,
        adapter_factory_source=adapter_factory_source,
        polymarket_executor_source=polymarket_executor_source,
        run_cycle_source=run_cycle_source,
    )
    mode = _classify_mode(
        client_import_available=client_import_available,
        signer_import_available=signer_import_available,
        clob_types_import_available=clob_types_import_available,
        legacy_transport_active=legacy_transport_active,
        legacy_dependency_pin_present=legacy_dependency_pin_present,
    )
    readiness = _build_readiness_report(
        mode=mode,
        adapter_protocol_source=adapter_protocol_source,
        adapter_factory_source=adapter_factory_source,
        legacy_adapter_source=legacy_adapter_source,
        target_adapter_source=target_adapter_source,
        order_manager_source=order_manager_source,
        ws_user_channel_source=ws_user_channel_source,
        heartbeat_watchdog_source=heartbeat_watchdog_source,
        ws_market_data_source=ws_market_data_source,
        order_state_machine_source=order_state_machine_source,
        runtime_control_plane_source=runtime_control_plane_source,
        polymarket_executor_source=polymarket_executor_source,
        run_cycle_source=run_cycle_source,
        manual_rest_signing_in_submitter=manual_rest_signing_in_submitter,
        manual_rest_signing_in_legacy_transport=manual_rest_signing_in_legacy_transport,
        legacy_transport_active=legacy_transport_active,
        target_adapter_runtime_enabled_override=target_adapter_runtime_enabled,
    )

    return PolymarketCapabilityReport(
        client_import_available=client_import_available,
        signer_import_available=signer_import_available,
        clob_types_import_available=clob_types_import_available,
        manual_rest_signing_in_submitter=manual_rest_signing_in_submitter,
        manual_rest_signing_in_legacy_transport=manual_rest_signing_in_legacy_transport,
        legacy_dependency_pin_present=legacy_dependency_pin_present,
        mode=mode,
        readiness=readiness,
    )


def _resolve_repo_root(repo_root: str | Path | None) -> Path:
    if repo_root is None:
        return Path(__file__).resolve().parents[2]
    return Path(repo_root).resolve()


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def _import_available(module_name: str, importer: ModuleImporter) -> bool:
    try:
        importer(module_name)
    except Exception:
        return False
    return True


def _build_readiness_report(
    *,
    mode: CapabilityMode,
    adapter_protocol_source: str,
    adapter_factory_source: str,
    legacy_adapter_source: str,
    target_adapter_source: str,
    order_manager_source: str,
    ws_user_channel_source: str,
    heartbeat_watchdog_source: str,
    ws_market_data_source: str,
    order_state_machine_source: str,
    runtime_control_plane_source: str,
    polymarket_executor_source: str,
    run_cycle_source: str,
    manual_rest_signing_in_submitter: bool,
    manual_rest_signing_in_legacy_transport: bool,
    legacy_transport_active: bool,
    target_adapter_runtime_enabled_override: bool | None,
) -> PolymarketReadinessReport:
    adapter_protocol_present = _class_exists(adapter_protocol_source, class_name="PolymarketAdapterProtocol")
    adapter_factory_present = _function_exists(adapter_factory_source, function_name="build_polymarket_adapter")
    legacy_adapter_present = _class_exists(legacy_adapter_source, class_name="LegacyPolymarketAdapter")
    target_adapter_present = _class_exists(target_adapter_source, class_name="TargetPolymarketAdapter")
    order_manager_present = _class_exists(order_manager_source, class_name="OrderManager")
    user_channel_present = _class_exists(ws_user_channel_source, class_name="PolymarketUserChannel")
    heartbeat_watchdog_present = _class_exists(heartbeat_watchdog_source, class_name="HeartbeatWatchdog")
    ws_market_data_present = _class_exists(ws_market_data_source, class_name="PolymarketMarketDataChannel")
    order_state_machine_present = _class_exists(order_state_machine_source, class_name="OrderStateMachine")
    runtime_control_plane_present = _class_exists(runtime_control_plane_source, class_name="RuntimeControlPlane")
    adapter_seam_present = adapter_protocol_present and adapter_factory_present and legacy_adapter_present
    legacy_transport_isolated = manual_rest_signing_in_legacy_transport and not manual_rest_signing_in_submitter
    target_capabilities = _extract_boolean_capabilities(
        target_adapter_source,
        constant_name="TARGET_POLYMARKET_ADAPTER_CAPABILITIES",
        constructor_name="PolymarketAdapterCapabilities",
        keys=_ADAPTER_CAPABILITY_KEYS,
    )
    order_manager_capabilities = _extract_boolean_capabilities(
        order_manager_source,
        constant_name="ORDER_MANAGER_SUBSTRATE_CAPABILITIES",
        constructor_name="OrderManagerSubstrateCapabilities",
        keys=_ORDER_MANAGER_CAPABILITY_KEYS,
    )
    order_manager_seeded = order_manager_present and all(order_manager_capabilities.values())
    runtime_control_plane_capabilities = _extract_boolean_capabilities(
        runtime_control_plane_source,
        constant_name="RUNTIME_CONTROL_PLANE_CAPABILITIES",
        constructor_name="RuntimeControlPlaneCapabilities",
        keys=_RUNTIME_CONTROL_PLANE_CAPABILITY_KEYS,
    )
    runtime_cancel_replace_present = (
        runtime_control_plane_present
        and runtime_control_plane_capabilities["cancel_replace_guard"]
        and _class_method_exists(runtime_control_plane_source, class_name="RuntimeControlPlane", method_name="request_cancel_replace")
    )
    runtime_reconnect_reconciliation_present = (
        runtime_control_plane_present
        and runtime_control_plane_capabilities["reconnect_reconciliation_guard"]
        and _class_method_exists(runtime_control_plane_source, class_name="RuntimeControlPlane", method_name="mark_reconnect_required")
        and _class_method_exists(runtime_control_plane_source, class_name="RuntimeControlPlane", method_name="complete_reconnect_sync")
    )
    runtime_active_notional_cap_present = (
        runtime_control_plane_present
        and runtime_control_plane_capabilities["active_notional_cap_guard"]
        and _class_method_exists(
            runtime_control_plane_source,
            class_name="RuntimeControlPlane",
            method_name="_active_notional_cap_reasons",
        )
    )
    runtime_control_plane_wired = (
        _function_has_parameter(
            polymarket_executor_source,
            function_name="execute_live_order",
            parameter_name="runtime_control_plane",
        )
        and _function_calls_attribute(
            polymarket_executor_source,
            function_name="execute_live_order",
            object_name="runtime_control_plane",
            attribute_name="evaluate_submit",
        )
        and _function_calls_attribute(
            polymarket_executor_source,
            function_name="execute_live_order",
            object_name="runtime_control_plane",
            attribute_name="record_submitted",
        )
        and _function_calls_attribute(
            polymarket_executor_source,
            function_name="execute_live_order",
            object_name="runtime_control_plane",
            attribute_name="apply_reconcile",
        )
    )
    runtime_readiness_gate_present = (
        runtime_control_plane_present
        and _class_method_exists(runtime_control_plane_source, class_name="RuntimeControlPlane", method_name="readiness_blockers")
        and _function_calls_attribute(
            polymarket_executor_source,
            function_name="execute_live_order",
            object_name="runtime_control_plane",
            attribute_name="readiness_blockers",
        )
    )
    runtime_control_plane_runtime_injected = _runtime_injects_control_plane(run_cycle_source)
    target_adapter_runtime_enabled = (
        bool(target_adapter_runtime_enabled_override)
        if target_adapter_runtime_enabled_override is not None
        else _target_adapter_runtime_enabled(run_cycle_source)
    )
    runtime_control_plane_seeded = (
        runtime_control_plane_present
        and all(runtime_control_plane_capabilities.values())
        and runtime_cancel_replace_present
        and runtime_reconnect_reconciliation_present
        and runtime_active_notional_cap_present
    )
    lifecycle_substrate_ready = (
        order_manager_seeded
        and user_channel_present
        and heartbeat_watchdog_present
        and target_capabilities["cancel"]
        and target_capabilities["cancel_all"]
        and target_capabilities["heartbeat"]
    )
    operationally_ready = (
        mode == "target_ready"
        and adapter_seam_present
        and not legacy_transport_active
        and target_adapter_present
        and target_capabilities["submit"]
        and target_capabilities["reconcile"]
        and lifecycle_substrate_ready
        and ws_market_data_present
        and order_state_machine_present
        and runtime_control_plane_seeded
        and runtime_control_plane_wired
        and runtime_readiness_gate_present
        and runtime_control_plane_runtime_injected
        and target_adapter_runtime_enabled
    )
    blockers = _build_readiness_blockers(
        mode=mode,
        legacy_transport_active=legacy_transport_active,
        target_adapter_present=target_adapter_present,
        target_capabilities=target_capabilities,
        order_manager_present=order_manager_present,
        order_manager_seeded=order_manager_seeded,
        user_channel_present=user_channel_present,
        heartbeat_watchdog_present=heartbeat_watchdog_present,
        ws_market_data_present=ws_market_data_present,
        order_state_machine_present=order_state_machine_present,
        runtime_control_plane_present=runtime_control_plane_present,
        runtime_control_plane_wired=runtime_control_plane_wired,
        runtime_readiness_gate_present=runtime_readiness_gate_present,
        runtime_control_plane_runtime_injected=runtime_control_plane_runtime_injected,
        target_adapter_runtime_enabled=target_adapter_runtime_enabled,
        runtime_cancel_replace_present=runtime_cancel_replace_present,
        runtime_reconnect_reconciliation_present=runtime_reconnect_reconciliation_present,
        runtime_active_notional_cap_present=runtime_active_notional_cap_present,
        lifecycle_substrate_ready=lifecycle_substrate_ready,
    )
    return PolymarketReadinessReport(
        stage=_classify_readiness_stage(
            adapter_seam_present=adapter_seam_present,
            legacy_transport_isolated=legacy_transport_isolated,
            target_adapter_present=target_adapter_present,
            order_manager_seeded=order_manager_seeded,
            lifecycle_substrate_ready=lifecycle_substrate_ready,
            runtime_control_plane_seeded=runtime_control_plane_seeded,
            runtime_control_plane_wired=runtime_control_plane_wired,
        ),
        adapter_seam_present=adapter_seam_present,
        legacy_transport_active=legacy_transport_active,
        legacy_transport_isolated=legacy_transport_isolated,
        target_adapter_present=target_adapter_present,
        target_submit_supported=target_capabilities["submit"],
        target_reconcile_supported=target_capabilities["reconcile"],
        target_cancel_supported=target_capabilities["cancel"],
        target_cancel_all_supported=target_capabilities["cancel_all"],
        target_heartbeat_supported=target_capabilities["heartbeat"],
        order_manager_present=order_manager_present,
        order_manager_seeded=order_manager_seeded,
        user_channel_present=user_channel_present,
        heartbeat_watchdog_present=heartbeat_watchdog_present,
        ws_market_data_present=ws_market_data_present,
        order_state_machine_present=order_state_machine_present,
        runtime_control_plane_present=runtime_control_plane_present,
        runtime_control_plane_wired=runtime_control_plane_wired,
        runtime_readiness_gate_present=runtime_readiness_gate_present,
        runtime_control_plane_runtime_injected=runtime_control_plane_runtime_injected,
        target_adapter_runtime_enabled=target_adapter_runtime_enabled,
        runtime_cancel_replace_present=runtime_cancel_replace_present,
        runtime_reconnect_reconciliation_present=runtime_reconnect_reconciliation_present,
        runtime_active_notional_cap_present=runtime_active_notional_cap_present,
        lifecycle_substrate_ready=lifecycle_substrate_ready,
        operationally_ready=operationally_ready,
        blockers=blockers,
    )


def _build_readiness_blockers(
    *,
    mode: CapabilityMode,
    legacy_transport_active: bool,
    target_adapter_present: bool,
    target_capabilities: dict[str, bool],
    order_manager_present: bool,
    order_manager_seeded: bool,
    user_channel_present: bool,
    heartbeat_watchdog_present: bool,
    ws_market_data_present: bool,
    order_state_machine_present: bool,
    runtime_control_plane_present: bool,
    runtime_control_plane_wired: bool,
    runtime_readiness_gate_present: bool,
    runtime_control_plane_runtime_injected: bool,
    target_adapter_runtime_enabled: bool,
    runtime_cancel_replace_present: bool,
    runtime_reconnect_reconciliation_present: bool,
    runtime_active_notional_cap_present: bool,
    lifecycle_substrate_ready: bool,
) -> tuple[str, ...]:
    blockers: list[str] = []
    if mode != "target_ready":
        blockers.append(f"compatibility_mode_{mode}")
    if legacy_transport_active:
        blockers.append("legacy_transport_active")
    if not target_adapter_present:
        blockers.append("target_adapter_missing")
    else:
        for capability_name in _ADAPTER_CAPABILITY_KEYS:
            if target_capabilities[capability_name]:
                continue
            blockers.append(f"target_adapter_{capability_name}_unsupported")
    if not order_manager_present:
        blockers.append("order_manager_missing")
    elif not order_manager_seeded:
        blockers.append("order_manager_substrate_incomplete")
    else:
        if not user_channel_present:
            blockers.append("user_channel_missing")
        if not heartbeat_watchdog_present:
            blockers.append("heartbeat_watchdog_missing")
    if not ws_market_data_present:
        blockers.append("ws_market_data_missing")
    if not order_state_machine_present:
        blockers.append("order_state_machine_missing")
    if not runtime_control_plane_present:
        blockers.append("runtime_control_plane_missing")
    if not runtime_control_plane_wired:
        blockers.append("runtime_control_plane_not_wired")
    if runtime_control_plane_present and not runtime_readiness_gate_present:
        blockers.append("runtime_readiness_gate_missing")
    if runtime_control_plane_wired and not runtime_control_plane_runtime_injected:
        blockers.append("runtime_control_plane_runtime_not_injected")
    if not target_adapter_runtime_enabled:
        blockers.append("target_adapter_runtime_disabled")
    if not runtime_cancel_replace_present:
        blockers.append("runtime_cancel_replace_missing")
    if not runtime_reconnect_reconciliation_present:
        blockers.append("runtime_reconnect_reconciliation_missing")
    if not runtime_active_notional_cap_present:
        blockers.append("runtime_active_notional_cap_missing")
    if not lifecycle_substrate_ready:
        blockers.append("lifecycle_substrate_missing")
    return tuple(blockers)


def _classify_readiness_stage(
    *,
    adapter_seam_present: bool,
    legacy_transport_isolated: bool,
    target_adapter_present: bool,
    order_manager_seeded: bool,
    lifecycle_substrate_ready: bool,
    runtime_control_plane_seeded: bool,
    runtime_control_plane_wired: bool,
) -> ReadinessStage:
    if not adapter_seam_present:
        return "legacy_only"
    if runtime_control_plane_seeded and runtime_control_plane_wired:
        return "runtime_control_plane_seeded"
    if lifecycle_substrate_ready:
        return "control_plane_seeded"
    if order_manager_seeded:
        return "order_manager_seeded"
    if target_adapter_present:
        return "bounded_target"
    if legacy_transport_isolated:
        return "transport_isolated_legacy"
    return "legacy_only"


def _class_exists(source: str, *, class_name: str) -> bool:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return False
    return any(isinstance(node, ast.ClassDef) and node.name == class_name for node in module.body)


def _function_exists(source: str, *, function_name: str) -> bool:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return False
    return any(isinstance(node, ast.FunctionDef) and node.name == function_name for node in module.body)


def _class_method_exists(source: str, *, class_name: str, method_name: str) -> bool:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return False
    for node in module.body:
        if not isinstance(node, ast.ClassDef) or node.name != class_name:
            continue
        return any(isinstance(candidate, ast.FunctionDef) and candidate.name == method_name for candidate in node.body)
    return False


def _function_has_parameter(source: str, *, function_name: str, parameter_name: str) -> bool:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return False
    for node in module.body:
        if not isinstance(node, ast.FunctionDef) or node.name != function_name:
            continue
        return any(argument.arg == parameter_name for argument in (*node.args.args, *node.args.kwonlyargs))
    return False


def _function_calls_attribute(
    source: str,
    *,
    function_name: str,
    object_name: str,
    attribute_name: str,
) -> bool:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return False
    for node in module.body:
        if not isinstance(node, ast.FunctionDef) or node.name != function_name:
            continue
        for candidate in ast.walk(node):
            if not isinstance(candidate, ast.Call):
                continue
            func = candidate.func
            if not isinstance(func, ast.Attribute) or func.attr != attribute_name:
                continue
            if isinstance(func.value, ast.Name) and func.value.id == object_name:
                return True
        return False
    return False


def _runtime_injects_control_plane(source: str) -> bool:
    if not source.strip():
        return False
    try:
        module = ast.parse(source)
    except SyntaxError:
        return "RuntimeControlPlane" in source and "runtime_control_plane=" in source

    constructs_control_plane = False
    injects_control_plane = False
    for candidate in ast.walk(module):
        if not isinstance(candidate, ast.Call):
            continue
        func = candidate.func
        if isinstance(func, ast.Name) and func.id == "RuntimeControlPlane":
            constructs_control_plane = True
        elif isinstance(func, ast.Attribute) and func.attr == "RuntimeControlPlane":
            constructs_control_plane = True
        if any(keyword.arg == "runtime_control_plane" for keyword in candidate.keywords):
            injects_control_plane = True
    return constructs_control_plane and injects_control_plane


def _target_adapter_runtime_enabled(source: str) -> bool:
    if not source.strip():
        return False
    try:
        module = ast.parse(source)
    except SyntaxError:
        return "enable_target_adapter_runtime: bool = False" not in source

    for node in ast.walk(module):
        if not isinstance(node, ast.AnnAssign):
            continue
        if not isinstance(node.target, ast.Name):
            continue
        if node.target.id != "enable_target_adapter_runtime":
            continue
        return not (isinstance(node.value, ast.Constant) and node.value.value is False)
    return True


def _extract_boolean_capabilities(
    source: str,
    *,
    constant_name: str,
    constructor_name: str,
    keys: tuple[str, ...],
) -> dict[str, bool]:
    default_capabilities = {key: False for key in keys}
    try:
        module = ast.parse(source)
    except SyntaxError:
        return default_capabilities

    for node in module.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(target, ast.Name) and target.id == constant_name for target in node.targets):
            continue
        if not isinstance(node.value, ast.Call):
            return default_capabilities
        if not isinstance(node.value.func, ast.Name) or node.value.func.id != constructor_name:
            return default_capabilities
        capabilities = dict(default_capabilities)
        for keyword in node.value.keywords:
            if keyword.arg not in capabilities:
                continue
            if isinstance(keyword.value, ast.Constant) and isinstance(keyword.value.value, bool):
                capabilities[keyword.arg] = keyword.value.value
        return capabilities
    return default_capabilities


def _has_manual_rest_signing_in_submitter(source: str) -> bool:
    if not source or not all(marker in source for marker in _MANUAL_SIGNING_MARKERS):
        return False
    return _function_calls(source, function_name="build_polymarket_submitter", callee_name="_auth_headers")


def _has_manual_rest_signing_in_legacy_transport(source: str) -> bool:
    if not source or not all(marker in source for marker in _LEGACY_TRANSPORT_MARKERS):
        return False
    return _function_calls(source, function_name="submit_order_via_legacy_rest", callee_name="_auth_headers") and _function_calls(
        source,
        function_name="reconcile_order_via_legacy_rest",
        callee_name="_auth_headers",
    )


def _function_calls(source: str, *, function_name: str, callee_name: str) -> bool:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return False

    for node in module.body:
        if not isinstance(node, ast.FunctionDef) or node.name != function_name:
            continue
        for candidate in ast.walk(node):
            if not isinstance(candidate, ast.Call):
                continue
            func = candidate.func
            if isinstance(func, ast.Name) and func.id == callee_name:
                return True
        return False
    return False


def _has_legacy_py_clob_client_pin(pyproject_text: str) -> bool:
    if not pyproject_text.strip():
        return False
    try:
        pyproject = tomllib.loads(pyproject_text)
    except tomllib.TOMLDecodeError:
        normalized = pyproject_text.replace(" ", "")
        return "py-clob-client" in normalized and _LEGACY_PY_CLOB_CLIENT_UPPER_BOUND in normalized

    dependencies = pyproject.get("project", {}).get("dependencies", [])
    if not isinstance(dependencies, list):
        return False

    for dependency in dependencies:
        if not isinstance(dependency, str):
            continue
        normalized = dependency.replace(" ", "")
        if normalized.startswith("py-clob-client") and _LEGACY_PY_CLOB_CLIENT_UPPER_BOUND in normalized:
            return True
    return False


def _legacy_transport_active(
    *,
    manual_rest_signing_in_submitter: bool,
    manual_rest_signing_in_legacy_transport: bool,
    adapter_factory_source: str,
    polymarket_executor_source: str,
    run_cycle_source: str,
) -> bool:
    if manual_rest_signing_in_submitter:
        return True
    if not manual_rest_signing_in_legacy_transport:
        return False
    return not _target_adapter_default_runtime_path(
        adapter_factory_source=adapter_factory_source,
        polymarket_executor_source=polymarket_executor_source,
        run_cycle_source=run_cycle_source,
    )


def _target_adapter_default_runtime_path(
    *,
    adapter_factory_source: str,
    polymarket_executor_source: str,
    run_cycle_source: str,
) -> bool:
    return (
        _function_kwonly_default_literal(
            adapter_factory_source,
            function_name="build_polymarket_adapter",
            parameter_name="adapter_kind",
        )
        == "target"
        and _class_attribute_literal(
            polymarket_executor_source,
            class_name="PolymarketExecutionConfig",
            attribute_name="adapter_kind",
        )
        == "target"
        and _class_attribute_literal(
            run_cycle_source,
            class_name="CycleRunnerConfig",
            attribute_name="polymarket_adapter_kind",
        )
        == "target"
        and _run_cycle_adapter_env_default_is_target(run_cycle_source)
        and _run_cycle_invalid_adapter_fallback_is_target(run_cycle_source)
    )


def _function_kwonly_default_literal(source: str, *, function_name: str, parameter_name: str) -> str | None:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return None
    for node in module.body:
        if not isinstance(node, ast.FunctionDef) or node.name != function_name:
            continue
        for argument, default in zip(node.args.kwonlyargs, node.args.kw_defaults, strict=False):
            if argument.arg != parameter_name:
                continue
            if isinstance(default, ast.Constant) and isinstance(default.value, str):
                return default.value
            return None
        return None
    return None


def _class_attribute_literal(source: str, *, class_name: str, attribute_name: str) -> str | None:
    try:
        module = ast.parse(source)
    except SyntaxError:
        return None
    for node in module.body:
        if not isinstance(node, ast.ClassDef) or node.name != class_name:
            continue
        for statement in node.body:
            if isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name):
                if statement.target.id == attribute_name and isinstance(statement.value, ast.Constant):
                    return statement.value.value if isinstance(statement.value.value, str) else None
            if isinstance(statement, ast.Assign):
                if not any(isinstance(target, ast.Name) and target.id == attribute_name for target in statement.targets):
                    continue
                if isinstance(statement.value, ast.Constant) and isinstance(statement.value.value, str):
                    return statement.value.value
                return None
        return None
    return None


def _run_cycle_adapter_env_default_is_target(source: str) -> bool:
    normalized = "".join(source.replace("'", '"').split())
    return 'os.getenv("AI_SCREENER_POLYMARKET_ADAPTER_KIND","target")' in normalized


def _run_cycle_invalid_adapter_fallback_is_target(source: str) -> bool:
    normalized = "".join(source.replace("'", '"').split())
    return 'ifconfig.polymarket_adapter_kindin{"legacy","target"}else"target"' in normalized


def _classify_mode(
    *,
    client_import_available: bool,
    signer_import_available: bool,
    clob_types_import_available: bool,
    legacy_transport_active: bool,
    legacy_dependency_pin_present: bool,
) -> CapabilityMode:
    if legacy_transport_active and legacy_dependency_pin_present:
        return "legacy_only"
    if (
        client_import_available
        and signer_import_available
        and clob_types_import_available
        and not legacy_transport_active
        and not legacy_dependency_pin_present
    ):
        return "target_ready"
    return "dual_ready"


__all__ = ["PolymarketCapabilityReport", "PolymarketReadinessReport", "probe_polymarket_capabilities"]
