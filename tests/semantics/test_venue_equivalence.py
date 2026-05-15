from src.semantics.venue_equivalence import EquivalenceClass, classify_venue_equivalence
from src.signals.cross_venue_matching import build_cross_venue_equivalence_artifact
from src.venues.models import NormalizedOrderBook, NormalizedOutcomeMarket, OutcomeContractKey


def _market(
    *,
    venue: str,
    side: str = "yes",
    underlying: str | None = "HYPE",
    expiry: int | None = 1773133200,
    target: float | None = 34.5,
    settlement_source: str | None = "official_exchange_settlement",
    contract_class: str | None = "priceBinary",
    rules_text: str = "Resolves against the official exchange mark at expiry.",
    rules_source: str = "official_rules",
    two_sided: bool = True,
) -> NormalizedOutcomeMarket:
    venue_token_id = f"{venue}-{side}"
    book = NormalizedOrderBook.from_levels(
        venue=venue,
        asset_id=venue_token_id,
        bids=[{"price": "0.49", "size": "100"}],
        asks=[{"price": "0.51", "size": "100"}] if two_sided else [],
        snapshot_ts_ms=1773133100000,
    )
    key = OutcomeContractKey(
        venue=venue,
        venue_market_id=f"{venue}-market",
        venue_token_id=venue_token_id,
        normalized_event_id=f"{venue}:HYPE:20260310-1100:34.5",
        side=side,
        underlying=underlying,
        expiry_ts_utc=expiry,
        target_price=target,
        settlement_source=settlement_source,
        contract_class=contract_class,
        asset_id=venue_token_id,
    )
    return NormalizedOutcomeMarket.from_contract_key(
        contract_key=key,
        book=book,
        rules_text=rules_text,
        rules_source=rules_source,
    )


def test_classifies_exact_only_when_contract_rules_source_and_execution_match() -> None:
    left = _market(venue="polymarket", side="yes")
    right = _market(venue="hyperliquid", side="side_0")

    result = classify_venue_equivalence(left, right)

    assert result.match_class is EquivalenceClass.EXACT
    assert result.cross_venue_trade_allowed is True
    assert result.advisory_only is True
    assert result.not_for_runtime_policy is True
    assert result.reasons == ("exact_settlement_equivalence",)


def test_source_mismatch_blocks_cross_venue_trade_even_with_same_terms() -> None:
    left = _market(venue="polymarket", settlement_source="polymarket_rules")
    right = _market(venue="hyperliquid", side="side_0", settlement_source="hyperliquid_outcome_meta")

    result = classify_venue_equivalence(left, right)

    assert result.match_class is EquivalenceClass.SOURCE_MISMATCH
    assert result.cross_venue_trade_allowed is False
    assert "settlement_source_mismatch" in result.reasons


def test_time_and_threshold_mismatches_are_specific_fail_closed_classes() -> None:
    left = _market(venue="polymarket")

    time_mismatch = classify_venue_equivalence(left, _market(venue="hyperliquid", side="side_0", expiry=1773133500))
    threshold_mismatch = classify_venue_equivalence(left, _market(venue="hyperliquid", side="side_0", target=35.0))

    assert time_mismatch.match_class is EquivalenceClass.TIME_MISMATCH
    assert time_mismatch.cross_venue_trade_allowed is False
    assert "expiry_mismatch" in time_mismatch.reasons
    assert threshold_mismatch.match_class is EquivalenceClass.THRESHOLD_MISMATCH
    assert threshold_mismatch.cross_venue_trade_allowed is False
    assert "target_price_mismatch" in threshold_mismatch.reasons


def test_missing_rules_or_execution_evidence_blocks_exactness() -> None:
    missing_rules = classify_venue_equivalence(
        _market(venue="polymarket", rules_text=""),
        _market(venue="hyperliquid", side="side_0"),
    )
    missing_execution = classify_venue_equivalence(
        _market(venue="polymarket", two_sided=False),
        _market(venue="hyperliquid", side="side_0"),
    )

    assert missing_rules.match_class is EquivalenceClass.AMBIGUOUS_RULES
    assert missing_rules.cross_venue_trade_allowed is False
    assert "missing_rules_evidence" in missing_rules.reasons
    assert missing_execution.match_class is EquivalenceClass.NEAR_EQUIVALENT
    assert missing_execution.cross_venue_trade_allowed is False
    assert "missing_executable_evidence" in missing_execution.reasons


