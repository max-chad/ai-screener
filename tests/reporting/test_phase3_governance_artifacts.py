from __future__ import annotations

import pytest

from src.reporting.phase3_governance_artifacts import build_phase3_governance_artifacts


def _profitability_row(
    family: str,
    label: str = "candidate_live_canary",
    *,
    market_category: str = "politics",
    market_category_source: str = "polymarket_tags",
    gate_failures: list[str] | None = None,
    live_readiness_blockers: list[str] | None = None,
    advisory_only: bool = True,
    not_for_runtime_policy: bool = True,
) -> dict[str, object]:
    return {
        "family": family,
        "market_category": market_category,
        "market_category_source": market_category_source,
        "profitability_label": label,
        "gate_failures": list(gate_failures or []),
        "live_readiness_blockers": list(live_readiness_blockers or []),
        "advisory_only": advisory_only,
        "not_for_runtime_policy": not_for_runtime_policy,
    }


def _replay_row(
    family: str,
    *,
    segment_scorecard_label: str = "candidate_phase3_governance",
    segment_scorecard_blockers: list[str] | None = None,
    family_suppression_label: str = "not_suppressed_candidate_watch",
    family_suppression_reasons: list[str] | None = None,
    advisory_only: bool = True,
    not_for_runtime_policy: bool = True,
) -> dict[str, object]:
    return {
        "family": family,
        "segment_scorecard_label": segment_scorecard_label,
        "segment_scorecard_blockers": list(segment_scorecard_blockers or []),
        "family_suppression_label": family_suppression_label,
        "family_suppression_reasons": list(family_suppression_reasons or []),
        "advisory_only": advisory_only,
        "not_for_runtime_policy": not_for_runtime_policy,
    }


def _profitability_payload(rows: list[dict[str, object]], **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "profitability_advisory_only": True,
        "profitability_not_for_runtime_policy": True,
        "family_profitability_scorecards": rows,
        "category_rollups": [_category_rollup("politics")],
    }
    payload.update(overrides)
    return payload


def _category_rollup(
    category: str,
    *,
    source: str = "polymarket_tags",
    replay_fill_qualified_count: int = 3,
    independent_cycle_count: int = 3,
    independent_day_count: int = 1,
    market_family_count: int = 1,
    advisory_only: bool = True,
    not_for_runtime_policy: bool = True,
) -> dict[str, object]:
    return {
        "market_category": category,
        "market_category_source": source,
        "replay_fill_qualified_count": replay_fill_qualified_count,
        "independent_cycle_count": independent_cycle_count,
        "independent_day_count": independent_day_count,
        "market_family_count": market_family_count,
        "advisory_only": advisory_only,
        "not_for_runtime_policy": not_for_runtime_policy,
    }

def _replay_payload(rows: list[dict[str, object]], **overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "evidence_complete": True,
        "phase2_closeout_label": "phase2_candidate_ready_for_phase3_governance",
        "phase2_closeout_blockers": [],
        "family_rollups": rows,
    }
    payload.update(overrides)
    return payload


def test_phase3_governance_allows_advisory_review_only_when_profitability_and_replay_agree() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload([_profitability_row("alpha")]),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_governance_advisory_only"] is True
    assert payload["phase3_governance_not_for_runtime_policy"] is True
    assert payload["phase3_advisory_allowlist_review_families"] == ["alpha"]
    assert payload["phase3_advisory_kill_review_families"] == []
    assert payload["phase3_category_readiness_rows"] == [
        {
            "market_category": "politics",
            "market_category_source": "polymarket_tags",
            "category_source_trusted": True,
            "category_source_trust_label": "trusted_category_metadata",
            "min_replay_qualified_rows_met": True,
            "category_repeatability_met": True,
            "category_repeatability_blockers": [],
            "replay_fill_qualified_count": 3,
            "independent_cycle_count": 3,
            "independent_day_count": 1,
            "market_family_count": 1,
            "advisory_only": True,
            "not_for_runtime_policy": True,
        }
    ]
    [row] = payload["phase3_family_governance_rows"]
    assert row["family"] == "alpha"
    assert row["market_category"] == "politics"
    assert row["market_category_source"] == "polymarket_tags"
    assert row["category_source_trusted"] is True
    assert row["category_source_trust_label"] == "trusted_category_metadata"
    assert row["category_repeatability_met"] is True
    assert row["category_repeatability_blockers"] == []
    assert row["governance_label"] == "advisory_allowlist_review"
    assert row["governance_action"] == "advisory_review_for_future_allowlist_only"
    assert row["governance_gate_failures"] == []
    assert row["advisory_only"] is True
    assert row["not_for_runtime_policy"] is True


