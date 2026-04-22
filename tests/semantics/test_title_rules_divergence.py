from src.semantics.title_rules_divergence import assess_title_rules_divergence
from src.signals.features import MarketFeature


def test_assess_title_rules_divergence_detects_comparator_conflict() -> None:
    signal = assess_title_rules_divergence(
        MarketFeature(
            market_id="m-divergence",
            question="Will CPI exceed 3% in April 2026?",
            rules_text="This market resolves YES if April 2026 CPI is below 3% according to the official BLS release.",
        )
    )

    assert signal.score == 0.9
    assert signal.flags == ("comparator_conflict",)


def test_assess_title_rules_divergence_detects_low_keyword_overlap() -> None:
    signal = assess_title_rules_divergence(
        MarketFeature(
            market_id="m-keywords",
            question="Will Apple release a foldable iPhone in 2026?",
            rules_text="This market resolves based on Samsung reporting new tablet shipments in Asia.",
        )
    )

    assert signal.score == 0.35
    assert signal.flags == ("low_keyword_overlap",)
