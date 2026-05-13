import hashlib
import json
from pathlib import Path


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")


def _write_supporting_artifact(artifacts_dir: Path, prefix: str, cycle_id: int, payload: dict | None = None) -> str:
    name = f"{prefix}-cycle-{cycle_id}.json"
    _write_json(artifacts_dir / name, payload or {"cycle_id": cycle_id, "prefix": prefix})
    return name


def _write_cycle(artifacts_dir: Path, cycle_id: int, *, prefixes: tuple[str, ...], complete: bool = True) -> None:
    lineage_rows = []
    for prefix in prefixes:
        name = _write_supporting_artifact(artifacts_dir, prefix, cycle_id)
        content = (artifacts_dir / name).read_bytes()
        lineage_rows.append(
            {
                "artifact_path": name,
                "artifact_bytes": len(content),
                "artifact_sha256": hashlib.sha256(content).hexdigest(),
                "artifact_provenance": "observed_file_hash",
            }
        )
    cycle_path = artifacts_dir / f"cycle-{cycle_id}.json"
    cycle_payload = {
        "cycle_id": cycle_id,
        "cycle_complete": complete,
        "cycle_completion_marker_path": f"cycle-{cycle_id}.complete.json",
        "artifact_lineage_ready": bool(lineage_rows),
        "artifact_lineage_row_count": len(lineage_rows),
        "artifact_lineage_rows": lineage_rows,
        "forecast_oos_calibration_report": {"advisory_only": True, "not_for_runtime_policy": True},
        "observe_profitability_calibration_schema": "observe_profitability_calibration_v1",
    }
    _write_json(cycle_path, cycle_payload)
    cycle_bytes = cycle_path.read_bytes()
    _write_json(
        artifacts_dir / f"cycle-{cycle_id}.complete.json",
        {
            "schema_version": 1,
            "marker_schema": "cycle_completion_marker_v1",
            "cycle_id": cycle_id,
            "cycle_complete": True,
            "cycle_artifact_path": cycle_path.name,
            "cycle_artifact_sha256": hashlib.sha256(cycle_bytes).hexdigest(),
            "cycle_artifact_bytes": len(cycle_bytes),
        },
    )


def test_observe_artifact_provenance_reports_complete_retained_cycle(tmp_path: Path) -> None:
    from src.reporting.observe_artifact_provenance import build_observe_artifact_provenance_report

    required = (
        "hyperliquid-observe",
        "venue-evidence",
        "cross-venue-equivalence",
        "cross-venue-ev",
        "shadow-execution-replay",
    )
    _write_cycle(tmp_path, 101, prefixes=required)

    report = build_observe_artifact_provenance_report(tmp_path, required_artifact_prefixes=required)

    assert report["status"] == "ok"
    assert report["advisory_only"] is True
    assert report["not_for_runtime_policy"] is True
    assert report["latest_cycle_id"] == 101
    assert report["ready_cycle_count"] == 1
    assert report["blocker_counts"] == {}
    assert report["cycles"][0]["completion_marker_valid"] is True
    assert report["cycles"][0]["retained_required_artifact_count"] == len(required)
    assert report["cycles"][0]["missing_required_artifact_prefixes"] == []


def test_observe_artifact_provenance_blocks_missing_required_retention(tmp_path: Path) -> None:
    from src.reporting.observe_artifact_provenance import build_observe_artifact_provenance_report

    _write_cycle(tmp_path, 102, prefixes=("hyperliquid-observe", "venue-evidence"))

    report = build_observe_artifact_provenance_report(
        tmp_path,
        required_artifact_prefixes=("hyperliquid-observe", "venue-evidence", "cross-venue-ev"),
    )

    assert report["status"] == "blocked"
    assert report["blocker_counts"]["missing_required_retained_artifact"] == 1
    assert report["cycles"][0]["missing_required_artifact_prefixes"] == ["cross-venue-ev"]


def test_observe_artifact_provenance_respects_completion_marker_checksum(tmp_path: Path) -> None:
    from src.reporting.observe_artifact_provenance import build_observe_artifact_provenance_report

    _write_cycle(tmp_path, 103, prefixes=("hyperliquid-observe",))
    marker = tmp_path / "cycle-103.complete.json"
    payload = json.loads(marker.read_text(encoding="utf-8"))
    payload["cycle_artifact_sha256"] = "stale"
    _write_json(marker, payload)

    report = build_observe_artifact_provenance_report(
        tmp_path,
        required_artifact_prefixes=("hyperliquid-observe",),
    )

    assert report["status"] == "blocked"
    assert report["ready_cycle_count"] == 0
    assert report["blocker_counts"]["invalid_completion_marker"] == 1
    assert report["cycles"][0]["completion_marker_valid"] is False


def test_observe_artifact_provenance_blocks_missing_supporting_artifact_file(tmp_path: Path) -> None:
    from src.reporting.observe_artifact_provenance import build_observe_artifact_provenance_report

    _write_cycle(tmp_path, 105, prefixes=("hyperliquid-observe",))
    (tmp_path / "hyperliquid-observe-cycle-105.json").unlink()

    report = build_observe_artifact_provenance_report(
        tmp_path,
        required_artifact_prefixes=("hyperliquid-observe",),
    )

    assert report["status"] == "blocked"
    assert report["blocker_counts"]["retained_artifact_missing_or_hash_mismatch"] == 1
    assert report["cycles"][0]["missing_required_artifact_prefixes"] == ["hyperliquid-observe"]


def test_observe_artifact_provenance_blocks_stale_supporting_artifact_hash(tmp_path: Path) -> None:
    from src.reporting.observe_artifact_provenance import build_observe_artifact_provenance_report

    _write_cycle(tmp_path, 106, prefixes=("hyperliquid-observe",))
    _write_json(tmp_path / "hyperliquid-observe-cycle-106.json", {"cycle_id": 106, "mutated": True})

    report = build_observe_artifact_provenance_report(
        tmp_path,
        required_artifact_prefixes=("hyperliquid-observe",),
    )

    assert report["status"] == "blocked"
    assert report["blocker_counts"]["retained_artifact_missing_or_hash_mismatch"] == 1
    assert report["cycles"][0]["missing_required_artifact_prefixes"] == ["hyperliquid-observe"]


def test_observe_artifact_provenance_cli_emits_json(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_artifact_provenance import main

    _write_cycle(tmp_path, 104, prefixes=("hyperliquid-observe",))

    assert main([str(tmp_path), "--required-artifact-prefix", "hyperliquid-observe", "--indent", "0"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ok"
    assert payload["latest_cycle_id"] == 104
