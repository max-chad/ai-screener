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


@dataclass(slots=True, frozen=True)
class PostMortemWindowComparison:
    current: PostMortemReport
    previous: PostMortemReport
    promote_rate_delta: float
    mean_adjusted_score_delta: float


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


def _promote_rate(report: PostMortemReport) -> float:
    if report.total_entries <= 0:
        return 0.0
    return report.decision_counts.get("promote", 0) / report.total_entries


def compare_post_mortem_windows(
    entries: list[DecisionJournalEntry],
    *,
    current_cycles: tuple[int, ...],
    previous_cycles: tuple[int, ...],
) -> PostMortemWindowComparison:
    current_set = set(current_cycles)
    previous_set = set(previous_cycles)

    current_report = summarize_decision_journal([row for row in entries if row.cycle_id in current_set])
    previous_report = summarize_decision_journal([row for row in entries if row.cycle_id in previous_set])

    return PostMortemWindowComparison(
        current=current_report,
        previous=previous_report,
        promote_rate_delta=_promote_rate(current_report) - _promote_rate(previous_report),
        mean_adjusted_score_delta=current_report.mean_adjusted_score - previous_report.mean_adjusted_score,
    )
