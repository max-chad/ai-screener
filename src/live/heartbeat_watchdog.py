from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

HeartbeatLevel = Literal["healthy", "degraded", "stale"]


@dataclass(slots=True, frozen=True)
class HeartbeatWatchdogConfig:
    heartbeat_interval_seconds: float = 5.0
    heartbeat_ack_timeout_seconds: float = 10.0
    activity_degraded_after_seconds: float = 5.0
    activity_stale_after_seconds: float = 12.0


@dataclass(slots=True, frozen=True)
class HeartbeatStatus:
    level: HeartbeatLevel
    reasons: tuple[str, ...]
    heartbeat_due: bool
    pending_heartbeat_id: str | None
    last_heartbeat_sent_at: float | None
    last_heartbeat_ack_at: float | None
    last_channel_activity_at: float | None
    last_seen_sequence: int | None


class HeartbeatWatchdog:
    def __init__(self, *, config: HeartbeatWatchdogConfig | None = None) -> None:
        self.config = config or HeartbeatWatchdogConfig()
        self._last_heartbeat_sent_at: float | None = None
        self._last_heartbeat_ack_at: float | None = None
        self._last_channel_activity_at: float | None = None
        self._last_seen_sequence: int | None = None
        self._pending_heartbeat_id: str | None = None

    def record_heartbeat_sent(self, *, sent_at: float, heartbeat_id: str | None = None) -> None:
        self._last_heartbeat_sent_at = float(sent_at)
        normalized_heartbeat_id = str(heartbeat_id or "").strip()
        self._pending_heartbeat_id = normalized_heartbeat_id or None

    def record_heartbeat_ack(self, *, ack_at: float, heartbeat_id: str | None = None) -> bool:
        normalized_heartbeat_id = str(heartbeat_id or "").strip() or None
        if self._pending_heartbeat_id and normalized_heartbeat_id not in {None, self._pending_heartbeat_id}:
            return False
        self._last_heartbeat_ack_at = float(ack_at)
        self._pending_heartbeat_id = None
        return True

    def observe_channel_activity(self, *, observed_at: float, sequence: int | None = None) -> None:
        self._last_channel_activity_at = float(observed_at)
        if sequence is not None:
            self._last_seen_sequence = int(sequence)

    def assess(self, *, now: float) -> HeartbeatStatus:
        now_ts = float(now)
        reasons: list[str] = []
        level: HeartbeatLevel = "healthy"

        observations = (self._last_heartbeat_sent_at, self._last_heartbeat_ack_at, self._last_channel_activity_at)
        if not math.isfinite(now_ts) or any(
            not math.isfinite(value) or value > now_ts for value in observations if value is not None
        ):
            reasons.append("heartbeat_clock_invalid")
            level = "stale"

        heartbeat_due = False
        ack_timed_out = False
        if self._last_heartbeat_sent_at is not None:
            send_age = now_ts - self._last_heartbeat_sent_at
            heartbeat_due = send_age >= self.config.heartbeat_interval_seconds
            ack_timed_out = send_age >= self.config.heartbeat_ack_timeout_seconds and (
                self._last_heartbeat_ack_at is None
                or self._last_heartbeat_ack_at < self._last_heartbeat_sent_at
            )
        # If the sender stops, no new pending request will ever time out.
        ack_expired = (
            self._last_heartbeat_ack_at is not None
            and now_ts - self._last_heartbeat_ack_at >= self.config.activity_stale_after_seconds
        )
        if ack_expired or ack_timed_out:
            reasons.append("heartbeat_ack_stale")
            level = "stale"

        if self._last_channel_activity_at is not None:
            activity_age = now_ts - self._last_channel_activity_at
            if activity_age >= self.config.activity_stale_after_seconds:
                reasons.append("channel_activity_stale")
                level = "stale"
            elif activity_age >= self.config.activity_degraded_after_seconds and level != "stale":
                reasons.append("channel_activity_degraded")
                level = "degraded"

        return HeartbeatStatus(
            level=level,
            reasons=tuple(reasons),
            heartbeat_due=heartbeat_due,
            pending_heartbeat_id=self._pending_heartbeat_id,
            last_heartbeat_sent_at=self._last_heartbeat_sent_at,
            last_heartbeat_ack_at=self._last_heartbeat_ack_at,
            last_channel_activity_at=self._last_channel_activity_at,
            last_seen_sequence=self._last_seen_sequence,
        )


__all__ = [
    "HeartbeatLevel",
    "HeartbeatStatus",
    "HeartbeatWatchdog",
    "HeartbeatWatchdogConfig",
]
