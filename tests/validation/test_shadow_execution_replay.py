from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.validation.shadow_execution_replay import (
    build_shadow_execution_replay,
    build_shadow_execution_replay_artifact,
    load_shadow_execution_replay_artifacts,
    summarize_shadow_execution_replay_artifacts,
    SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION,
    replay_shadow_trade_input,
    replay_shadow_trade_observation,
    shadow_execution_replay_row_to_dict,
    summarize_shadow_execution_replay,
)
from src.validation.shadow_pnl import ShadowTradeInput, ShadowTradeObservation, shadow_trade_observation_from_dict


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
        "run_id": "test-run",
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


def test_shadow_execution_replay_summary_surfaces_quote_freshness_blockers() -> None:
    rows = [
        replay_shadow_trade_input(_input(candidate_key="future", ask_book_levels="[[0.43, 20.0]]", book_ts="200", entry_ts=100.0)),
        replay_shadow_trade_input(_input(candidate_key="missing", ask_book_levels="[[0.43, 20.0]]", book_ts="", entry_ts=100.0)),
        replay_shadow_trade_input(
            _input(candidate_key="stale", ask_book_levels="[[0.43, 20.0]]", book_ts="1", entry_ts=500.0),
            max_quote_age_seconds=60.0,
        ),
    ]

    summary = summarize_shadow_execution_replay(rows)

    assert summary["execution_replay_quote_freshness_blocked_count"] == 3
    assert summary["execution_replay_quote_from_future_count"] == 1
    assert summary["execution_replay_quote_stale_count"] == 1
    assert summary["execution_replay_quote_age_missing_count"] == 1
    assert summary["execution_replay_quote_freshness_reason_counts"] == {
        "quote_age_missing": 1,
        "quote_from_future": 1,
        "quote_stale": 1,
    }


def test_replay_input_blocks_missing_fee_evidence_instead_of_using_zero_cost() -> None:
    replay = replay_shadow_trade_input(
        _input(ask_book_levels="[[0.43, 20.0]]", fees_bps=None)  # type: ignore[arg-type]
    )

    assert replay.status == "blocked"
    assert "missing_fee_bps" in replay.reasons
    assert replay.fill_qualified is False
    assert replay.markout_eligible is False


def test_replay_observation_blocks_missing_cost_evidence_before_cost_adjusted_markout() -> None:
    replay = replay_shadow_trade_observation(
        _observation(
            ask_book_levels="[[0.43, 20.0]]",
            fees_bps=None,  # type: ignore[arg-type]
            spread_slippage_bps=None,  # type: ignore[arg-type]
            markout_5m_bps=18.0,
            markout_status_by_horizon={"5m": "observed"},
        )
    )
    payload = shadow_execution_replay_row_to_dict(replay)

    assert replay.status == "blocked"
    assert "missing_fee_bps" in replay.reasons
    assert "missing_spread_slippage_bps" in replay.reasons
    assert replay.fill_qualified is False
    assert replay.markout_eligible is False
    assert payload["net_markout_after_entry_cost_bps_by_horizon"] == {}


def test_replay_observation_from_persisted_dict_preserves_missing_cost_evidence() -> None:
    raw = {
        "cycle_id": 42,
        "candidate_key": "persisted-missing-costs",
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
        "executable_edge_bps": 100.0,
        "net_entry_edge_bps": 100.0,
        "entry_ts": 120.0,
        "book_ts": "100",
        "ask_book_levels": "[[0.43, 20.0]]",
        "markout_5m_bps": 18.0,
        "markout_status_by_horizon": {"5m": "observed"},
    }

    replay = replay_shadow_trade_observation(shadow_trade_observation_from_dict(raw))
    payload = shadow_execution_replay_row_to_dict(replay)

    assert replay.status == "blocked"
    assert "missing_fee_bps" in replay.reasons
    assert "missing_spread_slippage_bps" in replay.reasons
    assert replay.markout_eligible is False
    assert payload["net_markout_after_entry_cost_bps_by_horizon"] == {}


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


