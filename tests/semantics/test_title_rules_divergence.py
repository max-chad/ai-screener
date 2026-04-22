from src.semantics.title_rules_divergence import assess_title_rules_divergence


def test_assess_title_rules_divergence_blocks_action_and_timeframe_mismatch() -> None:
    result = assess_title_rules_divergence(
        question="Will the Fed cut rates in June 2026?",
        rules_text=(
            "This market resolves YES if the Federal Reserve leaves rates unchanged "
            "after the July 2026 FOMC meeting."
        ),
    )

    assert result.blocked is True
    assert "title_rules_action_mismatch" in result.flags
    assert "title_rules_timeframe_mismatch" in result.flags
    assert result.score >= 0.6


def test_assess_title_rules_divergence_is_quiet_when_question_and_rules_align() -> None:
    result = assess_title_rules_divergence(
        question="Will US CPI exceed 3.0% in April 2026?",
        rules_text=(
            "This market resolves YES if the official BLS CPI release for April 2026 "
            "shows headline CPI above 3.0%."
        ),
    )

    assert result.blocked is False
    assert result.flags == ()
    assert result.score == 0.0


def test_assess_title_rules_divergence_flags_numeric_threshold_mismatch_without_full_block() -> None:
    result = assess_title_rules_divergence(
        question="Will US CPI exceed 3.0% in April 2026?",
        rules_text=(
            "This market resolves YES if the official BLS CPI release for April 2026 "
            "shows headline CPI above 2.5%."
        ),
    )

    assert result.blocked is False
    assert result.flags == ("title_rules_numeric_mismatch",)
    assert 0.2 <= result.score < 0.5


def test_assess_title_rules_divergence_detects_nominate_verb_family_mismatch() -> None:
    result = assess_title_rules_divergence(
        question="Will the president nominate Jane Doe in 2026?",
        rules_text="This market resolves YES if Jane Doe withdraws from consideration in 2026.",
    )

    assert result.blocked is False
    assert "title_rules_action_mismatch" in result.flags
    assert result.score >= 0.4


def test_assess_title_rules_divergence_handles_comma_formatted_thresholds() -> None:
    result = assess_title_rules_divergence(
        question="Will BTC exceed 100,000 in 2026?",
        rules_text="This market resolves YES if BTC trades above 101,000 during 2026.",
    )

    assert result.flags == ("title_rules_numeric_mismatch",)
    assert result.blocked is False


def test_assess_title_rules_divergence_does_not_flag_equivalent_month_end_deadlines() -> None:
    result = assess_title_rules_divergence(
        question="Will candidate X win by July 2026?",
        rules_text="This market resolves YES if candidate X wins before August 1, 2026.",
    )

    assert result.flags == ()
    assert result.blocked is False
    assert result.score == 0.0


def test_assess_title_rules_divergence_flags_inclusive_exclusive_comparator_difference() -> None:
    result = assess_title_rules_divergence(
        question="Will US CPI be at least 3.0% in April 2026?",
        rules_text="This market resolves YES if headline CPI is above 3.0% in April 2026.",
    )

    assert "title_rules_comparator_mismatch" in result.flags
    assert result.score >= 0.2



def test_assess_title_rules_divergence_preserves_negative_numeric_signs() -> None:
    result = assess_title_rules_divergence(
        question="Will CPI be below -0.5% in 2026?",
        rules_text="This market resolves YES if CPI is below 0.5% in 2026.",
    )

    assert "title_rules_numeric_mismatch" in result.flags
    assert result.blocked is False



def test_assess_title_rules_divergence_ignores_modal_may_in_rules_text() -> None:
    result = assess_title_rules_divergence(
        question="Will the Fed cut rates in June 2026?",
        rules_text="This market may resolve YES if the Federal Reserve cuts rates.",
    )

    assert "title_rules_timeframe_mismatch" not in result.flags



def test_assess_title_rules_divergence_flags_same_month_deadline_window_mismatch() -> None:
    result = assess_title_rules_divergence(
        question="Will candidate X win by July 2026?",
        rules_text="This market resolves YES if candidate X wins before July 1, 2026.",
    )

    assert "title_rules_timeframe_mismatch" in result.flags



def test_assess_title_rules_divergence_flags_range_mismatch_even_with_partial_numeric_overlap() -> None:
    result = assess_title_rules_divergence(
        question="Will CPI be between 2% and 3% in 2026?",
        rules_text="This market resolves YES if CPI is between 2% and 4% in 2026.",
    )

    assert "title_rules_numeric_mismatch" in result.flags



def test_assess_title_rules_divergence_flags_month_only_timeframe_mismatch() -> None:
    result = assess_title_rules_divergence(
        question="Will the Fed cut rates in June?",
        rules_text="This market resolves YES if the Federal Reserve cuts rates in July.",
    )

    assert "title_rules_timeframe_mismatch" in result.flags



def test_assess_title_rules_divergence_ignores_incidental_time_numerals() -> None:
    result = assess_title_rules_divergence(
        question="Will US CPI exceed 3.0% in April 2026?",
        rules_text=(
            "This market resolves YES if the 8:30 AM BLS release for April 2026 "
            "shows headline CPI above 3.0%."
        ),
    )

    assert "title_rules_numeric_mismatch" not in result.flags



def test_assess_title_rules_divergence_flags_conflicting_extra_rule_action() -> None:
    result = assess_title_rules_divergence(
        question="Will candidate X win in 2026?",
        rules_text="This market resolves YES if candidate X wins in 2026 and resigns before inauguration.",
    )

    assert "title_rules_action_mismatch" in result.flags



def test_assess_title_rules_divergence_flags_conflicting_extra_question_action() -> None:
    result = assess_title_rules_divergence(
        question="Will candidate X win in 2026 and resign before inauguration?",
        rules_text="This market resolves YES if candidate X wins in 2026.",
    )

    assert "title_rules_action_mismatch" in result.flags



def test_assess_title_rules_divergence_flags_asymmetric_month_narrowing() -> None:
    result = assess_title_rules_divergence(
        question="Will candidate X win in 2026?",
        rules_text="This market resolves YES if candidate X wins in June 2026.",
    )

    assert "title_rules_timeframe_mismatch" in result.flags



def test_assess_title_rules_divergence_treats_month_day_without_year_as_timeframe() -> None:
    result = assess_title_rules_divergence(
        question="Will candidate X win by July 1?",
        rules_text="This market resolves YES if candidate X wins by July 2.",
    )

    assert "title_rules_timeframe_mismatch" in result.flags
    assert "title_rules_numeric_mismatch" not in result.flags



def test_assess_title_rules_divergence_does_not_treat_verb_march_as_month() -> None:
    result = assess_title_rules_divergence(
        question="Will protesters march in 2026?",
        rules_text="This market resolves YES if protesters march in 2026.",
    )

    assert "title_rules_timeframe_mismatch" not in result.flags
