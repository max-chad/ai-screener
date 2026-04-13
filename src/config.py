from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class Settings:
    timezone: str = "UTC"
    simulation_only: bool = True
