from src.semantics.claim_graph import annotate_claim_graph
from src.signals.features import MarketFeature


def test_annotate_claim_graph_groups_same_semantic_claim_id_into_exact_equivalent_cluster() -> None:
    annotated = annotate_claim_graph(
        [
            MarketFeature(
                market_id="m-a",
                semantic_claim_id="claim-cpi-apr-2026",
                semantic_claim_subject="us cpi",
                semantic_claim_time_scope="2026-04",
                semantic_claim_resolution_authority="Official BLS CPI release",
            ),
            MarketFeature(
                market_id="m-b",
                semantic_claim_id="claim-cpi-apr-2026",
                semantic_claim_subject="us cpi",
                semantic_claim_time_scope="2026-04",
                semantic_claim_resolution_authority="Official BLS CPI release",
            ),
            MarketFeature(market_id="m-solo", semantic_claim_id="claim-solo"),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}
    assert by_market["m-a"].claim_cluster_id == "semantic:claim-cpi-apr-2026"
    assert by_market["m-b"].claim_cluster_id == "semantic:claim-cpi-apr-2026"
    assert by_market["m-a"].claim_graph_peer_count == 1
    assert by_market["m-a"].claim_graph_peer_market_ids == ("m-b",)
    assert by_market["m-a"].claim_graph_relation_types == ("exact_equivalent",)
    assert by_market["m-solo"].claim_graph_peer_count == 0


def test_annotate_claim_graph_falls_back_to_semantic_subject_scope_and_authority() -> None:
    annotated = annotate_claim_graph(
        [
            MarketFeature(
                market_id="m-subject-a",
                semantic_claim_subject="fed funds target",
                semantic_claim_time_scope="2026-06",
                semantic_claim_resolution_authority="Federal Reserve statement",
            ),
            MarketFeature(
                market_id="m-subject-b",
                semantic_claim_subject="fed funds target",
                semantic_claim_time_scope="2026-06",
                semantic_claim_resolution_authority="Federal Reserve statement",
            ),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}
    assert by_market["m-subject-a"].claim_graph_peer_market_ids == ("m-subject-b",)
    assert by_market["m-subject-a"].claim_graph_relation_types == ("near_equivalent",)
    assert by_market["m-subject-a"].claim_cluster_id.startswith("semantic-subject:")
