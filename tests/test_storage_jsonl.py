from __future__ import annotations

import os
from contextlib import contextmanager

import pytest

import src.storage as storage_module
from src.models import Opportunity
from src.storage import DecisionJournalEntry, JsonlStorage, JsonlStorageError


def test_jsonl_storage_roundtrip_for_opportunities_and_journal(tmp_path) -> None:
    storage = JsonlStorage(root_dir=tmp_path)

    storage.save_opportunity(Opportunity(opportunity_id="o1", market_id="m1", score=0.42))
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=7,
                hypothesis_id="h1",
                market_id="m1",
                decision="monitor",
                decision_reason="reason-a",
                validation_score=0.6,
                adjusted_score=0.55,
                regime_state="ok",
                live_allowed=False,
                live_reason="market_not_allowlisted",
                family="spread_dislocation_mean_reversion",
                token_id="tok-1",
                trade_side="buy",
                reference_price=0.42,
                liquidity_score=0.7,
                volume=15000.0,
                decision_ts=1713340000.0,
                rules_hash="abc123",
                rules_snapshot_ts="2026-04-22T08:11:00Z",
                source_type="official",
                clarification_seen=True,
                revised_data_sensitive=False,
                late_resolution_source_exposure=True,
                semantic_claim_id="claim-cpi-apr-2026",
                semantic_claim_subject="us cpi",
                semantic_claim_comparator="gt",
                semantic_claim_threshold="3%",
                semantic_claim_time_scope="2026-04",
                semantic_claim_resolution_authority="Official BLS CPI release",
                semantic_claim_confidence=0.82,
                semantic_claim_provider="dspy",
                semantic_ambiguity_score=0.21,
                semantic_ambiguity_level="low",
                semantic_ambiguity_flags="shadow_safe",
                semantic_ambiguity_blocked=False,
                semantic_ambiguity_provider="dspy",
                claim_cluster_id="semantic:claim-cpi-apr-2026",
                claim_graph_peer_count=1,
                claim_graph_peer_market_ids="m2",
                claim_graph_relation_types="exact_equivalent",
                monitor_only=True,
                claim_relation_type="exact_equivalent",
                claim_relation_peer_count=1,
                claim_relation_peer_market_ids="m2",
                semantic_risk_type="resolution_risk",
                semantic_risk_score=0.55,
                semantic_risk_level="high",
                semantic_risk_flags="clarification_seen,revised_data_sensitive",
                structural_gap_bps=1100.0,
                structural_gap_peer_market_ids="m2",
                structural_dislocation_case="strict_threshold_overpriced",
                structural_dislocation_summary="stricter threshold priced above looser threshold",
                structural_opportunity_score=0.468,
                structural_opportunity_rank=2,
                structural_trade_template="sell_strict_buy_loose",
                structural_anchor_market_ids="m1,m2",
                structural_net_edge_bps=1074.0,
                structural_pair_id="structural_pair:sell_strict_buy_loose:m1:m2",
                structural_leg_plan='[{"action":"sell","market_id":"m1","role":"primary"},{"action":"buy","market_id":"m2","role":"hedge"}]',
                structural_pair_notional_hint=2.0,
                structural_pair_cost_floor_bps=26.0,
                structural_pair_displayed_edge_bps=1100.0,
                structural_pair_effective_spread_bps=13.0,
                structural_pair_slippage_reserve_bps=7.0,
                structural_pair_fee_floor_bps=12.0,
                structural_pair_target_notional=25.0,
                structural_pair_executable_notional=19.5,
                structural_pair_unfilled_notional=5.5,
                structural_pair_fill_ratio=0.78,
                structural_pair_partial_fill_status="clipped",
                structural_pair_capacity_bottleneck_market_ids="m2",
                structural_pair_depth_capacity_notional=80.0,
                structural_pair_depth_utilization=0.312,
                structural_pair_executable_edge_bps=1048.0,
                structural_pair_recommended_notional=19.5,
                structural_pair_recommended_edge_bps=1048.0,
                structural_pair_composition_mode="generalized_bundle",
                structural_pair_composition_leg_count=3,
                structural_pair_composition_market_ids="m1,m2,m3",
                structural_pair_search_leg_count=4,
                structural_pair_search_market_ids="m0,m1,m2,m3",
                structural_pair_excluded_market_ids="m0",
                structural_pair_selection_reason="admissible_sub_basket",
                structural_pair_admissible_combination_count=3,
                structural_pair_comparison_mode="selected_subset_vs_full_bundle",
                structural_pair_comparison_reference_market_ids="m0,m1,m2,m3",
                structural_pair_comparison_reference_leg_count=4,
                structural_pair_comparison_reference_partial_fill_status="clipped",
                structural_pair_comparison_reference_viability_status="thin",
                structural_pair_comparison_reference_score=0.244,
                structural_pair_comparison_reference_recommended_notional=6.0,
                structural_pair_comparison_reference_recommended_edge_bps=980.0,
                structural_pair_comparison_score_delta=0.224,
                structural_pair_comparison_recommended_notional_delta=13.5,
                structural_pair_comparison_recommended_edge_bps_delta=68.0,
                structural_pair_comparison_degraded_market_ids="m0",
                structural_pair_comparison_reasons="selected_subset_preserves_notional,full_bundle_partial_fill_worse",
                structural_pair_comparison_reference_stress_leg_market_ids="m0",
                structural_pair_comparison_reference_stress_driver_reasons="capacity_clipped",
                structural_pair_depth_asymmetry_ratio=2.4,
                structural_pair_resize_driver="asymmetric_bundle_buffer",
                structural_pair_resize_driver_market_ids="m2",
                structural_pair_stress_leg_market_ids="m2",
                structural_pair_stress_driver_reasons="resize_asymmetric_bundle_buffer,depth_asymmetry",
                structural_pair_viability_status="viable",
                structural_pair_viability_reasons="",
                structural_leg_fill_assumptions='[{"action":"sell","assumed_fill_price":0.61,"available_depth_notional":95.0,"depth_penalty_bps":1.0,"depth_utilization":0.263,"effective_spread_bps":6.0,"half_spread_bps":6.0,"market_id":"m1","reference_price":0.62,"slippage_bps":4.0,"target_notional":25.0},{"action":"buy","assumed_fill_price":0.50,"available_depth_notional":80.0,"depth_penalty_bps":0.5,"depth_utilization":0.312,"effective_spread_bps":5.0,"half_spread_bps":5.0,"market_id":"m2","reference_price":0.49,"slippage_bps":3.5,"target_notional":25.0}]',
                structural_pair_fill_confidence=0.71,
                structural_pair_simulated_edge_bps=910.0,
            ),
            DecisionJournalEntry(
                cycle_id=8,
                hypothesis_id="h2",
                market_id="m2",
                decision="reject",
                decision_reason="reason-b",
                validation_score=0.2,
                adjusted_score=0.1,
                regime_state="monitor",
                live_allowed=False,
            ),
        ]
    )

    restored_opportunities = storage.list_opportunities()
    assert len(restored_opportunities) == 1
    assert restored_opportunities[0].opportunity_id == "o1"
    assert restored_opportunities[0].market_id == "m1"

    restored_all = storage.list_decision_journal()
    assert len(restored_all) == 2
    assert {row.cycle_id for row in restored_all} == {7, 8}

    restored_cycle = storage.list_decision_journal(cycle_id=7)
    assert len(restored_cycle) == 1
    assert restored_cycle[0].hypothesis_id == "h1"
    assert restored_cycle[0].live_reason == "market_not_allowlisted"
    assert restored_cycle[0].family == "spread_dislocation_mean_reversion"
    assert restored_cycle[0].token_id == "tok-1"
    assert restored_cycle[0].trade_side == "buy"
    assert restored_cycle[0].reference_price == 0.42
    assert restored_cycle[0].liquidity_score == 0.7
    assert restored_cycle[0].volume == 15000.0
    assert restored_cycle[0].decision_ts == 1713340000.0
    assert restored_cycle[0].rules_hash == "abc123"
    assert restored_cycle[0].rules_snapshot_ts == "2026-04-22T08:11:00Z"
    assert restored_cycle[0].source_type == "official"
    assert restored_cycle[0].clarification_seen is True
    assert restored_cycle[0].revised_data_sensitive is False
    assert restored_cycle[0].late_resolution_source_exposure is True
    assert restored_cycle[0].semantic_claim_id == "claim-cpi-apr-2026"
    assert restored_cycle[0].semantic_claim_provider == "dspy"
    assert restored_cycle[0].semantic_ambiguity_score == 0.21
    assert restored_cycle[0].semantic_ambiguity_level == "low"
    assert restored_cycle[0].semantic_ambiguity_flags == "shadow_safe"
    assert restored_cycle[0].semantic_ambiguity_provider == "dspy"
    assert restored_cycle[0].claim_cluster_id == "semantic:claim-cpi-apr-2026"
    assert restored_cycle[0].claim_graph_peer_count == 1
    assert restored_cycle[0].claim_graph_peer_market_ids == "m2"
    assert restored_cycle[0].claim_graph_relation_types == "exact_equivalent"
    assert restored_cycle[0].monitor_only is True
    assert restored_cycle[0].claim_relation_type == "exact_equivalent"
    assert restored_cycle[0].claim_relation_peer_count == 1
    assert restored_cycle[0].claim_relation_peer_market_ids == "m2"
    assert restored_cycle[0].semantic_risk_type == "resolution_risk"
    assert restored_cycle[0].semantic_risk_score == 0.55
    assert restored_cycle[0].semantic_risk_level == "high"
    assert restored_cycle[0].semantic_risk_flags == "clarification_seen,revised_data_sensitive"
    assert restored_cycle[0].structural_gap_bps == 1100.0
    assert restored_cycle[0].structural_gap_peer_market_ids == "m2"
    assert restored_cycle[0].structural_dislocation_case == "strict_threshold_overpriced"
    assert restored_cycle[0].structural_dislocation_summary == "stricter threshold priced above looser threshold"
    assert restored_cycle[0].structural_opportunity_score == 0.468
    assert restored_cycle[0].structural_opportunity_rank == 2
    assert restored_cycle[0].structural_trade_template == "sell_strict_buy_loose"
    assert restored_cycle[0].structural_anchor_market_ids == "m1,m2"
    assert restored_cycle[0].structural_net_edge_bps == 1074.0
    assert restored_cycle[0].structural_pair_id == "structural_pair:sell_strict_buy_loose:m1:m2"
    assert restored_cycle[0].structural_leg_plan == '[{"action":"sell","market_id":"m1","role":"primary"},{"action":"buy","market_id":"m2","role":"hedge"}]'
    assert restored_cycle[0].structural_pair_notional_hint == 2.0
    assert restored_cycle[0].structural_pair_cost_floor_bps == 26.0
    assert restored_cycle[0].structural_pair_displayed_edge_bps == 1100.0
    assert restored_cycle[0].structural_pair_effective_spread_bps == 13.0
    assert restored_cycle[0].structural_pair_slippage_reserve_bps == 7.0
    assert restored_cycle[0].structural_pair_fee_floor_bps == 12.0
    assert restored_cycle[0].structural_pair_target_notional == 25.0
    assert restored_cycle[0].structural_pair_executable_notional == 19.5
    assert restored_cycle[0].structural_pair_unfilled_notional == 5.5
    assert restored_cycle[0].structural_pair_fill_ratio == 0.78
    assert restored_cycle[0].structural_pair_partial_fill_status == "clipped"
    assert restored_cycle[0].structural_pair_capacity_bottleneck_market_ids == "m2"
    assert restored_cycle[0].structural_pair_depth_capacity_notional == 80.0
    assert restored_cycle[0].structural_pair_depth_utilization == 0.312
    assert restored_cycle[0].structural_pair_executable_edge_bps == 1048.0
    assert restored_cycle[0].structural_pair_recommended_notional == 19.5
    assert restored_cycle[0].structural_pair_recommended_edge_bps == 1048.0
    assert restored_cycle[0].structural_pair_composition_mode == "generalized_bundle"
    assert restored_cycle[0].structural_pair_composition_leg_count == 3
    assert restored_cycle[0].structural_pair_composition_market_ids == "m1,m2,m3"
    assert restored_cycle[0].structural_pair_search_leg_count == 4
    assert restored_cycle[0].structural_pair_search_market_ids == "m0,m1,m2,m3"
    assert restored_cycle[0].structural_pair_excluded_market_ids == "m0"
    assert restored_cycle[0].structural_pair_selection_reason == "admissible_sub_basket"
    assert restored_cycle[0].structural_pair_admissible_combination_count == 3
    assert restored_cycle[0].structural_pair_comparison_mode == "selected_subset_vs_full_bundle"
    assert restored_cycle[0].structural_pair_comparison_reference_market_ids == "m0,m1,m2,m3"
    assert restored_cycle[0].structural_pair_comparison_reference_leg_count == 4
    assert restored_cycle[0].structural_pair_comparison_reference_partial_fill_status == "clipped"
    assert restored_cycle[0].structural_pair_comparison_reference_viability_status == "thin"
    assert restored_cycle[0].structural_pair_comparison_reference_score == 0.244
    assert restored_cycle[0].structural_pair_comparison_reference_recommended_notional == 6.0
    assert restored_cycle[0].structural_pair_comparison_reference_recommended_edge_bps == 980.0
    assert restored_cycle[0].structural_pair_comparison_score_delta == 0.224
    assert restored_cycle[0].structural_pair_comparison_recommended_notional_delta == 13.5
    assert restored_cycle[0].structural_pair_comparison_recommended_edge_bps_delta == 68.0
    assert restored_cycle[0].structural_pair_comparison_degraded_market_ids == "m0"
    assert restored_cycle[0].structural_pair_comparison_reasons == "selected_subset_preserves_notional,full_bundle_partial_fill_worse"
    assert restored_cycle[0].structural_pair_comparison_reference_stress_leg_market_ids == "m0"
    assert restored_cycle[0].structural_pair_comparison_reference_stress_driver_reasons == "capacity_clipped"
    assert restored_cycle[0].structural_pair_depth_asymmetry_ratio == 2.4
    assert restored_cycle[0].structural_pair_resize_driver == "asymmetric_bundle_buffer"
    assert restored_cycle[0].structural_pair_resize_driver_market_ids == "m2"
    assert restored_cycle[0].structural_pair_stress_leg_market_ids == "m2"
    assert restored_cycle[0].structural_pair_stress_driver_reasons == "resize_asymmetric_bundle_buffer,depth_asymmetry"
    assert restored_cycle[0].structural_pair_viability_status == "viable"
    assert restored_cycle[0].structural_pair_viability_reasons == ""
    assert restored_cycle[0].structural_leg_fill_assumptions == '[{"action":"sell","assumed_fill_price":0.61,"available_depth_notional":95.0,"depth_penalty_bps":1.0,"depth_utilization":0.263,"effective_spread_bps":6.0,"half_spread_bps":6.0,"market_id":"m1","reference_price":0.62,"slippage_bps":4.0,"target_notional":25.0},{"action":"buy","assumed_fill_price":0.50,"available_depth_notional":80.0,"depth_penalty_bps":0.5,"depth_utilization":0.312,"effective_spread_bps":5.0,"half_spread_bps":5.0,"market_id":"m2","reference_price":0.49,"slippage_bps":3.5,"target_notional":25.0}]'
    assert restored_cycle[0].structural_pair_fill_confidence == 0.71
    assert restored_cycle[0].structural_pair_simulated_edge_bps == 910.0


