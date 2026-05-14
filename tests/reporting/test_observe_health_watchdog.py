import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _healthy_storage(storage: Path, *, now: datetime) -> None:
    _write_jsonl(storage / "decision_journal.jsonl", [{"cycle_id": 11, "decision": "reject"}])
    _write_jsonl(storage / "shadow_trade_observations.jsonl", [{"cycle_id": 11, "observation_status": "blocked"}])
    artifact = storage / "artifacts" / "cycle-11.json"
    _write_json(
        artifact,
        {
            "cycle_id": 11,
            "execution_mode": "paper",
            "executor_dry_run": True,
            "live_allowed": False,
            "live_submit_attempts_in_cycle": 0,
            "executions_submitted": 0,
            "artifact_lineage_ready": True,
        },
    )
    ts = now.timestamp()
    os.utime(artifact, (ts, ts))


def test_observe_health_watchdog_is_silent_for_fresh_safe_artifact(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)

    assert main(["--observe-storage-dir", str(tmp_path / "observe"), "--max-artifact-age-seconds", "7200", "--now", now.isoformat()]) == 0
    assert capsys.readouterr().out == ""


def test_observe_health_watchdog_alerts_on_stale_latest_artifact(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now - timedelta(hours=3))

    assert main(["--observe-storage-dir", str(tmp_path / "observe"), "--max-artifact-age-seconds", "7200", "--now", now.isoformat()]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "alert"
    assert payload["quiet_when_healthy"] is True
    assert payload["no_agent_watchdog"] is True
    assert payload["safety"]["live_authorized"] is False
    assert payload["findings"][0]["code"] == "latest_artifact_stale"


def test_observe_health_watchdog_alerts_on_live_submission_anomaly(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)
    anomaly_path = tmp_path / "observe" / "artifacts" / "cycle-12.json"
    _write_json(
        anomaly_path,
        {
            "cycle_id": 12,
            "execution_mode": "paper",
            "executor_dry_run": True,
            "live_allowed": False,
            "live_submit_attempts_in_cycle": 1,
            "executions_submitted": 0,
            "artifact_lineage_ready": True,
        },
    )
    os.utime(anomaly_path, (now.timestamp() + 1, now.timestamp() + 1))

    assert main(["--observe-storage-dir", str(tmp_path / "observe"), "--now", now.isoformat()]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert [finding["code"] for finding in payload["findings"]] == ["live_submit_attempt_anomaly"]


def test_observe_health_watchdog_alerts_on_stale_dead_writer_lock(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)
    _write_json(
        tmp_path / "observe" / "artifacts" / ".observe-cycle.lock",
        {
            "lock_schema": "observe_cycle_writer_lock_v1",
            "pid": 99999999,
            "cycle_id": 99,
            "created_at": (now - timedelta(hours=7)).isoformat(),
        },
    )

    assert main(["--observe-storage-dir", str(tmp_path / "observe"), "--now", now.isoformat()]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["findings"][0]["code"] == "stale_dead_writer_lock"
    assert payload["findings"][0]["lock_payload"]["cycle_id"] == 99


def test_observe_health_watchdog_treats_pid_reuse_lock_as_dead(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)
    _write_json(
        tmp_path / "observe" / "artifacts" / ".observe-cycle.lock",
        {
            "lock_schema": "observe_cycle_writer_lock_v1",
            "pid": os.getpid(),
            "process_start_ticks": -1,
            "cycle_id": 100,
            "created_at": now.isoformat(),
        },
    )

    assert main(["--observe-storage-dir", str(tmp_path / "observe"), "--now", now.isoformat()]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["findings"][0]["code"] == "stale_dead_writer_lock"
    assert payload["findings"][0]["lock_payload"]["cycle_id"] == 100


def test_observe_health_watchdog_keeps_fresh_active_writer_lock_quiet(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)
    _write_json(
        tmp_path / "observe" / "artifacts" / ".observe-cycle.lock",
        {
            "lock_schema": "observe_cycle_writer_lock_v1",
            "pid": os.getpid(),
            "cycle_id": 101,
            "created_at": now.isoformat(),
        },
    )

    assert main(["--observe-storage-dir", str(tmp_path / "observe"), "--now", now.isoformat()]) == 0
    assert capsys.readouterr().out == ""


def test_observe_health_watchdog_exit_zero_on_alert_for_no_agent_delivery(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    assert main(["--observe-storage-dir", str(tmp_path / "missing"), "--exit-zero-on-alert"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "alert"
    assert payload["findings"][0]["code"] == "latest_artifact_missing"


def test_observe_health_watchdog_print_healthy_outputs_status_json(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)

    assert main(["--observe-storage-dir", str(tmp_path / "observe"), "--print-healthy", "--now", now.isoformat()]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "healthy"


def test_observe_health_watchdog_handles_artifact_stat_race(tmp_path: Path, monkeypatch, capsys) -> None:
    from src.reporting import observe_health_watchdog

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)
    raced_path = tmp_path / "observe" / "artifacts" / "cycle-12.json"
    _write_json(
        raced_path,
        {
            "cycle_id": 12,
            "execution_mode": "paper",
            "executor_dry_run": True,
            "live_allowed": False,
            "live_submit_attempts_in_cycle": 0,
            "executions_submitted": 0,
            "artifact_lineage_ready": True,
        },
    )

    original_stat = Path.stat
    stat_calls = {"raced": 0}

    def racing_stat(self: Path, *args, **kwargs):
        if self == raced_path:
            stat_calls["raced"] += 1
            if stat_calls["raced"] > 1:
                raise FileNotFoundError(str(self))
        return original_stat(self, *args, **kwargs)

    monkeypatch.setattr(observe_health_watchdog.Path, "stat", racing_stat)

    assert observe_health_watchdog.main(["--observe-storage-dir", str(tmp_path / "observe"), "--now", now.isoformat()]) == 0
    assert capsys.readouterr().out == ""


def test_observe_health_watchdog_treats_unreadable_start_ticks_as_suspicious(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    from src.reporting import observe_health_watchdog

    now = datetime(2026, 5, 13, 9, 0, tzinfo=timezone.utc)
    _healthy_storage(tmp_path / "observe", now=now)
    _write_json(
        tmp_path / "observe" / "artifacts" / ".observe-cycle.lock",
        {
            "lock_schema": "observe_cycle_writer_lock_v1",
            "pid": os.getpid(),
            "process_start_ticks": 123,
            "cycle_id": 102,
            "created_at": now.isoformat(),
        },
    )
    monkeypatch.setattr(observe_health_watchdog, "_process_start_ticks", lambda _pid: None)

    assert observe_health_watchdog.main(["--observe-storage-dir", str(tmp_path / "observe"), "--now", now.isoformat()]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["findings"][0]["code"] == "stale_dead_writer_lock"


def test_observe_health_watchdog_alerts_when_latest_artifact_missing(tmp_path: Path, capsys) -> None:
    from src.reporting.observe_health_watchdog import main

    storage = tmp_path / "observe"
    (storage / "artifacts").mkdir(parents=True)
    _write_jsonl(storage / "decision_journal.jsonl", [])
    _write_jsonl(storage / "shadow_trade_observations.jsonl", [])

    assert main(["--observe-storage-dir", str(storage)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["findings"][0]["code"] == "latest_artifact_missing"
