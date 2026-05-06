from __future__ import annotations

from src.reporting.phase3_ev_governance_artifacts import build_phase3_ev_governance_artifacts


def _expected_value_diagnostic(
    value: object | None,
    *,
    forecast_quality_label: object | None = None,
    advisory_only: bool = True,
    compare_only: bool = True,
    not_for_runtime_policy: bool = True,
    probability_ev_available: bool = True,
) -> dict[str, object]:
    diagnostic = {
        "advisory_only": advisory_only,
        "compare_only": compare_only,
        "not_for_runtime_policy": not_for_runtime_policy,
        "probability_ev_available": probability_ev_available,
        "net_ev_bps": value,
        "positive_after_cost": isinstance(value, (int, float)) and value > 0,
    }
    if forecast_quality_label is not None:
        diagnostic["forecast_quality_label"] = forecast_quality_label
    return diagnostic


def _candidate_row(
    family: str,
    net_ev_bps: object,
    *,
    forecast_quality_label: object | None = None,
    advisory_only: bool = True,
    compare_only: bool = True,
    not_for_runtime_policy: bool = True,
    probability_ev_available: bool = True,
) -> dict[str, object]:
    return {
        "family": family,
        "expected_value_diagnostics": _expected_value_diagnostic(
            net_ev_bps,
            forecast_quality_label=forecast_quality_label,
            advisory_only=advisory_only,
            compare_only=compare_only,
            not_for_runtime_policy=not_for_runtime_policy,
            probability_ev_available=probability_ev_available,
        ),
    }


def _cycle(cycle_id: int, rows: list[dict[str, object]]) -> dict[str, object]:
    return {"cycle_id": cycle_id, "candidate_evidence": rows}


def _phase3_allowlist_summary(*families: str) -> dict[str, object]:
    return {
        "phase3_family_governance_rows": [
            {"family": family, "governance_label": "advisory_allowlist_review"}
            for family in families
        ]
    }


def _phase3_watch_summary(*families: str) -> dict[str, object]:
    return {
        "phase3_family_governance_rows": [
            {"family": family, "governance_label": "advisory_positive_watch"}
            for family in families
        ]
    }


def test_phase3_ev_governance_builds_candidate_label_with_allowlist_and_positive_thresholds() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0),
                    _candidate_row("alpha", 24.0),
                    _candidate_row("alpha", 18.0),
                ],
            ),
            _cycle(11, [_candidate_row("alpha", 12.0), _candidate_row("alpha", 8.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    assert payload["phase3_ev_governance_advisory_only"] is True
    assert payload["phase3_ev_family_governance_rows"][0]["ev_governance_label"] == "candidate_ev_governance"
    assert payload["phase3_ev_family_governance_rows"][0]["ev_sample_count"] == 5
    assert payload["phase3_ev_family_governance_rows"][0]["train_sample_count"] == 3
    assert payload["phase3_ev_family_governance_rows"][0]["holdout_sample_count"] == 2
    assert payload["phase3_ev_family_governance_rows"][0]["positive_after_cost_count"] == 5
    assert payload["phase3_ev_family_governance_rows"][0]["negative_after_cost_count"] == 0
    assert payload["phase3_ev_candidate_ev_governance_families"] == ("alpha",)
    assert payload["phase3_ev_positive_ev_watch_families"] == ()
    assert payload["phase3_ev_governance_label_counts"]["candidate_ev_governance"] == 1


def test_phase3_ev_governance_fails_closed_when_ev_diagnostics_are_invalid_or_incomplete() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", "not-a-number", advisory_only=True),
                    _candidate_row("alpha", 10.0, advisory_only=False),
                ],
            )
        ],
        _phase3_allowlist_summary("alpha"),
    )

    assert payload["phase3_ev_rows_examined"] == 2
    assert payload["phase3_ev_rows_valid"] == 0
    assert payload["phase3_ev_rows_skipped"] == 2
    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["family"] == "alpha"
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert "missing_valid_ev_evidence" in row["ev_governance_blockers"]
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == ("alpha",)
    assert payload["phase3_ev_rows_skipped_by_reason"].get("missing_or_invalid_net_ev_bps") == 1
    assert payload["phase3_ev_rows_skipped_by_reason"].get("ev_diagnostics_not_advisory_only") == 1


def test_phase3_ev_governance_marks_harmful_forecast_or_negative_holdout_as_negative_or_decaying() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 11.0), _candidate_row("alpha", 13.0)],
            ),
            _cycle(11, [_candidate_row("alpha", 9.0), _candidate_row("alpha", 14.0, forecast_quality_label="forecast_harmful")]),
        ],
        _phase3_allowlist_summary("alpha"),
    )

    [row] = payload["phase3_ev_family_governance_rows"]
    assert row["ev_governance_label"] == "ev_negative_or_decaying"
    assert row["forecast_quality_label"] == "forecast_harmful"
    assert "forecast_quality_harmful" in row["ev_governance_blockers"]


def test_phase3_ev_governance_watch_or_insufficient_when_not_allowlist() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 14.0), _candidate_row("alpha", 18.0), _candidate_row("alpha", 10.0)],
            ),
            _cycle(11, [_candidate_row("alpha", 13.0), _candidate_row("alpha", 16.0)]),
        ],
        _phase3_watch_summary("alpha"),
        min_total_samples=4,
    )
    watch_row = payload["phase3_ev_family_governance_rows"][0]
    assert watch_row["ev_governance_label"] == "positive_ev_watch"
    assert payload["phase3_ev_positive_ev_watch_families"] == ("alpha",)

    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [_candidate_row("alpha", 14.0), _candidate_row("alpha", 18.0), _candidate_row("alpha", 10.0)],
            ),
            _cycle(11, [_candidate_row("alpha", 13.0), _candidate_row("alpha", 16.0)]),
        ],
        None,
        min_total_samples=4,
    )
    insufficient_row = payload["phase3_ev_family_governance_rows"][0]
    assert insufficient_row["ev_governance_label"] == "insufficient_ev_evidence"
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == ("alpha",)


def test_phase3_ev_governance_old_one_cycle_evidence_is_insufficient() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 12.0),
                    _candidate_row("alpha", 13.0),
                    _candidate_row("alpha", 15.0),
                    _candidate_row("alpha", 17.0),
                    _candidate_row("alpha", 18.0),
                ],
            )
        ],
        _phase3_allowlist_summary("alpha"),
        min_total_samples=5,
    )

    row = payload["phase3_ev_family_governance_rows"][0]
    assert row["train_sample_count"] == 0
    assert row["holdout_sample_count"] == 0
    assert row["ev_governance_label"] == "insufficient_ev_evidence"
    assert payload["phase3_ev_insufficient_ev_evidence_families"] == ("alpha",)


def test_phase3_ev_governance_payload_keys_are_ev_phase3_prefixed() -> None:
    payload = build_phase3_ev_governance_artifacts(
        [
            _cycle(
                10,
                [
                    _candidate_row("alpha", 15.0),
                    _candidate_row("alpha", 24.0),
                ],
            ),
            _cycle(11, [_candidate_row("alpha", 15.0), _candidate_row("alpha", 17.0), _candidate_row("alpha", 14.0)]),
        ],
        _phase3_allowlist_summary("alpha"),
        min_total_samples=3,
        min_holdout_samples=2,
    )

    assert all(
        key.startswith("phase3_ev_") or key.startswith("phase3_ev_governance_")
        for key in payload
    )
    assert payload["phase3_ev_governance_advisory_only"] is True
    assert payload["phase3_ev_governance_not_for_runtime_policy"] is True
