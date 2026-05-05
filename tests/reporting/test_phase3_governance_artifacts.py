from __future__ import annotations

from src.reporting.phase3_governance_artifacts import build_phase3_governance_artifacts


def _profitability_row(
    family: str,
    label: str = "candidate_live_canary",
    *,
    gate_failures: list[str] | None = None,
    live_readiness_blockers: list[str] | None = None,
    advisory_only: bool = True,
    not_for_runtime_policy: bool = True,
) -> dict[str, object]:
    return {
        "family": family,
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


def _profitability_payload(rows: list[dict[str, object]]) -> dict[str, object]:
    return {
        "profitability_advisory_only": True,
        "profitability_not_for_runtime_policy": True,
        "family_profitability_scorecards": rows,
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
    [row] = payload["phase3_family_governance_rows"]
    assert row["family"] == "alpha"
    assert row["governance_label"] == "advisory_allowlist_review"
    assert row["governance_action"] == "advisory_review_for_future_allowlist_only"
    assert row["governance_gate_failures"] == []
    assert row["advisory_only"] is True
    assert row["not_for_runtime_policy"] is True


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
