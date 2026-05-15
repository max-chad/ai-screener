from __future__ import annotations

from src.semantics.resolution_rules import build_resolution_rules_artifact, parse_resolution_rules


def _row(**overrides: object) -> dict[str, object]:
    row: dict[str, object] = {
        "candidate_key": "pm|btc-above-110k|yes",
        "market_id": "btc-above-110k",
        "question": "Will BTC be above $110,000 at 12:00 UTC on May 31, 2026?",
        "rules_text": "This market resolves Yes if the official Coinbase BTC-USD spot price is strictly greater than $110,000 at 12:00 UTC on May 31, 2026. Source: Coinbase public API.",
        "resolution_source": "Coinbase public API",
        "end_date": "2026-05-31T12:00:00Z",
    }
    row.update(overrides)
    return row


def test_resolution_rules_extracts_precise_public_rule_semantics() -> None:
    parsed = parse_resolution_rules(_row())

    assert parsed["status"] == "ready"
    assert parsed["source_type"] == "official"
    assert parsed["public_source_classification"] == "named_public_official_source"
    assert parsed["deadline_timezone"] == "UTC"
    assert parsed["deadline_ambiguity"] is False
    assert parsed["operator"] == "gt"
    assert parsed["boundary_condition"] == "strict"
    assert parsed["verb_semantics"] == ["price_observation"]
    assert parsed["resolution_risk_blockers"] == []
    assert parsed["paper_execution_authorized"] is False
    assert parsed["live_execution_authorized"] is False


def test_resolution_rules_block_credible_reporting_without_source_classification() -> None:
    parsed = parse_resolution_rules(
        _row(
            rules_text="This market resolves Yes if credible reporting says the app launched by May 31, 2026.",
            resolution_source="credible reporting",
            end_date="2026-05-31",
        )
    )

    assert parsed["status"] == "blocked"
    assert parsed["source_type"] == "media_or_other"
    assert parsed["resolution_risk_blockers"] == [
        "source_class_unverified",
        "credible_reporting_source_unclassified",
        "deadline_timezone_missing",
        "boundary_condition_ambiguous",
    ]
    assert parsed["not_for_runtime_policy"] is True


def test_resolution_rules_block_missing_boundary_operator_and_timezone() -> None:
    parsed = parse_resolution_rules(
        _row(
            rules_text="This market resolves Yes if BTC reaches $110,000 on May 31, 2026.",
            resolution_source="Coinbase public API",
            end_date="2026-05-31",
        )
    )

    assert parsed["status"] == "blocked"
    assert parsed["resolution_risk_blockers"] == [
        "deadline_timezone_missing",
        "boundary_condition_ambiguous",
    ]
    assert parsed["operator"] == "unknown"
    assert parsed["boundary_condition"] == "ambiguous"


def test_resolution_rules_block_missing_named_source_even_when_rules_look_precise() -> None:
    parsed = parse_resolution_rules(_row(resolution_source=""))

    assert parsed["status"] == "blocked"
    assert parsed["public_source_classification"] == "missing_public_source"
    assert parsed["resolution_risk_blockers"] == ["source_missing"]


def test_resolution_rules_block_public_reporting_credible_reporting_even_with_precise_terms() -> None:
    parsed = parse_resolution_rules(
        _row(
            rules_text="Resolves Yes if credible reporting says BTC price is greater than $110000 at 12:00 UTC on May 31, 2026.",
            resolution_source="public reporting",
            end_date="2026-05-31T12:00:00Z",
        )
    )

    assert parsed["status"] == "blocked"
    assert parsed["source_type"] == "media_or_other"
    assert parsed["resolution_risk_blockers"] == ["source_class_unverified", "credible_reporting_source_unclassified"]


def test_resolution_rules_block_generic_public_reporting_even_without_credible_phrase() -> None:
    parsed = parse_resolution_rules(
        _row(
            rules_text="Resolves Yes if BTC price is greater than $110000 at 12:00 UTC on May 31, 2026.",
            resolution_source="public reporting",
            end_date="2026-05-31T12:00:00Z",
        )
    )

    assert parsed["status"] == "blocked"
    assert parsed["source_type"] == "media_or_other"
    assert parsed["resolution_risk_blockers"] == ["source_class_unverified"]


def test_resolution_rules_do_not_let_rules_text_rescue_generic_source() -> None:
    parsed = parse_resolution_rules(_row(resolution_source="public"))

    assert parsed["status"] == "blocked"
    assert parsed["source_type"] == "media_or_other"
    assert parsed["resolution_risk_blockers"] == ["source_class_unverified"]


def test_resolution_rules_block_generic_api_or_official_source_labels() -> None:
    for resolution_source in ("public API", "official source"):
        parsed = parse_resolution_rules(_row(resolution_source=resolution_source))

        assert parsed["status"] == "blocked"
        assert parsed["source_type"] == "media_or_other"
        assert parsed["resolution_risk_blockers"] == ["source_class_unverified"]


def test_resolution_rules_artifact_summarizes_ready_and_blocked_rows() -> None:
    artifact = build_resolution_rules_artifact(
        cycle_id=404,
        rule_rows=[
            _row(),
            _row(candidate_key="pm|launch|yes", rules_text="Resolves Yes if credible reporting says the app launched by May 31, 2026.", resolution_source="credible reporting", end_date="2026-05-31"),
        ],
    )

    assert artifact["schema_version"] == 1
    assert artifact["artifact_type"] == "resolution_rules"
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["paper_execution_authorized"] is False
    assert artifact["live_execution_authorized"] is False
    assert artifact["ready_count"] == 1
    assert artifact["blocked_count"] == 1
    assert artifact["blocker_counts"] == {
        "boundary_condition_ambiguous": 1,
        "credible_reporting_source_unclassified": 1,
        "deadline_timezone_missing": 1,
        "source_class_unverified": 1,
    }
    assert artifact["ready_rows"][0]["candidate_key"] == "pm|btc-above-110k|yes"
