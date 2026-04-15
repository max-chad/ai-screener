from __future__ import annotations

from dataclasses import asdict, dataclass

from src.agents.validation_agent import ValidationDecision
from src.reporting.metrics import (
    EdgeDecayAlert,
    HypothesisMetric,
    detect_edge_decay_alerts,
    rank_hypotheses_by_robustness,
    risk_adjusted_score,
)
from src.reporting.post_mortem import PostMortemWindowComparison, compare_post_mortem_windows
from src.storage import DecisionJournalEntry


@dataclass(slots=True, frozen=True)
class ExplainedHypothesis:
    hypothesis_id: str
    robustness: float
    score: float
    risk_adjusted_score: float
    decision: ValidationDecision
    why: str


@dataclass(slots=True, frozen=True)
class DailyOperatorReport:
    top_hypotheses: tuple[ExplainedHypothesis, ...]
    alerts: tuple[EdgeDecayAlert, ...]
    window_comparison: PostMortemWindowComparison | None = None
    degradation_triggers: tuple[tuple[str, int], ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "top_hypotheses": [asdict(x) for x in self.top_hypotheses],
            "alerts": [asdict(x) for x in self.alerts],
            "window_comparison": asdict(self.window_comparison) if self.window_comparison is not None else None,
            "degradation_triggers": [
                {"reason": reason, "count": count} for reason, count in self.degradation_triggers
            ],
        }


def _why_text(decision: ValidationDecision, reason: str) -> str:
    if decision == "promote":
        return f"promoted because {reason}"
    if decision == "reject":
        return f"rejected because {reason}"
    if decision == "monitor":
        return f"monitored because {reason}"
    raise ValueError(f"Unknown decision value: {decision}")


def _collect_degradation_triggers(entries: list[DecisionJournalEntry]) -> tuple[tuple[str, int], ...]:
    counts: dict[str, int] = {}
    for row in entries:
        for token in row.decision_reason.split(","):
            reason = token.strip()
            if not reason or reason == "ok":
                continue
            counts[reason] = counts.get(reason, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return tuple(ranked)


def build_daily_operator_report(
    metrics: list[HypothesisMetric],
    *,
    top_n: int = 5,
    edge_decay_threshold: float = 0.05,
    decision_journal_entries: list[DecisionJournalEntry] | None = None,
    current_cycles: tuple[int, ...] | None = None,
    previous_cycles: tuple[int, ...] | None = None,
) -> DailyOperatorReport:
    if isinstance(top_n, bool) or not isinstance(top_n, int) or top_n <= 0:
        raise ValueError("top_n must be a positive integer")
    if isinstance(edge_decay_threshold, bool) or not isinstance(edge_decay_threshold, (int, float)):
        raise ValueError("edge decay threshold must be numeric")
    if not 0 <= float(edge_decay_threshold) <= 1:
        raise ValueError("edge decay threshold must be within [0,1]")

    ranked = rank_hypotheses_by_robustness(metrics)[:top_n]
    explained = tuple(
        ExplainedHypothesis(
            hypothesis_id=m.hypothesis_id,
            robustness=m.robustness,
            score=m.score,
            risk_adjusted_score=risk_adjusted_score(m),
            decision=m.decision,
            why=_why_text(m.decision, m.reason),
        )
        for m in ranked
    )
    alerts = tuple(detect_edge_decay_alerts(metrics, threshold=float(edge_decay_threshold)))

    window_comparison: PostMortemWindowComparison | None = None
    degradation_triggers: tuple[tuple[str, int], ...] = ()
    if decision_journal_entries is not None and current_cycles is not None and previous_cycles is not None:
        window_comparison = compare_post_mortem_windows(
            decision_journal_entries,
            current_cycles=current_cycles,
            previous_cycles=previous_cycles,
        )
        current_cycle_set = set(current_cycles)
        degradation_triggers = _collect_degradation_triggers(
            [row for row in decision_journal_entries if row.cycle_id in current_cycle_set]
        )

    return DailyOperatorReport(
        top_hypotheses=explained,
        alerts=alerts,
        window_comparison=window_comparison,
        degradation_triggers=degradation_triggers,
    )
