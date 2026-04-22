from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class DSPyCacheProtocol(Protocol):
    def get(self, namespace: str, key: str) -> dict[str, Any] | None:
        ...

    def set(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        ...


def _cache_slot(namespace: str, key: str) -> str:
    return f"{namespace}:{key}"


@dataclass(slots=True)
class InMemoryDSPyCache:
    _store: dict[str, dict[str, Any]] = field(default_factory=dict)

    def get(self, namespace: str, key: str) -> dict[str, Any] | None:
        payload = self._store.get(_cache_slot(namespace, key))
        return dict(payload) if payload is not None else None

    def set(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        self._store[_cache_slot(namespace, key)] = dict(value)


@dataclass(slots=True)
class JsonFileDSPyCache:
    path: Path | str

    def __post_init__(self) -> None:
        self.path = Path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _load(self) -> dict[str, dict[str, Any]]:
        path = Path(self.path)
        if not path.exists():
            return {}
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return {}
        return {str(key): dict(value) for key, value in payload.items() if isinstance(value, dict)}

    def _save(self, payload: dict[str, dict[str, Any]]) -> None:
        Path(self.path).write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True), encoding="utf-8")

    def get(self, namespace: str, key: str) -> dict[str, Any] | None:
        payload = self._load().get(_cache_slot(namespace, key))
        return dict(payload) if payload is not None else None

    def set(self, namespace: str, key: str, value: dict[str, Any]) -> None:
        payload = self._load()
        payload[_cache_slot(namespace, key)] = dict(value)
        self._save(payload)
