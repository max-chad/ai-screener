from __future__ import annotations

from dataclasses import replace
import json
import math

import pytest

from src.storage import DecisionJournalEntry
from src.validation.shadow_pnl import (
    ShadowPriceObservation,
    ShadowTradeInput,
    apply_markouts_to_shadow_observation,
    build_shadow_candidate_key,
    build_shadow_trade_observation,
    build_shadow_trade_observations,
    shadow_trade_observation_from_dict,
    shadow_trade_observation_to_dict,
)


def _entry(
    *,
    cycle_id: int = 42,
    hypothesis_id: str = "hypothesis-1",
    market_id: str = "market-1",
    decision: str = "promote",
    family: str = "spread_dislocation_mean_reversion",
    token_id: str = "token-1",
    trade_side: str = "buy",
    reference_price: float = 0.42,
    structural_pair_executable_edge_bps: float = 0.0,
    structural_pair_recommended_notional: float = 0.0,
    structural_leg_fill_assumptions: str = "",
    decision_ts: float = 1000.0,
) -> DecisionJournalEntry:
    return DecisionJournalEntry(
        cycle_id=cycle_id,
        hypothesis_id=hypothesis_id,
        market_id=market_id,
        decision=decision,
        decision_reason="test",
        validation_score=0.81,
        adjusted_score=0.79,
        regime_state="ok",
        live_allowed=True,
        family=family,
        token_id=token_id,
        trade_side=trade_side,
        reference_price=reference_price,
        structural_pair_executable_edge_bps=structural_pair_executable_edge_bps,
        structural_pair_recommended_notional=structural_pair_recommended_notional,
        structural_leg_fill_assumptions=structural_leg_fill_assumptions,
        decision_ts=decision_ts,
    )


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
        "entry_ts": 1000.0,
    }
    data.update(overrides)
    return ShadowTradeInput(**data)  # type: ignore[arg-type]


def test_valid_promoted_candidate_input_creates_observed_shadow_trade() -> None:
    observation = build_shadow_trade_observation(_input())

    assert observation.observation_status == "observed"
    assert observation.entry_price == pytest.approx(0.42)
    assert observation.simulated_fill_price == pytest.approx(0.42)
    assert observation.requested_notional == pytest.approx(5.0)
    assert observation.executable_notional == pytest.approx(5.0)
    assert observation.fee_notional == pytest.approx(0.0)
    assert observation.spread_slippage_bps == pytest.approx(0.0)
    assert observation.executable_edge_bps == pytest.approx(0.0)
    assert observation.net_entry_edge_bps == pytest.approx(0.0)
    assert observation.blocked_reasons == ()


def test_buy_shadow_entry_uses_executable_ask_fees_slippage_and_capacity() -> None:
    observation = build_shadow_trade_observation(
        _input(
            reference_price=0.42,
            trade_side="buy",
            requested_notional=5.0,
            best_bid=0.41,
            best_ask=0.43,
            spread_bps=80.0,
            ask_depth_notional=2.0,
            fees_bps=20.0,
            slippage_bps=5.0,
            structural_pair_executable_edge_bps=120.0,
        )
    )

    assert observation.observation_status == "observed"
    assert observation.entry_price == pytest.approx(0.43)
    assert observation.simulated_fill_price == pytest.approx(0.43)
    assert observation.executable_notional == pytest.approx(2.0)
    assert observation.fee_notional == pytest.approx(2.0 * 20.0 / 10_000.0)
    assert observation.spread_slippage_bps == pytest.approx(85.0)
    assert observation.executable_edge_bps == pytest.approx(120.0)
    assert observation.net_entry_edge_bps == pytest.approx(15.0)
    assert observation.blocked_reasons == ("partial_fill",)


def test_sell_shadow_entry_uses_executable_bid_and_bid_depth() -> None:
    observation = build_shadow_trade_observation(
        _input(
            reference_price=0.42,
            trade_side="sell",
            requested_notional=5.0,
            best_bid=0.40,
            best_ask=0.44,
            spread_bps=95.0,
            bid_depth_notional=3.0,
            fees_bps=12.0,
            slippage_bps=8.0,
            structural_pair_executable_edge_bps=150.0,
        )
    )

    assert observation.observation_status == "observed"
    assert observation.entry_price == pytest.approx(0.40)
    assert observation.simulated_fill_price == pytest.approx(0.40)
    assert observation.executable_notional == pytest.approx(3.0)
    assert observation.fee_notional == pytest.approx(3.0 * 12.0 / 10_000.0)
    assert observation.spread_slippage_bps == pytest.approx(103.0)
    assert observation.net_entry_edge_bps == pytest.approx(35.0)
    assert observation.blocked_reasons == ("partial_fill",)