def test_replay_rows_carry_strict_execution_reproducibility_fields() -> None:
    replay = replay_shadow_trade_observation(
        _observation(
            case_id="case-strict-1",
            run_id="run-strict-1",
            requested_notional=6.0,
            ask_book_levels="[[0.43, 10.0], [0.44, 20.0]]",
            book_ts="100",
            entry_ts=120.0,
            fees_bps=2.5,
            spread_slippage_bps=1.0,
        )
    )
    payload = shadow_execution_replay_row_to_dict(replay)

    assert payload["order_identity"] == "shadow-replay:case-strict-1"
    assert payload["run_id"] == "run-strict-1"
    assert payload["quote_timestamp"] == 100.0
    assert payload["receive_timestamp"] == 120.0
    assert payload["bid_levels_used"] == []
    assert payload["ask_levels_used"] == [[0.43, 10.0], [0.44, pytest.approx(3.863636)]]
    assert payload["intended_notional"] == 6.0
    assert payload["executable_notional"] == 6.0
    assert payload["fee_source"] == "explicit_fee_bps"
    assert payload["capacity_source"] == "ask_book_levels"
    assert payload["adverse_selection_source"] == "quote_timestamp_vs_receive_timestamp"


def test_replay_observation_carries_cost_adjusted_markout_proxy() -> None:
    replay = replay_shadow_trade_observation(
        _observation(
            markout_5m_bps=18.0,
            markout_15m_bps=12.0,
            markout_30m_bps=None,
            markout_1h_bps=9.0,
            markout_2h_bps=-4.5,
            markout_4h_bps=6.0,
            markout_24h_bps=3.0,
            markout_status_by_horizon={
                "5m": "observed",
                "15m": "observed",
                "30m": "pending",
                "1h": "observed",
                "2h": "observed",
                "4h": "observed",
                "24h": "observed",
            },
            spread_slippage_bps=3.0,
            ask_book_levels="[[0.43, 20.0]]",
        )
    )
    payload = shadow_execution_replay_row_to_dict(replay)

    assert replay.advisory_only is True
    assert replay.not_for_runtime_policy is True
    assert payload["observed_markout_bps_by_horizon"] == {
        "5m": 18.0,
        "15m": 12.0,
        "1h": 9.0,
        "2h": -4.5,
        "4h": 6.0,
        "24h": 3.0,
    }
    assert payload["net_markout_after_entry_cost_bps_by_horizon"] == {
        "5m": 15.0,
        "15m": 9.0,
        "1h": 6.0,
        "2h": -7.5,
        "4h": 3.0,
        "24h": 0.0,
    }
    assert payload["markout_status_by_horizon"] == {
        "5m": "observed",
        "15m": "observed",
        "30m": "pending",
        "1h": "observed",
        "2h": "observed",
        "4h": "observed",
        "24h": "observed",
    }
    assert payload["observed_markout_horizon_count"] == 6
    assert payload["cost_adjusted_markout_advisory_only"] is True
    assert payload["cost_adjusted_markout_not_for_runtime_policy"] is True


def test_replay_observation_ignores_unobserved_markout_proxy() -> None:
    replay = replay_shadow_trade_observation(
        _observation(
            markout_5m_bps=100.0,
            markout_30m_bps=50.0,
            markout_status_by_horizon={"5m": "pending", "30m": "stale"},
            ask_book_levels="[[0.43, 20.0]]",
        )
    )
    payload = shadow_execution_replay_row_to_dict(replay)

    assert payload["markout_status_by_horizon"] == {"5m": "pending", "30m": "stale"}
    assert payload["observed_markout_bps_by_horizon"] == {}
    assert payload["net_markout_after_entry_cost_bps_by_horizon"] == {}
    assert payload["observed_markout_horizon_count"] == 0