def test_jsonl_storage_can_return_bounded_decision_journal_tail(tmp_path) -> None:
    storage = JsonlStorage(root_dir=tmp_path)
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=cycle_id,
                hypothesis_id=f"h-{cycle_id}",
                market_id=f"m-{cycle_id}",
                decision="reject",
                decision_reason="fixture",
                validation_score=0.1,
                adjusted_score=0.1,
                regime_state="ok",
                live_allowed=False,
            )
            for cycle_id in range(1, 6)
        ]
    )

    bounded = storage.list_decision_journal(max_rows=2)

    assert [entry.cycle_id for entry in bounded] == [4, 5]
    assert [entry.hypothesis_id for entry in bounded] == ["h-4", "h-5"]


def test_jsonl_storage_filters_decision_journal_by_cycle_without_full_materialization(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path)
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=1,
                hypothesis_id="h-old",
                market_id="m-old",
                decision="reject",
                decision_reason="fixture",
                validation_score=0.1,
                adjusted_score=0.1,
                regime_state="ok",
                live_allowed=False,
            ),
            DecisionJournalEntry(
                cycle_id=2,
                hypothesis_id="h-target",
                market_id="m-target",
                decision="monitor",
                decision_reason="fixture",
                validation_score=0.7,
                adjusted_score=0.7,
                regime_state="ok",
                live_allowed=False,
            ),
        ]
    )

    def _raise_if_full_read(_self, _path):
        raise AssertionError("decision journal should be streamed, not fully materialized")

    monkeypatch.setattr(JsonlStorage, "_read_jsonl", _raise_if_full_read)

    filtered = storage.list_decision_journal(cycle_id=2)

    assert len(filtered) == 1
    assert filtered[0].hypothesis_id == "h-target"


