from __future__ import annotations

import math
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any


DIAGNOSTIC_VERSION = 1
DEFAULT_FALLBACK_FEE_BPS = 4.0

_PRICE_FIELDS = ("reference_price", "price")
_PROBABILITY_FIELDS = (
    "advisory_forecast_probability",
    "hybrid_probability",
    "forecast_probability",
    "model_probability",
    "predicted_probability",
)
_SIDE_FIELDS = ("trade_side", "side", "action")
_ADVERSE_SELECTION_BPS_FIELDS = ("adverse_selection_bps", "adverse_selection_allowance_bps")
_CAPACITY_NOTIONAL_FIELDS = (
    "capacity_notional",
    "structural_pair_depth_capacity_notional",
    "executable_notional",
)
_QUOTE_FRESHNESS_READY_FIELDS = ("quote_freshness_ready", "quote_book_freshness_ready")
_STRUCTURAL_EDGE_FIELD = "structural_pair_executable_edge_bps"
_ADVISORY_EV_GOVERNANCE_PASSTHROUGH_FIELDS = (
    "forecast_quality_label",
    "family_horizon_calibration_label",
    "calibration_label",
    "forecast_brier_score",
    "brier_score",
    "forecast_baseline_brier_score",
    "baseline_brier_score",
    "forecast_log_loss",
    "log_loss",
    "forecast_baseline_log_loss",
    "baseline_log_loss",
    "calibration_error",
    "forecast_calibration_error",
    "forecast_metric_sample_count",
    "forecast_sample_count",
    "calibration_bucket_count",
    "forecast_metrics_advisory_only",
    "forecast_metrics_not_for_runtime_policy",
    "forecast_evaluation_mode",
    "forecast_split_mode",
    "time_split_mode",
    "train_window_end_cycle_id",
    "evaluation_cycle_id",
    "leakage_check_passed",
    "leak_check_passed",
    "semantic_ambiguity_blocked",
    "semantic_ambiguity_score",
    "semantic_risk_score",
    "semantic_ambiguity_level",
    "semantic_risk_level",
    "resolution_risk_score",
    "resolution_ambiguity_level",
    "resolution_risk_label",
)


