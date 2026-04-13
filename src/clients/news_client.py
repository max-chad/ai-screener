from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.request import Request, urlopen


@dataclass(slots=True)
class NewsClient:
    requester: Callable[[str, float], str] | None = None
    timeout_seconds: float = 5.0
    time_fn: Callable[[], float] = time.monotonic

    def _http_get(self, url: str, timeout: float) -> str:
        req = Request(url, method="GET")
        with urlopen(req, timeout=timeout) as resp:  # nosec - public GET only
            return resp.read().decode("utf-8", errors="replace")

    def get_text(self, url: str) -> tuple[str, float]:
        started = self.time_fn()
        fn = self.requester or self._http_get
        text = fn(url, self.timeout_seconds)
        latency_ms = (self.time_fn() - started) * 1000
        return text, latency_ms

    def get_json(self, url: str) -> tuple[dict[str, Any] | list[Any], float]:
        text, latency = self.get_text(url)
        parsed = json.loads(text)
        if not isinstance(parsed, (dict, list)):
            raise ValueError("JSON root must be object or array")
        return parsed, latency