def test_jsonl_storage_fails_closed_on_malformed_jsonl_line(tmp_path) -> None:
    journal_path = tmp_path / "decision_journal.jsonl"
    journal_path.write_text('{"cycle_id": 1}\nnot-json\n', encoding="utf-8")
    storage = JsonlStorage(root_dir=tmp_path)

    with pytest.raises(JsonlStorageError, match="jsonl_malformed_line:decision_journal.jsonl:2"):
        storage.list_decision_journal()


def test_jsonl_storage_fails_closed_on_non_object_jsonl_line(tmp_path) -> None:
    journal_path = tmp_path / "decision_journal.jsonl"
    journal_path.write_text('{"cycle_id": 1}\n["not", "object"]\n', encoding="utf-8")
    storage = JsonlStorage(root_dir=tmp_path)

    with pytest.raises(JsonlStorageError, match="jsonl_non_object_line:decision_journal.jsonl:2"):
        storage.list_decision_journal()


def test_jsonl_storage_append_uses_exclusive_lock_and_fsync(tmp_path, monkeypatch) -> None:
    storage = JsonlStorage(root_dir=tmp_path)
    lock_modes: list[str] = []
    fsync_targets: list[int] = []

    @contextmanager
    def fake_lock(_handle, mode: str):
        lock_modes.append(mode)
        yield

    def fake_fsync(fd: int) -> None:
        fsync_targets.append(fd)

    monkeypatch.setattr(storage_module, "advisory_file_lock", fake_lock)
    monkeypatch.setattr(storage_module.os, "fsync", fake_fsync)

    storage.save_opportunity(Opportunity(opportunity_id="o1", market_id="m1", score=0.42))

    assert lock_modes == ["exclusive"]
    assert len(fsync_targets) >= 2  # data file and containing directory
    assert os.path.exists(tmp_path / "opportunities.jsonl")