def test_shadow_entry_walks_orderbook_levels_for_fill_price_and_capacity() -> None:
    observation = build_shadow_trade_observation(
        _input(
            reference_price=0.42,
            trade_side="buy",
            requested_notional=20.0,
            best_bid=0.41,
            best_ask=0.43,
            ask_depth_notional=22.3,
            ask_book_levels="[[0.43, 10.0], [0.45, 40.0]]",
            structural_pair_executable_edge_bps=700.0,
        )
    )

    assert observation.observation_status == "observed"
    assert observation.entry_price == pytest.approx(0.445545, abs=0.000001)
    assert observation.simulated_fill_price == pytest.approx(0.445545, abs=0.000001)
    assert observation.executable_notional == pytest.approx(20.0)
    assert observation.spread_slippage_bps == pytest.approx(608.214, abs=0.001)
    assert observation.net_entry_edge_bps == pytest.approx(91.786, abs=0.001)
    assert "orderbook_walk_fill" in observation.blocked_reasons


def test_shadow_entry_reports_partial_orderbook_walk_in_fill_adjustment_summary() -> None:
    observation = build_shadow_trade_observation(
        _input(
            reference_price=0.42,
            trade_side="buy",
            requested_notional=20.0,
            best_ask=0.43,
            ask_depth_notional=8.8,
            ask_book_levels="[[0.43, 10.0], [0.45, 10.0]]",
            structural_pair_executable_edge_bps=900.0,
        )
    )

    assert observation.observation_status == "observed"
    assert observation.executable_notional == pytest.approx(8.8)
    assert observation.entry_price == pytest.approx(0.44, abs=0.000001)
    assert observation.blocked_reasons == ("partial_fill", "orderbook_walk_fill")


def test_journal_context_probability_and_book_fields_propagate_to_shadow_observation() -> None:
    entry = replace(
        _entry(
            family="orderbook_imbalance_reversion",
            market_id="market-context",
            token_id="token-context",
            trade_side="sell",
            reference_price=0.64,
            structural_pair_executable_edge_bps=12.5,
        ),
        case_id="case-v1|market-context",
        schema_version=2,
        event_type="decision_logged",
        event_version=1,
        market_title="Will context test resolve Yes?",
        question="Will context test resolve Yes?",
        rules="Resolves according to official source.",
        outcome="Yes",
        outcome_names="Yes,No",
        event_title="Context Test Event",
        condition_id="cond-context",
        forecast_probability=0.61,
        model_probability=0.62,
        predicted_probability=0.63,
        hybrid_probability=0.64,
        market_prior=0.55,
        spread_bps=18.0,
        best_bid=0.63,
        best_ask=0.65,
        bid_depth_notional=120.0,
        ask_depth_notional=90.0,
        book_depth_notional=210.0,
        book_ts="2026-04-26T06:00:00Z",
        bid_book_levels="[[0.63,100.0]]",
        ask_book_levels="[[0.65,80.0]]",
        market_category="Politics",
        market_category_source="polymarket_tags",
        market_tags="Politics,Elections",
    )

    observations = build_shadow_trade_observations([entry], default_requested_notional=2.0)

    observation = observations[0]
    payload = shadow_trade_observation_to_dict(observation)
    assert observation.case_id == "case-v1|market-context"
    assert observation.schema_version == 2
    assert observation.event_type == "shadow_observation_snapshot"
    assert observation.market_title == "Will context test resolve Yes?"
    assert observation.question == "Will context test resolve Yes?"
    assert observation.rules == "Resolves according to official source."
    assert observation.outcome == "Yes"
    assert observation.event_title == "Context Test Event"
    assert observation.condition_id == "cond-context"
    assert observation.forecast_probability == pytest.approx(0.61)
    assert observation.model_probability == pytest.approx(0.62)
    assert observation.predicted_probability == pytest.approx(0.63)
    assert observation.hybrid_probability == pytest.approx(0.64)
    assert observation.market_prior == pytest.approx(0.55)
    assert observation.best_bid == pytest.approx(0.63)
    assert observation.best_ask == pytest.approx(0.65)
    assert observation.book_depth_notional == pytest.approx(210.0)
    assert observation.book_ts == "2026-04-26T06:00:00Z"
    assert observation.market_category == "Politics"
    assert observation.market_category_source == "polymarket_tags"
    assert observation.market_tags == "Politics,Elections"
    assert payload["case_id"] == "case-v1|market-context"
    assert payload["market_title"] == "Will context test resolve Yes?"
    assert payload["market_category"] == "Politics"
    assert payload["market_category_source"] == "polymarket_tags"
    assert payload["market_tags"] == "Politics,Elections"
    reloaded = shadow_trade_observation_from_dict(payload)
    assert reloaded.market_category == "Politics"
    assert reloaded.market_category_source == "polymarket_tags"
    assert reloaded.market_tags == "Politics,Elections"
    assert payload["forecast_probability"] == pytest.approx(0.61)


