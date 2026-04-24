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


def test_probe_reports_current_repo_legacy_touchpoints_when_sdk_imports_are_available() -> None:
    report = probe_polymarket_capabilities(REPO_ROOT, importer=_importer_for(set(_SDK_MODULES)))

    assert report.client_import_available is True
    assert report.signer_import_available is True
    assert report.clob_types_import_available is True
    assert report.manual_rest_signing_in_submitter is False
    assert report.manual_rest_signing_in_legacy_transport is True
    assert report.legacy_dependency_pin_present is True
    assert report.mode == "legacy_only"


def test_probe_reports_missing_sdk_imports_without_requiring_real_sdk_install() -> None:
    report = probe_polymarket_capabilities(REPO_ROOT, importer=_importer_for({"py_clob_client.client"}))

    assert report.client_import_available is True
    assert report.signer_import_available is False
    assert report.clob_types_import_available is False
    assert report.manual_rest_signing_in_submitter is False
    assert report.manual_rest_signing_in_legacy_transport is True
    assert report.legacy_dependency_pin_present is True
    assert report.mode == "legacy_only"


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