def _minimal_journal_row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "cycle_id": 1,
        "hypothesis_id": "h-integrity",
        "market_id": "m-integrity",
        "decision": "reject",
        "decision_reason": "fixture",
        "validation_score": 0.1,
        "adjusted_score": 0.1,
        "regime_state": "ok",
        "live_allowed": False,
    }
    row.update(overrides)
    return row


def test_jsonl_decision_journal_rejects_string_bool_and_nonfinite_numbers(tmp_path) -> None:
    journal_path = tmp_path / "decision_journal.jsonl"
    storage = JsonlStorage(root_dir=tmp_path)

    journal_path.write_text('{"cycle_id":1,"hypothesis_id":"h","market_id":"m","decision":"reject","decision_reason":"fixture","validation_score":0.1,"adjusted_score":0.1,"regime_state":"ok","live_allowed":"false"}\n', encoding="utf-8")
    with pytest.raises(JsonlStorageError, match="jsonl_invalid_bool:decision_journal.jsonl:1:live_allowed"):
        storage.list_decision_journal()

    journal_path.write_text('{"cycle_id":1,"hypothesis_id":"h","market_id":"m","decision":"reject","decision_reason":"fixture","validation_score":0.1,"adjusted_score":0.1,"regime_state":"ok","live_allowed":false,"ev":NaN}\n', encoding="utf-8")
    with pytest.raises(JsonlStorageError, match="jsonl_nonfinite_float:decision_journal.jsonl:1:ev"):
        storage.list_decision_journal()

    journal_path.write_text('{"cycle_id":1,"hypothesis_id":"h","market_id":"m","decision":"reject","decision_reason":"fixture","validation_score":0.1,"adjusted_score":0.1,"regime_state":"ok","live_allowed":false,"capacity_notional":"Infinity"}\n', encoding="utf-8")
    with pytest.raises(JsonlStorageError, match="jsonl_nonfinite_float:decision_journal.jsonl:1:capacity_notional"):
        storage.list_decision_journal()


