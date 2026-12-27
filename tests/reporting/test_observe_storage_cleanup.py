import json
import subprocess
from pathlib import Path

import pytest

from src.reporting.observe_storage_cleanup import build_observe_cleanup_plan, cleanup_observe_storage


def test_observe_storage_cleanup_dry_run_keeps_audit_logs_by_default(tmp_path: Path) -> None:
    storage = tmp_path / "observe"
    artifacts = storage / "artifacts"
    logs = storage / "logs"
    artifacts.mkdir(parents=True)
    logs.mkdir()
    (artifacts / "cycle-1.json").write_text("{}", encoding="utf-8")
    (artifacts / ".gitkeep").write_text("", encoding="utf-8")
    (storage / "decision_journal.jsonl").write_text(json.dumps({"buggy": True}) + "\n", encoding="utf-8")
    (storage / "shadow_trade_observations.jsonl").write_text(json.dumps({"buggy": True}) + "\n", encoding="utf-8")
    (storage / "observe-cycle-stdout.abc123.json").write_text("{}", encoding="utf-8")
    (logs / "observe-wide.log").write_text("keep", encoding="utf-8")

    payload = cleanup_observe_storage(storage, dry_run=True, active_process_checker=lambda: False)

    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["dry_run"] is True
    assert payload["deleted_count"] == 0
    assert payload["delete_count"] == 4
    assert payload["files"] == [
        "artifacts/cycle-1.json",
        "decision_journal.jsonl",
        "observe-cycle-stdout.abc123.json",
        "shadow_trade_observations.jsonl",
    ]
    assert (artifacts / "cycle-1.json").exists()
    assert (logs / "observe-wide.log").exists()


def test_observe_storage_cleanup_apply_deletes_artifacts_and_jsonl(tmp_path: Path) -> None:
    storage = tmp_path / "observe"
    artifacts = storage / "artifacts"
    artifacts.mkdir(parents=True)
    (artifacts / "cycle-1.json").write_text("{}", encoding="utf-8")
    (storage / "decision_journal.jsonl").write_text("{}\n", encoding="utf-8")

    payload = cleanup_observe_storage(storage, dry_run=False, active_process_checker=lambda: False)

    assert payload["dry_run"] is False
    assert payload["delete_count"] == 2
    assert payload["deleted_count"] == 2
    assert not (artifacts / "cycle-1.json").exists()
    assert not (storage / "decision_journal.jsonl").exists()


def test_observe_storage_cleanup_can_include_logs(tmp_path: Path) -> None:
    storage = tmp_path / "observe"
    logs = storage / "logs"
    logs.mkdir(parents=True)
    (logs / "observe-wide.log").write_text("old log", encoding="utf-8")

    plan = build_observe_cleanup_plan(storage, include_logs=True)

    assert plan.files == (logs / "observe-wide.log",)


def test_observe_storage_cleanup_refuses_when_observe_process_active(tmp_path: Path) -> None:
    storage = tmp_path / "observe"
    storage.mkdir()

    with pytest.raises(RuntimeError, match="observe/run_cycle process is active"):
        cleanup_observe_storage(storage, active_process_checker=lambda: True)


@pytest.mark.parametrize("status", [None, 2])
def test_cleanup_refuses_apply_if_process_check_is_unavailable(tmp_path: Path, monkeypatch, status) -> None:
    def failed_check(*args, **kwargs):
        if status is None:
            raise FileNotFoundError
        return subprocess.CompletedProcess(args, status)

    monkeypatch.setattr(subprocess, "run", failed_check)
    sample = tmp_path / "example.jsonl"
    sample.write_text("example", encoding="utf-8")
    assert cleanup_observe_storage(tmp_path)["delete_count"] == 1
    with pytest.raises(RuntimeError, match="process state"):
        cleanup_observe_storage(tmp_path, dry_run=False)
    assert sample.read_text(encoding="utf-8") == "example"


def test_cleanup_preserves_writer_lock_and_refuses_apply(tmp_path: Path) -> None:
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    lock = artifacts / ".observe-cycle.lock"
    lock.write_text("active", encoding="utf-8")
    assert build_observe_cleanup_plan(tmp_path).files == ()
    with pytest.raises(RuntimeError, match="lock exists"):
        cleanup_observe_storage(tmp_path, dry_run=False, active_process_checker=lambda: False)
    assert lock.read_text(encoding="utf-8") == "active"


@pytest.mark.parametrize("alias", ["artifacts", "artifacts/example.json", "retention_cleanup_report.json"])
def test_cleanup_rejects_linked_locations_before_deleting(tmp_path: Path, alias: str) -> None:
    keep = tmp_path / "keep"
    keep.mkdir()
    target = keep / "original.txt"
    target.write_text("original", encoding="utf-8")
    link = tmp_path / alias
    link.parent.mkdir(exist_ok=True)
    try:
        link.symlink_to(keep if alias == "artifacts" else target, target_is_directory=alias == "artifacts")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks unavailable")
    sample = tmp_path / "example.jsonl"
    sample.write_text("example", encoding="utf-8")
    with pytest.raises(ValueError, match="linked"):
        cleanup_observe_storage(tmp_path, dry_run=False, active_process_checker=lambda: False)
    assert target.read_text(encoding="utf-8") == "original"
    assert sample.read_text(encoding="utf-8") == "example"
    assert link.is_symlink()



def test_observe_storage_cleanup_preserves_artifacts_referenced_by_complete_cycle_manifest(tmp_path: Path) -> None:
    storage = tmp_path / "observe"
    artifacts = storage / "artifacts"
    artifacts.mkdir(parents=True)
    support = artifacts / "cross-venue-ev-cycle-2.json"
    support.write_text(json.dumps({"cycle_id": 2, "status": "retained"}, sort_keys=True), encoding="utf-8")
    cycle = artifacts / "cycle-2.json"
    cycle.write_text(
        json.dumps(
            {
                "cycle_id": 2,
                "cycle_complete": True,
                "cycle_completion_marker_path": "cycle-2.complete.json",
                "artifact_lineage_ready": True,
                "artifact_lineage_rows": [
                    {
                        "artifact_path": support.name,
                        "artifact_provenance": "observed_file_hash",
                    }
                ],
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    marker = artifacts / "cycle-2.complete.json"
    marker.write_text(json.dumps({"cycle_id": 2, "cycle_artifact_path": cycle.name}, sort_keys=True), encoding="utf-8")
    stale = artifacts / "stale-cycle-1.json"
    stale.write_text("{}", encoding="utf-8")
    (storage / "decision_journal.jsonl").write_text("{}\n", encoding="utf-8")

    payload = cleanup_observe_storage(storage, dry_run=False, active_process_checker=lambda: False)

    assert payload["retention_policy"] == "protect_complete_cycle_manifest_references_v1"
    assert payload["protected_referenced_artifact_count"] == 3
    assert payload["protected_referenced_artifacts"] == [
        "artifacts/cross-venue-ev-cycle-2.json",
        "artifacts/cycle-2.complete.json",
        "artifacts/cycle-2.json",
    ]
    assert (support).exists()
    assert (cycle).exists()
    assert (marker).exists()
    assert not stale.exists()
    assert not (storage / "decision_journal.jsonl").exists()
    report_path = storage / "retention_cleanup_report.json"
    assert report_path.exists()
    report_payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert report_payload["deleted_count"] == payload["deleted_count"]
    assert report_payload["protected_referenced_artifacts"] == payload["protected_referenced_artifacts"]
