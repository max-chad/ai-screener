from src.semantics.claim_graph import annotate_claim_graph
from src.signals.features import MarketFeature



def test_annotate_claim_graph_groups_same_event_markets_and_flags_neg_risk() -> None:
    annotated = annotate_claim_graph(
        [
            MarketFeature(market_id="m-fed-a", event_id="e-fed", event_title="Fed 2026", neg_risk=True),
            MarketFeature(market_id="m-fed-b", event_id="e-fed", event_title="Fed 2026"),
            MarketFeature(market_id="m-solo", event_id="e-solo", event_title="Solo 2026"),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-fed-a"].claim_cluster_id == "event:e-fed"
    assert by_market["m-fed-b"].claim_cluster_id == "event:e-fed"
    assert by_market["m-fed-a"].claim_graph_peer_count == 1
    assert by_market["m-fed-a"].claim_graph_peer_market_ids == ("m-fed-b",)
    assert "event_cluster_multi_market" in by_market["m-fed-a"].claim_graph_flags
    assert "event_cluster_neg_risk" in by_market["m-fed-b"].claim_graph_flags
    assert by_market["m-solo"].claim_graph_peer_count == 0
    assert by_market["m-solo"].claim_graph_peer_market_ids == ()



def test_annotate_claim_graph_falls_back_to_event_slug_then_title() -> None:
    annotated = annotate_claim_graph(
        [
            MarketFeature(market_id="m-slug-a", event_slug="fed-2026"),
            MarketFeature(market_id="m-slug-b", event_slug="fed-2026"),
            MarketFeature(market_id="m-title-a", event_title="Election 2026!"),
            MarketFeature(market_id="m-title-b", event_title="Election 2026!"),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-slug-a"].claim_cluster_id == "event-slug:fed-2026"
    assert by_market["m-slug-b"].claim_cluster_id == "event-slug:fed-2026"
    assert by_market["m-title-a"].claim_cluster_id == "event-title:election-2026"
    assert by_market["m-title-b"].claim_cluster_id == "event-title:election-2026"
    assert by_market["m-title-a"].claim_graph_peer_market_ids == ("m-title-b",)



def test_annotate_claim_graph_merges_mixed_metadata_completeness_into_one_cluster() -> None:
    annotated = annotate_claim_graph(
        [
            MarketFeature(market_id="m-full", event_id="e-fed", event_slug="fed-2026", event_title="Fed 2026"),
            MarketFeature(market_id="m-slug-only", event_slug="fed-2026", event_title="Fed 2026"),
        ]
    )

    by_market = {feature.market_id: feature for feature in annotated}

    assert by_market["m-full"].claim_cluster_id == "event:e-fed"
    assert by_market["m-slug-only"].claim_cluster_id == "event:e-fed"
    assert by_market["m-full"].claim_graph_peer_market_ids == ("m-slug-only",)
    assert by_market["m-slug-only"].claim_graph_peer_market_ids == ("m-full",)