def test_phase3_governance_blocks_category_readiness_from_different_source() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("alpha", market_category="politics", market_category_source="polymarket_tags")],
            category_rollups=[_category_rollup("politics", source="manual_backfill")],
        ),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert payload["phase3_advisory_watch_families"] == ["alpha"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["market_category"] == "politics"
    assert row["market_category_source"] == "polymarket_tags"
    assert row["category_repeatability_met"] is False
    assert row["category_repeatability_blockers"] == ["category_source_mismatch"]
    assert "category_source_mismatch" in row["governance_gate_failures"]


def test_phase3_governance_blocks_title_heuristic_category_source_even_when_rollup_matches() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [
                _profitability_row(
                    "alpha",
                    market_category="politics",
                    market_category_source="title_heuristic",
                )
            ],
            category_rollups=[_category_rollup("politics", source="title_heuristic")],
        ),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert payload["phase3_advisory_watch_families"] == ["alpha"]
    [category] = payload["phase3_category_readiness_rows"]
    assert category["category_source_trusted"] is False
    assert category["category_source_trust_label"] == "untrusted_title_or_heuristic_source"
    assert category["category_repeatability_blockers"] == ["untrusted_category_source"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["category_source_trusted"] is False
    assert row["category_source_trust_label"] == "untrusted_title_or_heuristic_source"
    assert row["category_repeatability_blockers"] == ["untrusted_category_source"]
    assert "category_repeatability_blocked" in row["governance_gate_failures"]
    assert "untrusted_category_source" in row["governance_gate_failures"]


def test_phase3_governance_blocks_missing_category_source_even_when_rollup_matches() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("alpha", market_category="politics", market_category_source="")],
            category_rollups=[_category_rollup("politics", source="")],
        ),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    [category] = payload["phase3_category_readiness_rows"]
    assert category["market_category_source"] == "missing"
    assert category["category_source_trusted"] is False
    assert category["category_source_trust_label"] == "missing_category_source"
    assert category["category_repeatability_blockers"] == ["missing_category_source"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["category_source_trusted"] is False
    assert row["category_source_trust_label"] == "missing_category_source"
    assert row["governance_label"] == "advisory_positive_watch"
    assert "missing_category_source" in row["governance_gate_failures"]


def test_phase3_governance_blocks_missing_category_source_even_without_category_rollup() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("alpha", market_category="politics", market_category_source="")],
            category_rollups=[],
        ),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["category_source_trusted"] is False
    assert row["category_source_trust_label"] == "missing_category_source"
    assert row["category_repeatability_blockers"] == ["missing_category_readiness"]
    assert row["governance_label"] == "advisory_positive_watch"
    assert "missing_category_source" in row["governance_gate_failures"]
    assert "missing_category_readiness" in row["governance_gate_failures"]