def test_missing_trade_side_fails_closed_without_prices_or_size() -> None:
    observation = build_shadow_trade_observation(_input(trade_side=""))

    assert observation.observation_status == "blocked"
    assert "missing_trade_side" in observation.blocked_reasons
    assert observation.entry_price is None
    assert observation.simulated_fill_price is None
    assert observation.executable_notional == pytest.approx(0.0)
    assert observation.executable_edge_bps == pytest.approx(0.0)


def test_non_finite_or_sentinel_market_and_token_fail_closed() -> None:
    observation = build_shadow_trade_observation(
        _input(
            market_id=math.nan,
            token_id="null",
        )
    )

    assert observation.observation_status == "blocked"
    assert "missing_market_id" in observation.blocked_reasons
    assert "missing_token_id" in observation.blocked_reasons
    assert observation.market_id == ""
    assert observation.token_id == ""
    assert observation.entry_price is None
    assert observation.simulated_fill_price is None


def test_builder_sanitizes_non_finite_or_sentinel_identifiers_before_keying() -> None:
    observations = build_shadow_trade_observations(
        [
            _entry(
                market_id=math.nan,  # type: ignore[arg-type]
                token_id="none",
            )
        ],
        default_requested_notional=2.0,
    )

    assert len(observations) == 1
    observation = observations[0]
    assert observation.observation_status == "blocked"
    assert observation.blocked_reasons == ("missing_market_id", "missing_token_id")
    assert "market_id=" in observation.candidate_key
    assert "market_id=nan" not in observation.candidate_key
    assert "token_id=none" not in observation.candidate_key


def test_invalid_trade_side_fails_closed_without_inferred_fill() -> None:
    observation = build_shadow_trade_observation(_input(trade_side="hold"))

    assert observation.observation_status == "blocked"
    assert "invalid_trade_side" in observation.blocked_reasons
    assert observation.entry_price is None
    assert observation.simulated_fill_price is None
    assert observation.executable_notional == pytest.approx(0.0)


@pytest.mark.parametrize("bad_price", [0.0, -0.01, math.inf, math.nan])
def test_missing_or_non_finite_reference_price_fails_closed(bad_price: float) -> None:
    observation = build_shadow_trade_observation(_input(reference_price=bad_price))

    assert observation.observation_status == "blocked"
    assert "invalid_reference_price" in observation.blocked_reasons
    assert observation.entry_price is None
    assert observation.simulated_fill_price is None
    assert observation.executable_notional == pytest.approx(0.0)


def test_structural_candidate_uses_exported_edge_and_recommended_notional() -> None:
    observation = build_shadow_trade_observation(
        _input(
            structural_pair_id="pair-1",
            structural_pair_executable_edge_bps=83.25,
            structural_pair_recommended_notional=7.5,
        )
    )

    assert observation.observation_status == "observed"
    assert observation.requested_notional == pytest.approx(7.5)
    assert observation.executable_notional == pytest.approx(7.5)
    assert observation.executable_edge_bps == pytest.approx(83.25)
    assert observation.net_entry_edge_bps == pytest.approx(83.25)