def test_replay_observation_carries_resolved_outcome_pnl_proxy() -> None:
    replay = replay_shadow_trade_observation(
        _observation(
            resolution_status="resolved",
            resolution_price=1.0,
            resolved_win_loss="win",
            gross_resolution_pnl=2.25,
            net_resolution_pnl=2.10,
            outcome_source="fixture-outcome-feed",
            outcome_checked_ts=900.0,
            ask_book_levels="[[0.43, 20.0]]",
        )
    )
    payload = shadow_execution_replay_row_to_dict(replay)

    assert replay.advisory_only is True
    assert replay.not_for_runtime_policy is True
    assert payload["resolution_status"] == "resolved"
    assert payload["resolution_price"] == 1.0
    assert payload["resolved_win_loss"] == "win"
    assert payload["gross_resolution_pnl"] == 2.25
    assert payload["net_resolution_pnl"] == 2.10
    assert payload["outcome_source"] == "fixture-outcome-feed"
    assert payload["outcome_checked_ts"] == 900.0
    assert payload["resolved_outcome_advisory_only"] is True
    assert payload["resolved_outcome_not_for_runtime_policy"] is True


def test_replay_observation_ignores_unresolved_outcome_pnl_proxy() -> None:
    replay = replay_shadow_trade_observation(
        _observation(
            resolution_status="pending",
            resolution_price=1.0,
            resolved_win_loss="win",
            gross_resolution_pnl=2.25,
            net_resolution_pnl=2.10,
            outcome_source="fixture-outcome-feed",
            outcome_checked_ts=900.0,
            ask_book_levels="[[0.43, 20.0]]",
        )
    )
    payload = shadow_execution_replay_row_to_dict(replay)

    assert payload["resolution_status"] == "pending"
    assert payload["resolution_price"] is None
    assert payload["resolved_win_loss"] == ""
    assert payload["gross_resolution_pnl"] is None
    assert payload["net_resolution_pnl"] is None
    assert payload["outcome_source"] == "fixture-outcome-feed"
    assert payload["outcome_checked_ts"] == 900.0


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
        "execution_replay_quote_freshness_blocked_count": 1,
        "execution_replay_quote_from_future_count": 0,
        "execution_replay_quote_stale_count": 1,
        "execution_replay_quote_age_missing_count": 0,
        "execution_replay_quote_freshness_reason_counts": {"quote_stale": 1},
        "execution_replay_status_counts": {"blocked": 2, "full": 1},
        "execution_replay_reason_counts": {"book_levels_missing": 1, "quote_stale": 1},
    }


def _make_shadow_rows(cycle_id: int = 42) -> list[object]:
    return build_shadow_execution_replay(
        [
            _observation(candidate_key="full", ask_book_levels="[[0.43, 20.0]]", cycle_id=cycle_id),
            _observation(candidate_key="stale", book_ts="100", entry_ts=500.0, cycle_id=cycle_id),
            _observation(candidate_key="blocked", book_depth_notional=10.0, cycle_id=cycle_id),
        ],
        max_quote_age_seconds=60.0,
    )


def test_build_shadow_execution_replay_artifact_schema_and_summary() -> None:
    rows = _make_shadow_rows()
    artifact = build_shadow_execution_replay_artifact(11, rows)

    assert artifact["schema_version"] == SHADOW_EXECUTION_REPLAY_ARTIFACT_VERSION
    assert artifact["schema_name"] == "shadow_execution_replay_v1"
    assert artifact["cycle_id"] == 11
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["execution_replay_version"] == 1
    assert artifact["row_count"] == len(rows)
    assert artifact["summary"]["execution_replay_total_count"] == len(rows)
    assert isinstance(artifact["rows"], list)
    assert len(artifact["rows"]) == len(rows)


