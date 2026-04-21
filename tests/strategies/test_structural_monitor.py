from src.signals.features import MarketFeature
from src.strategies.structural_monitor import annotate_structural_relations



def test_annotate_structural_relations_detects_complementary_actions_within_same_cluster() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-cut",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
            ),
            MarketFeature(
                market_id="m-hold",
                claim_cluster_id="event:e-fed",
                question="Will the Fed hold rates in June 2026?",
            ),
            MarketFeature(
                market_id="m-solo",
                claim_cluster_id="event:e-other",
                question="Will inflation fall in June 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-cut"].claim_relation_count == 1
    assert by_market["m-cut"].claim_relation_peer_market_ids == ("m-hold",)
    assert by_market["m-cut"].claim_relation_types == ("complementary_action",)
    assert by_market["m-hold"].claim_relation_types == ("complementary_action",)
    assert by_market["m-solo"].claim_relation_count == 0
    assert by_market["m-solo"].claim_relation_types == ()



def test_annotate_structural_relations_detects_timeframe_ladders() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-june",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by June 2026?",
            ),
            MarketFeature(
                market_id="m-july",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by July 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-june"].claim_relation_types == ("timeframe_ladder",)
    assert by_market["m-july"].claim_relation_types == ("timeframe_ladder",)



def test_annotate_structural_relations_detects_threshold_and_comparator_splits() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-25",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 25 bps in June 2026?",
            ),
            MarketFeature(
                market_id="m-50",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by at least 50 bps in June 2026?",
            ),
            MarketFeature(
                market_id="m-over-25",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by above 25 bps in June 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert "threshold_ladder" in by_market["m-25"].claim_relation_types
    assert "threshold_ladder" in by_market["m-50"].claim_relation_types
    assert "comparator_split" in by_market["m-25"].claim_relation_types
    assert "comparator_split" in by_market["m-over-25"].claim_relation_types



def test_annotate_structural_relations_ignores_intra_market_title_rules_mismatch() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-title-a",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                rules_text="This market resolves YES if the Fed cuts rates in June 2026.",
            ),
            MarketFeature(
                market_id="m-title-b",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates in June 2026?",
                rules_text="This market resolves YES if the Fed holds rates unchanged in June 2026.",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-title-a"].claim_relation_count == 0
    assert by_market["m-title-a"].claim_relation_types == ()
    assert by_market["m-title-b"].claim_relation_count == 0
    assert by_market["m-title-b"].claim_relation_types == ()



def test_annotate_structural_relations_treats_equivalent_deadlines_as_same_scope() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-by-july",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by July 2026?",
            ),
            MarketFeature(
                market_id="m-before-august",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates before August 1, 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-by-july"].claim_relation_count == 0
    assert by_market["m-by-july"].claim_relation_types == ()
    assert by_market["m-before-august"].claim_relation_count == 0
    assert by_market["m-before-august"].claim_relation_types == ()



def test_annotate_structural_relations_ignores_opposite_temporal_operators() -> None:
    annotated = annotate_structural_relations(
        [
            MarketFeature(
                market_id="m-after-june",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates after June 2026?",
            ),
            MarketFeature(
                market_id="m-by-june",
                claim_cluster_id="event:e-fed",
                question="Will the Fed cut rates by June 2026?",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-after-june"].claim_relation_count == 0
    assert by_market["m-after-june"].claim_relation_types == ()
    assert by_market["m-by-june"].claim_relation_count == 0
    assert by_market["m-by-june"].claim_relation_types == ()