def build_expected_value_diagnostic(
    candidate: Mapping[str, Any],
    *,
    fallback_fee_bps: float = DEFAULT_FALLBACK_FEE_BPS,
) -> dict[str, object]:
    side, side_source, side_invalid = _side(candidate)
    price, price_source, price_invalid = _unit_value(candidate, _PRICE_FIELDS, allow_zero=False)
    probability, probability_source, probability_invalid = _trusted_probability_value(candidate)
    ignored_probability_placeholder_fields = _ignored_probability_placeholder_fields(candidate)
    structural_edge = _finite_float(candidate.get(_STRUCTURAL_EDGE_FIELD))
    structural_edge_available = structural_edge is not None and structural_edge > 0.0

    unavailable_reasons: list[str] = []
    if side is None:
        unavailable_reasons.append("invalid_side" if side_invalid else "missing_side")
    if price is None:
        unavailable_reasons.append("invalid_price" if price_invalid else "missing_price")
    if probability is None:
        unavailable_reasons.append("invalid_probability" if probability_invalid else "missing_probability")

    fee_bps, fee_source = _fee_bps(
        candidate,
        price=price,
        fallback_fee_bps=fallback_fee_bps,
    )
    spread_cost_bps, spread_cost_source = _spread_cost_bps(candidate)
    adverse_selection_bps, adverse_selection_source = _adverse_selection_bps(candidate)
    capacity_notional, capacity_source = _capacity_notional(candidate)
    quote_freshness_ready, quote_freshness_source, quote_age_seconds, quote_freshness_blocker = (
        _quote_freshness(candidate)
    )
    economic_input_blockers = _economic_input_blockers(
        fee_source=fee_source,
        spread_cost_source=spread_cost_source,
        adverse_selection_source=adverse_selection_source,
        capacity_source=capacity_source,
        capacity_notional=capacity_notional,
        quote_freshness_ready=quote_freshness_ready,
        quote_freshness_blocker=quote_freshness_blocker,
    )
    economics_evidence_complete = not economic_input_blockers
    if economic_input_blockers:
        unavailable_reasons.extend(economic_input_blockers)
    probability_ev_available = not unavailable_reasons
    fee_cost_bps = _absolute_probability_cost_bps(price, fee_bps)
    spread_cost_probability_bps = _absolute_probability_cost_bps(price, spread_cost_bps)
    adverse_selection_cost_bps = _absolute_probability_cost_bps(price, adverse_selection_bps)
    execution_cost_bps = (
        _round_bps(fee_cost_bps + spread_cost_probability_bps)
        if fee_cost_bps is not None and spread_cost_probability_bps is not None
        else None
    )
    total_probability_cost_bps = (
        _round_bps(execution_cost_bps + adverse_selection_cost_bps)
        if execution_cost_bps is not None and adverse_selection_cost_bps is not None
        else None
    )

    gross_edge_bps: float | None = None
    net_ev_bps: float | None = None
    net_ev_per_share: float | None = None
    break_even_probability: float | None = None
    probability_margin_bps: float | None = None
    positive_after_cost: bool | None = None
    if probability_ev_available and side is not None and price is not None and probability is not None:
        total_cost = total_probability_cost_bps or 0.0
        gross_edge = probability - price if side == "buy" else price - probability
        gross_edge_bps = _round_bps(gross_edge * 10_000.0)
        cost_probability = total_cost / 10_000.0
        break_even_probability = _round_probability(price + cost_probability if side == "buy" else price - cost_probability)
        probability_margin = probability - break_even_probability if side == "buy" else break_even_probability - probability
        probability_margin_bps = _round_bps(probability_margin * 10_000.0)
        net_ev_bps = probability_margin_bps
        net_ev_per_share = round(net_ev_bps / 10_000.0, 8)
        positive_after_cost = net_ev_bps > 0.0

    diagnostic: dict[str, object] = {
        "version": DIAGNOSTIC_VERSION,
        "advisory_only": True,
        "compare_only": True,
        "not_for_runtime_policy": True,
        "status": "available" if probability_ev_available else "unavailable",
        "probability_ev_available": probability_ev_available,
        "unavailable_reasons": unavailable_reasons,
        "side": side or "missing",
        "side_source": side_source,
        "price": _round_probability(price),
        "price_source": price_source,
        "probability": _round_probability(probability),
        "probability_source": probability_source,
        "probability_source_precedence": list(_PROBABILITY_FIELDS),
        "ignored_probability_placeholder_fields": ignored_probability_placeholder_fields,
        "fee_bps": fee_bps,
        "fee_source": fee_source,
        "fee_cost_bps": fee_cost_bps,
        "spread_cost_bps": spread_cost_bps,
        "spread_cost_source": spread_cost_source,
        "spread_cost_probability_bps": spread_cost_probability_bps,
        "execution_cost_bps": execution_cost_bps,
        "adverse_selection_bps": adverse_selection_bps,
        "adverse_selection_source": adverse_selection_source,
        "adverse_selection_cost_bps": adverse_selection_cost_bps,
        "capacity_notional": _round_probability(capacity_notional),
        "capacity_source": capacity_source,
        "quote_freshness_ready": quote_freshness_ready,
        "quote_freshness_source": quote_freshness_source,
        "quote_age_seconds": _round_probability(quote_age_seconds),
        "economics_evidence_complete": economics_evidence_complete,
        "economic_input_blockers": tuple(economic_input_blockers),
        "total_probability_cost_bps": total_probability_cost_bps,
        "break_even_probability": break_even_probability,
        "probability_margin_bps": probability_margin_bps,
        "gross_edge_bps": gross_edge_bps,
        "net_ev_bps": net_ev_bps,
        "net_ev_per_share": net_ev_per_share,
        "positive_after_cost": positive_after_cost,
        "structural_edge_available": structural_edge_available,
        "structural_executable_edge_bps": _round_bps(structural_edge) if structural_edge_available else None,
        "structural_edge_source": _STRUCTURAL_EDGE_FIELD if structural_edge_available else "missing",
        "structural_edge_label": (
            "structural_executable_edge_not_probability_ev" if structural_edge_available else "missing"
        ),
    }
    for field in _ADVISORY_EV_GOVERNANCE_PASSTHROUGH_FIELDS:
        if field in candidate:
            diagnostic[field] = candidate[field]
    return diagnostic