def test_load_shadow_execution_replay_artifacts_skips_invalid_payloads_and_rows(tmp_path: Path) -> None:
    valid_rows = _make_shadow_rows(cycle_id=10)
    valid_payload = build_shadow_execution_replay_artifact(10, valid_rows)
    malformed = "{"

    bad_cycle_id_payload = dict(valid_payload, cycle_id=99)
    non_advisory_payload = dict(valid_payload, cycle_id=11, advisory_only=False)
    non_runtime_payload = dict(valid_payload, cycle_id=12, not_for_runtime_policy=False)
    invalid_rows_payload = dict(
        valid_payload,
        cycle_id=15,
        rows=[
            dict(valid_payload["rows"][0], cycle_id=15),
            "invalid-row",
            dict(valid_payload["rows"][1], cycle_id=9999),
            dict(valid_payload["rows"][2], advisory_only=False),
            dict(valid_payload["rows"][0], cycle_id=15, requested_notional="5.0"),
            dict(valid_payload["rows"][0], cycle_id=15, reasons=["ok", 1]),
            dict(valid_payload["rows"][0], cycle_id=15, fill_qualified="true"),
        ],
    )
    invalid_rows_payload["row_count"] = len(invalid_rows_payload["rows"])

    (tmp_path / "shadow-execution-replay-cycle-10.json").write_text(
        json.dumps(valid_payload, ensure_ascii=False),
        encoding="utf-8",
    )
    (tmp_path / "shadow-execution-replay-cycle-11.json").write_text(malformed, encoding="utf-8")
    (tmp_path / "shadow-execution-replay-cycle-12.json").write_text(json.dumps(bad_cycle_id_payload), encoding="utf-8")
    (tmp_path / "shadow-execution-replay-cycle-13.json").write_text(
        json.dumps(non_advisory_payload),
        encoding="utf-8",
    )
    (tmp_path / "shadow-execution-replay-cycle-14.json").write_text(
        json.dumps(non_runtime_payload),
        encoding="utf-8",
    )
    (tmp_path / "shadow-execution-replay-cycle-15.json").write_text(
        json.dumps(invalid_rows_payload),
        encoding="utf-8",
    )

    artifacts = load_shadow_execution_replay_artifacts(tmp_path)
    load_summary = summarize_shadow_execution_replay_artifacts(artifacts)

    assert [artifact.cycle_id for artifact in artifacts] == [10, 15]
    assert load_summary["shadow_execution_replay_artifact_count"] == 2
    assert load_summary["shadow_execution_replay_artifact_loaded_row_count"] == len(valid_payload["rows"]) + 1
    assert load_summary["shadow_execution_replay_artifact_skipped_row_count"] == 6
    assert artifacts[1].cycle_id == 15
    assert artifacts[1].row_count == 1
    assert artifacts[1].declared_row_count == 7
    assert artifacts[1].skipped_row_count == 6


def test_load_shadow_execution_replay_artifacts_skips_rows_missing_strict_replay_fields(tmp_path: Path) -> None:
    valid_rows = _make_shadow_rows(cycle_id=18)
    valid_payload = build_shadow_execution_replay_artifact(18, valid_rows)
    strict_row = dict(valid_payload["rows"][0])
    missing_quote_ts = dict(strict_row)
    missing_quote_ts.pop("quote_timestamp")
    missing_order_identity = dict(strict_row, order_identity="")
    invalid_levels = dict(strict_row, ask_levels_used=[[0.43, "bad-size"]])
    missing_source = dict(strict_row, fee_source="")
    missing_run_id = dict(strict_row)
    missing_run_id.pop("run_id")
    blank_run_id = dict(strict_row, run_id="")
    missing_capacity_source = dict(strict_row, capacity_source="missing")
    missing_adverse_selection_source = dict(strict_row, adverse_selection_source="missing")
    missing_active_levels = dict(strict_row, ask_levels_used=[])
    mismatched_active_levels = dict(strict_row, ask_levels_used=[[0.43, 1.0]])
    valid_payload["rows"] = [
        strict_row,
        missing_quote_ts,
        missing_order_identity,
        invalid_levels,
        missing_source,
        missing_run_id,
        blank_run_id,
        missing_capacity_source,
        missing_adverse_selection_source,
        missing_active_levels,
        mismatched_active_levels,
    ]
    valid_payload["row_count"] = len(valid_payload["rows"])
    (tmp_path / "shadow-execution-replay-cycle-18.json").write_text(
        json.dumps(valid_payload, ensure_ascii=False),
        encoding="utf-8",
    )

    [artifact] = load_shadow_execution_replay_artifacts(tmp_path)

    assert artifact.row_count == 1
    assert artifact.declared_row_count == 11
    assert artifact.skipped_row_count == 10