def test_observation_serialization_is_deterministic_and_json_safe() -> None:
    first = shadow_trade_observation_to_dict(build_shadow_trade_observation(_input()))
    second = shadow_trade_observation_to_dict(build_shadow_trade_observation(_input()))

    assert first == second
    assert tuple(first) == (
        "cycle_id",
        "candidate_key",
        "market_id",
        "token_id",
        "family",
        "trade_side",
        "observation_status",
        "entry_price",
        "simulated_fill_price",
        "requested_notional",
        "executable_notional",
        "fee_notional",
        "spread_slippage_bps",
        "executable_edge_bps",
        "net_entry_edge_bps",
        "blocked_reasons",
        "schema_version",
        "case_id",
        "run_id",
        "event_type",
        "event_version",
        "observation_version",
        "market_title",
        "question",
        "rules",
        "outcome",
        "outcome_names",
        "event_title",
        "condition_id",
        "market_url",
        "market_category",
        "market_category_source",
        "market_tags",
        "best_bid",
        "best_ask",
        "mid_price",
        "spread_bps",
        "bid_depth_notional",
        "ask_depth_notional",
        "book_depth_notional",
        "book_ts",
        "bid_book_levels",
        "ask_book_levels",
        "forecast_probability",
        "model_probability",
        "predicted_probability",
        "hybrid_probability",
        "market_prior",
        "forecast_model_version",
        "forecast_gate_reason",
        "forecast_accepted",
        "ev",
        "edge_bps",
        "fees_bps",
        "slippage_bps",
        "capacity_notional",
        "entry_ts",
        "markout_5m_bps",
        "markout_15m_bps",
        "markout_30m_bps",
        "markout_1h_bps",
        "markout_2h_bps",
        "markout_4h_bps",
        "markout_24h_bps",
        "markout_status_by_horizon",
        "resolution_status",
        "resolution_price",
        "resolved_win_loss",
        "gross_resolution_pnl",
        "net_resolution_pnl",
        "outcome_source",
        "outcome_checked_ts",
    )
    assert first["blocked_reasons"] == []
    json.dumps(first, sort_keys=True, allow_nan=False)


def test_builder_includes_promote_and_monitor_and_excludes_reject_by_default() -> None:
    observations = build_shadow_trade_observations(
        [
            _entry(cycle_id=1, hypothesis_id="promote", decision="promote"),
            _entry(cycle_id=1, hypothesis_id="monitor", decision="monitor"),
            _entry(cycle_id=1, hypothesis_id="reject", decision="reject"),
        ],
        default_requested_notional=2.0,
    )

    assert [row.candidate_key for row in observations] == [
        build_shadow_candidate_key(
            family="spread_dislocation_mean_reversion",
            market_id="market-1",
            token_id="token-1",
            trade_side="buy",
            hypothesis_id="promote",
        ),
        build_shadow_candidate_key(
            family="spread_dislocation_mean_reversion",
            market_id="market-1",
            token_id="token-1",
            trade_side="buy",
            hypothesis_id="monitor",
        ),
    ]
    assert [row.observation_status for row in observations] == ["observed", "observed"]
    assert all(row.requested_notional == pytest.approx(2.0) for row in observations)


def test_rejects_can_be_included_explicitly_for_diagnostics() -> None:
    observations = build_shadow_trade_observations(
        [_entry(decision="reject", hypothesis_id="reject")],
        default_requested_notional=2.0,
        include_decisions={"reject"},
    )

    assert len(observations) == 1
    assert observations[0].observation_status == "observed"
    assert "hypothesis_id=reject" in observations[0].candidate_key


def test_builder_uses_structural_recommended_notional_only_when_positive() -> None:
    observations = build_shadow_trade_observations(
        [
            _entry(
                hypothesis_id="positive-structural",
                structural_pair_executable_edge_bps=61.5,
                structural_pair_recommended_notional=9.0,
            ),
            _entry(
                hypothesis_id="zero-structural",
                structural_pair_executable_edge_bps=61.5,
                structural_pair_recommended_notional=0.0,
            ),
            _entry(
                hypothesis_id="nan-structural",
                structural_pair_executable_edge_bps=61.5,
                structural_pair_recommended_notional=math.nan,
            ),
        ],
        default_requested_notional=3.0,
    )

    assert [row.requested_notional for row in observations] == pytest.approx([9.0, 3.0, 3.0])
    assert [row.executable_notional for row in observations] == pytest.approx([9.0, 3.0, 3.0])
    assert [row.executable_edge_bps for row in observations] == pytest.approx([61.5, 61.5, 61.5])


def test_bad_journal_entry_produces_blocked_observation_not_crash() -> None:
    observations = build_shadow_trade_observations(
        [
            _entry(
                hypothesis_id="bad",
                market_id="",
                token_id="",
                trade_side="",
                reference_price=math.inf,
            )
        ],
        default_requested_notional=-10.0,
    )

    assert len(observations) == 1
    observation = observations[0]
    assert observation.observation_status == "blocked"
    assert observation.entry_price is None
    assert observation.simulated_fill_price is None
    assert observation.requested_notional == pytest.approx(0.0)
    assert observation.executable_notional == pytest.approx(0.0)
    assert observation.blocked_reasons == (
        "missing_market_id",
        "missing_token_id",
        "missing_trade_side",
        "invalid_reference_price",
    )


