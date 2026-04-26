from __future__ import annotations

from typing import Literal

from src.live.polymarket_adapter_protocol import PolymarketAdapterProtocol
from src.live.polymarket_legacy_adapter import LegacyPolymarketAdapter
from src.live.polymarket_submitter import PolymarketSubmitterConfig
from src.live.polymarket_target_adapter import TargetPolymarketAdapter

PolymarketAdapterKind = Literal["legacy", "target"]


def build_polymarket_adapter(
    config: PolymarketSubmitterConfig,
    *,
    adapter_kind: PolymarketAdapterKind = "target",
) -> PolymarketAdapterProtocol:
    if adapter_kind == "legacy":
        return LegacyPolymarketAdapter(config=config)
    if adapter_kind == "target":
        return TargetPolymarketAdapter(config=config)
    raise ValueError(f"Unsupported Polymarket adapter kind: {adapter_kind}")


__all__ = ["PolymarketAdapterKind", "build_polymarket_adapter"]
