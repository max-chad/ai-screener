from __future__ import annotations

from src.live.heartbeat_watchdog import HeartbeatWatchdog, HeartbeatWatchdogConfig


def test_watchdog_reports_healthy_when_ack_and_channel_activity_are_fresh() -> None:
    watchdog = HeartbeatWatchdog(
        config=HeartbeatWatchdogConfig(
            heartbeat_interval_seconds=5.0,
            heartbeat_ack_timeout_seconds=8.0,
            activity_degraded_after_seconds=4.0,
            activity_stale_after_seconds=9.0,
        )
    )
    watchdog.record_heartbeat_sent(sent_at=100.0, heartbeat_id="hb-1")
    watchdog.record_heartbeat_ack(ack_at=101.0, heartbeat_id="hb-1")
    watchdog.observe_channel_activity(observed_at=102.0, sequence=10)

    status = watchdog.assess(now=104.0)

    assert status.level == "healthy"
    assert status.reasons == ()
    assert status.last_seen_sequence == 10
    assert status.heartbeat_due is False


def test_watchdog_reports_degraded_when_channel_activity_slips_past_soft_threshold() -> None:
    watchdog = HeartbeatWatchdog(
        config=HeartbeatWatchdogConfig(
            heartbeat_interval_seconds=5.0,
            heartbeat_ack_timeout_seconds=8.0,
            activity_degraded_after_seconds=3.0,
            activity_stale_after_seconds=9.0,
        )
    )
    watchdog.record_heartbeat_sent(sent_at=100.0, heartbeat_id="hb-1")
    watchdog.record_heartbeat_ack(ack_at=101.0, heartbeat_id="hb-1")
    watchdog.observe_channel_activity(observed_at=100.0, sequence=4)

    status = watchdog.assess(now=104.5)

    assert status.level == "degraded"
    assert "channel_activity_degraded" in status.reasons
    assert "heartbeat_ack_stale" not in status.reasons


def test_watchdog_reports_stale_when_heartbeat_ack_is_missing_too_long() -> None:
    watchdog = HeartbeatWatchdog(
        config=HeartbeatWatchdogConfig(
            heartbeat_interval_seconds=5.0,
            heartbeat_ack_timeout_seconds=4.0,
            activity_degraded_after_seconds=3.0,
            activity_stale_after_seconds=12.0,
        )
    )
    watchdog.record_heartbeat_sent(sent_at=100.0, heartbeat_id="hb-1")
    watchdog.observe_channel_activity(observed_at=101.0, sequence=5)

    status = watchdog.assess(now=105.5)

    assert status.level == "stale"
    assert "heartbeat_ack_stale" in status.reasons
    assert status.pending_heartbeat_id == "hb-1"
