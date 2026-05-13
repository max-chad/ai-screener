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
    pairs = [
        classify_venue_equivalence(left, right)
        for left, right in combinations(normalized_rows, 2)
        if left.contract_key.venue != right.contract_key.venue
    ]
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
        "pair_count": len(pairs),
        "exact_pair_count": exact_pair_count,
        "actionable_pair_count": actionable_pair_count,
        "class_counts": dict(sorted(class_counts.items())),
        "non_exact_reason_counts": dict(sorted(non_exact_reason_counts.items())),
        "coverage_blocker_counts": dict(sorted(coverage_blocker_counts.items())),
        "pairs": pair_rows,
    }