def build_expected_value_input_diagnostic(candidate: Mapping[str, Any]) -> dict[str, object]:
    probability_fields_present = _present_fields(candidate, _PROBABILITY_FIELDS)
    price_fields_present = _present_fields(candidate, _PRICE_FIELDS)
    side_fields_present = _present_fields(candidate, _SIDE_FIELDS)
    probability, probability_source, _probability_invalid = _trusted_probability_value(candidate)

    return {
        "version": DIAGNOSTIC_VERSION,
        "advisory_only": True,
        "compare_only": True,
        "probability_fields_present": probability_fields_present,
        "probability_fields_missing": _missing_fields(_PROBABILITY_FIELDS, probability_fields_present),
        "price_fields_present": price_fields_present,
        "price_fields_missing": _missing_fields(_PRICE_FIELDS, price_fields_present),
        "side_fields_present": side_fields_present,
        "side_fields_missing": _missing_fields(_SIDE_FIELDS, side_fields_present),
        "probability_available": probability is not None,
        "probability_source": probability_source,
        "probability_source_precedence": list(_PROBABILITY_FIELDS),
        "ignored_probability_placeholder_fields": _ignored_probability_placeholder_fields(candidate),
        "price_available": _has_unit_value(candidate, _PRICE_FIELDS, allow_zero=False),
        "side_available": _has_buy_sell_side(candidate),
        "probability_recovery_candidate": "none",
        "recovery_candidate_reason": "non_probability_fields_not_used",
    }


def summarize_expected_value_diagnostics(
    rows: Sequence[Mapping[str, Any]],
    *,
    top_n: int = 10,
) -> dict[str, object]:
    unavailable_reason_counts: Counter[str] = Counter()
    blocker_counts_by_family: dict[str, Counter[str]] = {}
    blocker_counts_by_category: dict[str, Counter[str]] = {}
    blocker_counts_by_source_type: dict[str, Counter[str]] = {}
    probability_source_counts: Counter[str] = Counter()
    top_positive_candidates: list[dict[str, object]] = []
    available_count = 0
    positive_count = 0
    negative_count = 0
    zero_count = 0
    structural_edge_count = 0

    for row in rows:
        diagnostic = row.get("expected_value_diagnostics")
        if not isinstance(diagnostic, Mapping):
            unavailable_reason_counts["missing_expected_value_diagnostics"] += 1
            continue

        if _coerce_bool(diagnostic.get("structural_edge_available")):
            structural_edge_count += 1

        trusted_ev_available, unavailable_reasons = _trusted_complete_ev_state(diagnostic)
        if trusted_ev_available:
            available_count += 1
            probability_source = _text(diagnostic.get("probability_source"))
            if probability_source and probability_source != "missing":
                probability_source_counts[probability_source] += 1

            net_ev_bps = _finite_float(diagnostic.get("net_ev_bps"))
            if net_ev_bps is None:
                continue
            if net_ev_bps > 0.0:
                positive_count += 1
                top_positive_candidates.append(
                    {
                        "candidate_key": _text(row.get("candidate_key")),
                        "hypothesis_id": _text(row.get("hypothesis_id")),
                        "family": _text(row.get("family")) or "missing",
                        "market_id": _text(row.get("market_id")) or "missing",
                        "net_ev_bps": _round_bps(net_ev_bps),
                    }
                )
            elif net_ev_bps < 0.0:
                negative_count += 1
            else:
                zero_count += 1
            continue

        reasons = unavailable_reasons or _texts(diagnostic.get("unavailable_reasons"))
        unavailable_reason_counts.update(reasons or ("unknown",))
        _update_nested_counts(blocker_counts_by_family, _text(row.get("family")) or "missing", reasons or ("unknown",))
        _update_nested_counts(
            blocker_counts_by_category,
            _text(row.get("market_category") or row.get("category")) or "missing",
            reasons or ("unknown",),
        )
        _update_nested_counts(
            blocker_counts_by_source_type,
            _text(row.get("source_type")) or "missing",
            reasons or ("unknown",),
        )

    unavailable_count = max(0, len(rows) - available_count)
    top_positive_candidates.sort(
        key=lambda candidate: (
            -float(candidate["net_ev_bps"]),
            str(candidate["hypothesis_id"]),
            str(candidate["candidate_key"]),
        )
    )
    if top_n < 0:
        top_n = 0

    return {
        "expected_value_diagnostics_version": DIAGNOSTIC_VERSION,
        "expected_value_diagnostics_advisory_only": True,
        "expected_value_candidates_total": len(rows),
        "expected_value_probability_ev_available": available_count,
        "expected_value_probability_ev_unavailable": unavailable_count,
        "expected_value_unavailable_reason_counts": _sorted_positive_counts(unavailable_reason_counts),
        "expected_value_economic_blocker_counts_by_family": _sorted_nested_positive_counts(blocker_counts_by_family),
        "expected_value_economic_blocker_counts_by_category": _sorted_nested_positive_counts(blocker_counts_by_category),
        "expected_value_economic_blocker_counts_by_source_type": _sorted_nested_positive_counts(blocker_counts_by_source_type),
        "expected_value_probability_source_counts": _sorted_positive_counts(probability_source_counts),
        "expected_value_positive_after_cost_candidates": positive_count,
        "expected_value_negative_after_cost_candidates": negative_count,
        "expected_value_zero_after_cost_candidates": zero_count,
        "expected_value_structural_edge_candidates": structural_edge_count,
        "expected_value_top_positive_candidates": top_positive_candidates[:top_n],
    }