def test_phase3_governance_blocks_sparse_positive_category_from_allowlist_review() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("politics-whale", market_category="politics")],
            category_rollups=[
                _category_rollup(
                    "politics",
                    replay_fill_qualified_count=1,
                    independent_cycle_count=1,
                    independent_day_count=1,
                    market_family_count=1,
                )
            ],
        ),
        _replay_payload([_replay_row("politics-whale")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert payload["phase3_advisory_watch_families"] == ["politics-whale"]
    [category] = payload["phase3_category_readiness_rows"]
    assert category["market_category"] == "politics"
    assert category["min_replay_qualified_rows_met"] is False
    assert category["category_repeatability_met"] is False
    assert category["category_repeatability_blockers"] == [
        "min_replay_qualified_rows",
        "min_independent_cycle_count",
    ]
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "advisory_positive_watch"
    assert row["category_repeatability_met"] is False
    assert row["category_repeatability_blockers"] == [
        "min_replay_qualified_rows",
        "min_independent_cycle_count",
    ]
    assert "category_repeatability_blocked" in row["governance_gate_failures"]


def test_phase3_governance_does_not_borrow_category_readiness_from_other_families() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("sparse-politics", market_category="politics")],
            category_rollups=[
                _category_rollup(
                    "politics",
                    replay_fill_qualified_count=9,
                    independent_cycle_count=9,
                    independent_day_count=3,
                    market_family_count=3,
                )
            ],
            strategy_taxonomy_rows=[
                {
                    "family": "sparse-politics",
                    "strategy_taxonomy_label": "high_conviction_sparse",
                    "dominant_category": "politics",
                    "dominant_category_share": 1.0,
                    "fill_qualified_count": 1,
                    "qualified_rows_by_category": {"politics": 1},
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                }
            ],
        ),
        _replay_payload([_replay_row("sparse-politics")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["category_repeatability_met"] is True
    assert row["family_category_repeatability_met"] is False
    assert row["family_category_repeatability_blockers"] == ["family_min_replay_qualified_rows"]
    assert row["governance_label"] == "advisory_positive_watch"
    assert "family_category_repeatability_blocked" in row["governance_gate_failures"]


def test_phase3_governance_blocks_allowlist_when_family_category_lcb_is_not_positive() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("alpha", market_category="politics")],
            category_rollups=[
                _category_rollup(
                    "politics",
                    replay_fill_qualified_count=8,
                    independent_cycle_count=4,
                    independent_day_count=2,
                    market_family_count=2,
                )
            ],
            strategy_taxonomy_rows=[
                {
                    "family": "alpha",
                    "strategy_taxonomy_label": "systematic_volume",
                    "dominant_category": "politics",
                    "dominant_category_share": 0.55,
                    "category_entropy": 0.69,
                    "qualified_rows_by_category": {"politics": 5, "sports": 4},
                    "lower_confidence_bound_net_ev_bps_by_category": {"politics": -0.25, "sports": 3.5},
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                }
            ],
        ),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert payload["phase3_advisory_watch_families"] == ["alpha"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["category_entropy"] == 0.69
    assert row["qualified_rows_by_category"] == {"politics": 5, "sports": 4}
    assert row["category_lcb_net_ev_bps_by_category"] == {"politics": -0.25, "sports": 3.5}
    assert row["family_category_repeatability_met"] is False
    assert row["family_category_repeatability_blockers"] == ["family_category_lcb_not_positive"]
    assert "family_category_repeatability_blocked" in row["governance_gate_failures"]
    assert "family_category_lcb_not_positive" in row["governance_gate_failures"]
    assert "segment_stability_blocker:family_category_lcb_not_positive" in row["operator_caution_notes"]


def test_phase3_governance_blocks_broad_positive_when_any_visible_category_segment_is_unstable() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("alpha", market_category="politics")],
            category_rollups=[_category_rollup("politics", replay_fill_qualified_count=8, independent_cycle_count=4)],
            strategy_taxonomy_rows=[
                {
                    "family": "alpha",
                    "strategy_taxonomy_label": "systematic_volume",
                    "dominant_category": "politics",
                    "dominant_category_share": 0.5,
                    "category_entropy": 1.1,
                    "qualified_rows_by_category": {"politics": 5, "sports": 1},
                    "lower_confidence_bound_net_ev_bps_by_category": {"politics": 2.0, "sports": -1.0},
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                }
            ],
        ),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["segment_stability_blockers"] == [
        "unstable_category_subsegment_lcb",
        "sparse_category_subsegment_rows",
    ]
    assert row["family_category_repeatability_blockers"] == [
        "unstable_category_subsegment_lcb",
        "sparse_category_subsegment_rows",
    ]
    assert "family_category_repeatability_blocked" in row["governance_gate_failures"]
    assert "unstable_category_subsegment_lcb" in row["governance_gate_failures"]
    assert "sparse_category_subsegment_rows" in row["governance_gate_failures"]


