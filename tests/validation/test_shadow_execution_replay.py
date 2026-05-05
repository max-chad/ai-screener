from __future__ import annotations

import pytest

from src.validation.shadow_execution_replay import (
    build_shadow_execution_replay,
    replay_shadow_trade_input,
    replay_shadow_trade_observation,
    shadow_execution_replay_row_to_dict,
    summarize_shadow_execution_replay,
)
from src.validation.shadow_pnl import ShadowTradeInput, ShadowTradeObservation


def _input(**overrides: object) -> ShadowTradeInput:
    data: dict[str, object] = {
        "cycle_id": 42,
        "candidate_key": "candidate-1",
        "hypothesis_id": "hypothesis-1",
        "market_id": "market-1",
        "token_id": "token-1",
        "family": "spread_dislocation_mean_reversion",
        "trade_side": "buy",
        "decision": "promote",
        "validation_score": 0.81,
        "adjusted_score": 0.79,
        "reference_price": 0.42,
        "requested_notional": 5.0,
        "entry_ts": 120.0,
        "book_ts": "100",
    }
    data.update(overrides)
    return ShadowTradeInput(**data)  # type: ignore[arg-type]


def _observation(**overrides: object) -> ShadowTradeObservation:
    data: dict[str, object] = {
        "cycle_id": 42,
        "candidate_key": "candidate-legacy",
        "market_id": "market-legacy",
        "token_id": "token-legacy",
        "family": "spread_dislocation_mean_reversion",
        "trade_side": "buy",
        "observation_status": "observed",
        "entry_price": 0.43,
        "simulated_fill_price": 0.43,
        "requested_notional": 5.0,
        "executable_notional": 5.0,
        "fee_notional": 0.0,
        "spread_slippage_bps": 0.0,
        "executable_edge_bps": 100.0,
        "net_entry_edge_bps": 100.0,
        "blocked_reasons": (),
        "entry_ts": 120.0,
        "book_ts": "100",
        "ask_book_levels": "[[0.43, 20.0]]",
    }
    data.update(overrides)
    return ShadowTradeObservation(**data)  # type: ignore[arg-type]


def test_replay_does_not_fallback_to_legacy_depth_without_book_levels() -> None:
    row = _input(best_ask=0.43, ask_depth_notional=100.0, capacity_notional=100.0)

    replay = replay_shadow_trade_input(row)

    assert replay.execution_replay_version == 1
    assert replay.advisory_only is True
    assert replay.not_for_runtime_policy is True
    assert replay.status == "blocked"
    assert replay.reasons == ("book_levels_missing",)
    assert replay.executable_notional == pytest.approx(0.0)
    assert replay.average_fill_price is None
    assert replay.fill_qualified is False
    assert replay.markout_eligible is False


def test_replay_gates_stale_and_missing_quote_age() -> None:
    stale = replay_shadow_trade_input(
        _input(ask_book_levels="[[0.43, 20.0]]", book_ts="100", entry_ts=500.0),
        max_quote_age_seconds=60.0,
    )
    missing = replay_shadow_trade_input(_input(ask_book_levels="[[0.43, 20.0]]", book_ts="", entry_ts=120.0))

    assert stale.status == "blocked"
    assert stale.reasons == ("quote_stale",)
    assert stale.quote_age_seconds == pytest.approx(400.0)
    assert stale.markout_eligible is False
    assert missing.status == "blocked"
    assert missing.reasons == ("quote_age_missing",)
    assert missing.quote_age_seconds is None


def test_replay_blocks_future_quote_age() -> None:
    replay = replay_shadow_trade_input(_input(ask_book_levels="[[0.43, 20.0]]", book_ts="200", entry_ts=100.0))

    assert replay.status == "blocked"
    assert replay.reasons == ("quote_from_future",)
    assert replay.quote_age_seconds == pytest.approx(-100.0)
    assert replay.fill_qualified is False
    assert replay.markout_eligible is False


def test_replay_rows_carry_advisory_flags_and_legacy_marker() -> None:
    replay = replay_shadow_trade_observation(_observation())
    payload = shadow_execution_replay_row_to_dict(replay)

    assert replay.execution_replay_version == 1
    assert replay.advisory_only is True
    assert replay.not_for_runtime_policy is True
    assert replay.legacy_advisory is True
    assert replay.fill_qualified is True
    assert replay.markout_eligible is True
    assert replay.status == "full"
    assert payload["execution_replay_version"] == 1
    assert payload["advisory_only"] is True
    assert payload["not_for_runtime_policy"] is True
    assert payload["legacy_advisory"] is True


def test_execution_replay_summary_is_deterministic() -> None:
    rows = build_shadow_execution_replay(
        [
            _input(candidate_key="full", ask_book_levels="[[0.43, 20.0]]"),
            _input(candidate_key="stale", ask_book_levels="[[0.43, 20.0]]", entry_ts=500.0),
            _input(candidate_key="missing-levels", ask_depth_notional=100.0, capacity_notional=100.0),
        ],
        max_quote_age_seconds=60.0,
    )

    summary = summarize_shadow_execution_replay(rows)

    assert summary == {
        "execution_replay_version": 1,
        "execution_replay_advisory_only": True,
        "execution_replay_not_for_runtime_policy": True,
        "execution_replay_total_count": 3,
        "execution_replay_fill_qualified_count": 1,
        "execution_replay_markout_eligible_count": 1,
        "execution_replay_blocked_count": 2,
        "execution_replay_quote_stale_count": 1,
        "execution_replay_quote_age_missing_count": 0,
        "execution_replay_status_counts": {"blocked": 2, "full": 1},
        "execution_replay_reason_counts": {"book_levels_missing": 1, "quote_stale": 1},
    }
