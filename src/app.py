from __future__ import annotations

from dataclasses import dataclass

from src.config import Settings
from src.storage import InMemoryStorage


@dataclass(slots=True)
class App:
    settings: Settings
    storage: InMemoryStorage


def create_app(settings: Settings | None = None, storage: InMemoryStorage | None = None) -> App:
    return App(settings=settings or Settings(), storage=storage or InMemoryStorage())
