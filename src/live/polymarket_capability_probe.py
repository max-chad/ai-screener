from __future__ import annotations

import ast
import importlib
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

CapabilityMode = Literal["legacy_only", "dual_ready", "target_ready"]
ModuleImporter = Callable[[str], object]

_LEGACY_PY_CLOB_CLIENT_UPPER_BOUND = "<0.35"
_MANUAL_SIGNING_MARKERS = (
    "def _auth_headers(",
    '"POLY_SIGNATURE"',
    '"POLY_API_KEY"',
    '"/order"',
)
_LEGACY_TRANSPORT_MARKERS = _MANUAL_SIGNING_MARKERS + ('"/orders/',)


@dataclass(slots=True, frozen=True)
class PolymarketCapabilityReport:
    client_import_available: bool
    signer_import_available: bool
    clob_types_import_available: bool
    manual_rest_signing_in_submitter: bool
    manual_rest_signing_in_legacy_transport: bool
    legacy_dependency_pin_present: bool
    mode: CapabilityMode


def probe_polymarket_capabilities(
    repo_root: str | Path | None = None,
    *,
    importer: ModuleImporter | None = None,
) -> PolymarketCapabilityReport:
    resolved_root = _resolve_repo_root(repo_root)
    import_module = importer or importlib.import_module
    submitter_source = _read_text(resolved_root / "src/live/polymarket_submitter.py")
    legacy_transport_source = _read_text(resolved_root / "src/live/polymarket_legacy_transport.py")
    pyproject_text = _read_text(resolved_root / "pyproject.toml")

    client_import_available = _import_available("py_clob_client.client", import_module)
    signer_import_available = _import_available("py_clob_client.signer", import_module)
    clob_types_import_available = _import_available("py_clob_client.clob_types", import_module)
    manual_rest_signing_in_submitter = _has_manual_rest_signing_in_submitter(submitter_source)
    manual_rest_signing_in_legacy_transport = _has_manual_rest_signing_in_legacy_transport(legacy_transport_source)
    legacy_dependency_pin_present = _has_legacy_py_clob_client_pin(pyproject_text)

    return PolymarketCapabilityReport(
        client_import_available=client_import_available,
        signer_import_available=signer_import_available,
        clob_types_import_available=clob_types_import_available,
        manual_rest_signing_in_submitter=manual_rest_signing_in_submitter,
        manual_rest_signing_in_legacy_transport=manual_rest_signing_in_legacy_transport,
        legacy_dependency_pin_present=legacy_dependency_pin_present,
        mode=_classify_mode(
            client_import_available=client_import_available,
            signer_import_available=signer_import_available,
            clob_types_import_available=clob_types_import_available,
            manual_rest_signing_in_submitter=manual_rest_signing_in_submitter,
            manual_rest_signing_in_legacy_transport=manual_rest_signing_in_legacy_transport,
            legacy_dependency_pin_present=legacy_dependency_pin_present,
        ),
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


def _classify_mode(
    *,
    client_import_available: bool,
    signer_import_available: bool,
    clob_types_import_available: bool,
    manual_rest_signing_in_submitter: bool,
    manual_rest_signing_in_legacy_transport: bool,
    legacy_dependency_pin_present: bool,
) -> CapabilityMode:
    manual_rest_signing_present = manual_rest_signing_in_submitter or manual_rest_signing_in_legacy_transport
    if manual_rest_signing_present and legacy_dependency_pin_present:
        return "legacy_only"
    if (
        client_import_available
        and signer_import_available
        and clob_types_import_available
        and not manual_rest_signing_present
        and not legacy_dependency_pin_present
    ):
        return "target_ready"
    return "dual_ready"


__all__ = ["PolymarketCapabilityReport", "probe_polymarket_capabilities"]