def test_load_shadow_execution_replay_artifacts_skips_inconsistent_markout_closeout_evidence(tmp_path: Path) -> None:
    replay = replay_shadow_trade_observation(
        _observation(
            cycle_id=19,
            markout_5m_bps=18.0,
            markout_status_by_horizon={"5m": "observed", "15m": "pending", "30m": "stale"},
            resolution_status="resolved",
            resolution_price=1.0,
            resolved_win_loss="win",
            gross_resolution_pnl=2.25,
            net_resolution_pnl=2.10,
            outcome_source="fixture-outcome-feed",
            outcome_checked_ts=900.0,
            ask_book_levels="[[0.43, 20.0]]",
        )
    )
    valid_payload = build_shadow_execution_replay_artifact(19, [replay])
    strict_row = dict(valid_payload["rows"][0])
    missing_observed_value = dict(
        strict_row,
        observed_markout_bps_by_horizon={},
        net_markout_after_entry_cost_bps_by_horizon={"5m": 15.0},
    )
    zero_filled_pending = dict(
        strict_row,
        observed_markout_bps_by_horizon={"5m": 18.0, "15m": 0.0},
        net_markout_after_entry_cost_bps_by_horizon={"5m": 18.0, "15m": 0.0},
    )
    bool_resolution_price = dict(strict_row, resolution_price=True)
    missing_resolution_price = dict(strict_row, resolution_price=None)
    missing_resolution_pnl = dict(strict_row, net_resolution_pnl=None)
    unresolved_win_loss = dict(strict_row, resolution_status="pending", resolved_win_loss="win")
    valid_payload["rows"] = [
        strict_row,
        missing_observed_value,
        zero_filled_pending,
        bool_resolution_price,
        missing_resolution_price,
        missing_resolution_pnl,
        unresolved_win_loss,
    ]
    valid_payload["row_count"] = len(valid_payload["rows"])
    (tmp_path / "shadow-execution-replay-cycle-19.json").write_text(
        json.dumps(valid_payload, ensure_ascii=False),
        encoding="utf-8",
    )

    [artifact] = load_shadow_execution_replay_artifacts(tmp_path)

    assert artifact.row_count == 1
    assert artifact.declared_row_count == 7
    assert artifact.skipped_row_count == 6


def test_load_shadow_execution_replay_artifacts_strict_mode_rejects_row_count_mismatch(tmp_path: Path) -> None:
    payload = build_shadow_execution_replay_artifact(16, _make_shadow_rows(cycle_id=16))
    payload["row_count"] = int(payload["row_count"]) + 1
    (tmp_path / "shadow-execution-replay-cycle-16.json").write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError,
        match="shadow_execution_replay_artifact_row_count_mismatch:shadow-execution-replay-cycle-16.json:declared=4:actual=3",
    ):
        load_shadow_execution_replay_artifacts(tmp_path, strict_schema=True)


def test_load_shadow_execution_replay_artifacts_honors_latest_n(tmp_path: Path) -> None:
    for cycle_id in (20, 21, 22):
        payload = build_shadow_execution_replay_artifact(cycle_id, _make_shadow_rows(cycle_id=cycle_id))
        (tmp_path / f"shadow-execution-replay-cycle-{cycle_id}.json").write_text(
            json.dumps(payload, ensure_ascii=False),
            encoding="utf-8",
        )

    artifacts = load_shadow_execution_replay_artifacts(tmp_path, latest_n=2)

    assert [artifact.cycle_id for artifact in artifacts] == [21, 22]
