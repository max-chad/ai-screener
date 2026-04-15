from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from src.storage import DecisionJournalEntry


@dataclass(slots=True, frozen=True)
class PostMortemReport:
    total_entries: int
    decision_counts: dict[str, int]
    regime_counts: dict[str, int]
    mean_validation_score: float
    mean_adjusted_score: float
    top_reasons: tuple[tuple[str, int], ...]


def summarize_decision_journal(entries: list[DecisionJournalEntry], top_n_reasons: int = 5) -> PostMortemReport:
    total_entries = len(entries)
    if total_entries == 0:
        return PostMortemReport(
            total_entries=0,
            decision_counts={},
            regime_counts={},
            mean_validation_score=0.0,
            mean_adjusted_score=0.0,
            top_reasons=(),
        )

    decision_counts = dict(Counter(row.decision for row in entries))
    regime_counts = dict(Counter(row.regime_state for row in entries))
    mean_validation_score = sum(row.validation_score for row in entries) / total_entries
    mean_adjusted_score = sum(row.adjusted_score for row in entries) / total_entries

    reason_counter: Counter[str] = Counter()
    for row in entries:
        for token in row.decision_reason.split(","):
            reason = token.strip()
            if reason:
                reason_counter[reason] += 1

    ranked_reasons = sorted(reason_counter.items(), key=lambda item: (-item[1], item[0]))[:top_n_reasons]

    return PostMortemReport(
        total_entries=total_entries,
        decision_counts=decision_counts,
        regime_counts=regime_counts,
        mean_validation_score=mean_validation_score,
        mean_adjusted_score=mean_adjusted_score,
        top_reasons=tuple(ranked_reasons),
    )