def test_jsonl_storage_rejects_nan_writes(tmp_path) -> None:
    storage = JsonlStorage(root_dir=tmp_path)

    with pytest.raises(JsonlStorageError, match="jsonl_nonfinite_write:decision_journal.jsonl"):
        storage.save_decision_journal(
            [
                DecisionJournalEntry(
                    cycle_id=1,
                    hypothesis_id="h-nan",
                    market_id="m-nan",
                    decision="reject",
                    decision_reason="fixture",
                    validation_score=float("nan"),
                    adjusted_score=0.1,
                    regime_state="ok",
                    live_allowed=False,
                )
            ]
        )

    assert not (tmp_path / "decision_journal.jsonl").exists()



def test_jsonl_decision_journal_error_location_cannot_be_spoofed(tmp_path) -> None:
    journal_path = tmp_path / "decision_journal.jsonl"
    journal_path.write_text('{"__jsonl_path":"spoofed.jsonl","__jsonl_line":999,"cycle_id":1,"hypothesis_id":"h","market_id":"m","decision":"reject","decision_reason":"fixture","validation_score":0.1,"adjusted_score":0.1,"regime_state":"ok","live_allowed":"false"}\n', encoding="utf-8")
    storage = JsonlStorage(root_dir=tmp_path)

    with pytest.raises(JsonlStorageError, match="jsonl_invalid_bool:decision_journal.jsonl:1:live_allowed"):
        storage.list_decision_journal()