def summarize_expected_value_input_diagnostics(rows: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    probability_field_presence_counts: Counter[str] = Counter()
    missing_probability_by_family: Counter[str] = Counter()
    missing_probability_by_source_type: Counter[str] = Counter()
    invalid_or_missing_side_by_family: Counter[str] = Counter()
    probability_available_count = 0
    price_available_count = 0
    side_available_count = 0
    available_price_missing_probability_count = 0

    for row in rows:
        diagnostic = row.get("expected_value_input_diagnostics")
        if isinstance(diagnostic, Mapping):
            probability_available = _coerce_bool(diagnostic.get("probability_available"))
            price_available = _coerce_bool(diagnostic.get("price_available"))
            side_available = _coerce_bool(diagnostic.get("side_available"))
            for field in _texts(diagnostic.get("probability_fields_present")):
                if field in _PROBABILITY_FIELDS:
                    probability_field_presence_counts[field] += 1
        else:
            probability_available = False
            price_available = False
            side_available = False

        if probability_available:
            probability_available_count += 1
        else:
            family = _text(row.get("family")) or "missing"
            source_type = _text(row.get("source_type")) or "missing"
            missing_probability_by_family[family] += 1
            missing_probability_by_source_type[source_type] += 1

        if price_available:
            price_available_count += 1
        if side_available:
            side_available_count += 1
        else:
            invalid_or_missing_side_by_family[_text(row.get("family")) or "missing"] += 1

        if price_available and not probability_available:
            available_price_missing_probability_count += 1

    total = len(rows)
    return {
        "expected_value_input_diagnostics_version": DIAGNOSTIC_VERSION,
        "expected_value_input_diagnostics_advisory_only": True,
        "expected_value_input_diagnostics_compare_only": True,
        "expected_value_input_candidates_total": total,
        "expected_value_input_probability_available": probability_available_count,
        "expected_value_input_probability_unavailable": max(0, total - probability_available_count),
        "expected_value_input_price_available": price_available_count,
        "expected_value_input_price_unavailable": max(0, total - price_available_count),
        "expected_value_input_side_available": side_available_count,
        "expected_value_input_side_unavailable": max(0, total - side_available_count),
        "expected_value_input_probability_field_presence_counts": _sorted_positive_counts(
            probability_field_presence_counts
        ),
        "expected_value_input_missing_probability_by_family": _sorted_positive_counts(
            missing_probability_by_family
        ),
        "expected_value_input_missing_probability_by_source_type": _sorted_positive_counts(
            missing_probability_by_source_type
        ),
        "expected_value_input_invalid_or_missing_side_by_family": _sorted_positive_counts(
            invalid_or_missing_side_by_family
        ),
        "expected_value_input_available_price_missing_probability_count": (
            available_price_missing_probability_count
        ),
    }


def build_ev_counterfactual_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """Compare current promote decisions with an EV-positive candidate set.

    This is intentionally diagnostic-only. It reads already materialized
    candidate evidence rows and returns artifact fields; callers must not feed
    these values back into validation, governance, or execution policy.
    """

    current_promotes = 0
    ev_positive_candidates = 0
    overlap_count = 0
    current_promoted_ev_negative_count = 0
    ev_positive_not_promoted_count = 0
    ev_positive_family_counts: Counter[str] = Counter()

    for row in rows:
        decision = _text(row.get("decision") or row.get("governance_decision"))
        is_current_promote = decision == "promote"
        if is_current_promote:
            current_promotes += 1

        diagnostic = row.get("expected_value_diagnostics")
        if not isinstance(diagnostic, Mapping) or not _trusted_complete_ev_state(diagnostic)[0]:
            continue
        net_ev_bps = _finite_float(diagnostic.get("net_ev_bps"))
        if net_ev_bps is None:
            continue

        is_ev_positive = net_ev_bps > 0.0
        if is_ev_positive:
            ev_positive_candidates += 1
            ev_positive_family_counts[_text(row.get("family")) or "missing"] += 1
            if is_current_promote:
                overlap_count += 1
            else:
                ev_positive_not_promoted_count += 1
        elif net_ev_bps < 0.0 and is_current_promote:
            current_promoted_ev_negative_count += 1

    return {
        "ev_counterfactual_current_promotes": current_promotes,
        "ev_counterfactual_ev_positive_candidates": ev_positive_candidates,
        "ev_counterfactual_overlap_count": overlap_count,
        "ev_counterfactual_current_promoted_ev_negative_count": current_promoted_ev_negative_count,
        "ev_counterfactual_ev_positive_not_promoted_count": ev_positive_not_promoted_count,
        "ev_counterfactual_family_counts": _sorted_positive_counts(ev_positive_family_counts),
    }


def build_phase4_ev_promotion_diagnostics(rows: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """Build Phase 4 compare-only EV/promotion alignment diagnostics.

    Phase 4 is reporting-only here: it compares the current promote set with
    trusted EV-positive evidence and never authorizes promotion, CLOB submit,
    cancellation, or live execution.  Missing/unsafe EV diagnostics fail closed
    into blocker counts rather than being treated as neutral proof.
    """

    current_promotes = 0
    ev_positive_candidates = 0
    overlap_count = 0
    current_promoted_ev_negative_count = 0
    ev_positive_not_promoted_count = 0
    trusted_ev_rows = 0
    untrusted_or_missing_rows = 0
    ev_positive_family_counts: Counter[str] = Counter()
    blocker_counts: Counter[str] = Counter()

    for row in rows:
        decision = _text(row.get("decision") or row.get("governance_decision"))
        is_current_promote = decision == "promote"
        if is_current_promote:
            current_promotes += 1

        diagnostic = row.get("expected_value_diagnostics")
        if not isinstance(diagnostic, Mapping):
            untrusted_or_missing_rows += 1
            blocker_counts["missing_expected_value_diagnostics"] += 1
            continue

        safety_flags_ok = (
            diagnostic.get("advisory_only") is True
            and diagnostic.get("compare_only") is True
            and diagnostic.get("not_for_runtime_policy") is True
        )
        if not safety_flags_ok:
            untrusted_or_missing_rows += 1
            blocker_counts["unsafe_expected_value_scope_flags"] += 1
            continue

        trusted_ev_available, trust_blockers = _trusted_complete_ev_state(diagnostic)
        if not trusted_ev_available:
            untrusted_or_missing_rows += 1
            reasons = trust_blockers or _texts(diagnostic.get("unavailable_reasons")) or ("unknown_ev_unavailable",)
            for reason in reasons:
                blocker_counts[reason] += 1
            continue

        net_ev_bps = _finite_float(diagnostic.get("net_ev_bps"))
        if net_ev_bps is None:
            untrusted_or_missing_rows += 1
            blocker_counts["missing_net_ev_bps"] += 1
            continue

        trusted_ev_rows += 1
        if net_ev_bps > 0.0:
            ev_positive_candidates += 1
            ev_positive_family_counts[_text(row.get("family")) or "missing"] += 1
            if is_current_promote:
                overlap_count += 1
            else:
                ev_positive_not_promoted_count += 1
        elif net_ev_bps < 0.0 and is_current_promote:
            current_promoted_ev_negative_count += 1

    mismatch_count = current_promoted_ev_negative_count + ev_positive_not_promoted_count
    if trusted_ev_rows <= 0:
        status = "phase4_compare_only_no_trusted_ev_evidence"
        next_action = "repair_expected_value_evidence_before_policy_discussion"
    elif untrusted_or_missing_rows > 0:
        status = "phase4_compare_only_evidence_blocked"
        next_action = "repair_expected_value_evidence_before_alignment_review"
    elif mismatch_count:
        status = "phase4_compare_only_policy_ev_mismatch_detected"
        next_action = "review_current_policy_vs_ev_counterfactual_before_any_policy_change"
    else:
        status = "phase4_compare_only_policy_ev_aligned_for_review"
        next_action = "continue_human_review_no_runtime_policy_change"

    return {
        "phase4_ev_compare_only_advisory_only": True,
        "phase4_ev_not_for_runtime_policy": True,
        "phase4_ev_status": status,
        "phase4_ev_next_action": next_action,
        "phase4_ev_trusted_ev_row_count": trusted_ev_rows,
        "phase4_ev_untrusted_or_missing_row_count": untrusted_or_missing_rows,
        "phase4_ev_current_promotes": current_promotes,
        "phase4_ev_positive_candidates": ev_positive_candidates,
        "phase4_ev_overlap_count": overlap_count,
        "phase4_ev_current_promoted_ev_negative_count": current_promoted_ev_negative_count,
        "phase4_ev_positive_not_promoted_count": ev_positive_not_promoted_count,
        "phase4_ev_mismatch_count": mismatch_count,
        "phase4_ev_blocker_counts": _sorted_positive_counts(blocker_counts),
        "phase4_ev_positive_family_counts": _sorted_positive_counts(ev_positive_family_counts),
        "phase4_ev_promotion_policy_changed": False,
        "phase4_ev_live_execution_authorized": False,
        "phase4_ev_clob_submission_authorized": False,
        "phase4_ev_clob_cancellation_authorized": False,
    }


def _trusted_complete_ev_state(diagnostic: Mapping[str, Any]) -> tuple[bool, tuple[str, ...]]:
    """Fail closed unless probability EV is backed by complete economics evidence."""

    blockers: list[str] = []
    if diagnostic.get("probability_ev_available") is not True:
        unavailable = _texts(diagnostic.get("unavailable_reasons")) or ("unknown_ev_unavailable",)
        return False, tuple(dict.fromkeys(unavailable))
    if not (
        diagnostic.get("advisory_only") is True
        and diagnostic.get("compare_only") is True
        and diagnostic.get("not_for_runtime_policy") is True
    ):
        blockers.append("unsafe_expected_value_scope_flags")
    if diagnostic.get("economics_evidence_complete") is not True:
        blockers.extend(_texts(diagnostic.get("economic_input_blockers")) or ("missing_economic_input_evidence",))
    if diagnostic.get("quote_freshness_ready") is not True:
        quote_blockers = _texts(diagnostic.get("economic_input_blockers"))
        quote_blocker = next((reason for reason in quote_blockers if "quote" in reason), "missing_quote_freshness")
        blockers.append(quote_blocker)
    if _finite_float(diagnostic.get("net_ev_bps")) is None:
        blockers.append("missing_net_ev_bps")

    deduped: list[str] = []
    for blocker in blockers:
        if blocker and blocker not in deduped:
            deduped.append(blocker)
    return not deduped, tuple(deduped)


def _unit_value(
    candidate: Mapping[str, Any],
    fields: Sequence[str],
    *,
    allow_zero: bool,
) -> tuple[float | None, str, bool]:
    for field in fields:
        if field not in candidate:
            continue
        raw = candidate.get(field)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        value = _finite_float(raw)
        if value is None:
            return None, field, True
        if allow_zero:
            if 0.0 <= value <= 1.0:
                return value, field, False
        elif 0.0 < value < 1.0:
            return value, field, False
        return None, field, True
    return None, "missing", False


def _is_degenerate_probability_placeholder(value: float) -> bool:
    return value in (0.0, 1.0)


def _trusted_probability_value(candidate: Mapping[str, Any]) -> tuple[float | None, str, bool]:
    """Select probability evidence with deterministic precedence.

    Exact 0/1 values are treated as scanner/default placeholders, not trusted
    probability evidence. They are skipped so accepted advisory forecast metadata
    can supply compare-only probability instead of being shadowed by defaults.
    """

    for field in _PROBABILITY_FIELDS:
        if field not in candidate:
            continue
        raw = candidate.get(field)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        value = _finite_float(raw)
        if value is None:
            return None, field, True
        if _is_degenerate_probability_placeholder(value):
            continue
        if 0.0 < value < 1.0:
            return value, field, False
        return None, field, True
    return None, "missing", False


def _ignored_probability_placeholder_fields(candidate: Mapping[str, Any]) -> list[str]:
    ignored: list[str] = []
    for field in sorted(_PROBABILITY_FIELDS):
        if field not in candidate:
            continue
        raw = candidate.get(field)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            continue
        value = _finite_float(raw)
        if value is not None and _is_degenerate_probability_placeholder(value):
            ignored.append(field)
    return ignored


def _present_fields(candidate: Mapping[str, Any], fields: Sequence[str]) -> list[str]:
    return [
        field
        for field in fields
        if field in candidate and _text(candidate.get(field))
    ]


def _missing_fields(fields: Sequence[str], present_fields: Sequence[str]) -> list[str]:
    present = set(present_fields)
    return [field for field in fields if field not in present]


def _has_unit_value(
    candidate: Mapping[str, Any],
    fields: Sequence[str],
    *,
    allow_zero: bool,
) -> bool:
    for field in fields:
        if field not in candidate:
            continue
        value = _finite_float(candidate.get(field))
        if value is None:
            continue
        if allow_zero and 0.0 <= value <= 1.0:
            return True
        if not allow_zero and 0.0 < value < 1.0:
            return True
    return False


def _has_buy_sell_side(candidate: Mapping[str, Any]) -> bool:
    return any(_text(candidate.get(field)).lower() in {"buy", "sell"} for field in _SIDE_FIELDS)


def _side(candidate: Mapping[str, Any]) -> tuple[str | None, str, bool]:
    for field in _SIDE_FIELDS:
        if field not in candidate:
            continue
        side = _text(candidate.get(field)).lower()
        if side in {"buy", "sell"}:
            return side, field, False
        return None, field, True
    return None, "missing", False


def _fee_bps(
    candidate: Mapping[str, Any],
    *,
    price: float | None,
    fallback_fee_bps: float,
) -> tuple[float, str]:
    fallback = max(0.0, _finite_float(fallback_fee_bps) or 0.0)
    taker_base_fee = _finite_float(candidate.get("taker_base_fee"))
    if taker_base_fee is None:
        return _round_bps(fallback), "fallback_fee_bps" if fallback > 0.0 else "missing"
    if taker_base_fee <= 0.0:
        return 0.0, "taker_base_fee"
    if price is None:
        return _round_bps(max(0.0, taker_base_fee)), "taker_base_fee"
    fee_bps = taker_base_fee * max(0.0, 1.0 - price)
    if fallback > 0.0:
        fee_bps = max(fee_bps, fallback)
    return _round_bps(fee_bps), "taker_base_fee"


def _spread_cost_bps(candidate: Mapping[str, Any]) -> tuple[float, str]:
    spread_bps = _finite_float(candidate.get("spread_bps"))
    if spread_bps is None or spread_bps <= 0.0:
        return 0.0, "missing"
    return _round_bps(spread_bps / 2.0), "spread_bps"


def _adverse_selection_bps(candidate: Mapping[str, Any]) -> tuple[float, str]:
    for field in _ADVERSE_SELECTION_BPS_FIELDS:
        if field not in candidate:
            continue
        value = _finite_float(candidate.get(field))
        if value is None or value < 0.0:
            return 0.0, field
        return _round_bps(value), field
    return 0.0, "missing"


def _capacity_notional(candidate: Mapping[str, Any]) -> tuple[float | None, str]:
    for field in _CAPACITY_NOTIONAL_FIELDS:
        if field not in candidate:
            continue
        value = _finite_float(candidate.get(field))
        if value is None or value <= 0.0:
            return None, field
        return round(value, 8), field
    return None, "missing"


def _quote_freshness(candidate: Mapping[str, Any]) -> tuple[bool, str, float | None, str | None]:
    quote_age_seconds = _finite_float(candidate.get("quote_age_seconds"))
    max_quote_age_seconds = _finite_float(candidate.get("max_quote_age_seconds"))
    for field in _QUOTE_FRESHNESS_READY_FIELDS:
        if field not in candidate:
            continue
        if candidate.get(field) is not True:
            return False, field, quote_age_seconds, "stale_quote_freshness"
        if "quote_age_seconds" in candidate and (quote_age_seconds is None or quote_age_seconds < 0.0):
            return False, "quote_age_seconds", quote_age_seconds, "invalid_quote_freshness"
        if max_quote_age_seconds is not None:
            if max_quote_age_seconds <= 0.0:
                return False, "max_quote_age_seconds", quote_age_seconds, "invalid_quote_freshness"
            if quote_age_seconds is None or quote_age_seconds > max_quote_age_seconds:
                return False, "quote_age_seconds", quote_age_seconds, "stale_quote_freshness"
        return True, field, quote_age_seconds, None

    if quote_age_seconds is not None or max_quote_age_seconds is not None:
        if quote_age_seconds is None or quote_age_seconds < 0.0:
            return False, "quote_age_seconds", quote_age_seconds, "invalid_quote_freshness"
        if max_quote_age_seconds is None or max_quote_age_seconds <= 0.0:
            return False, "max_quote_age_seconds", quote_age_seconds, "invalid_quote_freshness"
        if quote_age_seconds > max_quote_age_seconds:
            return False, "quote_age_seconds", quote_age_seconds, "stale_quote_freshness"
        return True, "quote_age_seconds", quote_age_seconds, None

    return False, "missing", None, "missing_quote_freshness"


def _economic_input_blockers(
    *,
    fee_source: str,
    spread_cost_source: str,
    adverse_selection_source: str,
    capacity_source: str,
    capacity_notional: float | None,
    quote_freshness_ready: bool,
    quote_freshness_blocker: str | None,
) -> list[str]:
    blockers: list[str] = []
    if fee_source in {"missing", "fallback_fee_bps"}:
        blockers.append("missing_fee_model")
    if spread_cost_source == "missing":
        blockers.append("missing_spread_cost")
    if adverse_selection_source == "missing":
        blockers.append("missing_adverse_selection_cost")
    if capacity_source == "missing" or capacity_notional is None or capacity_notional <= 0.0:
        blockers.append("missing_capacity")
    if not quote_freshness_ready:
        blockers.append(quote_freshness_blocker or "missing_quote_freshness")
    return blockers


def _absolute_probability_cost_bps(price: float | None, cost_bps: float | None) -> float | None:
    """Convert price-relative/notional cost bps into absolute probability bps."""

    if price is None or cost_bps is None:
        return None
    return _round_bps(max(0.0, price) * max(0.0, cost_bps))


def _finite_float(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value):
        return None
    return value


def _round_probability(value: float | None) -> float | None:
    if value is None:
        return None
    return round(value, 8)


def _round_bps(value: float | None) -> float | None:
    if value is None:
        return None
    return round(value, 3)


def _text(raw: Any) -> str:
    return str(raw).strip() if raw is not None else ""


def _texts(raw: Any) -> tuple[str, ...]:
    if raw is None:
        return ()
    values: Sequence[Any]
    if isinstance(raw, (str, bytes, bytearray)):
        values = (raw,)
    elif isinstance(raw, Sequence):
        values = raw
    else:
        values = (raw,)

    normalized: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = _text(value)
        if text and text not in seen:
            seen.add(text)
            normalized.append(text)
    return tuple(normalized)


def _coerce_bool(raw: Any) -> bool:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return math.isfinite(float(raw)) and float(raw) != 0.0
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _update_nested_counts(target: dict[str, Counter[str]], key: str, reasons: Sequence[str]) -> None:
    bucket = target.setdefault(key, Counter())
    bucket.update(reasons)


def _sorted_positive_counts(counter: Counter[str]) -> dict[str, int]:
    return {key: int(counter[key]) for key in sorted(counter) if counter[key] > 0}


def _sorted_nested_positive_counts(counters: Mapping[str, Counter[str]]) -> dict[str, dict[str, int]]:
    return {
        key: counts
        for key in sorted(counters)
        if (counts := _sorted_positive_counts(counters[key]))
    }