def test_phase3_governance_carries_strategy_taxonomy_without_overriding_readiness() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("politics-whale", market_category="politics")],
            category_rollups=[
                _category_rollup(
                    "politics",
                    replay_fill_qualified_count=1,
                    independent_cycle_count=1,
                    independent_day_count=1,
                    market_family_count=1,
                )
            ],
            strategy_taxonomy_rows=[
                {
                    "family": "politics-whale",
                    "strategy_taxonomy_label": "high_conviction_sparse",
                    "dominant_category": "politics",
                    "dominant_category_share": 1.0,
                    "fill_qualified_count": 1,
                    "segment_stability_blockers": ["global_sample_spread_across_categories"],
                    "advisory_only": True,
                    "not_for_runtime_policy": True,
                }
            ],
        ),
        _replay_payload([_replay_row("politics-whale")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["strategy_taxonomy_label"] == "high_conviction_sparse"
    assert row["strategy_taxonomy_advisory_only"] is True
    assert row["strategy_taxonomy_not_for_runtime_policy"] is True
    assert row["strategy_taxonomy_segment_stability_blockers"] == ["global_sample_spread_across_categories"]
    assert row["operator_caution_notes"] == [
        "leaderboard_pnl_is_taxonomy_not_proof",
        "positive_result_is_sparse_high_conviction_anecdote",
        "positive_result_dominated_by_single_category",
        "segment_stability_blocker:global_sample_spread_across_categories",
    ]
    assert row["governance_label"] == "advisory_positive_watch"
    assert "category_repeatability_blocked" in row["governance_gate_failures"]


def test_phase3_governance_fails_closed_when_replay_oos_evidence_is_missing() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload([_profitability_row("alpha")]),
        None,
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert payload["phase3_insufficient_evidence_families"] == ["alpha"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "insufficient_evidence"
    assert "missing_replay_oos_evidence" in row["governance_gate_failures"]


def test_phase3_governance_live_readiness_blocker_prevents_allowlist_review() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [_profitability_row("alpha", live_readiness_blockers=["live_readiness_not_evaluated"])]
        ),
        _replay_payload([_replay_row("alpha")]),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert payload["phase3_advisory_watch_families"] == ["alpha"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "advisory_positive_watch"
    assert "profitability_live_readiness_blocked" in row["governance_gate_failures"]


def test_phase3_governance_known_sink_family_stays_suppressed() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload([_profitability_row("orderbook_imbalance_reversion")]),
        _replay_payload(
            [
                _replay_row(
                    "orderbook_imbalance_reversion",
                    family_suppression_label="suppressed_by_default_pending_clean_replay",
                    family_suppression_reasons=[
                        "known_broad_sink_family_requires_explicit_rehabilitation"
                    ],
                )
            ]
        ),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert payload["phase3_advisory_suppressed_families"] == ["orderbook_imbalance_reversion"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "advisory_suppressed"
    assert "known_broad_sink_family_requires_explicit_rehabilitation" in row["governance_gate_failures"]


def test_phase3_governance_negative_edge_wins_over_watch() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload([_profitability_row("bad", label="positive_watch")]),
        _replay_payload(
            [
                _replay_row(
                    "bad",
                    family_suppression_label="suppress_negative_edge",
                    family_suppression_reasons=["negative_resolution_profitability"],
                )
            ]
        ),
    )

    assert payload["phase3_advisory_kill_review_families"] == ["bad"]
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "advisory_kill_review"
    assert "negative_resolution_profitability" in row["governance_gate_failures"]


def test_phase3_candidate_leaderboard_ranks_only_gate_clear_advisory_candidates() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [
                _profitability_row("zeta"),
                _profitability_row("alpha"),
                _profitability_row("watch", live_readiness_blockers=["live_readiness_not_evaluated"]),
                _profitability_row("bad", label="negative_edge_kill"),
            ],
            category_rollups=[_category_rollup("politics", replay_fill_qualified_count=12, market_family_count=4)],
        ),
        _replay_payload(
            [
                _replay_row("zeta"),
                _replay_row("alpha"),
                _replay_row("watch"),
                _replay_row(
                    "bad",
                    family_suppression_label="suppress_negative_edge",
                    family_suppression_reasons=["negative_resolution_profitability"],
                ),
            ]
        ),
    )

    assert payload["phase3_candidate_leaderboard_advisory_only"] is True
    assert payload["phase3_candidate_leaderboard_not_for_runtime_policy"] is True
    assert payload["phase3_candidate_leaderboard_row_count"] == 4
    assert payload["phase3_candidate_leaderboard_candidate_count"] == 2
    rows = payload["phase3_candidate_leaderboard_rows"]
    assert [(row["family"], row["leaderboard_rank"], row["leaderboard_bucket"]) for row in rows] == [
        ("alpha", 1, "candidate_clear_for_advisory_review"),
        ("zeta", 2, "candidate_clear_for_advisory_review"),
        ("bad", None, "excluded_advisory_kill_review"),
        ("watch", None, "excluded_advisory_positive_watch"),
    ]
    assert all(row["advisory_only"] is True and row["not_for_runtime_policy"] is True for row in rows)
    assert rows[0]["gate_clear"] is True
    assert rows[0]["review_or_block_reasons"] == []
    assert rows[0]["readiness_label"] == "advisory_allowlist_review"
    assert rows[0]["candidate_count"] == 0
    assert rows[0]["fill_qualified_count"] == 0
    assert rows[0]["resolved_count"] == 0
    assert rows[0]["mean_net_ev_bps"] is None
    assert rows[0]["median_net_ev_bps"] is None
    assert rows[0]["lcb_net_ev_bps"] is None
    assert rows[0]["capacity_at_size"] is None
    assert rows[0]["stale_rate"] is None
    assert rows[0]["missing_cost_rate"] is None
    assert rows[0]["oos_win_rate"] is None
    assert rows[2]["gate_clear"] is False
    assert rows[2]["readiness_blockers"] == ["negative_profitability_scorecard", "negative_resolution_profitability"]
    assert rows[3]["review_or_block_reasons"] == [
        "profitability_live_readiness_blocked",
        "live_readiness_not_evaluated",
    ]


def test_phase3_governance_normalizes_family_names_and_sorts_deterministically() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload(
            [
                _profitability_row("family:watch", label="positive_watch"),
                _profitability_row("zeta"),
                _profitability_row("bad", label="negative_edge_kill"),
            ]
        ),
        _replay_payload(
            [
                _replay_row("watch", segment_scorecard_label="blocked_or_insufficient_segment_evidence"),
                _replay_row("family:zeta"),
                _replay_row("bad"),
            ]
        ),
    )

    assert [row["family"] for row in payload["phase3_family_governance_rows"]] == ["zeta", "bad", "watch"]
    assert payload["phase3_advisory_allowlist_review_families"] == ["zeta"]
    assert payload["phase3_advisory_kill_review_families"] == ["bad"]
    assert payload["phase3_advisory_watch_families"] == ["watch"]