def test_jsonl_decision_journal_uses_legacy_book_depth_only_when_needed(tmp_path) -> None:
    journal_path = tmp_path / "decision_journal.jsonl"
    journal_path.write_text('{"cycle_id":1,"hypothesis_id":"h","market_id":"m","decision":"reject","decision_reason":"fixture","validation_score":0.1,"adjusted_score":0.1,"regime_state":"ok","live_allowed":false,"book_depth_notional":12.5,"book_depth":"Infinity"}\n', encoding="utf-8")
    storage = JsonlStorage(root_dir=tmp_path)

    [entry] = storage.list_decision_journal()

    assert entry.book_depth_notional == 12.5


def test_jsonl_storage_rejects_nan_append_without_modifying_existing_file(tmp_path) -> None:
    storage = JsonlStorage(root_dir=tmp_path)
    storage.save_decision_journal(
        [
            DecisionJournalEntry(
                cycle_id=1,
                hypothesis_id="h-ok",
                market_id="m-ok",
                decision="reject",
                decision_reason="fixture",
                validation_score=0.1,
                adjusted_score=0.1,
                regime_state="ok",
                live_allowed=False,
            )
        ]
    )
    journal_path = tmp_path / "decision_journal.jsonl"
    before = journal_path.read_text(encoding="utf-8")

    with pytest.raises(JsonlStorageError, match="jsonl_nonfinite_write:decision_journal.jsonl"):
        storage.save_decision_journal(
            [
                DecisionJournalEntry(
                    cycle_id=2,
                    hypothesis_id="h-nan",
                    market_id="m-nan",
                    decision="reject",
                    decision_reason="fixture",
                    validation_score=0.1,
                    adjusted_score=float("inf"),
                    regime_state="ok",
                    live_allowed=False,
                )
            ]
        )

    assert journal_path.read_text(encoding="utf-8") == before
