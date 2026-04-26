from __future__ import annotations

import pytest

from src.live.polymarket_adapter_factory import build_polymarket_adapter
from src.live.polymarket_legacy_adapter import LegacyPolymarketAdapter
from src.live.polymarket_submitter import PolymarketSubmitterConfig
from src.live.polymarket_target_adapter import TargetPolymarketAdapter


def test_factory_builds_target_adapter_by_default() -> None:
    adapter = build_polymarket_adapter(config=PolymarketSubmitterConfig())

    assert isinstance(adapter, TargetPolymarketAdapter)
    assert adapter.capabilities.submit is True
    assert adapter.capabilities.reconcile is True


def test_factory_still_builds_legacy_adapter_when_explicitly_selected() -> None:
    adapter = build_polymarket_adapter(config=PolymarketSubmitterConfig(), adapter_kind="legacy")

    assert isinstance(adapter, LegacyPolymarketAdapter)
    assert adapter.capabilities.submit is True
    assert adapter.capabilities.reconcile is True


def test_factory_builds_target_adapter_when_selected() -> None:
    adapter = build_polymarket_adapter(config=PolymarketSubmitterConfig(), adapter_kind="target")

    assert isinstance(adapter, TargetPolymarketAdapter)
    assert adapter.capabilities.submit is True
    assert adapter.capabilities.reconcile is True


def test_factory_rejects_unknown_adapter_kind() -> None:
    with pytest.raises(ValueError, match="Unsupported Polymarket adapter kind"):
        build_polymarket_adapter(config=PolymarketSubmitterConfig(), adapter_kind="bogus")