def test_phase3_governance_requires_advisory_and_not_for_runtime_source_flags() -> None:
    payload = build_phase3_governance_artifacts(
        {**_profitability_payload([_profitability_row("alpha", advisory_only=False)]), "profitability_not_for_runtime_policy": False},
        _replay_payload([_replay_row("alpha", not_for_runtime_policy=False)], advisory_only=False),
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "insufficient_evidence"
    assert "profitability_source_not_advisory_only" in row["governance_gate_failures"]
    assert "profitability_payload_not_for_runtime_policy" in row["governance_gate_failures"]
    assert "replay_payload_not_advisory_only" in row["governance_gate_failures"]
    assert "replay_source_not_for_runtime_policy" in row["governance_gate_failures"]


def test_phase3_governance_requires_payload_advisory_flags_to_be_present_and_true() -> None:
    payload = build_phase3_governance_artifacts(
        {"family_profitability_scorecards": [_profitability_row("alpha")]},
        {"evidence_complete": True, "phase2_closeout_label": "phase2_candidate_ready_for_phase3_governance", "family_rollups": [_replay_row("alpha")]},
    )

    assert payload["phase3_advisory_allowlist_review_families"] == []
    [row] = payload["phase3_family_governance_rows"]
    assert row["governance_label"] == "insufficient_evidence"
    assert "profitability_payload_not_advisory_only" in row["governance_gate_failures"]
    assert "profitability_payload_not_for_runtime_policy" in row["governance_gate_failures"]
    assert "replay_payload_not_advisory_only" in row["governance_gate_failures"]
    assert "replay_payload_not_for_runtime_policy" in row["governance_gate_failures"]


def test_phase3_governance_missing_family_replay_row_is_insufficient_evidence() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload([_profitability_row("alpha")]),
        _replay_payload([_replay_row("other")]),
    )

    row_by_family = {row["family"]: row for row in payload["phase3_family_governance_rows"]}
    assert payload["phase3_advisory_allowlist_review_families"] == []
    assert "alpha" in payload["phase3_insufficient_evidence_families"]
    assert row_by_family["alpha"]["governance_label"] == "insufficient_evidence"
    assert "missing_replay_family_rollup" in row_by_family["alpha"]["governance_gate_failures"]


def test_phase3_governance_strict_mode_rejects_mismatched_source_row_counts() -> None:
    with pytest.raises(ValueError, match="artifact_row_count_mismatch:family_profitability_scorecards:declared=2:actual=1"):
        build_phase3_governance_artifacts(
            _profitability_payload(
                [_profitability_row("alpha")],
                family_profitability_scorecards_row_count=2,
            ),
            _replay_payload([_replay_row("alpha")]),
            strict_schema=True,
        )


def test_phase3_governance_strict_mode_rejects_malformed_rows_before_dropping_them() -> None:
    with pytest.raises(ValueError, match="artifact_schema_violation:family_rollups:row=2:non_object"):
        build_phase3_governance_artifacts(
            _profitability_payload([_profitability_row("alpha")]),
            _replay_payload([_replay_row("alpha"), "not-a-row"]),
            strict_schema=True,
        )


def test_phase3_governance_reports_generated_row_counts() -> None:
    payload = build_phase3_governance_artifacts(
        _profitability_payload([_profitability_row("alpha"), _profitability_row("beta")]),
        _replay_payload([_replay_row("alpha"), _replay_row("beta")]),
        strict_schema=True,
    )

    assert payload["phase3_family_governance_row_count"] == 2
    assert payload["phase3_category_readiness_row_count"] == 1
    assert payload["phase3_generated_artifact_row_counts"] == {
        "phase3_category_readiness_rows": 1,
        "phase3_family_governance_rows": 2,
        "phase3_candidate_leaderboard_rows": 2,
    }
