from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from itertools import combinations
from typing import Any

from src.semantics.venue_equivalence import EquivalenceClass, classify_venue_equivalence
from src.venues.models import NormalizedOutcomeMarket


def build_cross_venue_equivalence_artifact(rows: Iterable[NormalizedOutcomeMarket]) -> dict[str, Any]:
    """Build an advisory-only cross-venue equivalence report.

    This function reports exact/non-exact settlement equivalence between normalized
    venue rows. It does not generate scanner signals, promotions, runtime-policy
    inputs, or live execution candidates.
    """

    normalized_rows = list(rows)
    candidate_pairs = [
        (left, right)
        for left, right in combinations(normalized_rows, 2)
        if left.contract_key.venue != right.contract_key.venue
    ]
    prefilter_blocker_counts: Counter[str] = Counter()
    prefilter_rows: list[dict[str, Any]] = []
    plausible_pairs: list[tuple[NormalizedOutcomeMarket, NormalizedOutcomeMarket]] = []
    for left, right in candidate_pairs:
        blocker = _prefilter_blocker(left, right)
        if blocker is None:
            plausible_pairs.append((left, right))
            continue
        prefilter_blocker_counts[blocker] += 1
        prefilter_rows.append(_prefilter_row(left, right, blocker))

    pairs = [classify_venue_equivalence(left, right) for left, right in plausible_pairs]
    pair_rows = [pair.to_artifact_dict() for pair in pairs]
    class_counts = Counter(pair.match_class.value for pair in pairs)
    non_exact_reason_counts: Counter[str] = Counter()
    coverage_blocker_counts: Counter[str] = Counter()
    for pair in pairs:
        if pair.match_class is EquivalenceClass.EXACT:
            continue
        for reason in pair.reasons:
            non_exact_reason_counts[reason] += 1
        coverage_blocker_counts["no_exact_equivalence"] += 1
    exact_pair_count = class_counts.get(EquivalenceClass.EXACT.value, 0)
    actionable_pair_count = sum(1 for pair in pairs if pair.cross_venue_trade_allowed)

    return {
        "schema": "cross_venue_equivalence_v1",
        "advisory_only": True,
        "not_for_runtime_policy": True,
        "generates_signals": False,
        "all_mids_executable_evidence": False,
        "cross_venue_trade_candidates_require_exact": True,
        "strict_settlement_match_required": True,
        "title_similarity_match_allowed": False,
        "all_non_exact_pairs_blocked": all(
            pair.cross_venue_trade_allowed is (pair.match_class is EquivalenceClass.EXACT) for pair in pairs
        ),
        "row_count": len(normalized_rows),
        "candidate_pair_count": len(candidate_pairs),
        "pair_count": len(pairs),
        "prefiltered_pair_count": sum(prefilter_blocker_counts.values()),
        "prefilter_blocker_counts": dict(sorted(prefilter_blocker_counts.items())),
        "prefilter_preserves_diagnostics": True,
        "prefilter_rows": prefilter_rows,
        "exact_pair_count": exact_pair_count,
        "actionable_pair_count": actionable_pair_count,
        "class_counts": dict(sorted(class_counts.items())),
        "non_exact_reason_counts": dict(sorted(non_exact_reason_counts.items())),
        "coverage_blocker_counts": dict(sorted(coverage_blocker_counts.items())),
        "pairs": pair_rows,
    }


def _prefilter_blocker(left: NormalizedOutcomeMarket, right: NormalizedOutcomeMarket) -> str | None:
    left_key = left.contract_key
    right_key = right.contract_key
    if _known_mismatch(left_key.underlying, right_key.underlying):
        return "prefilter_underlying_mismatch"
    if _known_mismatch(left_key.contract_class, right_key.contract_class):
        return "prefilter_contract_class_mismatch"
    if left_key.expiry_ts_utc is not None and right_key.expiry_ts_utc is not None and left_key.expiry_ts_utc != right_key.expiry_ts_utc:
        return "prefilter_expiry_mismatch"
    if left_key.target_price is not None and right_key.target_price is not None and abs(float(left_key.target_price) - float(right_key.target_price)) > 1e-9:
        return "prefilter_target_price_mismatch"
    return None


def _prefilter_row(left: NormalizedOutcomeMarket, right: NormalizedOutcomeMarket, blocker: str) -> dict[str, Any]:
    return {
        "left": _identity(left),
        "right": _identity(right),
        "prefilter_blocker": blocker,
        "classified": False,
        "cross_venue_trade_allowed": False,
    }


def _identity(row: NormalizedOutcomeMarket) -> dict[str, Any]:
    key = row.contract_key
    return {
        "venue": key.venue,
        "venue_market_id": key.venue_market_id,
        "venue_token_id": key.venue_token_id,
        "side": key.side,
        "underlying": key.underlying,
        "expiry_ts_utc": key.expiry_ts_utc,
        "target_price": key.target_price,
        "settlement_source": key.settlement_source,
        "contract_class": key.contract_class,
    }


def _known_mismatch(left: object, right: object) -> bool:
    left_text = _norm(left)
    right_text = _norm(right)
    return bool(left_text and right_text and left_text != right_text)


def _norm(value: object) -> str:
    return " ".join(str(value or "").strip().casefold().split())
