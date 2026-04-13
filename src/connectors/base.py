from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(slots=True, frozen=True)
class CatalystEvent:
    source: str
    title: str
    url: str
    timestamp_utc: str
    latency_ms: float


class CatalystConnector(Protocol):
    def fetch(self) -> list[CatalystEvent]:
        ...