def test_cross_venue_equivalence_artifact_is_advisory_and_only_exact_pairs_are_actionable() -> None:
    polymarket = _market(venue="polymarket", side="yes")
    exact_hl = _market(venue="hyperliquid", side="side_0")
    source_mismatch_hl = _market(venue="hyperliquid", side="side_0", settlement_source="hyperliquid_outcome_meta")

    artifact = build_cross_venue_equivalence_artifact([polymarket, exact_hl, source_mismatch_hl])

    assert artifact["schema"] == "cross_venue_equivalence_v1"
    assert artifact["advisory_only"] is True
    assert artifact["not_for_runtime_policy"] is True
    assert artifact["cross_venue_trade_candidates_require_exact"] is True
    assert artifact["title_similarity_match_allowed"] is False
    assert artifact["strict_settlement_match_required"] is True
    assert artifact["pair_count"] == 2
    assert artifact["exact_pair_count"] == 1
    assert artifact["actionable_pair_count"] == 1
    assert artifact["class_counts"] == {"EXACT": 1, "SOURCE_MISMATCH": 1}
    assert artifact["non_exact_reason_counts"] == {"settlement_source_mismatch": 1}
    assert artifact["coverage_blocker_counts"] == {"no_exact_equivalence": 1}
    assert artifact["pairs"][0]["match_class"] == "EXACT"
    assert artifact["pairs"][0]["exact_settlement_match"] is True
    assert artifact["pairs"][0]["title_similarity_match_used"] is False
    assert artifact["pairs"][0]["cross_venue_trade_allowed"] is True
    assert artifact["pairs"][1]["match_class"] == "SOURCE_MISMATCH"
    assert artifact["pairs"][1]["exact_settlement_match"] is False
    assert artifact["pairs"][1]["strict_settlement_fields"]["settlement_source"] is False
    assert artifact["pairs"][1]["cross_venue_trade_allowed"] is False


def test_title_similarity_or_shared_event_id_never_creates_exact_equivalence() -> None:
    polymarket = _market(
        venue="polymarket",
        underlying=None,
        expiry=None,
        target=None,
        settlement_source=None,
        rules_text="",
        rules_source="",
    )
    hyperliquid = _market(
        venue="hyperliquid",
        side="side_0",
        underlying=None,
        expiry=None,
        target=None,
        settlement_source=None,
        rules_text="",
        rules_source="",
    )

    result = classify_venue_equivalence(polymarket, hyperliquid)
    artifact = build_cross_venue_equivalence_artifact([polymarket, hyperliquid])

    assert polymarket.contract_key.normalized_event_id.split(":", 1)[1] == hyperliquid.contract_key.normalized_event_id.split(":", 1)[1]
    assert result.match_class is not EquivalenceClass.EXACT
    assert result.cross_venue_trade_allowed is False
    assert "missing_settlement_source" in result.reasons
    assert artifact["title_similarity_match_allowed"] is False
    assert artifact["coverage_blocker_counts"] == {"no_exact_equivalence": 1}
    assert artifact["pairs"][0]["title_similarity_match_used"] is False
    assert artifact["pairs"][0]["exact_settlement_match"] is False



def test_different_rules_prose_can_be_exact_when_canonical_settlement_terms_match() -> None:
    left = _market(
        venue="polymarket",
        side="yes",
        rules_text="Resolves Yes if the official exchange mark is above the target at expiry.",
        rules_source="polymarket_rules",
        settlement_source="official_exchange_settlement",
    )
    right = _market(
        venue="hyperliquid",
        side="side_0",
        rules_text="Outcome 0 wins when the same official exchange settlement price exceeds the threshold.",
        rules_source="hyperliquid_rules",
        settlement_source="official_exchange_settlement",
    )

    result = classify_venue_equivalence(left, right)

    assert result.match_class is EquivalenceClass.EXACT
    assert result.cross_venue_trade_allowed is True
    assert result.reasons == ("exact_settlement_equivalence",)


def test_opposite_or_unknown_side_polarity_blocks_exactness() -> None:
    left = _market(venue="polymarket", side="yes")
    opposite = classify_venue_equivalence(left, _market(venue="hyperliquid", side="side_1"))
    unknown = classify_venue_equivalence(left, _market(venue="hyperliquid", side="outcome_a"))

    assert opposite.match_class is not EquivalenceClass.EXACT
    assert opposite.cross_venue_trade_allowed is False
    assert "side_polarity_mismatch" in opposite.reasons
    assert unknown.match_class is not EquivalenceClass.EXACT
    assert unknown.cross_venue_trade_allowed is False
    assert "side_polarity_unknown" in unknown.reasons


def test_side_polarity_is_reported_in_equivalence_artifact_fields() -> None:
    polymarket = _market(venue="polymarket", side="yes")
    opposite_hl = _market(venue="hyperliquid", side="side_1")

    artifact = build_cross_venue_equivalence_artifact([polymarket, opposite_hl])

    assert artifact["exact_pair_count"] == 0
    assert artifact["non_exact_reason_counts"] == {"side_polarity_mismatch": 1}
    assert artifact["pairs"][0]["strict_settlement_fields"]["side_polarity"] is False
    assert artifact["pairs"][0]["left"]["canonical_side"] == "yes"
    assert artifact["pairs"][0]["right"]["canonical_side"] == "no"



def test_cross_venue_equivalence_prefilters_implausible_pairs_with_reason_counts() -> None:
    polymarket_hype = _market(venue="polymarket", side="yes", underlying="HYPE")
    hyperliquid_btc = _market(venue="hyperliquid", side="side_0", underlying="BTC")
    hyperliquid_hype = _market(venue="hyperliquid", side="side_0", underlying="HYPE")

    artifact = build_cross_venue_equivalence_artifact([polymarket_hype, hyperliquid_btc, hyperliquid_hype])

    assert artifact["candidate_pair_count"] == 2
    assert artifact["pair_count"] == 1
    assert artifact["prefiltered_pair_count"] == 1
    assert artifact["prefilter_blocker_counts"] == {"prefilter_underlying_mismatch": 1}
    assert artifact["prefilter_preserves_diagnostics"] is True
    assert artifact["pairs"][0]["match_class"] == "EXACT"
