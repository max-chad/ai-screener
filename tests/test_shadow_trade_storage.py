from __future__ import annotations

import json
from pathlib import Path

from src.storage import InMemoryStorage, JsonlStorage
from src.validation.shadow_pnl import ShadowTradeObservation, shadow_trade_observation_to_dict


def _observation(
    *,
    cycle_id: int,
    candidate_key: str,
    market_id: str = "m-1",
    token_id: str = "tok-1",
    family: str = "spread_dislocation_mean_reversion",
    status: str = "observed",
    blocked_reasons: tuple[str, ...] = (),
    requested_notional: float = 2.0,
    executable_notional: float = 2.0,
    executable_edge_bps: float = 75.0,
    net_entry_edge_bps: float = 75.0,
) -> ShadowTradeObservation:
    return ShadowTradeObservation(
        cycle_id=cycle_id,
        candidate_key=candidate_key,
        market_id=market_id,
        token_id=token_id,
        family=family,
        trade_side="buy",
        observation_status=status,
        entry_price=0.42 if status == "observed" else None,
        simulated_fill_price=0.42 if status == "observed" else None,
        requested_notional=requested_notional,
        executable_notional=executable_notional,
        fee_notional=0.0,
        spread_slippage_bps=0.0,
        executable_edge_bps=executable_edge_bps,
        net_entry_edge_bps=net_entry_edge_bps,
        blocked_reasons=blocked_reasons,
    )


def test_in_memory_storage_roundtrips_shadow_trade_observations_by_cycle() -> None:
    storage = InMemoryStorage()
    first = _observation(cycle_id=101, candidate_key="k-1")
    second = _observation(cycle_id=102, candidate_key="k-2", market_id="m-2")

    storage.save_shadow_trade_observations([first, second])

    assert storage.list_shadow_trade_observations() == [first, second]
    assert storage.list_shadow_trade_observations(cycle_id=101) == [first]
    assert storage.list_shadow_trade_observations(cycle_id=999) == []


def test_jsonl_storage_uses_separate_shadow_trade_stream_and_ignores_unknown_fields(tmp_path) -> None:
    storage = JsonlStorage(root_dir=tmp_path)
    observed = _observation(cycle_id=7, candidate_key="k-observed")
    blocked = _observation(
        cycle_id=8,
        candidate_key="k-blocked",
        market_id="m-blocked",
        token_id="",
        status="blocked",
        blocked_reasons=("missing_token_id",),
        executable_notional=0.0,
        executable_edge_bps=0.0,
        net_entry_edge_bps=0.0,
    )

    assert storage.list_shadow_trade_observations() == []

    storage.save_shadow_trade_observations([observed, blocked])

    shadow_path = tmp_path / "shadow_trade_observations.jsonl"
    assert shadow_path.exists()
    assert not (tmp_path / "decision_journal.jsonl").exists()
    assert len(shadow_path.read_text(encoding="utf-8").splitlines()) == 2

    future_row = shadow_trade_observation_to_dict(observed)
    future_row["cycle_id"] = 9
    future_row["candidate_key"] = "k-future"
    future_row["future_schema_field"] = {"ignored": True}
    with shadow_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(future_row, ensure_ascii=False, sort_keys=True) + "\n")

    restored_all = storage.list_shadow_trade_observations()
    assert [row.cycle_id for row in restored_all] == [7, 8, 9]
    assert restored_all[0] == observed
    assert restored_all[1] == blocked
    assert restored_all[2].candidate_key == "k-future"

    restored_cycle = storage.list_shadow_trade_observations(cycle_id=8)
    assert restored_cycle == [blocked]


def test_jsonl_shadow_observations_are_upserted_by_logical_identity(tmp_path: Path) -> None:
    storage = JsonlStorage(root_dir=tmp_path)
    original = _observation(cycle_id=7, candidate_key="k-upsert")
    enriched = ShadowTradeObservation(
        **{
            **shadow_trade_observation_to_dict(original),
            "event_type": "shadow_markout_updated",
            "observation_version": 2,
            "markout_30m_bps": 42.0,
            "markout_status_by_horizon": {"30m": "observed"},
        }
    )

    storage.save_shadow_trade_observations([original])
    storage.save_shadow_trade_observations([enriched])

    shadow_path = tmp_path / "shadow_trade_observations.jsonl"
    assert len(shadow_path.read_text(encoding="utf-8").splitlines()) == 1
    restored = storage.list_shadow_trade_observations()
    assert len(restored) == 1
    assert restored[0].candidate_key == "k-upsert"
    assert restored[0].event_type == "shadow_markout_updated"
    assert restored[0].observation_version == 2
    assert restored[0].markout_30m_bps == 42.0


def test_jsonl_storage_roundtrips_shadow_markout_and_outcome_fields(tmp_path: Path) -> None:
    storage = JsonlStorage(tmp_path)
    observation = _observation(cycle_id=501, candidate_key="k-phase2")
    observation = ShadowTradeObservation(
        **{
            **shadow_trade_observation_to_dict(observation),
            "entry_ts": 12345.0,
            "markout_5m_bps": 125.0,
            "markout_15m_bps": 90.0,
            "markout_1h_bps": 55.0,
            "markout_4h_bps": -12.5,
            "markout_status_by_horizon": {
                "5m": "observed",
                "15m": "observed",
                "30m": "pending",
                "1h": "observed",
                "2h": "pending",
                "4h": "observed",
                "24h": "pending",
            },
            "resolution_status": "resolved",
            "resolution_price": 1.0,
            "resolved_win_loss": "win",
            "gross_resolution_pnl": 2.0,
            "net_resolution_pnl": 1.95,
            "outcome_source": "fixture",
            "outcome_checked_ts": 13000.0,
        }
    )

    storage.save_shadow_trade_observations([observation])
    restored = storage.list_shadow_trade_observations(cycle_id=501)[0]

    assert restored.entry_ts == 12345.0
    assert restored.markout_5m_bps == 125.0
    assert restored.markout_15m_bps == 90.0
    assert restored.markout_1h_bps == 55.0
    assert restored.markout_4h_bps == -12.5
    assert dict(restored.markout_status_by_horizon)["5m"] == "observed"
    assert dict(restored.markout_status_by_horizon)["15m"] == "observed"
    assert dict(restored.markout_status_by_horizon)["1h"] == "observed"
    assert dict(restored.markout_status_by_horizon)["4h"] == "observed"
    assert restored.resolution_status == "resolved"
    assert restored.resolution_price == 1.0
    assert restored.resolved_win_loss == "win"
    assert restored.gross_resolution_pnl == 2.0
    assert restored.net_resolution_pnl == 1.95
    assert restored.outcome_source == "fixture"
    assert restored.outcome_checked_ts == 13000.0