def test_candidate_key_matches_v1_escaped_candidate_evidence_format() -> None:
    key = build_shadow_candidate_key(
        family="family with space",
        market_id="market/one",
        token_id="token|two",
        trade_side="buy",
        hypothesis_id="hypothesis=three",
    )

    assert key == (
        "v1|family=family%20with%20space"
        "|market_id=market%2Fone"
        "|token_id=token%7Ctwo"
        "|trade_side=buy"
        "|hypothesis_id=hypothesis%3Dthree"
    )



def test_shadow_builder_carries_entry_ts_from_decision_journal() -> None:
    observations = build_shadow_trade_observations(
        [_entry(decision_ts=1234.5)],
        default_requested_notional=2.0,
    )

    assert observations[0].entry_ts == pytest.approx(1234.5)


def test_markout_horizons_are_direction_aware_for_buy_candidates() -> None:
    observation = build_shadow_trade_observation(_input(reference_price=0.40, trade_side="buy", entry_ts=1000.0))

    updated = apply_markouts_to_shadow_observation(
        observation,
        [
            ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=1290.0, price=0.99),
            ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=1300.0, price=0.44),
            ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=1900.0, price=0.46),
            ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=2800.0, price=0.36),
            ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=4600.0, price=0.48),
            ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=8200.0, price=0.32),
            ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=15400.0, price=0.52),
        ],
    )

    assert updated.markout_5m_bps == pytest.approx(1000.0)
    assert updated.markout_15m_bps == pytest.approx(1500.0)
    assert updated.markout_30m_bps == pytest.approx(-1000.0)
    assert updated.markout_1h_bps == pytest.approx(2000.0)
    assert updated.markout_2h_bps == pytest.approx(-2000.0)
    assert updated.markout_4h_bps == pytest.approx(3000.0)
    assert dict(updated.markout_status_by_horizon) == {
        "5m": "observed",
        "15m": "observed",
        "30m": "observed",
        "1h": "observed",
        "2h": "observed",
        "4h": "observed",
        "24h": "pending",
    }


def test_markout_horizons_are_direction_aware_for_sell_candidates() -> None:
    observation = build_shadow_trade_observation(_input(reference_price=0.70, trade_side="sell", entry_ts=1000.0))

    updated = apply_markouts_to_shadow_observation(
        observation,
        [ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=1300.0, price=0.63)],
    )

    assert updated.markout_5m_bps == pytest.approx(1000.0)
    assert dict(updated.markout_status_by_horizon)["5m"] == "observed"


def test_missing_markout_inputs_stay_pending_not_zero() -> None:
    observation = build_shadow_trade_observation(_input(entry_ts=0.0, reference_price=0.50))

    updated = apply_markouts_to_shadow_observation(
        observation,
        [ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=1300.0, price=0.55)],
    )

    assert updated.markout_5m_bps is None
    assert updated.markout_30m_bps is None
    assert set(dict(updated.markout_status_by_horizon).values()) == {"missing_entry_ts"}


def test_old_shadow_observation_rows_load_with_pending_phase2_fields() -> None:
    loaded = shadow_trade_observation_from_dict(
        {
            "cycle_id": 1,
            "candidate_key": "old-key",
            "market_id": "market-old",
            "token_id": "token-old",
            "family": "fam-old",
            "trade_side": "buy",
            "observation_status": "observed",
            "entry_price": 0.5,
            "simulated_fill_price": 0.5,
            "requested_notional": 2.0,
            "executable_notional": 2.0,
            "fee_notional": 0.0,
            "spread_slippage_bps": 0.0,
            "executable_edge_bps": 0.0,
            "net_entry_edge_bps": 0.0,
            "blocked_reasons": [],
        }
    )

    assert loaded.entry_ts == pytest.approx(0.0)
    assert loaded.markout_5m_bps is None
    assert loaded.markout_15m_bps is None
    assert loaded.markout_30m_bps is None
    assert loaded.markout_1h_bps is None
    assert loaded.markout_2h_bps is None
    assert loaded.markout_4h_bps is None
    assert loaded.markout_24h_bps is None
    assert dict(loaded.markout_status_by_horizon) == {}
    assert loaded.resolution_status == ""
    assert loaded.net_resolution_pnl is None



def test_far_future_price_is_stale_not_reused_for_short_markout_horizon() -> None:
    observation = build_shadow_trade_observation(_input(reference_price=0.50, trade_side="buy", entry_ts=1000.0))

    updated = apply_markouts_to_shadow_observation(
        observation,
        [ShadowPriceObservation(market_id="market-1", token_id="token-1", observed_ts=1900.0, price=0.60)],
        max_observation_lag_seconds=60.0,
    )

    assert updated.markout_5m_bps is None
    assert dict(updated.markout_status_by_horizon)["5m"] == "stale"
