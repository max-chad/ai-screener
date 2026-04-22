from src.semantics.rules_snapshot import build_rules_snapshot


def test_build_rules_snapshot_hashes_semantic_text_and_derives_flags() -> None:
    snapshot = build_rules_snapshot(
        question="Will CPI exceed 3% in April 2026?",
        rules_text=(
            "This market resolves to the first official BLS release. "
            "Polymarket clarification may override ambiguous reporting, and revised data does not count."
        ),
        resolution_source="Official BLS CPI release",
        end_date="2026-05-13T12:30:00Z",
        snapshot_ts="2026-04-22T08:11:00Z",
    )

    assert snapshot.rules_hash
    assert snapshot.rules_snapshot_ts == "2026-04-22T08:11:00Z"
    assert snapshot.source_type == "official"
    assert snapshot.clarification_seen is True
    assert snapshot.revised_data_sensitive is True
    assert snapshot.late_resolution_source_exposure is True
